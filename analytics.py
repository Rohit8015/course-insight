"""Analytics for Course Insight: topic mastery, trends, support flags and focus lists.

All numbers are plain calculations on the LMS exports, so every figure the AI later
writes about can be traced back to the data. The AI never computes anything itself.
"""
from __future__ import annotations
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from config import ASSESSED, COURSE, RULES, TOPIC_BY_ID, TOPICS

REQUIRED = {
    "students": {"student_id", "name", "team"},
    "questions": {"question_id", "assessment", "question_text", "topic_id", "max_marks"},
    "quiz_responses": {"student_id", "question_id", "marks"},
    "classwork": {"student_id", "topic_id", "team_score_out_of_10", "submitted_late"},
    "activity_log": {"student_id", "session", "preread_opened_before_class"},
}


class DataError(ValueError):
    pass


def load_folder(folder: str | Path) -> dict[str, pd.DataFrame]:
    folder = Path(folder)
    return validate({name: pd.read_csv(folder / f"{name}.csv", dtype={"topic_id": str}) for name in REQUIRED})


def validate(data: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    for name, cols in REQUIRED.items():
        if name not in data:
            raise DataError(f"Missing file: {name}.csv")
        missing = cols - set(data[name].columns)
        if missing:
            raise DataError(f"{name}.csv is missing columns: {', '.join(sorted(missing))}")
    q = data["questions"].copy()
    q["topic_id"] = q["topic_id"].fillna("").astype(str).str.strip()
    data = dict(data)
    data["questions"] = q
    return data


def apply_tags(questions: pd.DataFrame, tags: dict[str, str]) -> pd.DataFrame:
    """Return questions with confirmed topic tags from Topic mapping applied."""
    q = questions.copy()
    for qid, topic in tags.items():
        q.loc[q["question_id"] == qid, "topic_id"] = topic
    return q


@dataclass
class Result:
    students: pd.DataFrame            # one row per student with all derived measures
    mastery: pd.DataFrame             # student_id x topic_id, 0-100 (NaN where not assessed)
    class_avg: dict[str, int]
    below_50: dict[str, int]
    evidence: dict[str, str]          # what each topic's mastery is based on
    preread_rate: list[int]           # % of students opening each session's pre-read
    quiz_avg: dict[str, int]
    untagged: pd.DataFrame
    overall_avg: int
    flagged: pd.DataFrame = field(default=None)


def compute(data: dict[str, pd.DataFrame], tags: dict[str, str] | None = None, rules: dict | None = None) -> Result:
    R = {**RULES, **(rules or {})}
    st = data["students"].copy()
    q = apply_tags(data["questions"], tags or {})
    resp = data["quiz_responses"].merge(q[["question_id", "assessment", "topic_id", "max_marks"]], on="question_id", how="left")
    cw = data["classwork"]
    act = data["activity_log"]

    # Quiz totals use every question, tagged or not: that is the grade students received.
    quiz_avg = {}
    for quiz in sorted(q["assessment"].unique()):
        sub = resp[resp["assessment"] == quiz]
        pct = (sub.groupby("student_id")["marks"].sum() / sub.groupby("student_id")["max_marks"].sum() * 100).round()
        key = "q" + quiz.split()[-1]
        st[key] = st["student_id"].map(pct).fillna(0).astype(int)
        quiz_avg[quiz] = int(round(pct.mean()))

    tagged = resp[resp["topic_id"].isin(TOPIC_BY_ID)]
    quiz_topic = (tagged.groupby(["student_id", "topic_id"])["marks"].sum()
                  / tagged.groupby(["student_id", "topic_id"])["max_marks"].sum() * 100).unstack()
    cw_topic = cw.pivot_table(index="student_id", columns="topic_id", values="team_score_out_of_10", aggfunc="mean") * 10

    mastery = pd.DataFrame(index=st["student_id"])
    evidence = {}
    for t in TOPICS:
        tid = t["id"]
        has_q = tid in quiz_topic.columns and quiz_topic[tid].notna().any()
        has_cw = tid in cw_topic.columns
        if has_q and has_cw:
            mastery[tid] = R["quiz_weight"] * quiz_topic[tid] + (1 - R["quiz_weight"]) * cw_topic[tid]
            n_items = int(q[q["topic_id"] == tid].shape[0])
            evidence[tid] = f"{n_items} quiz questions + class work"
        elif has_q:
            mastery[tid] = quiz_topic[tid]
            evidence[tid] = "quiz questions only"
        elif has_cw:
            mastery[tid] = cw_topic[tid]
            evidence[tid] = "class work only"
        else:
            mastery[tid] = float("nan")
            evidence[tid] = "not yet assessed"
    mastery = mastery.round()

    assessed_ids = [t["id"] for t in TOPICS if mastery[t["id"]].notna().any()]
    class_avg = {tid: int(round(mastery[tid].mean())) for tid in assessed_ids}
    below_50 = {tid: int((mastery[tid] < 50).sum()) for tid in assessed_ids}

    st = st.set_index("student_id")
    st["overall"] = mastery[assessed_ids].mean(axis=1).round().astype(int)
    st["prereads"] = act.groupby("student_id")["preread_opened_before_class"].sum()
    st["sessions"] = act.groupby("student_id")["session"].nunique()
    st["late"] = cw.groupby("student_id")["submitted_late"].sum()
    st[["prereads", "late"]] = st[["prereads", "late"]].fillna(0).astype(int)

    quiz_topics = [t["id"] for t in TOPICS if t.get("quiz") and t["id"] in assessed_ids]
    reasons, flags = [], []
    for sid, row in st.iterrows():
        weak = [tid for tid in quiz_topics
                if mastery.at[sid, tid] < R["weak_below"] and mastery.at[sid, tid] < class_avg[tid] - R["weak_gap"]]
        rs = []
        if len(weak) >= 2:
            rs.append(f"Well below the class in {len(weak)} topics: " + ", ".join(TOPIC_BY_ID[w]["short"] for w in weak))
        if row["prereads"] < R["preread_low"]:
            rs.append(f"Opened {row['prereads']} of {row['sessions']} pre-reads")
        if row["late"] >= R["late_warn"]:
            rs.append(f"{row['late']} late class-work submissions")
        if "q1" in st.columns and "q2" in st.columns and row["q1"] - row["q2"] >= R["quiz_drop"]:
            rs.append(f"Quiz score fell from {row['q1']}% to {row['q2']}%")
        flag = ((len(weak) >= R["flag_many_weak"] and row["overall"] < R["flag_many_weak_overall"])
                or row["prereads"] < R["preread_very_low"]
                or (len(rs) >= 2 and row["overall"] < R["flag_two_signs_overall"]))
        reasons.append(rs)
        flags.append(flag)
    st["reasons"] = reasons
    st["flag"] = flags
    st = st.reset_index()

    rate = (act.groupby("session")["preread_opened_before_class"].mean() * 100).round().astype(int).tolist()
    untagged = q[~q["topic_id"].isin(TOPIC_BY_ID)][["question_id", "assessment", "question_text"]]
    res = Result(students=st, mastery=mastery, class_avg=class_avg, below_50=below_50, evidence=evidence,
                 preread_rate=rate, quiz_avg=quiz_avg, untagged=untagged, overall_avg=int(round(st["overall"].mean())))
    res.flagged = st[st["flag"]].sort_values("overall")
    return res


def weakest_topics(res: Result, n=2):
    ids = [tid for tid in res.class_avg if TOPIC_BY_ID[tid].get("quiz")]
    return sorted(ids, key=lambda t: res.class_avg[t])[:n]


def reason_counts(res: Result) -> dict[str, int]:
    cats = [("Well below", "scores well below the class in several topics"), ("Opened", "few pre-reads opened"),
            ("late", "late class work"), ("fell", "a sharp drop between the two quizzes")]
    out = {label: int(sum(any(key in r for r in rs) for rs in res.flagged["reasons"])) for key, label in cats}
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def focus_list(res: Result, sid: str, n=3, rules: dict | None = None):
    R = {**RULES, **(rules or {})}
    items = []
    for tid, avg in res.class_avg.items():
        m = res.mastery.at[sid, tid]
        if m < R["target"]:
            score = (R["target"] - m) + max(0, avg - m) * 0.5 - (0 if TOPIC_BY_ID[tid].get("quiz") else 6)
            items.append({"topic_id": tid, "you": int(m), "class": avg, "score": score})
    return sorted(items, key=lambda x: -x["score"])[:n]


# ---------- Facts handed to the AI (and nothing else) ----------

def cohort_facts(res: Result) -> dict:
    return {
        "course": COURSE["name"], "as_of": COURSE["as_of"], "students": int(len(res.students)),
        "topics": [{"topic": TOPIC_BY_ID[t]["name"], "sessions": TOPIC_BY_ID[t]["sessions"], "class_average_pct": a,
                    "students_below_50": res.below_50[t], "evidence": res.evidence[t]} for t, a in res.class_avg.items()],
        "quiz_average_pct": res.quiz_avg, "overall_average_pct": res.overall_avg,
        "students_flagged": int(len(res.flagged)), "flag_reasons": reason_counts(res),
        "preread_open_rate_pct_by_session": res.preread_rate,
        "untagged_quiz_questions": int(len(res.untagged)),
        "upcoming": "Sessions 15–16 (business case, adoption and risk), group project, end-term worth 30%",
    }


def student_facts(res: Result, sid: str) -> dict:
    row = res.students.set_index("student_id").loc[sid]
    return {
        "first_name": row["name"].split()[0], "course": COURSE["name"], "as_of": COURSE["as_of"],
        "overall_pct": int(row["overall"]), "class_overall_pct": res.overall_avg,
        "topics": [{"topic": TOPIC_BY_ID[t]["name"], "you_pct": int(res.mastery.at[sid, t]), "class_pct": a}
                   for t, a in res.class_avg.items()],
        "quiz_pct": {k: int(row[k]) for k in ("q1", "q2") if k in row},
        "prereads_opened": f"{row['prereads']} of {row['sessions']}", "late_submissions": int(row["late"]),
        "focus_list": [{"topic": TOPIC_BY_ID[f["topic_id"]]["name"], "sessions": TOPIC_BY_ID[f["topic_id"]]["sessions"],
                        "you_pct": f["you"], "readings": [r[0] for r in TOPIC_BY_ID[f["topic_id"]]["readings"]]}
                       for f in focus_list(res, sid)],
        "next_sessions": "Sessions 15–16: Business case, adoption and risk", "end_term_weight_pct": RULES["end_term_weight"],
    }


# ---------- Rule-based summaries (used when no AI is configured, and as a fallback) ----------

def faculty_summary_rule(res: Result) -> str:
    w1, w2 = weakest_topics(res)
    t1, t2 = TOPIC_BY_ID[w1], TOPIC_BY_ID[w2]
    n = len(res.students)
    qa = list(res.quiz_avg.values())
    rc = reason_counts(res)
    top_reason, top_n = next(iter(rc.items())) if rc else ("none", 0)
    pr = res.preread_rate
    text = (f"{t1['name']} ({t1['sessions']}) is the weakest topic at {res.class_avg[w1]}% on average, with "
            f"{res.below_50[w1]} of {n} students below 50%. {t2['name']} follows at {res.class_avg[w2]}%. ")
    if len(qa) >= 2:
        text += f"The class average moved from {qa[0]}% on Quiz 1 to {qa[1]}% on Quiz 2. "
    text += f"{len(res.flagged)} students may need support; the most common reason is {top_reason} ({top_n} of them). "
    text += (f"Pre-read opens went from {pr[0]}% before Session 1 to {pr[-1]}% before Session {len(pr)}, so a short recap of "
             f"{t1['short'].lower()} before the end-term may help.")
    if len(res.untagged):
        text += f" {len(res.untagged)} quiz questions have no topic tag yet and are left out of topic mastery."
    return text


def student_summary_rule(res: Result, sid: str) -> str:
    row = res.students.set_index("student_id").loc[sid]
    first = row["name"].split()[0]
    best = max(res.class_avg, key=lambda t: res.mastery.at[sid, t] - res.class_avg[t])
    f = focus_list(res, sid)
    text = (f"{first}, your best topic so far is {TOPIC_BY_ID[best]['name']} at {int(res.mastery.at[sid, best])}%, "
            f"with a class average of {res.class_avg[best]}%. ")
    if f:
        t = TOPIC_BY_ID[f[0]["topic_id"]]
        text += (f"Your biggest opportunity is {t['name']} ({t['sessions']}) at {f[0]['you']}%, so start there: the end-term "
                 f"carries {RULES['end_term_weight']}% of the grade and covers every topic. ")
    else:
        text += "You are at or above the target in every topic assessed so far, so use revision to stretch your strongest areas. "
    if row["prereads"] >= 11:
        text += f"You have opened {row['prereads']} of {row['sessions']} pre-reads; keep that up for Sessions 15–16."
    else:
        text += f"You have opened {row['prereads']} of {row['sessions']} pre-reads, so reading ahead for Sessions 15–16 is an easy win."
    return text


# ---------- Output check: every number the AI writes must exist in the facts ----------

def _numbers_in(obj) -> set[int]:
    return {int(x) for x in re.findall(r"\d+", json.dumps(obj, ensure_ascii=False))}


def check_numbers(text: str, facts: dict) -> list[str]:
    """Return numbers in `text` that do not appear anywhere in `facts`."""
    allowed = _numbers_in(facts)
    found = re.findall(r"\d+(?:\.\d+)?", text)
    return sorted({n for n in found if not (n.isdigit() and int(n) in allowed)}, key=lambda x: float(x))
