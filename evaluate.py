"""Evaluation harness for the AI-written text (ties to course Sessions 9–10: validating AI outputs).

A small test set of facts, each with expected properties, is built from the sample (test) data.
Each case is sent to the model N times with the same prompt the app uses, and every output is
scored on properties a person can check:

* numbers_ok      every number in the text appears in the facts (analytics.check_numbers)
* topic_named     the expected topic (weakest topic, first focus topic, recap topic) is named
* first_name      student notes address the student by first name
* no_comparison   student notes with class comparison off do not compare with the class
* no_names        faculty summaries name no student
* reading_named   recap plans name at least one of the topic's readings

Results are appended to eval/results.csv, one row per output.

Run:  python evaluate.py --provider Gemini --runs 5      (key from .streamlit/secrets.toml or GEMINI_API_KEY)
      python evaluate.py --provider Claude --runs 5      (key from ANTHROPIC_API_KEY)
      python evaluate.py --provider None                 (rule-based baseline, no key needed)
Options: --pause seconds between calls (default 7, for free-tier limits), --retries after a rate limit,
         --course <code> to evaluate another course from courses/.
"""
from __future__ import annotations
import argparse
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import pandas as pd

import analytics as A
import prompts as P
from config import Course, load_course
from llm import DEFAULT_MODELS, LLM, LLMError, key_from_env, local_secrets

ROOT = Path(__file__).parent
RESULTS = ROOT / "eval" / "results.csv"
CHECKS = ["numbers_ok", "topic_named", "first_name", "no_comparison", "no_names", "reading_named"]
# "the class notes / slides" points to course material; it is not a comparison with classmates.
COMPARISON = re.compile(r"\bclass average|\bthe class\b(?!\s+(?:notes|slides|materials?|sessions?))|\bclassmates?\b"
                        r"|\bpeers?\b|\bother students\b|\bcohort\b", re.I)


def _topic_terms(course: Course, tid: str) -> list[str]:
    t = course.topic_by_id[tid]
    head = re.split(r"[,(]| and ", t["name"])[0].strip()          # "Semantic search, vector ..." -> "Semantic search"
    return list(dict.fromkeys([t["name"], t["short"], head]))


def _demo_tags(course: Course) -> dict[str, str]:
    """The true topics of the questions the test data leaves untagged (from the course's demo block)."""
    counters, tags = {}, {}
    untagged = set(course.demo.get("untagged", []))
    for quiz, topic, _ in course.demo.get("questions", []):
        counters[quiz] = counters.get(quiz, 0) + 1
        qid = f"Q{quiz[-1]}-{counters[quiz]:02d}"
        if qid in untagged:
            tags[qid] = topic
    return tags


def build_cases(data: dict | None = None, course: Course | None = None) -> list[dict]:
    C = course or load_course()
    data = data or A.load_folder(C.sample_dir)
    cases = []
    all_tags = _demo_tags(C)
    for name, tags, rules in [("base", {}, {}), ("tagged", all_tags, {}), ("strict", {}, {"weak_below": 55, "target": 80})]:
        res = A.compute(data, tags, rules, course=C)
        cases.append({"case_id": f"faculty-{name}", "kind": "faculty", "system": P.FACULTY_SYSTEM,
                      "facts": A.cohort_facts(res), "rule_text": A.faculty_summary_rule(res),
                      "expect": {"topic": _topic_terms(C, A.weakest_topics(res)[0]),
                                 "names": res.students["name"].tolist()}})

    res = A.compute(data, course=C)
    flagged = res.flagged["student_id"].head(2).tolist()
    others = res.students.loc[~res.students["flag"], "student_id"].head(2).tolist()
    for sid in flagged + others:
        f = A.focus_list(res, sid)
        for compare in (False, True):
            facts = A.student_facts(res, sid, compare=compare)
            cases.append({"case_id": f"student-{sid}-{'compare' if compare else 'own'}", "kind": "student",
                          "system": P.STUDENT_SYSTEM, "facts": facts,
                          "rule_text": A.student_summary_rule(res, sid, compare=compare),
                          "expect": {"topic": _topic_terms(C, f[0]["topic_id"]) if f else None,
                                     "first_name": facts["first_name"], "no_comparison": not compare}})

    for tid in A.weakest_topics(res, n=2):
        facts = A.recap_facts(res, tid)
        cases.append({"case_id": f"recap-{tid}", "kind": "recap", "system": P.RECAP_SYSTEM, "facts": facts,
                      "rule_text": A.recap_rule(facts),
                      "expect": {"topic": _topic_terms(C, tid), "readings": facts["readings"]}})
    return cases


def _mentions_reading(text: str, title: str) -> bool:
    """True if any three consecutive words of the reading title appear in the text."""
    words = re.findall(r"[\w'.-]+", title.lower())
    low = " ".join(re.findall(r"[\w'.-]+", text.lower()))
    return any(" ".join(words[i:i + 3]) in low for i in range(max(1, len(words) - 2)))


def score(case: dict, text: str) -> dict:
    """Score one output. Checks that do not apply to this kind of case are left blank."""
    exp, low = case["expect"], text.lower()
    bad = A.check_numbers(text, case["facts"])
    out = {c: None for c in CHECKS}
    out["numbers_ok"] = not bad
    out["unsupported"] = " ".join(bad)
    if exp.get("topic"):
        out["topic_named"] = any(_norm(t) in _norm(text) for t in exp["topic"])
    if "first_name" in exp:
        out["first_name"] = exp["first_name"].lower() in low
    if exp.get("no_comparison"):
        out["no_comparison"] = not COMPARISON.search(text)
    if "names" in exp:
        out["no_names"] = not any(n.lower() in low for n in exp["names"])
    if exp.get("readings"):                                  # topics with no listed readings skip this check
        out["reading_named"] = any(_mentions_reading(text, r) for r in exp["readings"])
    out["passed"] = all(v for c, v in out.items() if c in CHECKS and v is not None)
    return out


def _norm(s: str) -> str:
    """Lower case, British spelling: 'Organizational' and 'organisational' match."""
    return re.sub(r"iz(e|ed|es|ing|ation)", r"is\1", s.lower())


def _is_rate_limit(e: Exception) -> bool:
    """Errors worth waiting out: rate limits (429) and a temporarily overloaded model (503)."""
    msg = str(e)
    return any(s in msg for s in ("429", "RESOURCE_EXHAUSTED", "rate_limit", "503", "UNAVAILABLE", "overloaded"))         or "rate limit" in msg.lower()


def _retry_delay(e: Exception, attempt: int) -> float:
    """Seconds to wait after a rate-limit error: the delay the API asks for if it says, else a growing backoff."""
    m = re.search(r"retry(?:Delay'?:\s*'|\s+in\s+)([\d.]+)s", str(e), flags=re.I)
    return min(float(m.group(1)) + 1, 90) if m else min(20 * attempt, 90)


def run(cases: list[dict], llm: LLM | None = None, runs: int = 3, pause: float = 0.0, retries: int = 3,
        sleep=time.sleep, log=None) -> pd.DataFrame:
    """Run every case `runs` times through the model (or once through the rules if no model).

    `pause` seconds are left between model calls to stay under free-tier rate limits. A call that hits a
    rate limit is retried up to `retries` times after the delay the API asks for. Other errors are recorded.
    """
    use_ai = llm is not None and llm.available
    stamp = datetime.now().isoformat(timespec="seconds")
    rows, calls = [], 0
    for case in cases:
        for i in range(1, (runs if use_ai else 1) + 1):
            row = {"run_at": stamp, "provider": llm.provider if use_ai else "Rules",
                   "model": llm.model if use_ai else "", "case_id": case["case_id"], "kind": case["kind"], "run": i}
            if not use_ai:
                rows.append({**row, **score(case, case["rule_text"]), "error": "", "text": case["rule_text"]})
                continue
            for attempt in range(1, retries + 2):
                if calls and pause:
                    sleep(pause)
                calls += 1
                try:
                    text = llm.complete(case["system"], P.facts_block(case["facts"]),
                                        max_tokens=900 if case["kind"] == "recap" else 600)
                    row.update(score(case, text), error="", text=text)
                    break
                except LLMError as e:
                    if _is_rate_limit(e) and attempt <= retries:
                        wait = _retry_delay(e, attempt)
                        if log:
                            log(f"  rate limit on {case['case_id']}, waiting {wait:.0f}s (retry {attempt} of {retries})")
                        sleep(wait)
                        continue
                    row.update({c: None for c in CHECKS}, unsupported="", passed=False, error=str(e)[:200], text="")
                    break
            if log:
                log(f"{case['case_id']} run {i}: " + ("error" if row.get("error") else "passed" if row["passed"] else "failed"))
            rows.append(row)
    return pd.DataFrame(rows)


def summarise(df: pd.DataFrame) -> pd.DataFrame:
    """Share of outputs passing each check, by provider, model and kind of text."""
    if df.empty:
        return df
    g = df.groupby(["provider", "model", "kind"], dropna=False)
    out = g.agg(outputs=("case_id", "size"), errors=("error", lambda s: int((s.fillna("") != "").sum())))
    for c in ["numbers_ok", "topic_named", "passed"]:
        out[f"{c}_pct"] = g[c].apply(lambda s: round(100 * s.dropna().astype(bool).mean()) if s.notna().any() else None)
    out["last_run"] = g["run_at"].max()
    return out.reset_index()


def save(df: pd.DataFrame, path: Path = RESULTS) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, mode="a", header=not path.exists(), index=False)
    return path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--provider", choices=["Gemini", "Claude", "None"], default="Gemini")
    ap.add_argument("--model", default="")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--out", default=str(RESULTS))
    ap.add_argument("--pause", type=float, default=7.0,
                    help="seconds between model calls (default 7, under the Gemini free tier's 10 calls a minute)")
    ap.add_argument("--retries", type=int, default=3, help="retries after a rate-limit error (default 3)")
    ap.add_argument("--course", default=None, help="course code from courses/ (default: the default course)")
    a = ap.parse_args(argv)
    llm = None
    if a.provider != "None":
        llm = LLM(a.provider, key_from_env(a.provider, local_secrets()), a.model or DEFAULT_MODELS[a.provider])
        if not llm.available:
            print(f"No key found for {a.provider}. Add it to .streamlit/secrets.toml or set it as an "
                  "environment variable, or use --provider None.")
            return 1
    course = load_course(a.course) if a.course else load_course()
    cases = build_cases(course=course)
    df = run(cases, llm, a.runs, pause=a.pause if llm else 0, retries=a.retries, log=print if llm else None)
    path = save(df, Path(a.out))
    s = summarise(df)
    print(s.drop(columns="last_run").to_string(index=False))
    print(f"\n{len(df)} outputs, {int(df['passed'].sum())} passed every check. Appended to {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
