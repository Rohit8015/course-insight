# CLAUDE.md: Course Insight prototype

## What this is

Course Insight is a working prototype for Group B7's live consulting project in the course
*AI-Powered Consulting & Problem Solving* (INF557-PPM-022), PGPM Batch 22, SPJIMR.

The problem: SPJIMR's Moodle LMS holds quiz answers, class-work scores and pre-read activity, but faculty and
students see only raw grades. The prototype adds an AI insight layer on top of LMS exports:

- **Faculty** get mastery by topic, quiz trends, pre-read engagement and explainable flags for students who may need support.
- **Students** get a personal progress summary and a ranked list of topics to focus on, linked to course readings.
- **Topic tagging**: AI suggests a topic for each quiz question and faculty confirm it. Untagged questions are the root cause of the problem.

The demo course is AIPCS itself (8 topics = the 8 session pairs in the course outline), modelled after Session 14 of 18.
Two more SPJIMR courses are set up from their outlines: INF501-PPM-022 (*Business Transformation in Digital Age*,
after Session 20 of 27) and INF533-PPM-022 (*AI and Analytics Foundation*, after Session 13 of 18; one quiz, named
"Quiz 1"; final component "final project and viva"). DEMO-BA101 is made up. Each course is one file in
`courses/<code>.yaml`; instructor names are deliberately left out of the public repo.

**Scope rule:** the project uses **generated test data only**. Never add code that downloads, scrapes or asks for
real student or LMS records, and never commit real data.

## Run it

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py                                     # http://localhost:8501
python -m pytest -q                                      # 40 tests, all must pass
python data_gen.py                                       # regenerate test data for every course (seeded, deterministic)
python evaluate.py --provider None                       # AI eval harness (rules baseline); --provider Gemini --runs 5 with a key
```

AI is optional. Without a key the app uses rule-based summaries and keyword tagging. To turn the AI on, set
`GEMINI_API_KEY` (default provider; the course uses the free Google stack) or `ANTHROPIC_API_KEY`, or paste a key
in the sidebar. Keys go in `.streamlit/secrets.toml` (gitignored), never in `secrets.toml.example` (tracked). Model
names live in `llm.DEFAULT_MODELS` and can be changed in the sidebar.

## Architecture

```
Moodle downloads -> moodle.py (adapter) ┐
LMS exports (5 CSVs) ─────────────────────┴-> analytics.validation_report (data check)
                     -> analytics.py (rules: mastery, trends, flags, focus list)
                     -> facts dict (aggregated numbers only)
                     -> llm.py + prompts.py (AI writes text from facts)
                     -> analytics.check_numbers (every number in AI text must exist in facts)
                     -> app.py (Streamlit views)
```

| File | Responsibility |
|---|---|
| `config.py` | `load_course(code) -> Course`, `list_courses()`; shared thresholds in `RULES` and recap time blocks in `RECAP_BLOCKS`. `COURSE`/`TOPICS`/`TOPIC_BY_ID` are shortcuts for the default course only. |
| `config.py` (setup) | `check_course_dict`, `save_course`, `delete_course` (built-ins in `BUILT_IN` are protected), `course_to_dict`, `auto_demo` (demo spec from topics), `preread_rules(sessions)` (scales pre-read thresholds; `RULES` assume 14 sessions). |
| `courses/<code>.yaml` | One course: topics (sessions, quiz, readings, keywords, key_ideas), assessments, `upcoming`, optional `rules:` overrides, `demo:` spec for test data. |
| `data_gen.py` | Seeded generator for test data, driven by each course's `demo:` block (some questions deliberately untagged). `to_moodle()` writes the same data as Moodle downloads next to it. Regenerating the default course must reproduce `data/sample/` exactly. |
| `analytics.py` | Pure functions, all course-aware (`compute(..., course=)` stores it on `Result.course`): `load_folder`, `validate`, `validation_report`, `load_tags`/`save_tags`, `apply_tags`, `compute -> Result` (incl. `topic_trend`, `classwork_avg`, `responses`), `lost_marks` (a student's questions below full marks), `focus_list`, `cohort_facts`, `student_facts(compare=)`, `recap_facts`, rule-based summaries and `recap_rule`, `check_numbers`. No Streamlit imports. |
| `moodle.py` | Moodle adapter: quiz Grades reports + gradebook export (+ activity_log.csv, optional question bank) -> five-file data. Files recognised by columns (`kind_of`). Pure. |
| `evaluate.py` | Eval harness: `build_cases`, `score`, `run` (paced, retries on rate limits), `summarise`; appends to `eval/results.csv`. |
| `report.py` | `faculty_pdf(res, summary_text, source, is_test) -> bytes`: one A4 page (fpdf2, Latin-1 core fonts via `clean`). |
| `llm.py` | `LLM` class over Gemini (`google-genai`) and Claude (`anthropic`); `complete`, `complete_json`, `parse_json`; raises `LLMError`. |
| `prompts.py` | System prompts. Every prompt hands the model facts and forbids new numbers. |
| `app.py` | Streamlit UI. Course selector; five pages selected by `st.session_state.page`; Faculty/Student role stub. Binds `TOPICS`, `TOPIC_BY_ID`, `RULES` etc. to the selected course at the top of each run. |
| `tests/test_app.py` | Logic tests plus an `AppTest` render of every page. |

**Data schema** (`analytics.REQUIRED`):

| File | Columns |
|---|---|
| students.csv | student_id, name, team |
| questions.csv | question_id, assessment, question_text, topic_id (blank = untagged), max_marks |
| quiz_responses.csv | student_id, question_id, marks |
| classwork.csv | student_id, topic_id, team_score_out_of_10, submitted_late |
| activity_log.csv | student_id, session, preread_opened_before_class |

**Mastery rule:** for a topic with tagged quiz questions, mastery = 75% quiz score on those questions + 25% team
class-work score. Topics without quiz questions use class work only. T8 (Sessions 15–16) is not yet assessed.

**Session state keys in app.py:** `course_code`, `course_loaded` (a change resets tags, rules, chat, student, loaded data),
`page`, `tags` (question_id -> topic_id, confirmed by faculty, loaded from and saved to `data/tags/<code>.csv`), `reviewed` (set of flagged student ids), `ai_text` (cached AI outputs keyed by block + hash of
facts), `chat`, `student`, `map_rows`, `loaded` (last data faculty loaded; reused by the student role), and widget
keys kept alive while hidden: `role`, `source`, `moodle_sample`, `compare`, `rule_target`, `rule_weak_below`,
`rule_preread_low`, and `next_course`/`flash` (set by Course setup before a rerun, applied before the course
selector is created). The Course setup page renders before data loads and ends with `st.stop()`; the Student role
cannot open it.

## Rules to keep (these are the design principles in the report)

1. **The AI never calculates.** All numbers come from `analytics.py`. The model receives only aggregated facts
   (`cohort_facts`, `student_facts`), never raw rows or CSVs.
2. **Every AI text goes through `check_numbers`** before it is shown, and any unsupported number is flagged on screen.
   It also reads numbers written as words (tens and teens always; one to nine only before percent/points/students).
3. **Every AI feature has a rule-based fallback.** The app must run fully with no API key and must not crash on API errors.
4. **People decide.** Flags are suggestions for faculty review; nothing is sent to students; nothing touches grades.
5. **Explainable.** Every flag shows its reasons; every text has a "Show the data behind this text" panel
   (`analytics.facts_table`); thresholds live in `config.RULES`, not scattered in code. Pre-read opens never flag a
   student on their own (`engagement_alone_flags: False`); faculty and student interviews called them a weak signal.
6. **Student view:** lead with personal progress and recommendations. Research (Rets et al., 2021) shows students
   dislike peer comparison, so class comparison should stay optional.
7. **No secrets in the repo.** Keys go in env vars or `.streamlit/secrets.toml`, which is gitignored.

## Working conventions

- Keep `analytics.py` pure and testable; put UI code only in `app.py`.
- Add or update a test in `tests/` for every logic change; `python -m pytest -q` must pass before you finish.
- After UI changes, run `streamlit run app.py` and check the affected page, or add an `AppTest` case.
- Use `width="stretch"` (not `use_container_width`) on Streamlit elements; the installed version warns on the old form.
- Keep user-facing text plain and specific. Say "test data", never present test numbers as real SPJIMR results.
- If you change a threshold or rule, update the "How it works" page and the README so they stay true.

## Backlog (in priority order)

Done: 1 persist topic tags, 2 optional class comparison (toggle, off by default), 3 Moodle export adapter (`moodle.py`
+ `validation_report`), 4 topic trend chart, 5 AI recap planner (key ideas from the course file), 6 evaluation harness
(`evaluate.py`, paced with rate-limit retries), 7 multi-course support (`courses/*.yaml` + selector), 8 role stub,
9 one-page PDF summary (`report.py`), Course setup page, `final_assessment` per course. Live Gemini eval
(`gemini-2.5-flash`, paced, 3 runs): AIPCS 38/39 (1 API error), INF501 39/39, INF533 39/39; no unsupported
numbers in any output. The comparison check ignores "the class notes/slides".

Open:

10. ~~Deploy~~ Done: https://course-insight-gamy2un5t6chajxrqwarc6.streamlit.app/ (redeploys on every push to `main`; Gemini key in the app's secrets).
11. **Moodle logs.** Turn the raw Moodle log export into `activity_log.csv` using a session calendar in config.
12. ~~Live AI eval on the other courses~~ Done (see above).
13. **Persist courses added in the hosted app** (e.g. commit via the GitHub API, or an external store).

## Definition of done

Tests pass, the app runs with no key and with a key, AI output is number-checked, the README and the "How it works"
page match the behaviour, and no real student data or secrets are in the repo.
