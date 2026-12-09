"""Generate test data shaped like LMS exports for a course.

The data is synthetic: made-up students in teams, answers to quiz questions, team class-work
scores and pre-read opens for each session so far. The course's YAML file (courses/<code>.yaml,
`demo` block) sets the question bank, topic difficulty, class size and seed. The output has the
structure a pilot would receive from the LMS, so the same code runs on real, anonymised exports.

Run:  python data_gen.py            (writes test data for every course in courses/)
"""
from pathlib import Path
import numpy as np
import pandas as pd
from config import Course, list_courses, load_course

FIRST = ("Aarav Aditi Akash Ananya Arjun Bhavya Chirag Devika Dhruv Esha Farhan Gauri Harsh Isha Ishaan "
         "Jahnavi Karan Kavya Kunal Lavanya Manav Meera Mihir Naina Neel Nikita Ojas Pallavi Pranav Priya "
         "Rahul Riya Rohan Saanvi Sahil Sanya Shreya Siddharth Simran Tanvi Tanay Uday Vaani Varun Vedika "
         "Vihaan Yash Zoya Aisha Kabir Mansi Nakul Ritika Samar Tara Udit Vrinda Arnav Diya Raghav").split()


def generate(out_dir=None, seed=None, course: Course | None = None):
    """Write the five CSV files for `course` (default course if None) to out_dir (its sample_dir if None)."""
    C = course or load_course()
    demo = C.demo
    if not demo.get("questions"):
        raise ValueError(f"{C.code}: no demo block with questions in its YAML file")
    rng = np.random.default_rng(demo.get("seed", 1) if seed is None else seed)
    sig = lambda x: 1 / (1 + np.exp(-x))
    n, n_teams = int(demo.get("students", 60)), int(demo.get("teams", 12))
    sessions = int(C.info.get("sessions_done") or 14)
    difficulty = {str(k): float(v) for k, v in demo["difficulty"].items()}
    cw_topics = list(difficulty)
    untagged = set(demo.get("untagged", []))
    team_skill = rng.normal(0, 0.5, n_teams)
    letters = list("ABCDGJKMNPRSTV")

    students, ability = [], {}
    for i in range(n):
        sid = f"S{i+1:02d}"
        team = i % n_teams
        a, drift = rng.normal(0, 0.7), rng.normal(0, 0.5)
        eng = 0.6 * a + rng.normal(0, 0.8)
        ability[sid] = (a, drift, eng, team)
        students.append({"student_id": sid, "name": f"{FIRST[i % len(FIRST)]} {rng.choice(letters)}.", "team": f"Team {team+1}"})

    q_rows, counters = [], {}
    for quiz, topic, text in demo["questions"]:
        counters[quiz] = counters.get(quiz, 0) + 1
        qid = f"Q{quiz[-1]}-{counters[quiz]:02d}"
        q_rows.append({"question_id": qid, "assessment": quiz, "question_text": text,
                       "topic_id": "" if qid in untagged else topic, "max_marks": 1, "_true_topic": topic})

    topic_idx = {t["id"]: k for k, t in enumerate(C.topics)}
    skill = {}
    for sid, (a, drift, eng, team) in ability.items():
        skill[sid] = {t: a + d + rng.normal(0, 0.45) + drift * topic_idx[t] * 0.05 for t, d in difficulty.items()}

    responses = []
    for sid in ability:
        for q in q_rows:
            p = sig(1.15 * skill[sid][q["_true_topic"]] + 0.8)
            responses.append({"student_id": sid, "question_id": q["question_id"], "marks": int(rng.random() < p)})

    team_scores = {(tm, t): int(np.clip(round(6.6 + 1.3 * (team_skill[tm] + difficulty[t] * 0.7) + rng.normal(0, 0.7)), 3, 10))
                   for tm in range(n_teams) for t in cw_topics}
    classwork = []
    for sid, (a, drift, eng, team) in ability.items():
        for t in cw_topics:
            score = team_scores[(team, t)]
            late = int(rng.random() < sig(-2.7 - 1.0 * eng))
            classwork.append({"student_id": sid, "topic_id": t, "team_score_out_of_10": score, "submitted_late": late})

    activity = []
    for sid, (a, drift, eng, team) in ability.items():
        for s in range(1, sessions + 1):
            activity.append({"student_id": sid, "session": s,
                             "preread_opened_before_class": int(rng.random() < sig(1.5 + 1.0 * eng - 0.06 * (s - 1)))})

    out = Path(out_dir) if out_dir is not None else C.sample_dir
    out.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(students).to_csv(out / "students.csv", index=False)
    pd.DataFrame(q_rows).drop(columns="_true_topic").to_csv(out / "questions.csv", index=False)
    pd.DataFrame(responses).to_csv(out / "quiz_responses.csv", index=False)
    pd.DataFrame(classwork).to_csv(out / "classwork.csv", index=False)
    pd.DataFrame(activity).to_csv(out / "activity_log.csv", index=False)
    return out


def to_moodle(sample_dir=None, out_dir=None, course: Course | None = None):
    """Write the sample data again in the shape of Moodle downloads, to demo and test moodle.py.

    Produces one quiz Grades report per quiz, a gradebook export with a Group column and one
    class-work item per topic, and activity_log.csv in the five-file format. Topic tags are not
    exported (Moodle reports do not carry them), which is the problem Topic mapping solves.
    One student gets an extra unfinished attempt, as real reports often have.
    """
    C = course or load_course()
    src = Path(sample_dir) if sample_dir is not None else C.sample_dir
    out = Path(out_dir) if out_dir is not None else C.moodle_sample_dir
    out.mkdir(parents=True, exist_ok=True)
    st = pd.read_csv(src / "students.csv")
    q = pd.read_csv(src / "questions.csv")
    resp = pd.read_csv(src / "quiz_responses.csv")
    cw = pd.read_csv(src / "classwork.csv")
    split = st["name"].str.rsplit(" ", n=1)
    who = pd.DataFrame({"student_id": st["student_id"], "First name": split.str[0], "Surname": split.str[1],
                        "Email address": st["student_id"].str.lower() + "@students.example.edu", "Group": st["team"]})

    for quiz, qq in q.groupby("assessment"):
        wide = resp[resp["question_id"].isin(qq["question_id"])].pivot(index="student_id", columns="question_id", values="marks")
        cols = {qid: f"Q. {int(qid.split('-')[1])} /{m:.2f}" for qid, m in zip(qq["question_id"], qq["max_marks"])}
        wide = wide[list(cols)].rename(columns=cols)
        rep = who.drop(columns="Group").merge(wide, left_on="student_id", right_index=True).drop(columns="student_id")
        rep.insert(3, "State", "Finished")
        rep.insert(4, "Started on", "1 October 2026  10:00 AM")
        rep.insert(5, "Completed", "1 October 2026  10:20 AM")
        rep.insert(6, "Time taken", "20 mins")
        rep.insert(7, f"Grade/{qq['max_marks'].sum():.2f}", wide.sum(axis=1).values)
        avg = {c: "" for c in rep.columns}
        avg["Surname"] = "Overall average"
        for c in rep.columns[7:]:
            avg[c] = f"{rep[c].mean():.2f}"
            rep[c] = rep[c].map(lambda v: f"{v:.2f}")
        extra = rep.iloc[[0]].copy()
        extra["State"] = "In progress"
        for c in rep.columns[7:]:
            extra[c] = "-"
        rep = pd.concat([rep, extra, pd.DataFrame([avg])], ignore_index=True)
        rep.to_csv(out / f"{C.code}-{quiz}-grades.csv", index=False)

    book = who.rename(columns={"Surname": "Last name"}).copy()
    book.insert(3, "ID number", "")
    for t in sorted(cw["topic_id"].unique()):
        short = C.topic_by_id[t]["short"]
        book[f"Assignment: {t} {short} class work (Real)"] = book["student_id"].map(
            cw[cw["topic_id"] == t].set_index("student_id")["team_score_out_of_10"]).map(lambda v: f"{v:.2f}")
    book["Last downloaded from this course"] = "9 December 2026  09:00 AM"
    book.drop(columns="student_id").to_csv(out / f"{C.code} Grades.csv", index=False)
    (out / "activity_log.csv").write_text((src / "activity_log.csv").read_text())
    return out


if __name__ == "__main__":
    for code in list_courses():
        c = load_course(code)
        if c.demo.get("questions"):
            print(code, "test data written to", generate(course=c), "and", to_moodle(course=c))
