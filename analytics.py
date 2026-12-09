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

from config import Course, load_course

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


# ---------- Validation report: lists every problem instead of stopping at the first ----------

BLOCKING = {"Missing", "Missing columns"}


def validation_report(data: dict[str, pd.DataFrame], course: Course | None = None) -> list[dict]:
    """Check the five files and return one row per finding: file, status, rows, detail.

    Status is OK, Missing or Missing columns (these block the analysis), Check (probably a
    data problem, analysis still runs) or Note (for information).
    """
    TOPIC_BY_ID = (course or load_course()).topic_by_id
    rows, ok = [], set()
    for name, cols in REQUIRED.items():
        df = data.get(name)
        if df is None:
            rows.append({"file": f"{name}.csv", "status": "Missing", "rows": 0, "detail": "File not provided"})
            continue
        missing = sorted(cols - set(df.columns))
        if missing:
            rows.append({"file": f"{name}.csv", "status": "Missing columns", "rows": len(df),
                         "detail": "Missing: " + ", ".join(missing)})
            continue
        ok.add(name)
        rows.append({"file": f"{name}.csv", "status": "OK", "rows": len(df), "detail": ""})

    def add(file, status, detail):
        rows.append({"file": f"{file}.csv", "status": status, "rows": None, "detail": detail})

    ids = set(data["students"]["student_id"].astype(str)) if "students" in ok else None
    for name in ("quiz_responses", "classwork", "activity_log"):
        if ids is not None and name in ok:
            unknown = set(data[name]["student_id"].astype(str)) - ids
            if unknown:
                add(name, "Check", f"{len(unknown)} student ids not in students.csv, e.g. {sorted(unknown)[0]}")
    if ids is not None and "activity_log" in ok:
        none = ids - set(data["activity_log"]["student_id"].astype(str))
        if none:
            add("activity_log", "Check", f"{len(none)} students have no activity rows, so they count 0 pre-reads")
    if "questions" in ok:
        topics = data["questions"]["topic_id"].fillna("").astype(str).str.strip()
        unknown = sorted(set(topics[(topics != "") & ~topics.isin(TOPIC_BY_ID)]))
        if unknown:
            add("questions", "Check", f"Topic ids not in this course: {', '.join(unknown)} (treated as untagged)")
        untagged = int((~topics.isin(TOPIC_BY_ID)).sum())
        if untagged:
            add("questions", "Note", f"{untagged} questions have no topic tag; tag them in Topic mapping")
    if {"questions", "quiz_responses"} <= ok:
        q = data["questions"].set_index("question_id")
        resp = data["quiz_responses"]
        unknown = set(resp["question_id"]) - set(q.index)
        if unknown:
            add("quiz_responses", "Check", f"{len(unknown)} question ids not in questions.csv, e.g. {sorted(unknown)[0]}")
        maxm = pd.to_numeric(resp["question_id"].map(q["max_marks"]), errors="coerce")
        over = int((pd.to_numeric(resp["marks"], errors="coerce") > maxm).sum())
        if over:
            add("quiz_responses", "Check", f"{over} answers score above the question's max_marks")
    if "classwork" in ok:
        unknown = sorted(set(data["classwork"]["topic_id"].astype(str)) - set(TOPIC_BY_ID))
        if unknown:
            add("classwork", "Check", f"Topic ids not in this course: {', '.join(unknown)} (ignored)")
    return rows


def report_blocks(report: list[dict]) -> bool:
    return any(r["status"] in BLOCKING for r in report)


# ---------- Topic tags confirmed by faculty (persisted to data/tags.csv) ----------

TAG_COLUMNS = ["question_id", "topic_id"]


def load_tags(path: str | Path, course: Course | None = None) -> dict[str, str]:
    """Read confirmed tags. A missing or unreadable file means no tags; unknown topics are dropped."""
    TOPIC_BY_ID = (course or load_course()).topic_by_id
    path = Path(path)
    if not path.exists():
        return {}
    try:
        df = pd.read_csv(path, dtype=str)
    except (pd.errors.EmptyDataError, pd.errors.ParserError, OSError):
        return {}
    if not set(TAG_COLUMNS) <= set(df.columns):
        return {}
    df = df.dropna(subset=TAG_COLUMNS)
    return {r.question_id.strip(): r.topic_id.strip() for r in df.itertuples() if r.topic_id.strip() in TOPIC_BY_ID}


def save_tags(path: str | Path, tags: dict[str, str], course: Course | None = None) -> None:
    TOPIC_BY_ID = (course or load_course()).topic_by_id
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = sorted((q, t) for q, t in tags.items() if t in TOPIC_BY_ID)
    pd.DataFrame(rows, columns=TAG_COLUMNS).to_csv(path, index=False)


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
    topic_trend: list[dict] = field(default_factory=list)    # class quiz % per (topic, quiz), course order
    classwork_avg: dict[str, int] = field(default_factory=dict)
    flagged: pd.DataFrame = field(default=None)
    course: Course = field(default=None)
    responses: pd.DataFrame = field(default=None)     # quiz answers with assessment, topic, max marks, question text


def compute(data: dict[str, pd.DataFrame], tags: dict[str, str] | None = None, rules: dict | None = None,
            course: Course | None = None) -> Result:
    C = course or load_course()
    TOPICS, TOPIC_BY_ID = C.topics, C.topic_by_id
    R = {**C.rules, **(rules or {})}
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
    quiz_topic = quiz_topic.reindex(st["student_id"])
    cw_topic = cw.pivot_table(index="student_id", columns="topic_id", values="team_score_out_of_10", aggfunc="mean") * 10
    cw_topic = cw_topic.reindex(st["student_id"])

    mastery = pd.DataFrame(index=st["student_id"])
    evidence = {}
    for t in TOPICS:
        tid = t["id"]
        has_q = tid in quiz_topic.columns and quiz_topic[tid].notna().any()
        has_cw = tid in cw_topic.columns and cw_topic[tid].notna().any()
        if has_q and has_cw:
            # A student who missed the quiz keeps their class-work score rather than no score.
            mastery[tid] = (R["quiz_weight"] * quiz_topic[tid] + (1 - R["quiz_weight"]) * cw_topic[tid]).fillna(cw_topic[tid])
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

    # Class quiz score on each topic's tagged questions, per quiz (the topic trend chart).
    order = {t["id"]: i for i, t in enumerate(TOPICS)}
    per = tagged.groupby(["topic_id", "assessment", "student_id"])[["marks", "max_marks"]].sum()
    by_tq = (per["marks"] / per["max_marks"] * 100).groupby(level=[0, 1]).mean()
    n_q = q[q["topic_id"].isin(TOPIC_BY_ID)].groupby(["topic_id", "assessment"]).size()
    topic_trend = sorted(({"topic_id": t, "assessment": a, "quiz_pct": int(round(v)), "questions": int(n_q.get((t, a), 0))}
                          for (t, a), v in by_tq.items()), key=lambda r: (order[r["topic_id"]], r["assessment"]))
    classwork_avg = {tid: int(round(cw_topic[tid].mean())) for tid in cw_topic.columns
                     if tid in TOPIC_BY_ID and cw_topic[tid].notna().any()}

    st = st.set_index("student_id")
    st["overall"] = mastery[assessed_ids].mean(axis=1).fillna(0).round().astype(int)
    st["prereads"] = act.groupby("student_id")["preread_opened_before_class"].sum()
    st["sessions"] = act.groupby("student_id")["session"].nunique()
    st["late"] = cw.groupby("student_id")["submitted_late"].sum()
    st[["prereads", "sessions", "late"]] = st[["prereads", "sessions", "late"]].fillna(0).astype(int)

    # Weak-topic checks use topics that have quiz evidence in this data.
    quiz_topics = [tid for tid in assessed_ids if "quiz" in evidence[tid]]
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
        # Engagement (pre-read opens) is a weak signal: files can be downloaded once or notes shared. By default it
        # never flags a student on its own; it only counts as one warning sign next to a low score.
        flag = ((len(weak) >= R["flag_many_weak"] and row["overall"] < R["flag_many_weak_overall"])
                or (R.get("engagement_alone_flags", False) and row["prereads"] < R["preread_very_low"])
                or (len(rs) >= 2 and row["overall"] < R["flag_two_signs_overall"]))
        reasons.append(rs)
        flags.append(flag)
    st["reasons"] = reasons
    st["flag"] = flags
    st = st.reset_index()

    rate = (act.groupby("session")["preread_opened_before_class"].mean() * 100).round().astype(int).tolist()
    untagged = q[~q["topic_id"].isin(TOPIC_BY_ID)][["question_id", "assessment", "question_text"]]
    res = Result(students=st, mastery=mastery, class_avg=class_avg, below_50=below_50, evidence=evidence,
                 preread_rate=rate, quiz_avg=quiz_avg, untagged=untagged, overall_avg=int(round(st["overall"].mean())),
                 topic_trend=topic_trend, classwork_avg=classwork_avg, course=C)
    res.flagged = st[st["flag"]].sort_values("overall")
    res.responses = resp.merge(q[["question_id", "question_text"]], on="question_id", how="left")
    return res


def lost_marks(res: Result, sid: str) -> pd.DataFrame:
    """Questions where a student lost marks, by quiz, with the question's topic (blank if untagged).

    A student asked: "where were those two marks cut, and which questions were they on?" This answers it from the
    student's own answers only; no AI and no comparison with the class.
    """
    cols = ["Quiz", "Marks", "Topic", "Question"]
    r = res.responses
    if r is None or r.empty:
        return pd.DataFrame(columns=cols)
    r = r[(r["student_id"] == sid) & (r["marks"] < r["max_marks"])].sort_values(["assessment", "question_id"])
    topic = {t["id"]: t["short"] for t in res.course.topics} if res.course else {}
    return pd.DataFrame({
        "Quiz": r["assessment"].values,
        "Marks": [f"{m:g} of {x:g}" for m, x in zip(r["marks"], r["max_marks"])],
        "Topic": [topic.get(t, "Not tagged yet") for t in r["topic_id"]],
        "Question": r["question_text"].values,
    }, columns=cols)


def quiz_topic_ids(res: Result) -> list[str]:
    """Assessed topics whose mastery includes tagged quiz questions."""
    return [tid for tid in res.class_avg if "quiz" in res.evidence[tid]]


def weakest_topics(res: Result, n=2):
    """Weakest topics by class average. Uses quiz-assessed topics; falls back to all assessed topics."""
    ids = quiz_topic_ids(res) or list(res.class_avg)
    return sorted(ids, key=lambda t: res.class_avg[t])[:n]


def reason_counts(res: Result) -> dict[str, int]:
    cats = [("Well below", "scores well below the class in several topics"), ("Opened", "few pre-reads opened"),
            ("late", "late class work"), ("fell", "a sharp drop between the two quizzes")]
    out = {label: int(sum(any(key in r for r in rs) for rs in res.flagged["reasons"])) for key, label in cats}
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def focus_list(res: Result, sid: str, n=3, rules: dict | None = None):
    R = {**res.course.rules, **(rules or {})}
    items = []
    for tid, avg in res.class_avg.items():
        m = res.mastery.at[sid, tid]
        if pd.notna(m) and m < R["target"]:
            score = (R["target"] - m) + max(0, avg - m) * 0.5 - (0 if "quiz" in res.evidence[tid] else 6)
            items.append({"topic_id": tid, "you": int(m), "class": avg, "score": score})
    return sorted(items, key=lambda x: -x["score"])[:n]


# ---------- Facts handed to the AI (and nothing else) ----------

def cohort_facts(res: Result) -> dict:
    C = res.course
    T = C.topic_by_id
    return {
        "course": C.info["name"], "as_of": C.info["as_of"], "students": int(len(res.students)),
        "topics": [{"topic": T[t]["name"], "sessions": T[t]["sessions"], "class_average_pct": a,
                    "students_below_50": res.below_50[t], "evidence": res.evidence[t]} for t, a in res.class_avg.items()],
        "quiz_average_pct": res.quiz_avg, "overall_average_pct": res.overall_avg,
        "students_flagged": int(len(res.flagged)), "flag_reasons": reason_counts(res),
        "preread_open_rate_pct_by_session": res.preread_rate,
        "untagged_quiz_questions": int(len(res.untagged)),
        "upcoming": C.upcoming,
    }


def student_facts(res: Result, sid: str, compare: bool = False, rules: dict | None = None) -> dict:
    """Facts for one student's note. Class numbers are included only when the student turns comparison on."""
    C = res.course
    T = C.topic_by_id
    row = res.students.set_index("student_id").loc[sid]
    topics = []
    for t, a in res.class_avg.items():
        m = res.mastery.at[sid, t]
        if pd.notna(m):
            topics.append({"topic": T[t]["name"], "you_pct": int(m), **({"class_pct": a} if compare else {})})
    facts = {
        "first_name": row["name"].split()[0], "course": C.info["name"], "as_of": C.info["as_of"],
        "overall_pct": int(row["overall"]),
        "topics": topics,
        "quiz_pct": {k: int(row[k]) for k in ("q1", "q2") if k in row},
        "prereads_opened": f"{row['prereads']} of {row['sessions']}", "late_submissions": int(row["late"]),
        "focus_list": [{"topic": T[f["topic_id"]]["name"], "sessions": T[f["topic_id"]]["sessions"],
                        "you_pct": f["you"], "readings": [r[0] for r in T[f["topic_id"]]["readings"]]}
                       for f in focus_list(res, sid, rules=rules)],
        "next_sessions": C.next_sessions, "final_assessment": C.final_assessment,
        "final_assessment_weight_pct": C.rules["end_term_weight"],
    }
    if compare:
        facts["class_overall_pct"] = res.overall_avg
    return facts


def recap_facts(res: Result, tid: str) -> dict:
    """Facts for a recap plan: topic, its key ideas and readings, and class numbers only (no student data)."""
    C = res.course
    t = C.topic_by_id[tid]
    return {
        "topic": t["name"], "sessions": t["sessions"], "key_ideas": t.get("key_ideas", []),
        "students": int(len(res.students)),
        "class_average_pct": res.class_avg[tid], "students_below_50": res.below_50[tid], "evidence": res.evidence[tid],
        "quiz_results": [{"assessment": r["assessment"], "class_quiz_pct": r["quiz_pct"], "questions": r["questions"]}
                         for r in res.topic_trend if r["topic_id"] == tid],
        "class_work_pct": res.classwork_avg.get(tid),
        "readings": [r[0] for r in t["readings"]],
        "total_minutes": sum(m for _, m in C.recap_blocks),
        "blocks": [{"part": p, "minutes": m} for p, m in C.recap_blocks],
    }


# ---------- Rule-based summaries (used when no AI is configured, and as a fallback) ----------

def faculty_summary_rule(res: Result) -> str:
    T = res.course.topic_by_id
    ws = weakest_topics(res)
    if not ws:
        return "No topic has been assessed yet, so there is nothing to summarise."
    n = len(res.students)
    t1 = T[ws[0]]
    text = (f"{t1['name']} ({t1['sessions']}) is the weakest topic at {res.class_avg[ws[0]]}% on average, with "
            f"{res.below_50[ws[0]]} of {n} students below 50%. ")
    if len(ws) > 1:
        text += f"{T[ws[1]]['name']} follows at {res.class_avg[ws[1]]}%. "
    qa = list(res.quiz_avg.items())
    if len(qa) >= 2:
        text += f"The class average moved from {qa[0][1]}% on {qa[0][0]} to {qa[1][1]}% on {qa[1][0]}. "
    rc = reason_counts(res)
    top_reason, top_n = next(iter(rc.items())) if rc else ("none", 0)
    text += f"{len(res.flagged)} students may need support; the most common reason is {top_reason} ({top_n} of them). "
    pr = res.preread_rate
    if pr:
        text += (f"Pre-read opens went from {pr[0]}% before Session 1 to {pr[-1]}% before Session {len(pr)}, so a short "
                 f"recap of {t1['short'].lower()} before the {res.course.final_assessment} may help.")
    if len(res.untagged):
        text += f" {len(res.untagged)} quiz questions have no topic tag yet and are left out of topic mastery."
    return text


def student_summary_rule(res: Result, sid: str, compare: bool = False, rules: dict | None = None) -> str:
    C = res.course
    T = C.topic_by_id
    row = res.students.set_index("student_id").loc[sid]
    first = row["name"].split()[0]
    mine = {t: res.mastery.at[sid, t] for t in res.class_avg if pd.notna(res.mastery.at[sid, t])}
    text = f"{first}, "
    if mine:
        best = (max(mine, key=lambda t: mine[t] - res.class_avg[t]) if compare else max(mine, key=mine.get))
        text += f"your best topic so far is {T[best]['name']} at {int(mine[best])}%"
        text += f", with a class average of {res.class_avg[best]}%. " if compare else ". "
    f = focus_list(res, sid, rules=rules)
    if f:
        t = T[f[0]["topic_id"]]
        text += (f"Your biggest opportunity is {t['name']} ({t['sessions']}) at {f[0]['you']}%, so start there: the "
                 f"{C.final_assessment} carries {C.rules['end_term_weight']}% of the grade and covers every topic. ")
    else:
        text += "You are at or above the target in every topic assessed so far, so use revision to stretch your strongest areas. "
    nxt = C.next_topic["sessions"] if C.next_topic else "the coming sessions"
    if row["prereads"] >= C.rules["preread_good"]:
        text += f"You have opened {row['prereads']} of {row['sessions']} pre-reads; keep that up for {nxt}."
    else:
        text += f"You have opened {row['prereads']} of {row['sessions']} pre-reads, so reading ahead for {nxt} is an easy win."
    return text


def recap_rule(facts: dict) -> str:
    """A template recap outline built only from the recap facts."""
    mins = {b["part"]: b["minutes"] for b in facts["blocks"]}
    parts = list(mins)
    ideas = facts.get("key_ideas") or [facts["topic"].lower()]
    quiz = facts["quiz_results"][0] if facts["quiz_results"] else None
    hook = (f"The class averages {facts['class_average_pct']}% on this topic and {facts['students_below_50']} of "
            f"{facts['students']} students are below 50%.")
    if quiz:
        hook += f" On {quiz['assessment']} the class scored {quiz['class_quiz_pct']}% on its {quiz['questions']} questions."
    teach = ("Re-explain " + (" and ".join(ideas[:2]) if len(ideas) > 1 else ideas[0])
             + ", using one worked example from the course case. Say what a strong answer looks like.")
    practice = (f"Pairs apply {ideas[-1]} to one short question in the style of {quiz['assessment']}, "
                "then compare answers with the next pair." if quiz else
                f"Pairs apply {ideas[-1]} to one short class-work style task, then compare with the next pair.")
    lines = [f"**{facts['total_minutes']}-minute recap: {facts['topic']}** ({facts['sessions']})", ""]
    body = [hook + " Ask the room where the reasoning usually breaks.", teach, practice,
            ("Point to the readings: " + "; ".join(f"*{r}*" for r in facts["readings"]) + "."
             if facts["readings"] else f"Point to the class notes and slides from {facts['sessions']}.")]
    for i, (part, text) in enumerate(zip(parts, body), 1):
        lines.append(f"{i}. **{part}** ({mins[part]} min). {text}")
    return "\n".join(lines)


# ---------- Output check: every number the AI writes must exist in the facts ----------

def _numbers_in(obj) -> set[int]:
    return {int(x) for x in re.findall(r"\d+", json.dumps(obj, ensure_ascii=False))}


_UNITS = "one two three four five six seven eight nine".split()
_TEENS = "ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_WORD_VALUE = {**{w: i + 1 for i, w in enumerate(_UNITS)}, **{w: i + 10 for i, w in enumerate(_TEENS)},
               **{w: (i + 2) * 10 for i, w in enumerate(_TENS)}}
# Tens and teens always count as numbers ("fifty-eight", "sixteen"). A unit word counts only before a measure
# ("eight percent", "nine students"), so ordinary prose such as "one worked example" is not flagged.
_NUMBER_WORDS = re.compile(
    r"\b(?:(?P<tens>" + "|".join(_TENS) + r")(?:[-\s](?P<unit>" + "|".join(_UNITS) + r"))?|(?P<teen>" + "|".join(_TEENS)
    + r")|(?P<lone>" + "|".join(_UNITS) + r")(?=\s*(?:%|percent|per cent|points?|students?\b)))\b", re.I)


def _word_numbers(text: str) -> list[tuple[str, int]]:
    """Numbers written as words, e.g. [("fifty-eight", 58), ("nine students" -> ("nine", 9))]."""
    out = []
    for m in _NUMBER_WORDS.finditer(text):
        words = [w.lower() for w in (m["tens"], m["unit"], m["teen"], m["lone"]) if w]
        out.append((m.group(0), sum(_WORD_VALUE[w] for w in words)))
    return out


def facts_table(facts: dict) -> pd.DataFrame:
    """Flatten the facts an AI text was written from into two columns (Fact, Value) for display.

    Faculty asked "how have you arrived at that number? Show me the data": this is the table behind every AI text.
    """
    rows = []

    def walk(prefix: str, v):
        if isinstance(v, dict):
            for k, x in v.items():
                walk(f"{prefix} > {k}" if prefix else str(k), x)
        elif isinstance(v, (list, tuple)) and v and all(isinstance(x, dict) for x in v):
            for i, x in enumerate(v, 1):
                key = next((k for k in ("topic", "name", "id") if x.get(k)), None)
                walk(f"{prefix} > {x[key] if key else i}", {k: y for k, y in x.items() if k != key})
        elif isinstance(v, (list, tuple)):
            rows.append((prefix, ", ".join(str(x) for x in v) or "-"))
        else:
            rows.append((prefix, "-" if v is None else str(v)))

    walk("", facts)

    def label(path: str) -> str:       # "topics > Framing > class_average_pct" -> "class average (%) · Framing"
        parts = [p.replace("_pct", " (%)").replace("_", " ") for p in path.split(" > ")]
        return " · ".join([parts[-1]] + parts[1:-1]) if len(parts) > 2 else " · ".join(reversed(parts))

    rows = [(label(f), v) for f, v in rows]
    return pd.DataFrame(rows, columns=["Fact", "Value"])


def check_numbers(text: str, facts: dict) -> list[str]:
    """Return numbers in `text` (as digits or as words) that do not appear anywhere in `facts`."""
    allowed = _numbers_in(facts)
    found = re.findall(r"\d+(?:\.\d+)?", text)
    bad = {n for n in found if not (n.isdigit() and int(n) in allowed)}
    bad |= {w for w, v in _word_numbers(text) if v not in allowed}
    return sorted(bad, key=lambda x: (not x[0].isdigit(), float(x) if x[0].isdigit() else 0, x.lower()))
