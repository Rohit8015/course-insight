"""Smoke and logic tests. Run:  python -m pytest -q"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import analytics as A  # noqa: E402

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


def test_app_pages_render():
    from streamlit.testing.v1 import AppTest
    for page in ["Faculty dashboard", "Student view", "Topic mapping", "Ask about the class", "How it works"]:
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
        at.session_state["page"] = page
        at.run()
        assert not at.exception, (page, at.exception)
