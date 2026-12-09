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

Run:  python evaluate.py --provider Gemini --runs 5      (key from GEMINI_API_KEY)
      python evaluate.py --provider Claude --runs 5      (key from ANTHROPIC_API_KEY)
      python evaluate.py --provider None                 (rule-based baseline, no key needed)
"""
from __future__ import annotations
import argparse
import re
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

import analytics as A
import prompts as P
from config import TOPIC_BY_ID
from llm import DEFAULT_MODELS, LLM, LLMError, key_from_env, local_secrets

ROOT = Path(__file__).parent
SAMPLE = ROOT / "data" / "sample"
RESULTS = ROOT / "eval" / "results.csv"
CHECKS = ["numbers_ok", "topic_named", "first_name", "no_comparison", "no_names", "reading_named"]
COMPARISON = re.compile(r"\bclass average|\bthe class\b|\bclassmates?\b|\bpeers?\b|\bother students\b|\bcohort\b", re.I)


def _topic_terms(tid: str) -> list[str]:
    return [TOPIC_BY_ID[tid]["name"], TOPIC_BY_ID[tid]["short"]]


def build_cases(data: dict | None = None) -> list[dict]:
    data = data or A.load_folder(SAMPLE)
    cases = []
    all_tags = {"Q2-02": "T4", "Q2-07": "T5", "Q2-09": "T5", "Q2-11": "T6"}
    for name, tags, rules in [("base", {}, {}), ("tagged", all_tags, {}), ("strict", {}, {"weak_below": 55, "target": 80})]:
        res = A.compute(data, tags, rules)
        cases.append({"case_id": f"faculty-{name}", "kind": "faculty", "system": P.FACULTY_SYSTEM,
                      "facts": A.cohort_facts(res), "rule_text": A.faculty_summary_rule(res),
                      "expect": {"topic": _topic_terms(A.weakest_topics(res)[0]),
                                 "names": res.students["name"].tolist()}})

    res = A.compute(data)
    flagged = res.flagged["student_id"].head(2).tolist()
    others = res.students.loc[~res.students["flag"], "student_id"].head(2).tolist()
    for sid in flagged + others:
        f = A.focus_list(res, sid)
        for compare in (False, True):
            facts = A.student_facts(res, sid, compare=compare)
            cases.append({"case_id": f"student-{sid}-{'compare' if compare else 'own'}", "kind": "student",
                          "system": P.STUDENT_SYSTEM, "facts": facts,
                          "rule_text": A.student_summary_rule(res, sid, compare=compare),
                          "expect": {"topic": _topic_terms(f[0]["topic_id"]) if f else None,
                                     "first_name": facts["first_name"], "no_comparison": not compare}})

    for tid in A.weakest_topics(res, n=2):
        facts = A.recap_facts(res, tid)
        cases.append({"case_id": f"recap-{tid}", "kind": "recap", "system": P.RECAP_SYSTEM, "facts": facts,
                      "rule_text": A.recap_rule(facts),
                      "expect": {"topic": _topic_terms(tid), "readings": facts["readings"]}})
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
        out["topic_named"] = any(t.lower() in low for t in exp["topic"])
    if "first_name" in exp:
        out["first_name"] = exp["first_name"].lower() in low
    if exp.get("no_comparison"):
        out["no_comparison"] = not COMPARISON.search(text)
    if "names" in exp:
        out["no_names"] = not any(n.lower() in low for n in exp["names"])
    if "readings" in exp:
        out["reading_named"] = any(_mentions_reading(text, r) for r in exp["readings"])
    out["passed"] = all(v for c, v in out.items() if c in CHECKS and v is not None)
    return out


def run(cases: list[dict], llm: LLM | None = None, runs: int = 3) -> pd.DataFrame:
    """Run every case `runs` times through the model (or once through the rules if no model)."""
    use_ai = llm is not None and llm.available
    stamp = datetime.now().isoformat(timespec="seconds")
    rows = []
    for case in cases:
        for i in range(1, (runs if use_ai else 1) + 1):
            row = {"run_at": stamp, "provider": llm.provider if use_ai else "Rules",
                   "model": llm.model if use_ai else "", "case_id": case["case_id"], "kind": case["kind"], "run": i}
            try:
                text = (llm.complete(case["system"], P.facts_block(case["facts"]),
                                     max_tokens=900 if case["kind"] == "recap" else 600)
                        if use_ai else case["rule_text"])
                row.update(score(case, text), error="", text=text)
            except LLMError as e:
                row.update({c: None for c in CHECKS}, unsupported="", passed=False, error=str(e)[:200], text="")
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
    a = ap.parse_args(argv)
    llm = None
    if a.provider != "None":
        llm = LLM(a.provider, key_from_env(a.provider, local_secrets()), a.model or DEFAULT_MODELS[a.provider])
        if not llm.available:
            print(f"No key found for {a.provider}. Add it to .streamlit/secrets.toml or set it as an "
                  "environment variable, or use --provider None.")
            return 1
    cases = build_cases()
    df = run(cases, llm, a.runs)
    path = save(df, Path(a.out))
    s = summarise(df)
    print(s.drop(columns="last_run").to_string(index=False))
    print(f"\n{len(df)} outputs, {int(df['passed'].sum())} passed every check. Appended to {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
