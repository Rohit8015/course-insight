"""Course Insight: AI-enabled learning analytics on LMS data.

Run:  streamlit run app.py
"""
from __future__ import annotations
import hashlib
import json
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import analytics as A
import evaluate as E
import moodle as M
import prompts as P
import data_gen
import report
import yaml
from config import RULES as RULES_DEFAULT
from config import (BUILT_IN, DEFAULT_COURSE, CourseError, auto_demo, check_course_dict, course_to_dict,
                    delete_course, list_courses, load_course, preread_rules, save_course)
from llm import DEFAULT_MODELS, LLM, LLMError, key_from_env

st.set_page_config(page_title="Course Insight", page_icon="📊", layout="wide")
ACC, INK, MUTED = "#ff4a1c", "#141110", "#8c8480"
HEAT = [[0, ACC], [0.45, "#ffb199"], [0.7, "#fbe9e3"], [1, "#ffffff"]]
HERE = Path(__file__).parent
PAGES = ["Faculty dashboard", "Student view", "Topic mapping", "Ask about the class", "Course setup", "How it works"]
ROLE_PAGES = {"Faculty": PAGES, "Student": ["Student view", "How it works"]}
SOURCES = ["Sample data", "Upload five CSV files", "Upload Moodle exports"]

ss = st.session_state
ss.setdefault("page", PAGES[0])
ss.setdefault("reviewed", set())
ss.setdefault("ai_text", {})
ss.setdefault("chat", [])
ss.setdefault("student", None)
ss.setdefault("map_rows", None)
ss.setdefault("loaded", None)
COURSES = list_courses()
if ss.get("next_course") in COURSES:          # set by Course setup after saving or importing a course
    ss.course_code = ss.pop("next_course")
if ss.get("course_code") not in COURSES:
    ss.course_code = DEFAULT_COURSE if DEFAULT_COURSE in COURSES else COURSES[0]
RULE_KEYS = {"rule_target": "target", "rule_weak_below": "weak_below", "rule_preread_low": "preread_low"}
for k, v in {"role": "Faculty", "source": SOURCES[0], "moodle_sample": True, "compare": False, "course_code": ss.course_code,
             **{key: None for key in RULE_KEYS}}.items():
    ss.setdefault(k, v)
    ss[k] = ss[k]   # keep the value while its widget is hidden (e.g. in the student role)


# ---------------- Sidebar: course, role, navigation, data, AI, rules ----------------
with st.sidebar:
    st.markdown("### Course Insight")
    st.selectbox("Course", COURSES, key="course_code",
                 format_func=lambda c: f"{c} · {load_course(c).info['name']}",
                 help="One file per course in courses/<code>.yaml. Add a file to add a course.")
    try:
        C = load_course(ss.course_code)
    except CourseError as e:
        st.error(str(e))
        st.stop()
    # Course-specific names used throughout this script.
    TOPICS, TOPIC_BY_ID, COURSE, ASSESSMENTS = C.topics, C.topic_by_id, C.info, C.assessments
    RULES, RECAP_BLOCKS, KEYWORDS = C.rules, C.recap_blocks, C.keywords
    if ss.get("course_loaded") != C.code:          # first run, or the course changed: reset course state
        ss.course_loaded = C.code
        ss.tags = A.load_tags(C.tags_file, C)      # confirmed tags survive a restart
        ss.map_rows, ss.chat, ss.student, ss.loaded, ss.reviewed = None, [], None, None, set()
        for key, rule in RULE_KEYS.items():
            ss[key] = RULES[rule]
    st.caption(f"{COURSE['programme']} · {COURSE['as_of']}")
    st.radio("Role", ["Faculty", "Student"], key="role", horizontal=True,
             help="Role stub. In a pilot the role and the student come from the LMS login.")
    role = ss.role
    if ss.page not in ROLE_PAGES[role]:
        ss.page = ROLE_PAGES[role][0]
    st.radio("View", ROLE_PAGES[role], key="page", label_visibility="collapsed")

    uploads = None
    if role == "Faculty":
        st.divider()
        st.markdown("**Data**")
        st.radio("Data source", SOURCES, key="source", label_visibility="collapsed")
        if ss.source == SOURCES[1]:
            uploads = st.file_uploader("Upload the five CSV files", type="csv", accept_multiple_files=True,
                                       help="students.csv, questions.csv, quiz_responses.csv, classwork.csv, activity_log.csv")
        elif ss.source == SOURCES[2]:
            uploads = st.file_uploader("Upload Moodle exports, in any order", type="csv", accept_multiple_files=True,
                                       help="Quiz Grades reports (one per quiz), the gradebook export, activity_log.csv, "
                                            "and optionally a question bank CSV. See How it works.")
            if not uploads:
                st.checkbox("Use the sample Moodle-format test files", key="moodle_sample")
    st.divider()

    st.markdown("**AI provider**")
    provider = st.selectbox("Provider", ["Gemini", "Claude", "None (rules only)"], label_visibility="collapsed")
    prov = provider if provider in DEFAULT_MODELS else "None"
    env_key = key_from_env(prov, st.secrets if hasattr(st, "secrets") else None) if prov != "None" else ""
    api_key, model = "", ""
    if prov != "None":
        api_key = st.text_input("API key", value="", type="password",
                                placeholder="Found in environment" if env_key else "Paste your key",
                                help="Kept only in this browser session. Or set it as an environment variable or Streamlit secret.") or env_key
        model = st.text_input("Model", value=DEFAULT_MODELS[prov])
    llm = LLM(prov, api_key, model)
    st.caption(("AI on: " if llm.available else "") + llm.label())

    if role == "Faculty":
        st.divider()
        with st.expander("Rules"):
            st.slider("Focus-list target (%)", 50, 90, step=5, key="rule_target")
            st.slider("Weak topic: below (%)", 30, 70, step=5, key="rule_weak_below")
            st.slider("Warning sign: pre-reads opened fewer than", 2, 14, key="rule_preread_low",
                      help="Low pre-read opens count as one warning sign. They never flag a student on their own: "
                           "the LMS cannot see downloaded files or shared notes.")
    rules = {"target": ss.rule_target, "weak_below": ss.rule_weak_below, "preread_low": ss.rule_preread_low}


# ---------------- Course setup (faculty) ----------------
# Rendered before any data is loaded, so a course can be set up before it has data.
TOPIC_COLS = ["id", "short", "name", "sessions", "quiz", "not_yet_taught", "readings", "keywords", "key_ideas"]


def topics_frame(course) -> pd.DataFrame:
    if course is None:
        rows = [{"id": f"T{i}", "short": "", "name": "", "sessions": f"Sessions {2 * i - 1}–{2 * i}",
                 "quiz": q, "not_yet_taught": i == 4, "readings": "", "keywords": "", "key_ideas": ""}
                for i, q in [(1, "Quiz 1"), (2, "Quiz 1"), (3, "Quiz 2"), (4, "")]]
    else:
        rows = [{"id": t["id"], "short": t["short"], "name": t["name"], "sessions": t["sessions"], "quiz": t.get("quiz") or "",
                 "not_yet_taught": bool(t.get("pending")),
                 "readings": "; ".join(f"{n} | {u}" if u else n for n, u in t["readings"]),
                 "keywords": ", ".join(t.get("keywords", [])), "key_ideas": "; ".join(t.get("key_ideas", []))}
                for t in course.topics]
    return pd.DataFrame(rows, columns=TOPIC_COLS)


def frame_to_topics(df: pd.DataFrame) -> list[dict]:
    def text(v):
        return "" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v).strip()
    topics = []
    for r in df.to_dict("records"):
        if not any(text(r.get(c)) for c in ("id", "short", "name")):
            continue                                  # skip empty rows
        readings = []
        for part in text(r.get("readings")).split(";"):
            if part.strip():
                title, _, url = part.partition("|")
                readings.append({"title": title.strip(), **({"url": url.strip()} if url.strip() else {})})
        topics.append({"id": text(r.get("id")), "short": text(r.get("short")), "name": text(r.get("name")),
                       "sessions": text(r.get("sessions")), "quiz": text(r.get("quiz")) or None,
                       **({"pending": True} if bool(r.get("not_yet_taught")) else {}),
                       "readings": readings,
                       "keywords": [k.strip() for k in text(r.get("keywords")).split(",") if k.strip()],
                       "key_ideas": [k.strip() for k in text(r.get("key_ideas")).split(";") if k.strip()]})
    return topics


def assessments_frame(course) -> pd.DataFrame:
    rows = ([{"component": a, "when": w, "weight": wt, "status": st_} for a, w, wt, st_ in course.assessments]
            if course is not None else
            [{"component": "Class work", "when": "All sessions", "weight": 20, "status": "Ongoing"},
             {"component": "Quiz 1", "when": "", "weight": 10, "status": "Done"},
             {"component": "Quiz 2", "when": "", "weight": 10, "status": "Done"},
             {"component": "End term", "when": "End-term week", "weight": 30, "status": "Upcoming"}])
    return pd.DataFrame(rows, columns=["component", "when", "weight", "status"])


def finish_save(c, generated: bool, message: str):
    """After a course is saved: optionally build its test data, switch to it, and say what to do next."""
    if generated:
        data_gen.generate(course=c)
        data_gen.to_moodle(course=c)
    st.cache_data.clear()
    ss.next_course, ss.course_loaded = c.code, None
    ss.flash = (f"{message} It is now selected in the sidebar. "
                + ("Test data was generated: open the Faculty dashboard or Student view to check the analysis."
                   if generated else "Load its exports in the sidebar, then open the Faculty dashboard to check the analysis."))
    st.rerun()


def page_course_setup():
    st.title("Course setup")
    st.write("Add a course, or change the topics, readings and assessments of one. Each course is saved as "
             "`courses/<code>.yaml` and appears in the course selector. To check the analysis, tick *Generate test "
             "data* (made-up students, no real records) or load the course's own exports in the sidebar.")
    if ss.get("flash"):
        st.success(ss.pop("flash"))
    tab_edit, tab_file = st.tabs(["Add or edit a course", "Import, export or delete"])

    with tab_edit:
        target = st.selectbox("Course", ["New course"] + COURSES, key="setup_target",
                              format_func=lambda c: c if c == "New course" else load_course(c).label)
        new = target == "New course"
        base = None if new else load_course(target)
        with st.form(f"course_form_{target}"):
            c1, c2 = st.columns([1, 2])
            code = c1.text_input("Course code", value="" if new else base.code, disabled=not new,
                                 placeholder="e.g. MKT501", help="Letters, digits, '-' or '_'. Used as the file name.")
            name = c2.text_input("Course name", value="" if new else base.info["name"])
            c1, c2, c3 = st.columns(3)
            programme = c1.text_input("Programme", value="" if new else base.info.get("programme", ""))
            as_of = c2.text_input("Data as of", value="" if new else base.info.get("as_of", ""),
                                  placeholder="e.g. after Session 10 of 20")
            sessions_done = c3.number_input("Sessions so far", 1, 60,
                                            value=int((base.info.get("sessions_done") if base else None) or 10))
            c1, c2, c3 = st.columns([2, 1, 1])
            upcoming = c1.text_input("What comes next (shown to the AI)", value="" if new else base.upcoming,
                                     placeholder="e.g. Sessions 11–12 (pricing), group project, end-term worth 30%")
            final_name = c2.text_input("Final assessment", value="end-term" if new else base.final_assessment,
                                       help="Named in student notes, e.g. 'end-term' or 'final project'.")
            final_weight = c3.number_input("Its weight (%)", 0, 100,
                                           value=int((base.rules if base else RULES_DEFAULT)["end_term_weight"]))
            st.markdown("**Topics** · one row per topic. *Quiz*: the quiz that tests it, ending in a number "
                        "(e.g. Quiz 1), blank for class work only. *Readings*: `title | link`, separated by `;`. "
                        "*Keywords* (comma-separated) drive tagging without AI; *key ideas* (`;`-separated) feed the "
                        "recap planner.")
            topics_df = st.data_editor(
                topics_frame(base), num_rows="dynamic", hide_index=True, width="stretch", key=f"topics_{target}",
                column_config={"id": st.column_config.TextColumn("Id", width="small", required=True),
                               "short": st.column_config.TextColumn("Short name", width="small"),
                               "name": st.column_config.TextColumn("Topic name", width="medium"),
                               "sessions": st.column_config.TextColumn("Sessions", width="small"),
                               "quiz": st.column_config.TextColumn("Quiz", width="small"),
                               "not_yet_taught": st.column_config.CheckboxColumn("Not yet taught"),
                               "readings": st.column_config.TextColumn("Readings", width="large"),
                               "keywords": st.column_config.TextColumn("Keywords", width="medium"),
                               "key_ideas": st.column_config.TextColumn("Key ideas", width="large")})
            st.markdown("**Assessments**")
            assess_df = st.data_editor(
                assessments_frame(base), num_rows="dynamic", hide_index=True, width="stretch", key=f"assess_{target}",
                column_config={"weight": st.column_config.NumberColumn("Weight (%)", min_value=0, max_value=100)})
            locked = not new and target in BUILT_IN and bool(base.demo)
            gen = st.checkbox("Generate test data for this course (made-up students) so the analysis can be checked now",
                              value=new, disabled=locked,
                              help="Built-in demo courses keep their own test data." if locked else
                                   "Writes quiz answers, class work and pre-read activity for made-up students. "
                                   "Replaces any test data this course already has.")
            c1, c2 = st.columns(2)
            n_students = c1.number_input("Test students", 10, 120, 40, disabled=locked)
            n_teams = c2.number_input("Teams", 2, 30, 8, disabled=locked)
            submitted = st.form_submit_button("Save course", type="primary")
        if submitted:
            topics = frame_to_topics(topics_df)
            raw = {"code": (code if new else base.code).strip(), "name": name.strip(), "programme": programme.strip(),
                   "as_of": as_of.strip(), "sessions_done": int(sessions_done), "upcoming": upcoming.strip(),
                   "final_assessment": final_name.strip() or "end-term",
                   **({"sample_dir": course_to_dict(base)["sample_dir"]} if base else {}),
                   "topics": topics,
                   "assessments": [{"component": str(r["component"]).strip(), "when": "" if pd.isna(r["when"]) else str(r["when"]),
                                    "weight": 0 if pd.isna(r["weight"]) else int(r["weight"]),
                                    "status": "" if pd.isna(r["status"]) else str(r["status"])}
                                   for r in assess_df.to_dict("records") if str(r.get("component") or "").strip() not in ("", "nan")]}
            # Keep the course's rule overrides; scale pre-read thresholds to its number of sessions.
            rules_now = {**((course_to_dict(base).get("rules") or {}) if base is not None else {}),
                         **preread_rules(int(sessions_done)), "end_term_weight": int(final_weight)}
            overrides = {k: v for k, v in rules_now.items() if RULES_DEFAULT.get(k) != v}
            if overrides:
                raw["rules"] = overrides
            if gen and not locked:
                raw["demo"] = auto_demo(topics, int(n_students), int(n_teams))
            elif base is not None and base.demo:
                raw["demo"] = base.demo
            errs = check_course_dict(raw)
            if gen and not locked and not raw["demo"]["questions"]:
                errs.append("To generate test data, give at least one taught topic a quiz.")
            if errs:
                st.error("The course was not saved:\n\n" + "\n".join(f"- {e}" for e in errs))
            else:
                try:
                    c = save_course(raw, overwrite=not new)
                except CourseError as e:
                    st.error(str(e))
                else:
                    finish_save(c, gen and not locked, f"Saved {c.label}.")

    with tab_file:
        st.subheader("Export")
        st.caption("Download a course file to keep it, share it, or add it to the repository's `courses/` folder.")
        st.download_button(f"Download {C.code}.yaml", yaml.safe_dump(course_to_dict(C), sort_keys=False, allow_unicode=True),
                           f"{C.code}.yaml", "text/yaml")
        st.subheader("Import")
        up = st.file_uploader("Course file (.yaml)", type=["yaml", "yml"], key="course_upload")
        if up is not None:
            try:
                raw = yaml.safe_load(up.getvalue().decode("utf-8")) or {}
                errs = check_course_dict(raw) if isinstance(raw, dict) else ["The file is not a course file."]
            except (yaml.YAMLError, UnicodeDecodeError) as e:
                raw, errs = {}, [f"The file could not be read: {e}"]
            if errs:
                st.error("This course file has problems:\n\n" + "\n".join(f"- {e}" for e in errs))
            else:
                exists = raw["code"].strip() in COURSES
                over = st.checkbox(f"Replace the existing course {raw['code']}", value=False) if exists else False
                if st.button(f"Import {raw['code']} · {raw['name']}", type="primary", disabled=exists and not over):
                    try:
                        c = save_course(raw, overwrite=over)
                    except CourseError as e:
                        st.error(str(e))
                    else:
                        finish_save(c, bool(c.demo.get("questions")) and not (c.sample_dir / "students.csv").exists(),
                                    f"Imported {c.label}.")
        st.subheader("Delete")
        removable = [c for c in COURSES if c not in BUILT_IN]
        if not removable:
            st.caption("Only courses added here can be deleted; the built-in demo courses stay.")
        else:
            gone = st.selectbox("Course to delete", removable, format_func=lambda c: load_course(c).label)
            sure = st.checkbox(f"Yes, delete {gone}. Its course file is removed; its data files are kept.")
            if st.button("Delete course", disabled=not sure):
                delete_course(gone)
                st.cache_data.clear()
                if ss.course_code == gone:
                    ss.next_course = DEFAULT_COURSE
                ss.course_loaded = None
                ss.flash = f"Deleted {gone}."
                st.rerun()
    st.caption("On Streamlit Community Cloud, courses added here last until the app restarts. Download the course "
               "file and add it to `courses/` in the repository to keep it.")


if ss.page == "Course setup":
    page_course_setup()
    st.stop()


# ---------------- Data ----------------
@st.cache_data(show_spinner=False)
def load_sample(code: str):
    c = load_course(code)
    if not (c.sample_dir / "students.csv").exists():
        if not c.demo.get("questions"):
            raise A.DataError("this course has no test data yet. Upload its exports in the sidebar, or open "
                              "Course setup and save the course with 'Generate test data' ticked.")
        data_gen.generate(course=c)
    return A.load_folder(c.sample_dir), []


@st.cache_data(show_spinner=False)
def load_sample_moodle(code: str):
    c = load_course(code)
    if not c.moodle_sample_dir.exists():
        load_sample(code)
        data_gen.to_moodle(course=c)
    return M.convert([(p.name, pd.read_csv(p, dtype=str)) for p in sorted(c.moodle_sample_dir.glob("*.csv"))], c)


def load_data():
    """Return (data, report, is_test_data) for the chosen source. The student role reuses what faculty loaded."""
    if role == "Student":
        return ss.loaded or (*load_sample(C.code), True)
    if ss.source == SOURCES[1]:
        if not uploads:
            st.info("Upload the five LMS export files in the sidebar, or switch back to sample data. "
                    "The column layout is described under **How it works**.")
            st.stop()
        data = {Path(f.name).stem.lower(): pd.read_csv(f, dtype={"topic_id": str}) for f in uploads}
        return {k: v for k, v in data.items() if k in A.REQUIRED}, [], False
    if ss.source == SOURCES[2]:
        if uploads:
            return (*M.convert([(f.name, pd.read_csv(f, dtype=str)) for f in uploads], C), False)
        if not ss.moodle_sample:
            st.info("Upload your Moodle exports in the sidebar, or tick *Use the sample Moodle-format test files*.")
            st.stop()
        return (*load_sample_moodle(C.code), True)
    return (*load_sample(C.code), True)


try:
    data, notes, is_test = load_data()
    report_rows = notes + A.validation_report(data, C)
    if A.report_blocks(report_rows):
        st.error("The data could not be used. The check below lists what is missing.")
        st.dataframe(pd.DataFrame(report_rows), hide_index=True, width="stretch")
        st.stop()
    data = A.validate(data)
    res = A.compute(data, ss.tags, rules, course=C)
except (A.DataError, KeyError, ValueError, TypeError) as e:
    st.error(f"The data could not be read: {e}")
    st.stop()
if role == "Faculty":
    ss.loaded = (data, notes, is_test)

N = len(res.students)
students = res.students.set_index("student_id")
if ss.student not in students.index:
    ss.student = (res.flagged["student_id"].iloc[0] if role == "Faculty" and len(res.flagged) else students.index[0])
TEST_NOTE = " · generated test data: made-up students, no real records" if is_test else ""


# ---------------- Helpers ----------------
def go_to(page, student=None):
    ss.page = page
    if student:
        ss.student = student


def ai_block(key: str, rule_text: str, system: str, facts: dict, button: str = "Write with AI", max_tokens: int = 600):
    """Show a rule-based text, an AI rewrite on request, and a check of the AI's numbers.

    AI text is cached per set of facts, so it is never shown against numbers it was not written from.
    """
    fkey = key + ":" + hashlib.sha1(json.dumps(facts, sort_keys=True, default=str).encode()).hexdigest()[:12]
    box = st.container(border=True)
    text = ss.ai_text.get(fkey)
    if text:
        box.caption(f"AI draft · {llm.label()} · written only from the computed numbers. Check it before you act on it.")
        box.markdown(text)
        bad = A.check_numbers(text, facts)
        if bad:
            box.warning("Numbers not found in the data: " + ", ".join(bad) + ". Do not rely on this text; use the rule-based one.")
            shown = (rule_text, "Written by rules (the AI draft failed the number check)")
        else:
            box.success("Output check passed: every number in this text appears in the data.", icon="✅")
            shown = (text, f"AI draft ({llm.label()}), number check passed")
    else:
        box.caption("Auto text · written by rules from the computed numbers")
        box.markdown(rule_text)
        shown = (rule_text, "Written by rules from the computed numbers")
    with box.expander("Show the data behind this text"):
        st.caption("These are the only numbers the text was written from. All of them come from the rules in "
                   "analytics.py; the AI never calculates.")
        st.dataframe(A.facts_table(facts), hide_index=True, width="stretch",
                     column_config={"Fact": st.column_config.TextColumn(width="medium"),
                                    "Value": st.column_config.TextColumn(width="medium")})
    c1, c2 = box.columns([1, 1])
    if c1.button(button, key=f"btn_{key}", disabled=not llm.available, type="primary",
                 help=None if llm.available else "Add an API key in the sidebar to use AI"):
        with st.spinner("Writing from the numbers…"):
            try:
                ss.ai_text[fkey] = llm.complete(system, P.facts_block(facts), max_tokens=max_tokens)
            except LLMError as e:
                st.error(f"{e}. Showing the rule-based text.")
        st.rerun()
    if text and c2.button("Show rule-based version", key=f"rule_{key}"):
        ss.ai_text.pop(fkey, None)
        st.rerun()
    return shown


def readings_md(topic: dict) -> str:
    return ("\n".join(f"- [{n}]({u})" if u else f"- {n}" for n, u in topic["readings"])
            or f"- No readings listed; use the class notes from {topic['sessions']}.")


def topic_label(t: str) -> str:
    return f"{TOPIC_BY_ID[t]['short']} ({TOPIC_BY_ID[t]['sessions'].replace('Sessions ', 'S')})"


def topic_bars(values: dict, highlight=(), marker: dict | None = None, vline: tuple | None = (50, "50%"), height=360):
    """Horizontal bars per topic. `highlight` bars are red; `marker` adds a class-average tick per bar."""
    ids = list(values)
    names = [topic_label(t) for t in ids]
    fig = go.Figure(go.Bar(x=[values[t] for t in ids], y=names, orientation="h",
                           marker_color=[ACC if t in highlight else INK for t in ids],
                           text=[f"{values[t]:.0f}%" for t in ids], textposition="outside", name="You" if marker else "Score",
                           hovertemplate="%{y}: %{x:.0f}%<extra></extra>"))
    if marker:
        fig.add_trace(go.Scatter(x=[marker[t] for t in ids], y=names, mode="markers", name="Class average",
                                 marker=dict(symbol="line-ns", size=22, line=dict(width=3, color=ACC)),
                                 hovertemplate="Class: %{x:.0f}%<extra></extra>"))
    elif vline:
        fig.add_vline(x=vline[0], line_dash="dot", line_color=ACC, annotation_text=vline[1], annotation_position="top")
    fig.update_layout(height=height, margin=dict(l=0, r=30, t=20, b=0), xaxis=dict(range=[0, 108], ticksuffix="%"),
                      yaxis=dict(autorange="reversed"), showlegend=bool(marker),
                      legend=dict(orientation="h", y=-0.15), plot_bgcolor="rgba(0,0,0,0)")
    return fig


def trend_chart():
    """Class quiz score per topic and quiz, in course order, with team class work for reference."""
    ids = [t["id"] for t in TOPICS if t["id"] in res.class_avg]
    x = [topic_label(t) for t in ids]
    fig = go.Figure()
    colors = [INK, ACC, "#3d7ea6", "#7a9a3d"]
    for i, quiz in enumerate(sorted({r["assessment"] for r in res.topic_trend})):
        pts = {r["topic_id"]: r for r in res.topic_trend if r["assessment"] == quiz}
        fig.add_trace(go.Scatter(
            x=x, y=[pts[t]["quiz_pct"] if t in pts else None for t in ids], name=quiz, mode="lines+markers+text",
            text=[f"{pts[t]['quiz_pct']}%" if t in pts else "" for t in ids], textposition="top center",
            customdata=[pts[t]["questions"] if t in pts else 0 for t in ids],
            line=dict(color=colors[i % len(colors)], width=3), marker=dict(size=10),
            hovertemplate="%{x}: %{y}% on %{customdata} questions<extra>" + quiz + "</extra>"))
    fig.add_trace(go.Scatter(x=x, y=[res.classwork_avg.get(t) for t in ids], name="Class work", mode="lines+markers",
                             line=dict(color=MUTED, dash="dot"), marker=dict(size=6),
                             hovertemplate="%{x}: class work %{y}%<extra></extra>"))
    fig.update_layout(height=340, margin=dict(l=0, r=10, t=20, b=0), yaxis=dict(range=[0, 105], ticksuffix="%"),
                      legend=dict(orientation="h", y=-0.25), plot_bgcolor="rgba(0,0,0,0)")
    return fig


# ---------------- Faculty dashboard ----------------
def page_faculty():
    st.title("Faculty dashboard")
    st.caption(f"{COURSE['name']} · {N} students · {COURSE['as_of']}" + TEST_NOTE)
    issues = [r for r in report_rows if r["status"] != "OK"]
    if ss.source != SOURCES[0] and issues:
        with st.expander(f"Data check: {len(issues)} notes on the loaded files"):
            st.dataframe(pd.DataFrame(report_rows), hide_index=True, width="stretch")
    if len(res.untagged):
        c = st.container(border=True)
        c.markdown(f"**{len(res.untagged)} quiz questions have no topic tag**, so they are left out of topic mastery.")
        c.button("Tag them in Topic mapping", on_click=go_to, args=("Topic mapping",))

    weakest = A.weakest_topics(res)
    w1 = weakest[0]
    qa = list(res.quiz_avg.items())
    k = st.columns(len(qa[:2]) + 2)                          # one tile per quiz so far (a one-quiz course has no gap)
    if qa:
        k[0].metric(f"{qa[0][0]} average", f"{qa[0][1]}%")
    if len(qa) > 1:
        k[1].metric(f"{qa[1][0]} average", f"{qa[1][1]}%", f"{qa[1][1] - qa[0][1]} points", delta_color="normal")
    k = k[-2:]
    k[0].metric("Weakest topic", TOPIC_BY_ID[w1]["short"], f"{res.class_avg[w1]}% · {res.below_50[w1]} below 50%",
                delta_color="off", delta_arrow="off")
    k[1].metric("May need support", f"{len(res.flagged)} of {N}", "for your review", delta_color="off", delta_arrow="off")

    left, right = st.columns([1.1, 1])
    with left:
        st.subheader("Topic mastery across the class")
        st.caption("Class average by topic. Red bars are the two weakest quiz topics.")
        st.plotly_chart(topic_bars(res.class_avg, highlight=weakest), width="stretch")
        st.caption(" · ".join(f"{TOPIC_BY_ID[t]['short']}: {res.evidence[t]}" for t in res.class_avg))
    with right:
        st.subheader("Summary")
        summary = ai_block("faculty", A.faculty_summary_rule(res), P.FACULTY_SYSTEM, A.cohort_facts(res))
        st.subheader("Pre-reads opened before class")
        df = pd.DataFrame({"Session": range(1, len(res.preread_rate) + 1), "Opened (%)": res.preread_rate})
        fig = px.line(df, x="Session", y="Opened (%)", markers=True)
        fig.update_traces(line_color=ACC)
        fig.update_layout(height=230, margin=dict(l=0, r=10, t=10, b=0), yaxis=dict(range=[0, 100], ticksuffix="%"),
                          plot_bgcolor="rgba(0,0,0,0)")
        st.plotly_chart(fig, width="stretch")

    left, right = st.columns([1.1, 1])
    with left:
        st.subheader("Topic results through the course")
        if res.topic_trend:
            st.caption("Class score on each topic's tagged quiz questions, by quiz, in course order. "
                       "Dotted line: team class-work score. Untagged questions are left out until tagged.")
            st.plotly_chart(trend_chart(), width="stretch")
        else:
            st.info("No quiz question has a topic tag yet, so there is no topic trend. Tag questions in Topic mapping.")
    with right:
        st.subheader("Recap plan")
        order = A.weakest_topics(res, n=len(res.class_avg))
        tid = st.selectbox("Topic to recap (weakest first)", order, key="recap_topic",
                           format_func=lambda t: f"{TOPIC_BY_ID[t]['short']} · class {res.class_avg[t]}%")
        st.caption(f"A {sum(m for _, m in RECAP_BLOCKS)}-minute outline from the topic, its key ideas, its readings and the class "
                   "numbers only. The time blocks are fixed in config.RECAP_BLOCKS.")
        facts = A.recap_facts(res, tid)
        ai_block(f"recap_{tid}", A.recap_rule(facts), P.RECAP_SYSTEM, facts, button="Draft with AI", max_tokens=900)

    st.subheader(f"Students who may need support ({len(res.flagged)})")
    st.caption("Suggestions for your review, with the reasons shown. Nothing is sent to students automatically. "
               "Pre-read counts show only files opened on the LMS (not downloads or shared notes), so they never "
               "flag a student on their own.")
    cols = st.columns(3)
    for i, (_, s) in enumerate(res.flagged.iterrows()):
        with cols[i % 3].container(border=True):
            st.markdown(f"**{s['name']}** · {s['team']} · overall {s['overall']}%")
            st.markdown("\n".join(f"- {r}" for r in s["reasons"]) or "-")
            a, b = st.columns(2)
            done = a.checkbox("Reviewed", value=s["student_id"] in ss.reviewed, key=f"rev_{s['student_id']}")
            (ss.reviewed.add if done else ss.reviewed.discard)(s["student_id"])
            b.button("Open profile", key=f"open_{s['student_id']}", on_click=go_to, args=("Student view", s["student_id"]))

    st.subheader("Every student by topic")
    order = st.radio("Sort", ["Weakest overall first", "Name", "Team"], horizontal=True)
    df = students.copy()
    if order.startswith("Weakest"):
        df = df.sort_values("overall")
    elif order == "Name":
        df = df.sort_values("name")
    else:
        num = pd.to_numeric(df["team"].astype(str).str.extract(r"(\d+)")[0], errors="coerce").fillna(0)
        df = df.assign(t=num).sort_values(["t", "team", "overall"])
    ids = list(res.class_avg)
    z = res.mastery.loc[df.index, ids]
    labels = [f"{n} {'⚑' if f else ''}" for n, f in zip(df["name"], df["flag"])]
    fig = px.imshow(z.values, x=[TOPIC_BY_ID[t]["short"] for t in ids], y=labels, color_continuous_scale=HEAT,
                    zmin=30, zmax=90, text_auto=".0f", aspect="auto")
    fig.update_layout(height=22 * len(df) + 80, margin=dict(l=0, r=0, t=10, b=0), coloraxis_colorbar=dict(title="%"))
    fig.update_xaxes(side="top")
    st.plotly_chart(fig, width="stretch")
    st.caption("⚑ = flagged for review. Low scores are red.")

    c1, c2 = st.columns([2, 1])
    pick = c1.selectbox("Open a student's view", df.index, format_func=lambda s: students.at[s, "name"])
    c2.button("Open", on_click=go_to, args=("Student view", pick), width="stretch")
    out = res.mastery.join(students[["name", "team", "overall", "prereads", "late", "flag"]])
    out["reasons"] = students["reasons"].map("; ".join)
    d1, d2 = st.columns(2)
    d1.download_button("Download the class table (CSV)", out.to_csv().encode(), f"{C.code}_class_topic_mastery.csv",
                       "text/csv", width="stretch")
    d2.download_button("Download a one-page summary (PDF)", report.faculty_pdf(res, summary[0], summary[1], is_test),
                       f"{C.code}_faculty_summary.pdf", "application/pdf", width="stretch",
                       help="Key numbers, the summary shown above, topic mastery and the students flagged for review.")


# ---------------- Student view ----------------
def page_student():
    faculty = role == "Faculty"
    label = "Viewing as student" if faculty else "Signed in as (test login stub)"
    # No widget key: the index comes from ss.student, so the box always shows the student on the page, even after
    # the role, course or "Open profile" changes ss.student (a keyed box could show one name and render another).
    ids = list(students.index)
    sid = st.selectbox(label, ids, index=ids.index(ss.student),
                       format_func=lambda s: f"{students.at[s, 'name']} · {students.at[s, 'team']}" +
                                             (" (flagged)" if faculty and students.at[s, "flag"] else ""))
    ss.student = sid
    s = students.loc[sid]
    st.title(s["name"])
    if not faculty:
        st.caption("You see only your own progress. Your instructor sees the class view." + TEST_NOTE)
    st.info("Based on your quizzes and class work so far. It shows where to focus next, not how capable you are: "
            "one quiz is one data point.", icon="🧭")
    compare = st.toggle("Compare with the class", key="compare",
                        help="Off by default. Many students prefer to track their own progress rather than rank "
                             "against peers (Rets et al., 2021).")
    quizzes = [q for q in ("q1", "q2") if q in s and pd.notna(s[q])]
    k = st.columns(3 + len(quizzes))                          # one tile per quiz the student has a score for
    k[0].metric("Overall so far", f"{s['overall']}%",
                f"{s['overall'] - res.overall_avg} vs class" if compare else None, delta_color="normal")
    if "q1" in quizzes:
        k[1].metric("Quiz 1", f"{s['q1']}%")
    if quizzes == ["q1", "q2"]:
        k[2].metric("Quiz 2", f"{s['q2']}%", f"{s['q2'] - s['q1']} points")
    elif quizzes == ["q2"]:
        k[1].metric("Quiz 2", f"{s['q2']}%")
    k[-2].metric("Pre-reads opened", f"{s['prereads']} of {s['sessions']}")
    k[-1].metric("Late submissions", int(s["late"]))

    focus = A.focus_list(res, sid, rules=rules)
    left, right = st.columns([1.1, 1])
    with left:
        ai_block(f"stu_{sid}", A.student_summary_rule(res, sid, compare=compare, rules=rules), P.STUDENT_SYSTEM,
                 A.student_facts(res, sid, compare=compare, rules=rules))
        mine = {t: float(res.mastery.at[sid, t]) for t in res.class_avg if pd.notna(res.mastery.at[sid, t])}
        if compare:
            st.subheader("Your topics against the class")
            st.caption("Bars are you. The red line is the class average.")
            st.plotly_chart(topic_bars(mine, marker={t: res.class_avg[t] for t in mine}), width="stretch")
        else:
            st.subheader("Your topics")
            st.caption(f"Your score by topic. Red bars are on your focus list; the dotted line is the {rules['target']}% target.")
            st.plotly_chart(topic_bars(mine, highlight=[f["topic_id"] for f in focus],
                                       vline=(rules["target"], f"Target {rules['target']}%")), width="stretch")
        lost = A.lost_marks(res, sid)
        st.subheader("Where you lost marks")
        if lost.empty:
            st.caption("You got full marks on every quiz question so far.")
        else:
            st.caption(f"{len(lost)} quiz questions where you did not get full marks, with the topic each one tests. "
                       "From your own answers only.")
            with st.expander("Show the questions"):
                st.dataframe(lost, hide_index=True, width="stretch",
                             column_config={"Quiz": st.column_config.TextColumn(width="small"),
                                            "Marks": st.column_config.TextColumn(width="small")})
    with right:
        st.subheader(f"Focus before the {C.final_assessment}")
        st.caption(f"Topics under the {rules['target']}% target, biggest gap first. "
                   f"The {C.final_assessment} carries {RULES['end_term_weight']}% of the grade and covers every topic.")
        if not focus:
            st.success("You are at or above the target in every topic assessed so far.")
        for i, f in enumerate(focus, 1):
            t = TOPIC_BY_ID[f["topic_id"]]
            with st.container(border=True):
                st.markdown(f"**{i}. {t['name']}** · {t['sessions']}")
                st.caption(f"You {f['you']}%" + (f" · class {f['class']}%" if compare else "") + " · "
                           + (f"tested in {t['quiz']} and the {C.final_assessment}" if t.get("quiz") else "class work only so far"))
                st.markdown(readings_md(t))
        nxt = C.next_topic
        if nxt:
            with st.container(border=True):
                st.markdown(f"**Next: {nxt['name']}** · {nxt['sessions']}")
                st.markdown(readings_md(nxt))


# ---------------- Topic mapping ----------------
def suggest(questions: list[str]) -> list[dict]:
    if llm.available:
        try:
            out = llm.complete_json(P.MAPPING_SYSTEM, P.mapping_user(TOPICS, questions))
            by_i = {int(o.get("i", 0)): o for o in out if isinstance(o, dict)}
            rows = []
            for i, q in enumerate(questions, 1):
                o = by_i.get(i, {})
                if o.get("topic") in TOPIC_BY_ID:
                    rows.append({"topic": o["topic"], "confidence": o.get("confidence", "medium"),
                                 "why": str(o.get("why", ""))[:140], "source": "AI"})
                else:
                    rows.append({**keyword_tag(q), "source": "Rules"})
            return rows
        except (LLMError, ValueError, TypeError) as e:
            st.warning(f"AI tagging failed ({e}); using keyword rules instead.")
    return [{**keyword_tag(q), "source": "Rules"} for q in questions]


def keyword_tag(q: str) -> dict:
    low = q.lower()
    hits = {t: [k for k in ks if k in low] for t, ks in KEYWORDS.items()}
    best = max(hits, key=lambda t: len(hits[t]))
    n = len(hits[best])
    return {"topic": best if n else TOPICS[0]["id"], "confidence": "high" if n >= 2 else "medium" if n else "low",
            "why": ("Matched: " + ", ".join(hits[best][:3])) if n else "No clear keyword: needs a person"}


def save_tags():
    try:
        A.save_tags(C.tags_file, ss.tags, C)
        return True
    except OSError as e:
        st.warning(f"Tags apply for this session but could not be saved to {C.tags_file.name}: {e}")
        return False


def page_mapping():
    st.title("Topic mapping")
    st.write("Topic-level insight needs every quiz question tagged to a topic, and most question banks are not. "
             "The AI suggests a topic for each question; the faculty member confirms or changes it. "
             "Confirmed tags feed topic mastery straight away and are saved for next time.")
    st.caption("Using " + llm.label())
    src = st.radio("Questions to tag", [f"Untagged questions in the LMS data ({len(res.untagged)})", "Paste new questions"],
                   horizontal=True)
    texts, ids = [], []
    if src.startswith("Untagged"):
        qdf = res.untagged.reset_index(drop=True)
        if qdf.empty:
            st.success("Every quiz question has a topic tag.")
        else:
            st.dataframe(qdf, hide_index=True, width="stretch")
            ids, texts = qdf["question_id"].tolist(), qdf["question_text"].tolist()
    else:
        raw = st.text_area("One question per line", height=160,
                           value="An LLM judge prefers longer answers. What bias is this and how do you reduce it?\n"
                                 "Size the annual benefit of an AI assistant for Kaveri's dealer support team.")
        texts = [x.strip() for x in raw.splitlines() if x.strip()]
        ids = [f"NEW-{i+1:02d}" for i in range(len(texts))]

    if texts and st.button("Suggest topics" + (" with AI" if llm.available else ""), type="primary"):
        with st.spinner("Reading the questions…"):
            sug = suggest(texts)
        ss.map_rows = pd.DataFrame([{"question_id": i, "question": q, "topic": s["topic"], "confidence": s["confidence"],
                                     "why": s["why"], "source": s["source"], "confirm": False}
                                    for i, q, s in zip(ids, texts, sug)])

    if ss.map_rows is not None and not ss.map_rows.empty:
        st.subheader("Review and confirm")
        edited = st.data_editor(
            ss.map_rows, hide_index=True, width="stretch", key="map_editor",
            column_config={
                "topic": st.column_config.SelectboxColumn("Topic", options=[t["id"] for t in TOPICS], required=True,
                                                          help=" · ".join(f"{t['id']} {t['short']}" for t in TOPICS)),
                "confirm": st.column_config.CheckboxColumn("Confirm"),
                "question": st.column_config.TextColumn("Question", width="large"),
            },
            disabled=["question_id", "question", "confidence", "why", "source"])
        st.caption(" · ".join(f"{t['id']} = {t['short']}" for t in TOPICS))
        n = int(edited["confirm"].sum())
        c1, c2 = st.columns([1, 1])
        if c1.button(f"Apply {n} confirmed tag{'s' if n != 1 else ''}", disabled=n == 0):
            for _, r in edited[edited["confirm"]].iterrows():
                if not str(r["question_id"]).startswith("NEW-"):
                    ss.tags[r["question_id"]] = r["topic"]
            ss.map_rows = None
            if save_tags():
                st.toast(f"Tags applied and saved to data/tags/{C.tags_file.name}.")
            st.rerun()
        c2.download_button("Download tags (CSV)", edited[["question_id", "question", "topic", "confirm"]].to_csv(index=False).encode(),
                           "question_topic_tags.csv", "text/csv")

    if ss.tags:
        st.subheader(f"Confirmed tags ({len(ss.tags)})")
        st.dataframe(pd.DataFrame([{"question_id": q, "topic": f"{t} · {TOPIC_BY_ID[t]['short']}"}
                                   for q, t in sorted(ss.tags.items())]), hide_index=True, width="stretch")
        st.caption(f"Saved in data/tags/{C.tags_file.name} and loaded when the app starts. "
                   "In the full solution these are written back to the LMS question bank.")
        if st.button("Clear all confirmed tags"):
            ss.tags = {}
            save_tags()
            st.rerun()


# ---------------- Ask about the class ----------------
def page_ask():
    st.title("Ask about the class")
    st.write("Ask a question in plain words. The AI answers only from the computed numbers for this course, "
             "and every number in its answer is checked against them.")
    facts = A.cohort_facts(res)
    facts["flagged_students"] = [{"name": r["name"], "overall_pct": int(r["overall"]), "reasons": r["reasons"]}
                                 for _, r in res.flagged.iterrows()]
    facts["team_overall_pct"] = students.groupby("team")["overall"].mean().round().astype(int).to_dict()
    if not llm.available:
        st.info("Add an API key in the sidebar to ask questions. Everything else works without one.")
    for m in ss.chat:
        with st.chat_message(m["role"]):
            st.write(m["content"])
            if m.get("bad"):
                st.warning("Numbers not found in the data: " + ", ".join(m["bad"]))
    examples = ["Which topic should I recap first, and why?", "Which teams are struggling most?",
                "Why is Quiz 2 lower than Quiz 1?"]
    st.caption("Try: " + " · ".join(examples))
    q = st.chat_input("Ask about your class", disabled=not llm.available)
    if q:
        ss.chat.append({"role": "user", "content": q})
        history = "\n".join(f"{m['role']}: {m['content']}" for m in ss.chat[-6:])
        try:
            ans = llm.complete(P.QA_SYSTEM, P.facts_block(facts) + "\n\nConversation so far:\n" + history)
            ss.chat.append({"role": "assistant", "content": ans, "bad": A.check_numbers(ans, facts)})
        except LLMError as e:
            ss.chat.append({"role": "assistant", "content": f"Sorry, the AI could not answer: {e}"})
        st.rerun()
    if ss.chat and st.button("Clear conversation"):
        ss.chat = []
        st.rerun()


# ---------------- How it works ----------------
def page_how():
    st.title("How it works")
    c = st.columns(3)
    c[0].markdown("**1. Read authorised LMS data**\n\nQuiz answers by question, class-work scores, pre-read opens and "
                  "submission times, as exported from the Moodle gradebook and logs.")
    c[1].markdown("**2. Compute with rules people can check**\n\nTopic mastery, trends and support flags are plain "
                  "calculations in `analytics.py`. Every number traces back to the data.")
    c[2].markdown("**3. AI writes; people decide**\n\nThe AI turns computed numbers into plain language, drafts recap "
                  "plans and suggests question tags. An automatic check flags any number the AI wrote that is not in "
                  "the data. Faculty review flags and confirm tags. Nothing touches grades.")
    st.subheader("This course's assessments")
    st.dataframe(pd.DataFrame(ASSESSMENTS, columns=["Component", "When", "Weight (%)", "Status"]), hide_index=True)
    st.subheader("Rules behind the numbers")
    st.markdown(f"""
- **Topics** are the {len(TOPICS)} topics in the course outline, set in `courses/{C.code}.yaml`. Each course has its own file; pick the course at the top of the sidebar.
- **Mastery** = {int(RULES['quiz_weight']*100)}% from quiz questions tagged to the topic + {100-int(RULES['quiz_weight']*100)}% from the team's class-work score. Topics with no tagged quiz questions use class work only. A student who missed a quiz keeps their class-work score for its topics.
- **Weak topic**: under {rules['weak_below']}% and at least {RULES['weak_gap']} points under the class average, on topics with tagged quiz questions.
- **Support flag** when any of: {RULES['flag_many_weak']}+ weak topics with overall under {RULES['flag_many_weak_overall']}%; or two warning signs (several weak topics, under {rules['preread_low']} pre-reads opened, {RULES['late_warn']}+ late submissions, a {RULES['quiz_drop']}-point quiz drop) with overall under {RULES['flag_two_signs_overall']}%.
- **Focus list**: topics under the {rules['target']}% target, ranked by the gap to target plus half the gap to the class average.
- **Topic trend**: the class score on each topic's tagged questions, per quiz, in course order.
- **Recap plan**: a {sum(m for _, m in RECAP_BLOCKS)}-minute outline in fixed blocks ({", ".join(f"{p.split(':')[0].lower()} {m} min" for p, m in RECAP_BLOCKS)}), written from the topic, its key ideas and readings (from the course file) and class numbers only. The AI may add a worked example and a practice question, but no numbers that are not in the data.
- **Course setup** (faculty only): add or edit a course, generate test data for it and check the analysis. Pre-read thresholds scale with the sessions taught. Courses added in the hosted app are lost on restart unless the course file is downloaded and added to `courses/`.
- **Topic tags** confirmed in Topic mapping are saved to `data/tags/{C.code}.csv` and loaded at start.
- **Engagement** (pre-reads opened on the LMS) is context, not evidence of study: files can be downloaded once or notes shared. Low pre-reads count as one warning sign and never flag a student on their own (`engagement_alone_flags` in config).
- **Show the data**: every text, rule-based or AI, has a *Show the data behind this text* panel listing the facts it was written from.
- **Output check**: every number in an AI text, written as digits or as words ("fifty-eight percent"), must appear in the facts the AI was given. If one does not, the text is flagged and the rule-based text is used.
- **PDF summary**: the faculty dashboard downloads one A4 page with the key numbers, the summary shown on screen (an AI draft only if it passed the number check), topic mastery and the flagged students with reasons.
- **Where you lost marks** (student view): every quiz question where the student did not get full marks, with its topic. From the student's own answers only.
- **Student view** shows only the student's own numbers. Class comparison is a toggle, off by default. The *Role* switch is a stub for the LMS login: the student role sees only the student view and this page, with no flags.
""")
    st.subheader("Data the tool expects")
    schema = pd.DataFrame([(k, ", ".join(sorted(v))) for k, v in A.REQUIRED.items()], columns=["File", "Columns"])
    st.dataframe(schema, hide_index=True, width="stretch")
    st.markdown("""
**Moodle exports** can be uploaded as they come out of Moodle (choose *Upload Moodle exports*). Files are recognised by their columns:

- **Quiz Grades report** (Quiz → Results → Grades → download CSV), one per quiz. It carries the mark for each question (`Q. 1 /1.00` …). The quiz name is read from the file name. Unfinished attempts are dropped; with several attempts, the best is used.
- **Gradebook export** (Grades → Export → Plain text). Grade items whose name includes a topic id (`T3`) or a topic's short name (`Coworkers`) are read as class work out of 10. An optional `Group` column gives teams. Late submissions are not in this export.
- **activity_log.csv** in the format above (Moodle logs need the session calendar to decide "opened before class").
- Optional **question bank CSV** (`question_id`, `question_text`, `topic_id`) for question text and existing tags.

Every load runs a data check that lists missing files and columns, unknown ids and untagged questions.
""")
    st.subheader("Checking the AI")
    st.markdown("`evaluate.py` runs each AI text type on a small test set of facts several times and checks every output: "
                "no unsupported numbers, the right topic named, the student's first name, no class comparison when it is off, "
                "no student names in faculty summaries, and a reading named in recap plans. Results go to `eval/results.csv`.")
    if E.RESULTS.exists():
        try:
            summary = E.summarise(pd.read_csv(E.RESULTS))
            st.dataframe(summary, hide_index=True, width="stretch")
        except (pd.errors.ParserError, KeyError, ValueError) as e:
            st.caption(f"Could not read eval/results.csv: {e}")
    else:
        st.caption("No results yet. Run `python evaluate.py --provider Gemini --runs 5`.")
    st.subheader("Data protection and responsible AI")
    st.markdown("""
- Only data the programme office and IT authorise is used, and only what the pilot needs.
- Data is pseudonymised for development; students see only their own view, faculty only their own courses.
- No identifiable student data goes to an outside AI service without IT approval. The AI receives aggregated, computed facts, not raw records.
- Practices follow India's Digital Personal Data Protection Act, 2023 and SPJIMR's data policies.
""")


{"Faculty dashboard": page_faculty, "Student view": page_student, "Topic mapping": page_mapping,
 "Ask about the class": page_ask, "How it works": page_how}[ss.page]()
