"""Course configuration for the Course Insight prototype.

Everything specific to one course lives here: its topics (session pairs), the readings
linked from the student focus list, the assessment plan, and the rules behind mastery
and support flags. To pilot on another course, edit this file and supply that course's
CSV exports (see README.md).
"""

COURSE = {
    "name": "AI Powered Consulting and Problem Solving",
    "code": "INF557-PPM-022",
    "programme": "PGPM Batch 22",
    "as_of": "after Session 14 of 18",
    "sessions_done": 14,
}

# Topics follow the session pairs in the course outline.
TOPICS = [
    {"id": "T1", "short": "Framing", "name": "Framing and structuring the problem", "sessions": "Sessions 1–2", "quiz": "Quiz 1",
     "readings": [("What makes successful frameworks rise above the rest (MIT Sloan)", "https://sloanreview.mit.edu/article/what-makes-successful-frameworks-rise-above-the-rest/"),
                  ("How to make an information request list", "https://wsbig4confidential.com/post/ir-l")]},
    {"id": "T2", "short": "AI tools", "name": "AI tools, grounding and delegation", "sessions": "Sessions 3–4", "quiz": "Quiz 1",
     "readings": [("Dell'Acqua et al. on the jagged frontier", "https://pubsonline.informs.org/doi/10.1287/orsc.2025.21838"),
                  ("Google on Deep Research in Gemini", "https://support.google.com/gemini/answer/15719111")]},
    {"id": "T3", "short": "Coworkers", "name": "AI coworkers and consulting artefacts", "sessions": "Sessions 5–6", "quiz": "Quiz 1",
     "readings": [("Building a Gem, a step by step guide", "https://felloai.com/gemini-gems/"),
                  ("Coursiv on Gemini Canvas", "https://coursiv.io/blog/gemini-canvas")]},
    {"id": "T4", "short": "Client tools", "name": "Client tools and surveys", "sessions": "Sessions 7–8", "quiz": "Quiz 2",
     "readings": [("Google for Developers on Apps Script web apps", "https://developers.google.com/apps-script/guides/web"),
                  ("Google Docs Editors Help on building forms", "https://support.google.com/docs/answer/16346789")]},
    {"id": "T5", "short": "Validation", "name": "Validating and evaluating AI outputs", "sessions": "Sessions 9–10", "quiz": "Quiz 2",
     "readings": [("NIST on generative AI risks (AI 600-1)", "https://nvlpubs.nist.gov/nistpubs/ai/NIST.AI.600-1.pdf"),
                  ("Zheng et al. on judging LLM outputs", "https://proceedings.neurips.cc/paper_files/paper/2023/hash/91f18a1287b398d378ef22505bf41832-Abstract.html")]},
    {"id": "T6", "short": "Guardrails", "name": "Guardrails, law and prompting", "sessions": "Sessions 11–12", "quiz": "Quiz 2",
     "readings": [("OWASP risks for language model applications", "https://www.bdemerson.com/article/owasp-llm-top-10"),
                  ("PIB on the Indian data protection rules", "https://static.pib.gov.in/WriteReadData/specificdocs/documents/2025/nov/doc20251117695301.pdf")]},
    {"id": "T7", "short": "AI strategy", "name": "AI economics and client strategy", "sessions": "Sessions 13–14", "quiz": None,
     "readings": [("Brynjolfsson, Li and Raymond on generative AI at work", "https://www.nber.org/papers/w31161"),
                  ("Hyndman and Athanasopoulos on forecasting", "https://otexts.com/fpp3/")]},
    {"id": "T8", "short": "Business case", "name": "Business case, adoption and risk", "sessions": "Sessions 15–16", "quiz": None, "pending": True,
     "readings": [("NIST AI risk management framework", "https://nvlpubs.nist.gov/nistpubs/ai/NIST.AI.100-1.pdf"),
                  ("MIT CISR on guardrails and value tracking", "https://cisr.mit.edu/publication/2026_0901_AIRollerCoaster_ThorogoodReynoldsGill")]},
]
TOPIC_BY_ID = {t["id"]: t for t in TOPICS}
ASSESSED = [t for t in TOPICS if not t.get("pending")]

ASSESSMENTS = [
    ("Class work (group)", "All sessions", 20, "Ongoing"),
    ("Quiz 1", "After Session 6", 10, "Done"),
    ("Quiz 2", "After Session 12", 10, "Done"),
    ("Group project", "Sessions 17–18", 30, "Upcoming"),
    ("End term", "End-term week", 30, "Upcoming"),
]

# Rules. Kept explicit so every number and flag can be explained.
RULES = {
    "quiz_weight": 0.75,          # share of topic mastery from quiz questions (rest from class work)
    "weak_below": 50,             # a topic score under this is weak ...
    "weak_gap": 12,               # ... if it is also this many points under the class average
    "target": 70,                 # focus list target for each topic
    "preread_low": 8,             # fewer than this many pre-reads opened is a warning sign
    "preread_very_low": 6,        # fewer than this many raises a flag on its own
    "late_warn": 2,               # late class-work submissions that count as a warning sign
    "quiz_drop": 30,              # points fallen between quizzes that count as a warning sign
    "flag_many_weak": 4,          # weak topics that raise a flag ...
    "flag_many_weak_overall": 52, # ... when overall is under this
    "flag_two_signs_overall": 55, # two warning signs raise a flag when overall is under this
    "preread_good": 11,           # pre-reads opened that the student note praises
    "end_term_weight": 30,
}

# Ten-minute recap plan for a weak topic: (part, minutes). The AI fills in the content;
# the time blocks stay fixed so every number in the plan can be checked.
RECAP_BLOCKS = [
    ("Hook: show where the class stands", 2),
    ("Re-teach the core idea with one worked example", 4),
    ("Quick practice in pairs", 3),
    ("Close: point to the readings", 1),
]
