"""Smoke and logic tests. Run:  python -m pytest -q"""
import json
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import analytics as A  # noqa: E402
from config import TOPIC_BY_ID  # noqa: E402

DATA = A.load_folder(ROOT / "data" / "sample")


def test_compute_basics():
    r = A.compute(DATA)
    assert len(r.students) == 60
    assert set(r.class_avg) == {"T1", "T2", "T3", "T4", "T5", "T6", "T7"}
    assert 0 < len(r.flagged) < 20
    assert len(r.untagged) == 4
    assert all(r.flagged["reasons"].map(len) > 0)


def test_tags_reduce_untagged():
    r = A.compute(DATA, tags={"Q2-02": "T4", "Q2-07": "T5"})
    assert len(r.untagged) == 2


def test_rule_summaries_only_use_known_numbers():
    r = A.compute(DATA)
    assert A.check_numbers(A.faculty_summary_rule(r), A.cohort_facts(r)) == []
    for sid in r.students["student_id"].head(15):
        assert A.check_numbers(A.student_summary_rule(r, sid), A.student_facts(r, sid)) == []


def test_number_check_catches_invented_numbers():
    r = A.compute(DATA)
    assert "97" in A.check_numbers("The class averaged 97% on validation.", A.cohort_facts(r))


def test_focus_list_is_ranked():
    r = A.compute(DATA)
    sid = r.flagged["student_id"].iloc[0]
    f = A.focus_list(r, sid)
    assert f == sorted(f, key=lambda x: -x["score"])
    assert all(x["you"] < 70 for x in f)


def test_tags_persist(tmp_path):
    path = tmp_path / "tags.csv"
    assert A.load_tags(path) == {}                       # no file yet
    A.save_tags(path, {"Q2-02": "T4", "Q2-07": "T5", "Q2-09": "BAD"})
    assert A.load_tags(path) == {"Q2-02": "T4", "Q2-07": "T5"}
    A.save_tags(path, {})
    assert A.load_tags(path) == {}
    path.write_text("not,a,tag,file\n1,2,3,4\n")
    assert A.load_tags(path) == {}


def test_student_comparison_is_optional():
    r = A.compute(DATA)
    for sid in r.students["student_id"].head(10):
        own, both = A.student_facts(r, sid), A.student_facts(r, sid, compare=True)
        assert "class_overall_pct" not in own and all("class_pct" not in t for t in own["topics"])
        assert "class_overall_pct" in both and all("class_pct" in t for t in both["topics"])
        text = A.student_summary_rule(r, sid)
        assert "class" not in text.lower()
        assert A.check_numbers(text, own) == []
        assert A.check_numbers(A.student_summary_rule(r, sid, compare=True), both) == []


def test_topic_trend():
    r = A.compute(DATA)
    assert [x["topic_id"] for x in r.topic_trend] == ["T1", "T2", "T3", "T4", "T5", "T6"]
    assert sum(x["questions"] for x in r.topic_trend) == 26          # 30 questions, 4 untagged
    assert all(0 <= x["quiz_pct"] <= 100 for x in r.topic_trend)
    tagged = A.compute(DATA, tags={"Q2-02": "T4", "Q2-07": "T5", "Q2-09": "T5", "Q2-11": "T6"})
    assert sum(x["questions"] for x in tagged.topic_trend) == 30
    assert set(r.classwork_avg) == {"T1", "T2", "T3", "T4", "T5", "T6", "T7"}


def test_recap_plan_uses_only_facts():
    from config import RECAP_BLOCKS
    r = A.compute(DATA)
    for tid in r.class_avg:
        facts = A.recap_facts(r, tid)
        assert facts["total_minutes"] == sum(m for _, m in RECAP_BLOCKS)
        assert "name" not in json.dumps(facts)                         # no student data
        text = A.recap_rule(facts)
        assert A.check_numbers(text, facts) == []
        assert TOPIC_BY_ID[tid]["name"] in text and TOPIC_BY_ID[tid]["readings"][0][0] in text


def test_validation_report_lists_every_problem():
    data = dict(DATA)
    del data["activity_log"]
    data["classwork"] = data["classwork"].drop(columns=["submitted_late"])
    rep = A.validation_report(data)
    status = {r["file"]: r["status"] for r in rep}
    assert status["activity_log.csv"] == "Missing" and status["classwork.csv"] == "Missing columns"
    assert any("submitted_late" in r["detail"] for r in rep)
    assert A.report_blocks(rep)
    ok = A.validation_report(DATA)
    assert not A.report_blocks(ok)
    assert any(r["status"] == "Note" and "4 questions" in r["detail"] for r in ok)


def test_moodle_adapter_round_trip(tmp_path):
    import pandas as pd
    import data_gen
    import moodle as M
    out = data_gen.to_moodle(ROOT / "data" / "sample", tmp_path)
    files = [(p.name, pd.read_csv(p, dtype=str)) for p in sorted(out.glob("*.csv"))]
    assert sorted(M.kind_of(df) for _, df in files) == ["activity_log", "gradebook", "quiz", "quiz"]
    data, notes = M.convert(files)
    assert not A.report_blocks(notes + A.validation_report(data))
    assert any("unfinished" in n["detail"] for n in notes)              # the extra in-progress attempt is dropped
    r_moodle, r_sample = A.compute(A.validate(data)), A.compute(DATA)
    assert r_moodle.quiz_avg == r_sample.quiz_avg
    assert r_moodle.classwork_avg == r_sample.classwork_avg
    assert len(r_moodle.students) == 60 and len(r_moodle.untagged) == 30  # Moodle reports carry no topic tags
    assert A.weakest_topics(r_moodle)                                     # falls back to class-work topics
    assert A.check_numbers(A.faculty_summary_rule(r_moodle), A.cohort_facts(r_moodle)) == []
    # A question bank restores text and tags.
    bank = pd.read_csv(ROOT / "data" / "sample" / "questions.csv", dtype=str)[["question_id", "question_text", "topic_id"]]
    data, _ = M.convert(files + [("bank.csv", bank)])
    assert len(A.compute(A.validate(data)).untagged) == 4


def test_moodle_rejects_quiz_without_question_marks():
    import pandas as pd
    import moodle as M
    df = pd.DataFrame({"First name": ["A"], "Surname": ["B"], "Email address": ["a@x.org"], "Grade/10.00": ["5"]})
    assert M.kind_of(df) == "unknown"
    with pytest.raises(A.DataError):
        M.parse_quiz(df, "Quiz 1")


def test_eval_harness():
    import evaluate as E
    from llm import LLM
    cases = E.build_cases(DATA)
    assert {c["kind"] for c in cases} == {"faculty", "student", "recap"}
    base = E.run(cases)                                   # rule-based baseline
    assert base["passed"].all(), base.loc[~base["passed"], ["case_id", "unsupported"]]

    class Fake(LLM):                                      # a model that invents a number and names a student
        def complete(self, system, user, **kw):
            return "The class averaged 97% and Aarav B. struggled."
    df = E.run(cases[:1], Fake("Gemini", "k"), runs=2)
    assert len(df) == 2 and not df["numbers_ok"].any() and not df["no_names"].any() and not df["passed"].any()
    s = E.summarise(pd.concat([base, df]))
    assert set(s["provider"]) == {"Rules", "Gemini"}


def _app(**state):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90)
    for k, v in state.items():
        at.session_state[k] = v
    at.run()
    assert not at.exception, (state, at.exception)
    return at


def test_app_pages_render():
    for page in ["Faculty dashboard", "Student view", "Topic mapping", "Ask about the class", "How it works"]:
        _app(page=page)


def test_app_student_role_and_comparison():
    at = _app(role="Student", page="Faculty dashboard")
    assert at.session_state["page"] == "Student view"                     # faculty pages are not reachable
    assert all("flagged" not in str(o) for sb in at.selectbox for o in sb.options)
    _app(page="Student view", compare=True)


def test_app_moodle_sample():
    at = _app(source="Upload Moodle exports")
    assert not at.error


# ---------- Multi-course support ----------

def test_courses_load():
    import config
    codes = config.list_courses()
    assert codes[0] == config.DEFAULT_COURSE and "DEMO-BA101" in codes
    for code in codes:
        c = config.load_course(code)
        ids = [t["id"] for t in c.topics]
        assert len(ids) == len(set(ids))
        assert all(isinstance(r, tuple) and len(r) == 2 for t in c.topics for r in t["readings"])
        assert c.keywords and c.assessments and c.recap_blocks
    assert config.load_course("DEMO-BA101").rules["preread_very_low"] == 4      # course override
    assert config.load_course("DEMO-BA101").rules["target"] == config.RULES["target"]
    with pytest.raises(config.CourseError):
        config.load_course("NO-SUCH-COURSE")


def test_generator_reproduces_sample(tmp_path):
    import data_gen
    data_gen.generate(tmp_path)                       # default course, seed from its YAML
    for name in A.REQUIRED:
        assert (tmp_path / f"{name}.csv").read_text() == (ROOT / "data" / "sample" / f"{name}.csv").read_text()


def test_demo_course_end_to_end(tmp_path):
    import config
    import data_gen
    import moodle as M
    c = config.load_course("DEMO-BA101")
    data = A.load_folder(c.sample_dir)
    r = A.compute(data, course=c)
    assert set(r.class_avg) == {"B1", "B2", "B3", "B4", "B5"} and len(r.untagged) == 2
    assert A.check_numbers(A.faculty_summary_rule(r), A.cohort_facts(r)) == []
    for sid in r.students["student_id"].head(10):
        assert A.check_numbers(A.student_summary_rule(r, sid), A.student_facts(r, sid)) == []
        assert "Sessions 11–12" in A.student_summary_rule(r, sid)          # next topic comes from the course
    facts = A.recap_facts(r, A.weakest_topics(r)[0])
    assert facts["key_ideas"] and A.check_numbers(A.recap_rule(facts), facts) == []
    out = data_gen.to_moodle(c.sample_dir, tmp_path, course=c)
    mdata, notes = M.convert([(p.name, pd.read_csv(p, dtype=str)) for p in sorted(out.glob("*.csv"))], c)
    assert not A.report_blocks(notes + A.validation_report(mdata, c))
    assert A.compute(A.validate(mdata), course=c).classwork_avg == r.classwork_avg


def test_tags_are_per_course(tmp_path):
    import config
    demo = config.load_course("DEMO-BA101")
    path = tmp_path / "t.csv"
    A.save_tags(path, {"Q1-03": "B1", "Q2-02": "T4"}, demo)               # T4 is not a demo-course topic
    assert A.load_tags(path, demo) == {"Q1-03": "B1"}
    assert A.load_tags(path) == {}                                         # B1 is not a topic of the default course
    assert demo.tags_file != config.load_course().tags_file


# ---------- PDF export ----------

def test_pdf_is_one_page():
    import config
    import report
    for code in config.list_courses():
        c = config.load_course(code)
        r = A.compute(A.load_folder(c.sample_dir), course=c)
        pdf = report.faculty_pdf(r, A.faculty_summary_rule(r), "Written by rules", True)
        assert pdf[:5] == b"%PDF-" and b"/Count 1" in pdf
    # Many flags and a long summary still fit on one page.
    c = config.load_course()
    r = A.compute(DATA, course=c, rules={"preread_very_low": 13})
    assert len(r.flagged) > 40
    pdf = report.faculty_pdf(r, "A long summary – with “quotes” and **bold**. " * 25, "AI draft ✅", False)
    assert b"/Count 1" in pdf


def test_pdf_text_is_cleaned():
    import report
    assert report.clean("**Hook** (2 min) – “x” ✅ → y") == "Hook (2 min) - \"x\"  -> y"


# ---------- Evaluation pacing ----------

def test_eval_waits_and_retries_on_rate_limit():
    import evaluate as E
    from llm import LLM, LLMError
    calls, sleeps = [], []

    class Flaky(LLM):
        def complete(self, system, user, **kw):
            calls.append(1)
            if len(calls) == 1:
                raise LLMError("Gemini call failed: 429 RESOURCE_EXHAUSTED ... 'retryDelay': '5s'")
            return "No numbers here."

    cases = E.build_cases(DATA)[:1]
    df = E.run(cases, Flaky("Gemini", "k"), runs=2, pause=7, sleep=sleeps.append)
    assert len(calls) == 3 and df["error"].eq("").all()
    assert sleeps == [6.0, 7, 7]                         # retry delay from the API (+1s), then the pause between calls

    class Down(LLM):
        def complete(self, system, user, **kw):
            raise LLMError("Gemini call failed: 401 bad key")
    df = E.run(cases, Down("Gemini", "k"), runs=1, sleep=sleeps.append)
    assert df["error"].str.contains("401").all()        # other errors are not retried


def test_app_demo_course():
    for page in ["Faculty dashboard", "Student view", "Topic mapping", "How it works"]:
        _app(course_code="DEMO-BA101", page=page)
