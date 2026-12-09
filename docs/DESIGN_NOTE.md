# Course Insight: design note

Group B7 · AI-Powered Consulting & Problem Solving (INF557-PPM-022) · PGPM Batch 22, SPJIMR

## Problem

SPJIMR's Moodle holds quiz answers, class-work scores and pre-read activity, but faculty and students see only raw
grades. Faculty cannot see which topics a class is weak in, mainly because most quiz questions are not tagged to a
topic. Students get a score but no guidance on what to study next.

## What the prototype does

| For | What they get | Where AI helps |
|---|---|---|
| Faculty | Topic mastery, quiz trend, pre-read engagement, students who may need support (with reasons), a 10-minute recap plan for the weakest topic, a one-page PDF | Writes the class summary and the recap plan; answers questions about the class |
| Students | Their own progress, the quiz questions where they lost marks, and a ranked list of topics to focus on, with readings | Writes a short progress note |
| Topic tagging | Every untagged quiz question gets a suggested topic | Suggests the topic; faculty confirm |

The app runs on four courses: AIPCS itself, two SPJIMR course outlines (INF501, INF533) and one made-up course.
Faculty can add more from an outline. **All student data is generated test data.**

## Design rules, and how the code enforces them

| Rule | How it is enforced |
|---|---|
| **1. The AI never calculates.** | All numbers come from plain rules in `analytics.py`. The model receives only aggregated facts (averages, counts, topic names), never raw rows. |
| **2. Every AI number is checked.** | `check_numbers` compares every number in the AI text with the facts, including numbers written as words (an early eval caught the model spelling numbers out). A text with an unsupported number is flagged on screen, and the rule-based text is used instead, including in the PDF. |
| **3. Every AI feature has a rule-based fallback.** | Summaries, recap plans and tagging all have a rules version. The app runs fully with no API key and does not crash on API errors. |
| **4. People decide.** | Flags are suggestions with a *Reviewed* box. Tags need faculty confirmation. Nothing is sent to students; nothing touches grades. |
| **5. Explainable.** | Every flag lists its reasons. Every text, rule-based or AI, has a *Show the data behind this text* panel listing the facts it was written from. All thresholds live in one config file and are written out on the *How it works* page. |
| **6. Students see their own progress first.** | Class comparison is a toggle, off by default (students dislike peer ranking; Rets et al., 2021; our student interviewee preferred comparison with their own past results). The view says it shows where to focus next, not how capable the student is. The student role sees no flags and no other students. |
| **7. No secrets, no real data.** | API keys live in a gitignored file or the host's secret store. The code never downloads or scrapes LMS records. |

## Key rules behind the numbers

- **Mastery** of a topic = 75% from quiz questions tagged to it + 25% from the team's class-work score.
- **Support flag** when a student is well below the class in several topics, or shows two warning signs (several
  weak topics, late work, a sharp quiz drop, low pre-reads) with a low overall score. Pre-read opens never flag a
  student on their own: the LMS cannot see downloaded files or shared notes (a point raised in our faculty and
  student interviews).
- **Focus list**: the student's topics under the 70% target, biggest gap first.

## Evaluation

An evaluation harness (`evaluate.py`, tied to course Sessions 9–10) runs each AI feature on a fixed set of facts and
checks properties of the output: no unsupported numbers, the right topic named, the student's first name used, no
other student names, no peer comparison when it is off, and a course reading named in recap plans.

| Run | Checks passed |
|---|---|
| Rule-based baseline, all courses | all |
| Gemini 2.5 Flash, AIPCS (3 runs of 13 cases) | 38 of 39 (1 API error) |
| Gemini 2.5 Flash, INF501 | 39 of 39 |
| Gemini 2.5 Flash, INF533 | 39 of 39 (re-scored after fixing a checker false positive on "class notes") |

Every successful output (116 of 116) had zero unsupported numbers. An earlier run found the model writing numbers
as words; the check now reads those too, and the prompts ask for digits.

Results are logged in `eval/results.csv`.

## Limits

- Test data only. The thresholds have not been tuned on real classes.
- Pre-read activity comes from a prepared file; turning Moodle's raw log into it is still to do.
- Courses added in the hosted app are lost when it restarts unless the course file is downloaded and committed.
- The student role is a stub for the Moodle login.

## Next steps

1. Pilot on one course with real Moodle exports, inside SPJIMR, with data-protection sign-off.
2. Ask faculty whether the flags match the students they would have picked.
3. Convert the Moodle log export into pre-read activity.
4. Keep the evaluation running on every prompt change.
