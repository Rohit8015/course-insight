# Course Insight: AI-enabled learning analytics on LMS data

A working prototype for Group B7's consulting project (AI-Powered Consulting & Problem Solving, PGPM Batch 22, SPJIMR).
It adds an AI insight layer on top of LMS exports. Faculty get topic-level views and explainable support flags.
Students get a personal progress summary and a ranked focus list. The demo course is AIPCS itself, run on
**generated test data for 60 made-up students**. No real student records are included.

## Run it (about 5 minutes)

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

The app opens at http://localhost:8501. It works fully without an API key, using rule-based summaries and keyword tagging.

### Turn on the AI

* **Gemini (default, free tier):** create a key at https://aistudio.google.com/apikey, then paste it in the sidebar,
  or set `GEMINI_API_KEY` as an environment variable, or put it in `.streamlit/secrets.toml` (see the example file).
* **Claude:** choose *Claude* in the sidebar and use an `ANTHROPIC_API_KEY`.
* Model names change over time. If a call fails with a model error, type the current model name in the sidebar.

## What it does

| View | What it shows | Where the AI comes in |
|---|---|---|
| Faculty dashboard | Quiz trend, topic mastery, pre-read engagement, students who may need support (with reasons), a heatmap of every student by topic, CSV export | Writes the cohort summary from computed numbers |
| Student view | Personal metrics, topics against the class, a ranked focus list with the course's readings | Writes an encouraging progress note |
| Topic mapping | Quiz questions with no topic tag (4 in the sample) | Suggests a topic for each; faculty confirm, and topic mastery updates at once |
| Ask about the class | Plain-language questions about the cohort | Answers only from the computed facts |
| How it works | Rules, data format, data protection | — |

**Guardrails built in**

* The AI never sees raw records and never calculates. It receives computed, aggregated facts and only writes.
* **Output check:** every number in an AI answer is matched against the facts. Any number not found is flagged on screen.
* Support flags are suggestions for faculty review. Nothing is sent to students, and nothing touches grades.
* Every AI feature falls back to rules if the AI is off or fails.

## Use real data

Choose **Upload LMS exports** in the sidebar and upload five CSV files. Anonymised IDs are fine.

| File | Columns |
|---|---|
| students.csv | student_id, name, team |
| questions.csv | question_id, assessment, question_text, topic_id (blank if untagged), max_marks |
| quiz_responses.csv | student_id, question_id, marks |
| classwork.csv | student_id, topic_id, team_score_out_of_10, submitted_late |
| activity_log.csv | student_id, session, preread_opened_before_class |

These map to the Moodle quiz responses report, gradebook export and logs. To pilot another course, edit topics,
readings and rules in `config.py`.

## Project layout

```
app.py          Streamlit interface (five views)
analytics.py    Mastery, flags, focus lists, facts for the AI, output number check
llm.py          Gemini / Claude / rules-only provider layer
prompts.py      Grounded prompts
config.py       Course topics, readings, assessments and rules
data_gen.py     Generates the sample data (python data_gen.py)
data/sample/    Sample CSVs
tests/          python -m pytest -q
```

## Share a link (optional)

Push the folder to a GitHub repo, then deploy free on Streamlit Community Cloud (https://share.streamlit.io).
Add `GEMINI_API_KEY` under the app's *Secrets*. Do not commit your key.
