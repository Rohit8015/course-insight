# Course Insight: demo script (8 minutes)

For Group B7's presentation in AI-Powered Consulting & Problem Solving. Every number on screen is **generated test
data** (made-up students, no real records). Say so once at the start and once if anyone asks about a student.

Screenshots of every step are in [`docs/screenshots/`](screenshots/). If the live app or the internet fails, present
from them in the same order.

## Before you start (5 minutes before)

1. Open the deployed app (https://course-insight-gamy2un5t6chajxrqwarc6.streamlit.app/) and wait for it to wake up (Streamlit Community Cloud sleeps after a few idle days; the first
   load can take a minute).
2. Check the sidebar says **AI on: Gemini · gemini-2.5-flash**. If it says *Rules only (no AI)*, the key is missing
   from the app's secrets. The demo still works; skip the "Write with AI" clicks and say the app falls back to rules.
3. Course: **INF557-PPM-022**, Role: **Faculty**, Data: **Sample data**, page: **Faculty dashboard**.
4. Click **Write with AI** on the summary once, so the first AI call (the slowest) is not on stage.

## 1. The problem (30 seconds, no clicks)

> "Moodle already holds quiz answers, class-work scores and pre-read activity. Faculty see raw grades, students see a
> number. Nobody sees which *topics* the class is weak in, because most quiz questions are not tagged to a topic.
> Course Insight adds an insight layer on top of the LMS exports. We built it on our own course, AIPCS, after
> Session 14 of 18, with test data for 60 made-up students."

## 2. Faculty dashboard (2 minutes) — screenshots 01 to 03

- **Top tiles** (01): Quiz 1 at 70%, Quiz 2 at 62%, down 8 points. Weakest topic is **Validation** at 55%, with 31 of
  60 below 50%. 7 students may need support.
- **The banner:** "4 quiz questions have no topic tag." This is the root cause we found. Untagged questions are left
  out of topic mastery until someone tags them. (We fix this in step 4.)
- **Summary:** point to the **Write with AI** text and the green line *"Output check passed: every number in this
  text appears in the data."*
  > "The AI never calculates. It only rewrites numbers our rules computed, and every number it writes is checked.
  > If it makes one up, we show the rule-based text instead."
- **Students who may need support** (02): each card gives its reasons, e.g. Tara P.: well below the class in 5 topics,
  opened 7 of 14 pre-reads. The **Reviewed** box is for the faculty member.
- Open **Show the data behind this text** under the summary: the table of facts the text was written from.
  > "Our faculty interviewee asked: *how have you arrived at that number? Show me the data.* This is the answer."
- Pre-reads alone never flag a student.
  > "Faculty told us a student who hasn't opened a file on the LMS may still have studied it, so engagement is
  > context, not evidence."
  > "These are suggestions for review. Nothing is sent to students, and nothing touches grades."
- **Recap plan** (03): a 10-minute outline for the weakest topic, in fixed time blocks, written from the topic, its
  key ideas, its readings and class numbers only.

## 3. Student view (1.5 minutes) — screenshots 04 and 11

- Click **Open profile** on Tara P., or pick Student view.
- Personal numbers first: overall 44%, Quiz 1 47%, Quiz 2 33%. The note above them says this shows where to focus
  next, not how capable the student is ("one bad quiz shouldn't define a student", from our faculty interview).
- **Where you lost marks**: open the list of quiz questions the student dropped marks on, with each one's topic.
  > "A student we interviewed asked: *where were those two marks cut, and which questions were they on?*"
- **Focus before the end-term**: topics under the 70% target, biggest gap first, each with the course readings.
- Point to the **Compare with the class** toggle, which is **off by default**.
  > "Research (Rets et al., 2021) shows students dislike being ranked against peers, so comparison is opt-in."
- Switch **Role** to **Student** (11): the student sees only their own view and *How it works*. No flags, no other
  students. The "Signed in as" box is a stub for the Moodle login.
- Switch Role back to **Faculty**.

## 4. Topic mapping (1 minute) — screenshot 05

- Open **Topic mapping**: the 4 untagged Quiz 2 questions.
- Click **Suggest topics with AI**. The AI proposes a topic per question; the faculty member confirms or changes it.
- Confirm, go back to the dashboard: the banner is gone and topic mastery now counts those questions.
  > "People decide. The AI suggests, the faculty member confirms, and the tags are saved for next time."

## 5. Ask about the class (45 seconds) — screenshot 06

- Ask: *"Which topic should I recap first, and why?"*
- The answer uses only the computed facts, and gets the same number check.

## 6. Any course, not just ours (1.5 minutes) — screenshots 07, 09, 10, 12

- Course selector: switch to **INF533-PPM-022 · AI and Analytics Foundation** (09). Different course, different
  topics, one quiz so far, 5 of 50 flagged, weakest topic Prediction. Its student view (12) names the final
  component, the *final project and viva*, instead of an end-term.
- Switch to **INF501-PPM-022 · Business Transformation in Digital Age** (10): 27 sessions, two quizzes, 11 of 60
  flagged.
- Open **Course setup** (07):
  > "A faculty member adds a course from its outline: topics, sessions, readings, quizzes and weights. Tick *Generate
  > test data* and the whole analysis runs at once. Moodle exports can be uploaded in the sidebar."

## 7. Close (30 seconds) — screenshot 08

- Open **How it works**: every rule and threshold is written out, plus the AI evaluation result.
  > "On our evaluation set the Gemini drafts passed 39 of 39 checks: no unsupported numbers, the right topic named,
  > no student names, no peer comparison. Next steps are a pilot on one real course with the Moodle export, and
  > faculty feedback on the flags."
- Switch back to **INF557-PPM-022** before Q&A.

## Likely questions

| Question | Short answer |
|---|---|
| Is this real student data? | No. Every student and score is generated. The app never downloads or stores real LMS records. |
| What if the AI gets a number wrong? | Every AI text is checked; any number not in the computed facts is flagged and the rule-based text is used instead (the PDF uses that too). |
| What does the AI see? | Only aggregated facts (averages, counts, topic names). Never raw rows, never the CSVs. |
| Why not let the AI flag students? | Flags must be explainable and consistent. Rules with thresholds in one config file do that; the AI only writes text. |
| How would it connect to Moodle? | Upload the quiz *Grades* report and the gradebook export; an adapter maps them to the five files and lists anything missing. |
| What does it cost? | Gemini 2.5 Flash on the free tier covered our whole evaluation. Without a key everything still works on rules. |
| Who sees what? | Faculty see the class. A student sees only their own numbers, with comparison off by default. |
