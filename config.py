"""Configuration for the Course Insight prototype.

Course data lives in courses/<code>.yaml: topics (with readings, keywords and key ideas), the
assessment plan and the spec for generated test data. To pilot on another course, add a YAML file
there and supply that course's CSV or Moodle exports (see README.md). It appears in the course
selector automatically.

The rules behind mastery, support flags and the recap plan are shared by all courses and live
here, so every number and flag can be explained. A course may override any rule with a `rules:`
block in its YAML file.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).parent
COURSES_DIR = ROOT / "courses"
DEFAULT_COURSE = "INF557-PPM-022"

RULES = {
    "quiz_weight": 0.75,          # share of topic mastery from quiz questions (rest from class work)
    "weak_below": 50,             # a topic score under this is weak ...
    "weak_gap": 12,               # ... if it is also this many points under the class average
    "target": 70,                 # focus list target for each topic
    "preread_low": 8,             # fewer than this many pre-reads opened is a warning sign
    "preread_very_low": 6,        # fewer than this many raises a flag on its own, only if engagement_alone_flags
    # Interviews (Dec 2026): faculty and students warned that LMS opens are a weak signal (files are downloaded once,
    # notes are shared), so by default engagement alone never flags a student; it only adds a warning sign.
    "engagement_alone_flags": False,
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


class CourseError(ValueError):
    pass


@dataclass(frozen=True, eq=False)
class Course:
    code: str
    info: dict                     # name, code, programme, as_of, sessions_done
    topics: list[dict]             # id, short, name, sessions, quiz, pending, readings [(title, url)], keywords, key_ideas
    assessments: list[tuple]       # (component, when, weight %, status)
    rules: dict
    recap_blocks: list[tuple]
    upcoming: str
    sample_dir: Path
    demo: dict = field(default_factory=dict)
    final_assessment: str = "end-term"   # the big final component named in student notes

    @property
    def topic_by_id(self) -> dict[str, dict]:
        return {t["id"]: t for t in self.topics}

    @property
    def assessed(self) -> list[dict]:
        return [t for t in self.topics if not t.get("pending")]

    @property
    def next_topic(self) -> dict | None:
        return next((t for t in self.topics if t.get("pending")), None)

    @property
    def next_sessions(self) -> str:
        t = self.next_topic
        return f"{t['sessions']}: {t['name']}" if t else "the rest of the course"

    @property
    def keywords(self) -> dict[str, list[str]]:
        return {t["id"]: [k.lower() for k in t.get("keywords", [])] for t in self.topics}

    @property
    def moodle_sample_dir(self) -> Path:
        return self.sample_dir.parent / "sample_moodle"

    @property
    def tags_file(self) -> Path:
        return ROOT / "data" / "tags" / f"{self.code}.csv"

    @property
    def label(self) -> str:
        return f"{self.code} · {self.info['name']}"


def list_courses() -> list[str]:
    """Course codes with a YAML file in courses/, default course first."""
    codes = sorted(p.stem for p in COURSES_DIR.glob("*.yaml"))
    return sorted(codes, key=lambda c: c != DEFAULT_COURSE)


@lru_cache(maxsize=None)
def load_course(code: str = DEFAULT_COURSE) -> Course:
    path = COURSES_DIR / f"{code}.yaml"
    if not path.exists():
        raise CourseError(f"No course file {path.name} in courses/")
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    for key in ("name", "topics"):
        if not raw.get(key):
            raise CourseError(f"{path.name} needs a '{key}' entry")
    topics = []
    for t in raw["topics"]:
        missing = {"id", "short", "name", "sessions"} - set(t)
        if missing:
            raise CourseError(f"{path.name}: topic {t.get('id', '?')} is missing {', '.join(sorted(missing))}")
        topics.append({**t, "quiz": t.get("quiz") or None, "pending": bool(t.get("pending")),
                       "readings": [(r["title"], r.get("url") or "") for r in t.get("readings", [])],
                       "keywords": t.get("keywords") or [], "key_ideas": t.get("key_ideas") or []})
    info = {"name": raw["name"], "code": raw.get("code", code), "programme": raw.get("programme", ""),
            "as_of": raw.get("as_of", ""), "sessions_done": raw.get("sessions_done")}
    assessments = [(a["component"], a.get("when", ""), a.get("weight", 0), a.get("status", ""))
                   for a in raw.get("assessments", [])]
    blocks = [tuple(b) for b in raw["recap_blocks"]] if raw.get("recap_blocks") else RECAP_BLOCKS
    return Course(code=code, info=info, topics=topics, assessments=assessments,
                  rules={**RULES, **(raw.get("rules") or {})}, recap_blocks=blocks,
                  upcoming=raw.get("upcoming", ""), sample_dir=ROOT / raw.get("sample_dir", f"data/{code}/sample"),
                  demo=raw.get("demo") or {}, final_assessment=raw.get("final_assessment") or "end-term")


# ---------- Adding and editing courses (used by the Course setup page) ----------

BUILT_IN = {DEFAULT_COURSE, "DEMO-BA101"}       # shipped with the prototype; cannot be deleted from the app
CODE_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]{1,39}$"


def course_to_dict(c: Course) -> dict:
    """A Course as the plain dict stored in its YAML file."""
    d = {"code": c.code, "name": c.info["name"], "programme": c.info.get("programme", ""),
         "as_of": c.info.get("as_of", ""), "sessions_done": c.info.get("sessions_done"),
         "sample_dir": str(c.sample_dir.relative_to(ROOT)).replace("\\", "/"), "upcoming": c.upcoming,
         "final_assessment": c.final_assessment,
         "topics": [{"id": t["id"], "short": t["short"], "name": t["name"], "sessions": t["sessions"],
                     "quiz": t.get("quiz"), **({"pending": True} if t.get("pending") else {}),
                     "readings": [{"title": n, **({"url": u} if u else {})} for n, u in t["readings"]],
                     "keywords": list(t.get("keywords", [])), "key_ideas": list(t.get("key_ideas", []))}
                    for t in c.topics],
         "assessments": [{"component": a, "when": w, "weight": wt, "status": s} for a, w, wt, s in c.assessments]}
    overrides = {k: v for k, v in c.rules.items() if RULES.get(k) != v}
    if overrides:
        d["rules"] = overrides
    if c.demo:
        d["demo"] = c.demo
    return d


def check_course_dict(raw: dict) -> list[str]:
    """Problems that stop a course from being saved. Empty list = fine."""
    import re
    errs = []
    code = str(raw.get("code") or "").strip()
    if not re.match(CODE_PATTERN, code):
        errs.append("Course code: 2 to 40 letters, digits, '-' or '_', starting with a letter or digit.")
    if not str(raw.get("name") or "").strip():
        errs.append("Course name is required.")
    sd = raw.get("sessions_done")
    if not isinstance(sd, int) or sd < 1:
        errs.append("Sessions so far must be a whole number of at least 1.")
    topics = raw.get("topics") or []
    if not topics:
        errs.append("Add at least one topic.")
    ids = [str(t.get("id") or "").strip() for t in topics]
    if any(not i for i in ids):
        errs.append("Every topic needs an id (for example T1).")
    if any(not re.match(r"^[A-Za-z0-9_-]{1,12}$", i) for i in ids if i):
        errs.append("Topic ids: up to 12 letters, digits, '-' or '_' (for example T1).")
    dup = sorted({i for i in ids if i and ids.count(i) > 1})
    if dup:
        errs.append("Topic ids must be unique: " + ", ".join(dup))
    for t in topics:
        for key in ("short", "name", "sessions"):
            if not str(t.get(key) or "").strip():
                errs.append(f"Topic {t.get('id') or '?'}: '{key}' is required.")
    bad_quiz = sorted({str(t["quiz"]) for t in topics if t.get("quiz") and not re.match(r"^.*\D\d+$", str(t["quiz"]))})
    if bad_quiz:
        errs.append("Quiz names must end with a number, for example 'Quiz 1': " + ", ".join(bad_quiz))
    if topics and all(t.get("pending") for t in topics):
        errs.append("At least one topic must already be taught (not 'not yet taught').")
    return errs


def save_course(raw: dict, overwrite: bool = False) -> Course:
    """Validate and write courses/<code>.yaml, then return the loaded Course."""
    errs = check_course_dict(raw)
    if errs:
        raise CourseError(" ".join(errs))
    code = raw["code"].strip()
    path = COURSES_DIR / f"{code}.yaml"
    if path.exists() and not overwrite:
        raise CourseError(f"A course with code {code} already exists.")
    raw = {**raw, "code": code, "sample_dir": raw.get("sample_dir") or f"data/{code}/sample"}
    COURSES_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text("# Course file written by the Course setup page of Course Insight.\n"
                    + yaml.safe_dump(raw, sort_keys=False, allow_unicode=True, width=120), encoding="utf-8")
    load_course.cache_clear()
    return load_course(code)


def delete_course(code: str) -> None:
    if code in BUILT_IN:
        raise CourseError(f"{code} ships with the prototype and cannot be deleted here.")
    path = COURSES_DIR / f"{code}.yaml"
    if not path.exists():
        raise CourseError(f"No course file for {code}.")
    path.unlink()
    load_course.cache_clear()


RULES_SESSIONS = 14   # the pre-read thresholds in RULES are set for a course 14 sessions in


def preread_rules(sessions: int) -> dict:
    """Pre-read thresholds scaled to a course's number of sessions so far (same share of sessions as in RULES)."""
    return {k: max(1, round(RULES[k] * sessions / RULES_SESSIONS)) for k in ("preread_low", "preread_very_low", "preread_good")}


def auto_demo(topics: list[dict], students: int = 40, teams: int = 8, per_topic: int = 4, seed: int = 7) -> dict:
    """A `demo` block for generated test data, built from the topic list.

    Quiz questions are written from each quiz topic's key ideas (or its name). Topics that are taught get
    class work; difficulty varies by topic so the analysis has something to show. One question per quiz
    is left untagged, as in a real question bank.
    """
    import random
    rnd = random.Random(seed)
    questions, untagged, counters = [], [], {}
    for t in topics:
        if t.get("pending") or not t.get("quiz"):
            continue
        ideas = list(t.get("key_ideas") or []) or [t["name"].lower()]
        for k in range(per_topic):
            idea = ideas[k % len(ideas)]
            stem = ["Explain {} in your own words.", "Give a short example of {} from a business setting.",
                    "What goes wrong when {} is ignored?", "How would you check someone's work on {}?"][k % 4]
            questions.append([t["quiz"], t["id"], stem.format(idea)])
            counters[t["quiz"]] = counters.get(t["quiz"], 0) + 1
    for quiz, n in counters.items():
        untagged.append(f"Q{quiz[-1]}-{n:02d}")
    difficulty = {t["id"]: round(rnd.uniform(-0.5, 0.5), 2) for t in topics if not t.get("pending")}
    return {"seed": seed, "students": students, "teams": teams, "untagged": untagged,
            "difficulty": difficulty, "questions": questions}


# Shortcuts for the default course, for scripts and tests.
_DEFAULT = load_course(DEFAULT_COURSE)
COURSE = _DEFAULT.info
TOPICS = _DEFAULT.topics
TOPIC_BY_ID = _DEFAULT.topic_by_id
ASSESSED = _DEFAULT.assessed
ASSESSMENTS = _DEFAULT.assessments
