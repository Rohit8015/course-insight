"""Course Insight: AI-enabled learning analytics on LMS data.

Run:  streamlit run app.py
"""
from __future__ import annotations
import io
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import analytics as A
import prompts as P
from config import ASSESSMENTS, COURSE, RULES, TOPIC_BY_ID, TOPICS
from llm import DEFAULT_MODELS, LLM, LLMError, key_from_env

st.set_page_config(page_title="Course Insight", page_icon="📊", layout="wide")
ACC, INK = "#ff4a1c", "#141110"
HEAT = [[0, ACC], [0.45, "#ffb199"], [0.7, "#fbe9e3"], [1, "#ffffff"]]
SAMPLE = Path(__file__).parent / "data" / "sample"
PAGES = ["Faculty dashboard", "Student view", "Topic mapping", "Ask about the class", "How it works"]

ss = st.session_state
ss.setdefault("page", PAGES[0])
ss.setdefault("tags", {})
ss.setdefault("reviewed", set())
ss.setdefault("ai_text", {})
ss.setdefault("chat", [])
ss.setdefault("student", None)
ss.setdefault("map_rows", None)


# ---------------- Sidebar: navigation, data, AI, rules ----------------
with st.sidebar:
    st.markdown("### Course Insight")
    st.caption(f"{COURSE['name']} · {COURSE['programme']} · {COURSE['as_of']}")
    st.radio("View", PAGES, key="page", label_visibility="collapsed")
    st.divider()

    st.markdown("**Data**")
    source = st.radio("Data source", ["Sample data", "Upload LMS exports"], label_visibility="collapsed")
    uploads = None
    if source == "Upload LMS exports":
        uploads = st.file_uploader("Upload the five CSV files", type="csv", accept_multiple_files=True,
                                   help="students.csv, questions.csv, quiz_responses.csv, classwork.csv, activity_log.csv")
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
    st.divider()

    with st.expander("Rules"):
        target = st.slider("Focus-list target (%)", 50, 90, RULES["target"], 5)
        weak_below = st.slider("Weak topic: below (%)", 30, 70, RULES["weak_below"], 5)
        preread_very_low = st.slider("Flag if pre-reads opened fewer than", 2, 12, RULES["preread_very_low"])
    rules = {"target": target, "weak_below": weak_below, "preread_very_low": preread_very_low}


# ---------------- Data ----------------
@st.cache_data(show_spinner=False)
def load_sample():
    if not (SAMPLE / "students.csv").exists():
        import data_gen
        data_gen.generate(SAMPLE)
    return A.load_folder(SAMPLE)


def load_uploads(files):
    data = {}
    for f in files:
        name = Path(f.name).stem.lower()
        if name in A.REQUIRED:
            data[name] = pd.read_csv(f, dtype={"topic_id": str})
    return A.validate(data)


try:
    if source == "Upload LMS exports":
        if not uploads:
            st.info("Upload the five LMS export files in the sidebar, or switch back to sample data. "
                    "The column layout is described under **How it works**.")
            st.stop()
        data = load_uploads(uploads)
    else:
        data = load_sample()
    res = A.compute(data, ss.tags, rules)
except A.DataError as e:
    st.error(f"The data could not be read: {e}")
    st.stop()

N = len(res.students)
students = res.students.set_index("student_id")
if ss.student not in students.index:
    ss.student = res.flagged["student_id"].iloc[0] if len(res.flagged) else students.index[0]


# ---------------- Helpers ----------------
def go_to(page, student=None):
    ss.page = page
    if student:
        ss.student = student


def ai_block(key: str, rule_text: str, system: str, facts: dict, button: str = "Write with AI"):
    """Show a rule-based summary, an AI rewrite on request, and a check of the AI's numbers."""
    box = st.container(border=True)
    text = ss.ai_text.get(key)
    if text:
        box.caption(f"AI summary · {llm.label()} · written only from the computed numbers. Check it before you act on it.")
        box.write(text)
        bad = A.check_numbers(text, facts)
        if bad:
            box.warning("Numbers not found in the data: " + ", ".join(bad) + ". Do not rely on this summary; use the rule-based one.")
        else:
            box.success("Output check passed: every number in this summary appears in the data.", icon="✅")
    else:
        box.caption("Auto summary · written by rules from the computed numbers")
        box.write(rule_text)
    c1, c2 = box.columns([1, 1])
    if c1.button(button, key=f"btn_{key}", disabled=not llm.available, type="primary",
                 help=None if llm.available else "Add an API key in the sidebar to use AI"):
        with st.spinner("Writing from the numbers…"):
            try:
                ss.ai_text[key] = llm.complete(system, P.facts_block(facts))
            except LLMError as e:
                st.error(f"{e}. Showing the rule-based summary.")
        st.rerun()
    if text and c2.button("Show rule-based version", key=f"rule_{key}"):
        ss.ai_text.pop(key, None)
        st.rerun()


def topic_bars(values: dict, marker: dict | None = None, marker_name="Class average", height=360):
    ids = list(values)
    names = [f"{TOPIC_BY_ID[t]['short']} ({TOPIC_BY_ID[t]['sessions'].replace('Sessions ', 'S')})" for t in ids]
    w = A.weakest_topics(res) if marker is None else []
    colors = [ACC if t in w else INK for t in ids]
    fig = go.Figure(go.Bar(x=[values[t] for t in ids], y=names, orientation="h", marker_color=colors,
                           text=[f"{values[t]:.0f}%" for t in ids], textposition="outside", name="Score",
                           hovertemplate="%{y}: %{x:.0f}%<extra></extra>"))
    if marker:
        fig.add_trace(go.Scatter(x=[marker[t] for t in ids], y=names, mode="markers", name=marker_name,
                                 marker=dict(symbol="line-ns", size=22, line=dict(width=3, color=ACC)),
                                 hovertemplate="Class: %{x:.0f}%<extra></extra>"))
    else:
        fig.add_vline(x=50, line_dash="dot", line_color=ACC, annotation_text="50%", annotation_position="top")
    fig.update_layout(height=height, margin=dict(l=0, r=30, t=20, b=0), xaxis=dict(range=[0, 108], ticksuffix="%"),
                      yaxis=dict(autorange="reversed"), showlegend=bool(marker),
                      legend=dict(orientation="h", y=-0.15), plot_bgcolor="rgba(0,0,0,0)")
    return fig


# ---------------- Faculty dashboard ----------------
def page_faculty():
    st.title("Faculty dashboard")
    st.caption(f"{COURSE['name']} · {N} students · {COURSE['as_of']}" +
               (" · generated test data: made-up students, no real records" if source == "Sample data" else ""))
    if len(res.untagged):
        c = st.container(border=True)
        c.markdown(f"**{len(res.untagged)} quiz questions have no topic tag**, so they are left out of topic mastery.")
        c.button("Tag them in Topic mapping", on_click=go_to, args=("Topic mapping",))

    w1 = A.weakest_topics(res)[0]
    qa = list(res.quiz_avg.items())
    k = st.columns(4)
    k[0].metric(f"{qa[0][0]} average", f"{qa[0][1]}%")
    if len(qa) > 1:
        k[1].metric(f"{qa[1][0]} average", f"{qa[1][1]}%", f"{qa[1][1] - qa[0][1]} points", delta_color="normal")
    k[2].metric("Weakest topic", TOPIC_BY_ID[w1]["short"], f"{res.class_avg[w1]}% · {res.below_50[w1]} below 50%",
                delta_color="off", delta_arrow="off")
    k[3].metric("May need support", f"{len(res.flagged)} of {N}", "for your review", delta_color="off", delta_arrow="off")

    left, right = st.columns([1.1, 1])
    with left:
        st.subheader("Topic mastery across the class")
        st.caption("Class average by topic. Red bars are the two weakest quiz topics.")
        st.plotly_chart(topic_bars(res.class_avg), width="stretch")
        st.caption(" · ".join(f"{TOPIC_BY_ID[t]['short']}: {res.evidence[t]}" for t in res.class_avg))
    with right:
        st.subheader("Summary")
        ai_block("faculty", A.faculty_summary_rule(res), P.FACULTY_SYSTEM, A.cohort_facts(res))
        st.subheader("Pre-reads opened before class")
        df = pd.DataFrame({"Session": range(1, len(res.preread_rate) + 1), "Opened (%)": res.preread_rate})
        fig = px.line(df, x="Session", y="Opened (%)", markers=True)
        fig.update_traces(line_color=ACC)
        fig.update_layout(height=230, margin=dict(l=0, r=10, t=10, b=0), yaxis=dict(range=[0, 100], ticksuffix="%"),
                          plot_bgcolor="rgba(0,0,0,0)")
        st.plotly_chart(fig, width="stretch")

    st.subheader(f"Students who may need support ({len(res.flagged)})")
    st.caption("Suggestions for your review, with the reasons shown. Nothing is sent to students automatically.")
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
    df = (df.sort_values("overall") if order.startswith("Weakest") else df.sort_values("name") if order == "Name"
          else df.assign(t=df["team"].str.extract(r"(\d+)").astype(int)).sort_values(["t", "overall"]))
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
    st.download_button("Download the class table (CSV)", out.to_csv().encode(), "class_topic_mastery.csv", "text/csv")


# ---------------- Student view ----------------
def page_student():
    sid = st.selectbox("Viewing as student", students.index, key="student",
                       format_func=lambda s: f"{students.at[s, 'name']} · {students.at[s, 'team']}" +
                                             (" (flagged)" if students.at[s, "flag"] else ""))
    s = students.loc[sid]
    st.title(s["name"])
    k = st.columns(5)
    k[0].metric("Overall so far", f"{s['overall']}%", f"{s['overall'] - res.overall_avg} vs class", delta_color="normal")
    if "q1" in s and "q2" in s:
        k[1].metric("Quiz 1", f"{s['q1']}%")
        k[2].metric("Quiz 2", f"{s['q2']}%", f"{s['q2'] - s['q1']} points")
    k[3].metric("Pre-reads opened", f"{s['prereads']} of {s['sessions']}")
    k[4].metric("Late submissions", int(s["late"]))

    left, right = st.columns([1.1, 1])
    with left:
        ai_block(f"stu_{sid}", A.student_summary_rule(res, sid), P.STUDENT_SYSTEM, A.student_facts(res, sid))
        st.subheader("Your topics against the class")
        st.caption("Bars are you. The red line is the class average.")
        mine = {t: float(res.mastery.at[sid, t]) for t in res.class_avg}
        st.plotly_chart(topic_bars(mine, marker=res.class_avg), width="stretch")
    with right:
        st.subheader("Focus before the end-term")
        st.caption(f"Ranked by how far each topic sits below a {rules['target']}% target and below the class. "
                   f"The end-term carries {RULES['end_term_weight']}% of the grade and covers every topic.")
        for i, f in enumerate(A.focus_list(res, sid, rules=rules), 1):
            t = TOPIC_BY_ID[f["topic_id"]]
            with st.container(border=True):
                st.markdown(f"**{i}. {t['name']}** · {t['sessions']}")
                st.caption(f"You {f['you']}% · class {f['class']}% · "
                           + (f"tested in {t['quiz']} and the end-term" if t.get("quiz") else "class work only so far"))
                st.markdown("\n".join(f"- [{n}]({u})" for n, u in t["readings"]))
        nxt = TOPIC_BY_ID["T8"]
        with st.container(border=True):
            st.markdown(f"**Next: {nxt['name']}** · {nxt['sessions']}")
            st.markdown("\n".join(f"- [{n}]({u})" for n, u in nxt["readings"]))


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


KEYWORDS = {"T1": ["issue tree", "mece", "key question", "framing", "hypothesis", "pyramid", "minto", "governing thought", "stakeholder", "seven-step"],
            "T2": ["ground", "research tool", "deep research", "jagged", "delegat", "checkpoint"],
            "T3": ["gem", "coworker", "assistant", "knowledge file", "artefact", "artifact"],
            "T4": ["survey", "form", "apps script", "opal", "vibe", "host", "pitch"],
            "T5": ["validat", "judge", "rubric", "test set", "evaluat", "rater", "bias"],
            "T6": ["guardrail", "data protection", "law", "owasp", "prompt", "copyright", "disclos", "untrusted"],
            "T7": ["pricing", "hours", "economics", "use case", "forecast", "operating model"],
            "T8": ["business case", "adoption", "change", "roi", "benefit", "handover"]}


def keyword_tag(q: str) -> dict:
    low = q.lower()
    hits = {t: [k for k in ks if k in low] for t, ks in KEYWORDS.items()}
    best = max(hits, key=lambda t: len(hits[t]))
    n = len(hits[best])
    return {"topic": best if n else "T1", "confidence": "high" if n >= 2 else "medium" if n else "low",
            "why": ("Matched: " + ", ".join(hits[best][:3])) if n else "No clear keyword: needs a person"}


def page_mapping():
    st.title("Topic mapping")
    st.write("Topic-level insight needs every quiz question tagged to a topic, and most question banks are not. "
             "The AI suggests a topic for each question; the faculty member confirms or changes it. "
             "Confirmed tags feed topic mastery straight away.")
    st.caption("Using " + llm.label())
    src = st.radio("Questions to tag", [f"Untagged questions in the LMS data ({len(res.untagged)})", "Paste new questions"],
                   horizontal=True)
    if src.startswith("Untagged"):
        qdf = res.untagged.reset_index(drop=True)
        if qdf.empty:
            st.success("Every quiz question has a topic tag.")
            return
        st.dataframe(qdf, hide_index=True, width="stretch")
        ids, texts = qdf["question_id"].tolist(), qdf["question_text"].tolist()
    else:
        raw = st.text_area("One question per line", height=160,
                           value="An LLM judge prefers longer answers. What bias is this and how do you reduce it?\n"
                                 "Size the annual benefit of an AI assistant for Kaveri's dealer support team.")
        texts = [x.strip() for x in raw.splitlines() if x.strip()]
        ids = [f"NEW-{i+1:02d}" for i in range(len(texts))]

    if st.button("Suggest topics" + (" with AI" if llm.available else ""), type="primary", disabled=not texts):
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
            st.success("Tags applied. Topic mastery now includes these questions.")
            st.rerun()
        c2.download_button("Download tags (CSV)", edited[["question_id", "question", "topic", "confirm"]].to_csv(index=False).encode(),
                           "question_topic_tags.csv", "text/csv")
    if ss.tags:
        st.info("Tags applied this session: " + ", ".join(f"{q} → {t}" for q, t in ss.tags.items()) +
                ". In the full solution these are written back to the LMS question bank.")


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
    c[2].markdown("**3. AI writes; people decide**\n\nThe AI turns computed numbers into plain language and suggests "
                  "question tags. An automatic check flags any number the AI wrote that is not in the data. "
                  "Faculty review flags and confirm tags. Nothing touches grades.")
    st.subheader("This course's assessments")
    st.dataframe(pd.DataFrame(ASSESSMENTS, columns=["Component", "When", "Weight (%)", "Status"]), hide_index=True)
    st.subheader("Rules behind the numbers")
    st.markdown(f"""
- **Topics** are the eight session pairs in the course outline.
- **Mastery** = {int(RULES['quiz_weight']*100)}% from quiz questions tagged to the topic + {100-int(RULES['quiz_weight']*100)}% from the team's class-work score. Topics with no quiz yet use class work only.
- **Weak topic**: under {rules['weak_below']}% and at least {RULES['weak_gap']} points under the class average.
- **Support flag** when any of: {RULES['flag_many_weak']}+ weak topics with overall under {RULES['flag_many_weak_overall']}%; fewer than {rules['preread_very_low']} pre-reads opened; or two warning signs (several weak topics, under {RULES['preread_low']} pre-reads, {RULES['late_warn']}+ late submissions, a {RULES['quiz_drop']}-point quiz drop) with overall under {RULES['flag_two_signs_overall']}%.
- **Focus list**: topics under the {rules['target']}% target, ranked by the gap to target plus half the gap to the class average.
""")
    st.subheader("Data the tool expects")
    schema = pd.DataFrame([(k, ", ".join(sorted(v))) for k, v in A.REQUIRED.items()], columns=["File", "Columns"])
    st.dataframe(schema, hide_index=True, width="stretch")
    st.subheader("Data protection and responsible AI")
    st.markdown("""
- Only data the programme office and IT authorise is used, and only what the pilot needs.
- Data is pseudonymised for development; students see only their own view, faculty only their own courses.
- No identifiable student data goes to an outside AI service without IT approval. The AI receives aggregated, computed facts, not raw records.
- Practices follow India's Digital Personal Data Protection Act, 2023 and SPJIMR's data policies.
""")


{"Faculty dashboard": page_faculty, "Student view": page_student, "Topic mapping": page_mapping,
 "Ask about the class": page_ask, "How it works": page_how}[ss.page]()
