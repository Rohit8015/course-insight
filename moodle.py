"""Moodle export adapter: map Moodle downloads to the five-file schema in analytics.REQUIRED.

Files are recognised by their columns, so they can be uploaded in any order:

* Quiz Grades report (Quiz > Results > Grades, download as CSV). One row per attempt, with name
  and email columns and one "Q. n /max" column per question. This is the report that carries
  marks for each question; the Responses report holds answer text, not marks. If a student has
  several attempts, the finished attempt with the highest total is used. The quiz name comes from
  the file name ("...Quiz 2-grades.csv" -> "Quiz 2").
* Gradebook export (Grades > Export > Plain text file). One row per student and one column per grade
  item, such as "Assignment: T3 Coworkers class work (Real)". Items that name a topic id (T1..T8) or a
  topic's short name are read as class work, scaled to 0-10. Quiz items are skipped (the quiz reports
  have the detail). An optional "Group" column becomes the team.
* activity_log.csv in the five-file format. Moodle's raw logs need the session calendar to decide
  whether a pre-read was opened before class, so this pilot takes the log pre-processed.
* Optional question bank CSV (question_id, question_text and optionally topic_id) to add question
  text and existing tags. Without it, questions are named "Quiz 1 question 3" and are untagged.
* Optional students.csv in the five-file format, to supply teams.

Pure functions: no Streamlit, no network. Student ids come from Moodle's "ID number" if filled,
else from the part of the email address before the @.
"""
from __future__ import annotations
import re

import pandas as pd

from analytics import REQUIRED, DataError
from config import Course, load_course

QCOL = re.compile(r"^Q\.\s*(\d+)\s*/\s*([\d.,]+)\s*$")
ITEM = re.compile(r"^(?P<kind>[^:]+):\s*(?P<name>.+?)\s*\((?P<disp>Real|Percentage|Letter)\)\s*$")
FIRST, LAST, EMAIL, IDNUM = ["First name"], ["Surname", "Last name"], "Email address", "ID number"
TEAM_COLS = ["Group", "Groups", "Team", "team"]


def _num(v) -> float:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return float("nan")
    s = str(v).strip().replace(",", ".").rstrip("%").strip()
    try:
        return float(s)
    except ValueError:  # "-", "Requires grading", blank
        return float("nan")


def _col(df: pd.DataFrame, names: list[str]) -> str | None:
    return next((c for c in names if c in df.columns), None)


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df.columns = [str(c).strip() for c in df.columns]
    return df


def _ids(df: pd.DataFrame) -> pd.Series:
    ids = pd.Series("", index=df.index)
    if IDNUM in df.columns:
        ids = df[IDNUM].fillna("").astype(str).str.strip()
    if EMAIL in df.columns:
        local = df[EMAIL].fillna("").astype(str).str.split("@").str[0].str.strip().str.upper()
        ids = ids.where(ids != "", local)
    return ids


def _names(df: pd.DataFrame) -> pd.Series:
    first, last = _col(df, FIRST), _col(df, LAST)
    f = df[first].fillna("").astype(str) if first else ""
    s = df[last].fillna("").astype(str) if last else ""
    return (f + " " + s).str.strip()


def _team(df: pd.DataFrame) -> pd.Series | None:
    c = _col(df, TEAM_COLS)
    return df[c].fillna("No team").astype(str) if c else None


def quiz_prefix(assessment: str) -> str:
    d = re.findall(r"\d+", assessment)
    return f"Q{d[-1]}" if d else "Q" + re.sub(r"[^A-Za-z]", "", assessment)[:3].upper()


def assessment_from_filename(name: str, fallback: str) -> str:
    m = re.search(r"quiz[\s_-]*(\d+)", name, flags=re.I)
    return f"Quiz {m.group(1)}" if m else fallback


def kind_of(df: pd.DataFrame) -> str:
    cols = {str(c).strip() for c in df.columns}
    if any(QCOL.match(c) for c in cols):
        return "quiz"
    if any(ITEM.match(c) for c in cols):
        return "gradebook"
    for name in ("activity_log", "students", "classwork"):
        if REQUIRED[name] <= cols:
            return name
    if {"question_id", "question_text"} <= cols:
        return "bank"
    return "unknown"


def parse_quiz(df: pd.DataFrame, assessment: str):
    """Quiz Grades report -> (questions, quiz_responses, students, notes)."""
    df = _clean(df)
    qcols = [(c, int(m.group(1)), _num(m.group(2))) for c in df.columns if (m := QCOL.match(c))]
    if not qcols:
        raise DataError(f"{assessment}: no 'Q. n /marks' columns. Download the quiz Grades report with marks per question.")
    notes = []
    df["student_id"] = _ids(df)
    df = df[df["student_id"] != ""]  # drops the "Overall average" row and blank lines
    if "State" in df.columns:
        done = df["State"].astype(str).str.contains("finished", case=False)
        if (~done).sum():
            notes.append(f"{assessment}: {int((~done).sum())} unfinished attempts left out")
        df = df[done]
    marks = df[[c for c, _, _ in qcols]].map(_num)
    df = df.assign(_total=marks.sum(axis=1))
    best = df.groupby("student_id")["_total"].idxmax()
    if len(best) < len(df):
        notes.append(f"{assessment}: {len(df) - len(best)} extra attempts; the highest-scoring attempt is used")
    df, marks = df.loc[best.values], marks.loc[best.values]
    blank = int(marks.isna().sum().sum())
    if blank:
        notes.append(f"{assessment}: {blank} answers without a mark (not answered or needs grading) count as 0")

    prefix = quiz_prefix(assessment)
    qid = {c: f"{prefix}-{n:02d}" for c, n, _ in qcols}
    questions = pd.DataFrame([{"question_id": qid[c], "assessment": assessment, "question_text": f"{assessment} question {n}",
                               "topic_id": "", "max_marks": mx} for c, n, mx in qcols])
    resp = marks.fillna(0).assign(student_id=df["student_id"].values).melt(id_vars="student_id", var_name="col", value_name="marks")
    resp["question_id"] = resp["col"].map(qid)
    team = _team(df)
    students = pd.DataFrame({"student_id": df["student_id"].values, "name": _names(df).values,
                             "team": team.values if team is not None else None})
    return questions, resp[["student_id", "question_id", "marks"]], students, notes


def item_topic(name: str, course: Course | None = None) -> str | None:
    """Topic named in a grade item: the topic id as a word (T3), else its short name if exactly one matches."""
    topics = (course or load_course()).topic_by_id
    for tid in topics:
        if re.search(rf"\b{re.escape(tid)}\b", name):
            return tid
    low = name.lower()
    hits = [tid for tid, t in topics.items() if re.search(rf"\b{re.escape(t['short'].lower())}\b", low)]
    return hits[0] if len(hits) == 1 else None


def parse_gradebook(df: pd.DataFrame, course: Course | None = None, out_of: float = 10.0):
    """Gradebook export -> (classwork, students, notes). Real values are read as marks out of `out_of`."""
    df = _clean(df)
    df["student_id"] = _ids(df)
    df = df[df["student_id"] != ""]
    notes, rows, skipped = [], [], []
    for c in df.columns:
        m = ITEM.match(c)
        if not m or m.group("kind").strip().lower() in ("quiz", "course total"):
            continue
        tid = item_topic(m.group("name"), course)
        if not tid:
            skipped.append(m.group("name"))
            continue
        vals = df[c].map(_num)
        score = vals / 10 if m.group("disp") == "Percentage" else vals * 10 / out_of
        rows.append(pd.DataFrame({"student_id": df["student_id"].values, "topic_id": tid,
                                  "team_score_out_of_10": score.clip(0, 10).values}))
    if skipped:
        notes.append(f"Gradebook: {len(skipped)} items name no topic and are ignored, e.g. '{skipped[0]}'")
    if rows:
        cw = (pd.concat(rows).dropna(subset=["team_score_out_of_10"])
              .groupby(["student_id", "topic_id"], as_index=False)["team_score_out_of_10"].mean())
        cw["team_score_out_of_10"] = cw["team_score_out_of_10"].round(1)
        cw["submitted_late"] = 0
        notes.append("Gradebook: late submissions are not in the gradebook export, so submitted_late is 0 for everyone")
    else:
        cw = None
        notes.append("Gradebook: no grade item names a topic (its id such as T3, or its short name), so there is no class work")
    team = _team(df)
    if team is None:
        notes.append("Gradebook: no Group column, so teams are unknown")
    students = pd.DataFrame({"student_id": df["student_id"].values, "name": _names(df).values,
                             "team": team.values if team is not None else None})
    return cw, students, notes


def convert(files: list[tuple[str, pd.DataFrame]], course: Course | None = None) -> tuple[dict[str, pd.DataFrame], list[dict]]:
    """Moodle downloads (file name, DataFrame read with dtype=str) -> (five-file data, report notes)."""
    notes: list[str] = []
    questions, responses, roster, data = [], [], [], {}
    bank = None
    for i, (fname, df) in enumerate(files, 1):
        kind = kind_of(df)
        if kind == "quiz":
            quiz = assessment_from_filename(fname, f"Quiz {i}")
            q, r, s, n = parse_quiz(df, quiz)
            questions.append(q)
            responses.append(r)
            roster.append(s)
            notes.extend(n)
            notes.append(f"{fname}: read as the {quiz} Grades report ({len(q)} questions, {s.shape[0]} students)")
        elif kind == "gradebook":
            cw, s, n = parse_gradebook(df, course)
            if cw is not None:
                data["classwork"] = cw
            roster.insert(0, s)  # the gradebook roster wins
            notes.extend(n)
            notes.append(f"{fname}: read as the gradebook export")
        elif kind in ("activity_log", "classwork"):
            df = _clean(df)
            for c in REQUIRED[kind] - {"student_id", "topic_id"}:
                df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)
            data[kind] = df
            notes.append(f"{fname}: read as {kind}.csv")
        elif kind == "students":
            data["students"] = _clean(df)
            notes.append(f"{fname}: read as students.csv (names and teams)")
        elif kind == "bank":
            bank = _clean(df)
            notes.append(f"{fname}: read as the question bank")
        else:
            notes.append(f"{fname}: not recognised as a Moodle export and ignored")

    if questions:
        q = pd.concat(questions, ignore_index=True)
        if bank is not None:
            q = q.set_index("question_id")
            b = bank.set_index("question_id")
            for col in ("question_text", "topic_id"):
                if col in b.columns:
                    vals = b[col].reindex(q.index)
                    q[col] = vals.where(vals.notna() & (vals.astype(str).str.strip() != ""), q[col])
            q = q.reset_index()
        data["questions"] = q
        data["quiz_responses"] = pd.concat(responses, ignore_index=True)
    if "students" not in data and roster:
        s = pd.concat(roster, ignore_index=True)
        s["team"] = s.groupby("student_id")["team"].transform(lambda x: x.dropna().iloc[0] if x.notna().any() else "No team")
        data["students"] = s.drop_duplicates("student_id").reset_index(drop=True)
    report = [{"file": "Moodle adapter", "status": "Note", "rows": None, "detail": n} for n in notes]
    return data, report
