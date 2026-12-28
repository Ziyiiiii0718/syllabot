"""Question bank schema.

A bank is a list of levels; a level is a list of questions. On disk it is one JSON file:

    {"course": "STATS3A03", "levels": [
        {"id": "L1", "title": "Intro to transformations", "kind": "level",
         "source_docs": ["unit4_lec1_f26"],
         "questions": [
            {"id": "L1-0", "type": "mc", "prompt": "...", "choices": ["...", "..."], "answer": 1,
             "explanation": "...", "sources": [{"doc_id": "unit4_lec1_f26", "page": 6}]},
            {"id": "L1-1", "type": "num", "prompt": "...", "answer": 15.79, "tol": 0.15,
             "explanation": "...", "sources": [...]}]}]}

kind is "level" (one per lecture) or "boss" (one per practice set). An optional "group" names the
sub-room a level came from when a room merges several banks (see syllabot/rooms.py). `sources` point at the
same (doc_id, page) pairs the Q&A citations use, so the UI can link a question back to the slide.
Real course banks live in data/quest/ (gitignored); examples/quest_bank.example.json is a
small bank written from examples/sample_notes.txt.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from syllabot.types import Citation

QUESTION_TYPES = ("mc", "num")
LEVEL_KINDS = ("level", "boss")


class BankError(ValueError):
    """The bank file is malformed (bad answer index, unknown type, duplicate id, ...)."""


@dataclass
class Question:
    id: str
    type: str                      # "mc" (multiple choice) or "num" (numeric answer)
    prompt: str
    answer: float | int            # index into choices for "mc", the value for "num"
    explanation: str = ""
    choices: list[str] = field(default_factory=list)
    tol: float = 0.0               # absolute tolerance for "num"
    sources: list[Citation] = field(default_factory=list)
    verified_by: str = ""          # which self-check passed it ("heuristic", "judge:..."), "" if none

    def validate(self) -> None:
        if self.type not in QUESTION_TYPES:
            raise BankError(f"{self.id}: unknown type {self.type!r}")
        if not self.prompt.strip():
            raise BankError(f"{self.id}: empty prompt")
        if self.type == "mc":
            if len(self.choices) < 2:
                raise BankError(f"{self.id}: a multiple-choice question needs at least 2 choices")
            if not isinstance(self.answer, int) or not 0 <= self.answer < len(self.choices):
                raise BankError(f"{self.id}: answer must be an index into choices")
        else:
            if not isinstance(self.answer, (int, float)) or not math.isfinite(self.answer):
                raise BankError(f"{self.id}: numeric answer must be a finite number")
            if self.tol < 0:
                raise BankError(f"{self.id}: tol must be >= 0")

    def public(self) -> dict:
        """What the player sees before answering: no answer, tolerance or explanation."""
        out = {"id": self.id, "type": self.type, "prompt": self.prompt}
        if self.type == "mc":
            out["choices"] = list(self.choices)
        return out


@dataclass
class Level:
    id: str
    title: str
    questions: list[Question]
    kind: str = "level"
    source_docs: list[str] = field(default_factory=list)
    group: str = ""                # sub-room id in a room; levels unlock in order within a group

    def validate(self) -> None:
        if self.kind not in LEVEL_KINDS:
            raise BankError(f"level {self.id}: unknown kind {self.kind!r}")
        if not self.questions:
            raise BankError(f"level {self.id}: no questions")
        for q in self.questions:
            q.validate()


@dataclass
class QuestionBank:
    levels: list[Level]
    course: str = ""

    def __post_init__(self) -> None:
        self._by_id: dict[str, tuple[Level, Question]] = {}

    def validate(self) -> "QuestionBank":
        self._by_id = {}
        seen_levels: set[str] = set()
        for lv in self.levels:
            if lv.id in seen_levels:
                raise BankError(f"duplicate level id {lv.id!r}")
            seen_levels.add(lv.id)
            lv.validate()
            for q in lv.questions:
                if q.id in self._by_id:
                    raise BankError(f"duplicate question id {q.id!r}")
                self._by_id[q.id] = (lv, q)
        return self

    def question(self, qid: str) -> Question:
        try:
            return self._by_id[qid][1]
        except KeyError:
            raise KeyError(f"unknown question {qid!r}") from None

    def level_of(self, qid: str) -> Level:
        return self._by_id[qid][0]

    def level(self, level_id: str) -> Level:
        for lv in self.levels:
            if lv.id == level_id:
                return lv
        raise KeyError(f"unknown level {level_id!r}")

    def to_dict(self) -> dict:
        return {"course": self.course, "levels": [asdict(lv) for lv in self.levels]}

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=1), encoding="utf-8")

    @classmethod
    def from_dict(cls, data: dict) -> "QuestionBank":
        try:
            levels = [
                Level(
                    id=str(lv["id"]),
                    title=str(lv.get("title", lv["id"])),
                    kind=str(lv.get("kind", "level")),
                    source_docs=[str(d) for d in lv.get("source_docs", [])],
                    group=str(lv.get("group", "")),
                    questions=[_question_from_dict(q) for q in lv["questions"]],
                )
                for lv in data["levels"]
            ]
        except (KeyError, TypeError) as e:
            raise BankError(f"malformed bank: {e}") from e
        return cls(levels=levels, course=str(data.get("course", ""))).validate()


def _question_from_dict(q: dict) -> Question:
    answer = q["answer"]
    if q.get("type") == "mc":
        if isinstance(answer, bool) or not isinstance(answer, int):
            raise BankError(f"{q.get('id')}: answer must be an index into choices")
    return Question(
        id=str(q["id"]),
        type=str(q["type"]),
        prompt=str(q["prompt"]),
        answer=answer,
        explanation=str(q.get("explanation", "")),
        choices=[str(c) for c in q.get("choices", [])],
        tol=float(q.get("tol", 0.0)),
        sources=[Citation(doc_id=str(s["doc_id"]), page=int(s["page"])) for s in q.get("sources", [])],
        verified_by=str(q.get("verified_by", "")),
    )


def load_bank(path: Path) -> QuestionBank:
    return QuestionBank.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


_MINUS = re.compile("[\u2212\u2013\u2014]")


def parse_number(text: str) -> float | None:
    """Accept '0.25', '-0.5', '−0.5' (unicode minus), '1/4', '1,000'. None if it isn't a number."""
    s = _MINUS.sub("-", str(text)).replace(",", "").replace(" ", "").strip()
    if not s:
        return None
    try:
        if "/" in s:
            a, b = s.split("/", 1)
            return float(a) / float(b)
        value = float(s)
    except (ValueError, ZeroDivisionError):
        return None
    return value if math.isfinite(value) else None


def check_answer(q: Question, response: int | float | str) -> bool:
    """mc: response is the chosen index. num: a number or text, within q.tol of the answer."""
    if q.type == "mc":
        try:
            return int(response) == q.answer
        except (TypeError, ValueError):
            return False
    value = response if isinstance(response, (int, float)) else parse_number(str(response))
    if value is None:
        return False
    return abs(float(value) - float(q.answer)) <= q.tol + 1e-9
