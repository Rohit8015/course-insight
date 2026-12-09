"""Generate sample data shaped like Moodle exports for one course.

The data is synthetic: 60 made-up students in 12 teams, answers to 30 quiz questions,
team class-work scores and pre-read opens for 14 sessions. It reproduces the structure a
pilot would receive from the LMS, so the same code runs on real, anonymised exports.

Run:  python data_gen.py            (writes CSVs to data/sample/)
"""
from pathlib import Path
import numpy as np
import pandas as pd
from config import TOPICS

FIRST = ("Aarav Aditi Akash Ananya Arjun Bhavya Chirag Devika Dhruv Esha Farhan Gauri Harsh Isha Ishaan "
         "Jahnavi Karan Kavya Kunal Lavanya Manav Meera Mihir Naina Neel Nikita Ojas Pallavi Pranav Priya "
         "Rahul Riya Rohan Saanvi Sahil Sanya Shreya Siddharth Simran Tanvi Tanay Uday Vaani Varun Vedika "
         "Vihaan Yash Zoya Aisha Kabir Mansi Nakul Ritika Samar Tara Udit Vrinda Arnav Diya Raghav").split()

# Quiz question bank: (quiz, true topic, text). Five questions per topic.
QUESTIONS = [
    ("Quiz 1", "T1", "Rewrite 'Kaveri's sales are falling' as a SMART key question for the engagement."),
    ("Quiz 1", "T1", "Which branch breaks the MECE rule in this issue tree for Kaveri's margin decline?"),
    ("Quiz 1", "T1", "In the seven-step problem solving model, which step follows building the issue tree?"),
    ("Quiz 1", "T1", "Turn three findings on dealer churn into one governing thought using Minto's pyramid."),
    ("Quiz 1", "T1", "Who is the sponsor and who are the key stakeholders named in the Kaveri engagement letter?"),
    ("Quiz 1", "T2", "Which research tool grounds its answers only in the documents you upload?"),
    ("Quiz 1", "T2", "Give one task on the jagged frontier where AI is likely to mislead a consultant."),
    ("Quiz 1", "T2", "What should a delegation brief to an AI coworker contain?"),
    ("Quiz 1", "T2", "Where would you place a human checkpoint when delegating market research to Deep Research?"),
    ("Quiz 1", "T2", "Why does grounding decide how much you should trust an AI research answer?"),
    ("Quiz 1", "T3", "Write the instructions for a Gem that drafts a stakeholder map from interview notes."),
    ("Quiz 1", "T3", "Which knowledge files would you attach to a Gem that drafts issue trees for Kaveri?"),
    ("Quiz 1", "T3", "Name two risks of letting an AI coworker write client-facing artefacts unchecked."),
    ("Quiz 1", "T3", "How would you get an AI assistant to draw a hypothesis tree you can edit?"),
    ("Quiz 1", "T3", "What does 'consultant in the loop' mean for an artefact factory?"),
    ("Quiz 2", "T4", "List three quality checks for an AI-drafted client survey before you send it."),
    ("Quiz 2", "T4", "When would you build a client tool in Apps Script rather than Opal?"),
    ("Quiz 2", "T4", "How would you host and share a small calculator you vibe-coded for Kaveri's dealers?"),
    ("Quiz 2", "T4", "Which Google Form question type best captures dealer satisfaction on a scale?"),
    ("Quiz 2", "T4", "What feedback would you ask a live AI coach for during a pitch rehearsal?"),
    ("Quiz 2", "T5", "An LLM judge scores two consultant answers. Name two biases that could distort its scores."),
    ("Quiz 2", "T5", "Describe the validation loop for a market-size figure produced by AI."),
    ("Quiz 2", "T5", "How would you validate an AI output when there is no source to check against?"),
    ("Quiz 2", "T5", "What goes into a consulting test set for an AI assistant?"),
    ("Quiz 2", "T5", "How do rubrics and multiple raters make AI evaluation more reliable?"),
    ("Quiz 2", "T6", "Under India's data protection rules, what must Kaveri do before sending customer data to an outside AI tool?"),
    ("Quiz 2", "T6", "Name the four guardrail domains and one control for each."),
    ("Quiz 2", "T6", "Which OWASP risk applies when a client chatbot reads untrusted web pages?"),
    ("Quiz 2", "T6", "Who owns an AI-generated report under current copyright guidance, and what must be disclosed?"),
    ("Quiz 2", "T6", "Rewrite this prompt so the answer is grounded in the attached dealer data."),
]
# Questions left without a topic tag, as in a real question bank. Tag them in Topic mapping.
UNTAGGED = {"Q2-02", "Q2-07", "Q2-09", "Q2-11"}

DIFFICULTY = {"T1": 0.45, "T2": 0.10, "T3": 0.30, "T4": 0.20, "T5": -0.55, "T6": -0.30, "T7": 0.05}


def generate(out_dir="data/sample", seed=22105):
    rng = np.random.default_rng(seed)
    sig = lambda x: 1 / (1 + np.exp(-x))
    n, n_teams = 60, 12
    team_skill = rng.normal(0, 0.5, n_teams)
    letters = list("ABCDGJKMNPRSTV")

    students, ability = [], {}
    for i in range(n):
        sid = f"S{i+1:02d}"
        team = i % n_teams
        a, drift, eng = rng.normal(0, 0.7), rng.normal(0, 0.5), None
        eng = 0.6 * a + rng.normal(0, 0.8)
        ability[sid] = (a, drift, eng, team)
        students.append({"student_id": sid, "name": f"{FIRST[i]} {rng.choice(letters)}.", "team": f"Team {team+1}"})

    q_rows, counters = [], {"Quiz 1": 0, "Quiz 2": 0}
    for quiz, topic, text in QUESTIONS:
        counters[quiz] += 1
        qid = f"Q{quiz[-1]}-{counters[quiz]:02d}"
        q_rows.append({"question_id": qid, "assessment": quiz, "question_text": text,
                       "topic_id": "" if qid in UNTAGGED else topic, "max_marks": 1, "_true_topic": topic})

    topic_idx = {t["id"]: k for k, t in enumerate(TOPICS)}
    skill = {}
    for sid, (a, drift, eng, team) in ability.items():
        skill[sid] = {t: a + d + rng.normal(0, 0.45) + drift * topic_idx[t] * 0.05 for t, d in DIFFICULTY.items()}

    responses = []
    for sid in ability:
        for q in q_rows:
            p = sig(1.15 * skill[sid][q["_true_topic"]] + 0.8)
            responses.append({"student_id": sid, "question_id": q["question_id"], "marks": int(rng.random() < p)})

    team_scores = {(tm, t): int(np.clip(round(6.6 + 1.3 * (team_skill[tm] + DIFFICULTY[t] * 0.7) + rng.normal(0, 0.7)), 3, 10))
                   for tm in range(n_teams) for t in ["T1", "T2", "T3", "T4", "T5", "T6", "T7"]}
    classwork = []
    for sid, (a, drift, eng, team) in ability.items():
        for t in ["T1", "T2", "T3", "T4", "T5", "T6", "T7"]:
            score = team_scores[(team, t)]
            late = int(rng.random() < sig(-2.7 - 1.0 * eng))
            classwork.append({"student_id": sid, "topic_id": t, "team_score_out_of_10": score, "submitted_late": late})

    activity = []
    for sid, (a, drift, eng, team) in ability.items():
        for s in range(1, 15):
            activity.append({"student_id": sid, "session": s,
                             "preread_opened_before_class": int(rng.random() < sig(1.5 + 1.0 * eng - 0.06 * (s - 1)))})

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(students).to_csv(out / "students.csv", index=False)
    pd.DataFrame(q_rows).drop(columns="_true_topic").to_csv(out / "questions.csv", index=False)
    pd.DataFrame(responses).to_csv(out / "quiz_responses.csv", index=False)
    pd.DataFrame(classwork).to_csv(out / "classwork.csv", index=False)
    pd.DataFrame(activity).to_csv(out / "activity_log.csv", index=False)
    return out


def to_moodle(sample_dir="data/sample", out_dir="data/sample_moodle"):
    """Write the sample data again in the shape of Moodle downloads, to demo and test moodle.py.

    Produces one quiz Grades report per quiz, a gradebook export with a Group column and one
    class-work item per topic, and activity_log.csv in the five-file format. Topic tags are not
    exported (Moodle reports do not carry them), which is the problem Topic mapping solves.
    One student gets an extra unfinished attempt, as real reports often have.
    """
    src, out = Path(sample_dir), Path(out_dir)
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
        rep.to_csv(out / f"AIPCS-{quiz}-grades.csv", index=False)

    book = who.rename(columns={"Surname": "Last name"}).copy()
    book.insert(3, "ID number", "")
    for t in sorted(cw["topic_id"].unique()):
        short = next(x["short"] for x in TOPICS if x["id"] == t)
        book[f"Assignment: {t} {short} class work (Real)"] = book["student_id"].map(
            cw[cw["topic_id"] == t].set_index("student_id")["team_score_out_of_10"]).map(lambda v: f"{v:.2f}")
    book["Last downloaded from this course"] = "9 December 2026  09:00 AM"
    book.drop(columns="student_id").to_csv(out / "AIPCS Grades.csv", index=False)
    (out / "activity_log.csv").write_text((src / "activity_log.csv").read_text())
    return out


if __name__ == "__main__":
    print("Sample data written to", generate())
    print("Moodle-format sample written to", to_moodle())
