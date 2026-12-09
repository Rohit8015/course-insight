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

**Scope rule:** the project uses **generated test data only**. Never add code that downloads, scrapes or asks for
real student or LMS records, and never commit real data.

## Run it

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py                                     # http://localhost:8501
python -m pytest -q                                      # 6 tests, all must pass
python data_gen.py                                       # regenerate data/sample/*.csv (seeded, deterministic)
```

AI is optional. Without a key the app uses rule-based summaries and keyword tagging. To turn the AI on, set
`GEMINI_API_KEY` (default provider; the course uses the free Google stack) or `ANTHROPIC_API_KEY`, or paste a key
in the sidebar. Model names live in `llm.DEFAULT_MODELS` and can be changed in the sidebar.

## Architecture

```
LMS exports (5 CSVs) -> analytics.py (rules: mastery, trends, flags, focus list)
                     -> facts dict (aggregated numbers only)
                     -> llm.py + prompts.py (AI writes text from facts)
                     -> analytics.check_numbers (every number in AI text must exist in facts)
                     -> app.py (Streamlit views)
```

| File | Responsibility |
|---|---|
| `config.py` | Course data: topics, readings, assessment plan, and all thresholds in `RULES`. Edit this to pilot another course. |
| `data_gen.py` | Seeded generator for test data shaped like Moodle exports. 4 questions are deliberately left untagged (`UNTAGGED`). |
| `analytics.py` | Pure functions: `load_folder`, `validate`, `apply_tags`, `compute -> Result`, `focus_list`, `cohort_facts`, `student_facts`, rule-based summaries, `check_numbers`. No Streamlit imports. |
| `llm.py` | `LLM` class over Gemini (`google-genai`) and Claude (`anthropic`); `complete`, `complete_json`, `parse_json`; raises `LLMError`. |
| `prompts.py` | System prompts. Every prompt hands the model facts and forbids new numbers. |
| `app.py` | Streamlit UI. Five pages selected by `st.session_state.page`. |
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

**Session state keys in app.py:** `page`, `tags` (question_id -> topic_id, confirmed by faculty), `reviewed` (set of
flagged student ids), `ai_text` (cached AI outputs by key), `chat`, `student`, `map_rows`.

## Rules to keep (these are the design principles in the report)

1. **The AI never calculates.** All numbers come from `analytics.py`. The model receives only aggregated facts
   (`cohort_facts`, `student_facts`), never raw rows or CSVs.
2. **Every AI text goes through `check_numbers`** before it is shown, and any unsupported number is flagged on screen.
3. **Every AI feature has a rule-based fallback.** The app must run fully with no API key and must not crash on API errors.
4. **People decide.** Flags are suggestions for faculty review; nothing is sent to students; nothing touches grades.
5. **Explainable.** Every flag shows its reasons; thresholds live in `config.RULES`, not scattered in code.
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

1. **Persist topic tags.** Write confirmed tags to `data/tags.csv` and load them at start, so tagging survives a restart.
2. **Optional class comparison** in the student view (toggle, off by default), per rule 6.
3. **Moodle export adapter.** Map Moodle's quiz "Responses" report and gradebook export to the five-file schema, with a validation report that lists missing columns.
4. **Topic trend chart.** Mastery by topic across Quiz 1 and Quiz 2 in the faculty view.
5. **AI recap planner.** For the weakest topic, the AI drafts a 10-minute recap outline from the topic name, readings and class numbers only, with a number check.
6. **Evaluation harness** (ties to course Sessions 9–10). A small test set of facts plus expected properties; run the AI summaries N times and report the share with zero unsupported numbers and correct topic named. Save results to `eval/results.csv`.
7. **Multi-course support.** Move course config to `courses/<code>.yaml` and add a course selector.
8. **Role stub.** A simple faculty/student switch so the student view shows only that student's own data.
9. **Exports.** Download a one-page faculty summary as PDF.
10. **Deploy** to Streamlit Community Cloud (repo on GitHub; key in app secrets).

## Definition of done

Tests pass, the app runs with no key and with a key, AI output is number-checked, the README and the "How it works"
page match the behaviour, and no real student data or secrets are in the repo.
