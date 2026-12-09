# Course Insight: AI-enabled learning analytics on LMS data

A working prototype for Group B7's consulting project (AI-Powered Consulting & Problem Solving, PGPM Batch 22, SPJIMR).
It adds an AI insight layer on top of LMS exports. Faculty get topic-level views and explainable support flags.
Students get a personal progress summary and a ranked focus list. The main demo course is AIPCS itself, run on
**generated test data for 60 made-up students**. Two more SPJIMR courses are set up from their outlines
(INF501-PPM *Business Transformation in Digital Age*, INF533-PPM *AI and Analytics Foundation*), plus a made-up course
(DEMO-BA101). Every course runs on generated test data only. No real student records are included.

**Live app:** https://course-insight-gamy2un5t6chajxrqwarc6.streamlit.app/ (test data only; it may take a minute to wake up).

For the presentation: [demo script](docs/DEMO_SCRIPT.md) · [design note](docs/DESIGN_NOTE.md) · [screenshots](docs/screenshots/).

## Run it (about 5 minutes)

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

The app opens at http://localhost:8501. It works fully without an API key, using rule-based summaries and keyword tagging.

### Turn on the AI

* **Gemini (default, free tier):** create a key at https://aistudio.google.com/apikey, then paste it in the sidebar,
  or set `GEMINI_API_KEY` as an environment variable, or put it in `.streamlit/secrets.toml` (copy
  `secrets.toml.example`; the real file is gitignored, the example file is not, so never put a key in the example).
* **Claude:** choose *Claude* in the sidebar and use an `ANTHROPIC_API_KEY`.
* Model names change over time. If a call fails with a model error, type the current model name in the sidebar.

## What it does

| View | What it shows | Where the AI comes in |
|---|---|---|
| Faculty dashboard | Quiz trend, topic mastery, topic results through the course (by quiz), pre-read engagement, students who may need support (with reasons), a heatmap of every student by topic, CSV export, one-page PDF summary | Writes the cohort summary; drafts a 10-minute recap plan for the weakest topic |
| Student view | Personal metrics, your topics against a target, the quiz questions where you lost marks, a ranked focus list with the course's readings. Class comparison is a toggle, off by default | Writes an encouraging progress note |
| Topic mapping | Quiz questions with no topic tag (4 in the sample). Confirmed tags are saved to `data/tags/<course>.csv` | Suggests a topic for each; faculty confirm, and topic mastery updates at once |
| Ask about the class | Plain-language questions about the cohort | Answers only from the computed facts |
| Course setup (faculty only) | Add or edit a course (topics, readings, quizzes, assessments), generate test data for it, import/export/delete course files | — |
| How it works | Rules, data format, Moodle import, AI evaluation results, data protection | — |

A **Course** selector at the top of the sidebar switches between courses. A **Role** switch (a stub for the LMS login) shows the app as a student sees it: only the student
view and *How it works*, with no flags and no data or rule settings.

**Guardrails built in**

* The AI never sees raw records and never calculates. It receives computed, aggregated facts and only writes.
* **Output check:** every number in an AI answer, written as digits or as words ("fifty-eight percent"), is matched against the facts. Any number not found is flagged on screen.
* Support flags are suggestions for faculty review. Nothing is sent to students, and nothing touches grades.
* **Where you lost marks:** the student view lists each quiz question where the student dropped marks, with its topic.
* **Show the data:** every summary has a *Show the data behind this text* panel with the facts it was written from.
* Pre-read opens are context, not evidence: they count as one warning sign and never flag a student on their own
  (the LMS cannot see downloads or shared notes).
* Every AI feature falls back to rules if the AI is off or fails.
* AI text is cached per set of facts, so changing rules or tags never leaves an old AI summary on screen.

## Check the AI

`evaluate.py` is a small evaluation harness. It builds a test set of facts from the sample data (faculty summaries,
student notes with and without class comparison, recap plans), runs each through the model several times with the
app's own prompts, and checks every output: no unsupported numbers, the right topic named, the student's first name,
no class comparison when it is off, no student names in faculty summaries, a reading named in recap plans.

```bash
python evaluate.py --provider None              # rule-based baseline, no key needed
python evaluate.py --provider Gemini --runs 5   # key from .streamlit/secrets.toml or GEMINI_API_KEY
python evaluate.py --provider Gemini --course DEMO-BA101
```

Calls are paced (`--pause`, default 7 seconds) to stay under the Gemini free tier's limit of 10 calls a minute, and a
call that hits a rate limit is retried after the delay the API asks for (`--retries`, default 3). Results are appended
to `eval/results.csv`, and the summary appears on the *How it works* page.

## Use real data

Choose **Upload five CSV files** in the sidebar and upload five CSV files. Anonymised IDs are fine.

| File | Columns |
|---|---|
| students.csv | student_id, name, team |
| questions.csv | question_id, assessment, question_text, topic_id (blank if untagged), max_marks |
| quiz_responses.csv | student_id, question_id, marks |
| classwork.csv | student_id, topic_id, team_score_out_of_10, submitted_late |
| activity_log.csv | student_id, session, preread_opened_before_class |

Or choose **Upload Moodle exports** and upload the files as Moodle produces them, in any order (`moodle.py` recognises
them by their columns):

* each quiz's **Grades report** (Quiz > Results > Grades, CSV). This report has the mark for each question; the
  Responses report has answer text only. Unfinished attempts are dropped and the best attempt is kept.
* the **gradebook export** (Grades > Export > Plain text). Grade items whose names include a topic id (`T3`) or a topic's
  short name are read as class work out of 10; a `Group` column gives teams. Late submissions are not in this export.
* `activity_log.csv` in the format above, and optionally a question bank CSV (`question_id`, `question_text`, `topic_id`).

Moodle reports carry no topic tags, so every question arrives untagged; tag them in Topic mapping. Every load runs a
data check that lists missing files and columns, unknown ids and untagged questions. To try it without real files,
tick *Use the sample Moodle-format test files* (`data/sample_moodle/`).

## Add a course

Each course is one YAML file in `courses/` (see `courses/INF557-PPM-022.yaml` for the annotated format): name and
programme, topics with sessions, quiz, readings, tagging keywords and key ideas, the assessment plan, optional rule
overrides, and a `demo` block for generated test data. Drop in a new file and it appears in the course selector.
`python data_gen.py` writes test data for every course that has a `demo` block. `final_assessment` names the last
graded component (default "end-term"; INF533 uses "final project and viva"). Topics with no listed readings point
students and recap plans to the class notes from those sessions.

Faculty can also do this in the app: **Course setup** has a form for the course details, a topic table and an
assessment table, and a *Generate test data* option so the analysis can be checked at once. Pre-read thresholds scale
with the number of sessions taught. Courses can be downloaded or uploaded as YAML and deleted (built-in courses
cannot). On Streamlit Community Cloud the file system resets on restart, so download the YAML and commit it to
`courses/` to keep a course. Students can switch courses but cannot create or edit them. Shared rules and the recap time blocks
stay in `config.py`.

## Project layout

```
app.py              Streamlit interface (five views, faculty/student role stub)
analytics.py        Mastery, trends, flags, focus lists, recap facts, data check, tags file, output number check
moodle.py           Moodle export adapter (quiz Grades reports, gradebook) to the five-file schema
evaluate.py         Evaluation harness for the AI text; writes eval/results.csv
llm.py              Gemini / Claude / rules-only provider layer
prompts.py          Grounded prompts
config.py           Course loader (courses/*.yaml), shared rules and recap time blocks
courses/            One YAML file per course (topics, readings, assessments, test-data spec)
report.py           One-page faculty summary as PDF (fpdf2)
data_gen.py         Generates test data and its Moodle-format copy for each course (python data_gen.py)
data/sample/        Sample CSVs (test data)
data/sample_moodle/ The same test data shaped like Moodle downloads
data/<code>/        Test data for the other courses (sample/ and sample_moodle/)
data/tags/          Topic tags confirmed in Topic mapping, one CSV per course (created on first save)
tests/              python -m pytest -q
docs/               Demo script, one-page design note, screenshots of every page
```

## Share a link (optional)

Push the folder to a GitHub repo, then deploy free on Streamlit Community Cloud (https://share.streamlit.io).
Add `GEMINI_API_KEY` under the app's *Secrets*. Do not commit your key.
