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
                  demo=raw.get("demo") or {})


# Shortcuts for the default course, for scripts and tests.
_DEFAULT = load_course(DEFAULT_COURSE)
COURSE = _DEFAULT.info
TOPICS = _DEFAULT.topics
TOPIC_BY_ID = _DEFAULT.topic_by_id
ASSESSED = _DEFAULT.assessed
ASSESSMENTS = _DEFAULT.assessments
