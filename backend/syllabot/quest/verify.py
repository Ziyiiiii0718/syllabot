"""Self-check for generated questions, so unreliable ones never reach a level.

Every generated question cites the excerpts it came from (source doc + page). A checker reads
the question, its answer and explanation next to those excerpts and says keep or drop:

- HeuristicChecker (default, offline, free): the answer must be grounded in the cited text.
  Multiple choice: the correct choice's key words appear in the excerpt, and the choices are
  all different. Numeric: the answer, or every number in the prompt, appears in the excerpt.
  It is deliberately strict: it drops questions it can't tie to the text.
- JudgeChecker: reuses the eval LLM judge (syllabot.judge) and keeps a question only if the judge
  says its answer and explanation are faithful to the excerpts. Costs API usage
  (SYLLABOT_QUEST_CHECK=claude).

Checkers only filter. A kept question can still be wrong, so the bank stays a draft to read.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol

from syllabot.quest.bank import Question
from syllabot.types import Chunk, RetrievedChunk

_WORD = re.compile(r"[a-z0-9]+")
_NUM = re.compile(r"-?\d+(?:\.\d+)?")
_STOP = {"the", "a", "an", "of", "to", "and", "or", "in", "on", "for", "is", "are", "be", "by", "with",
         "it", "its", "as", "at", "that", "this", "from", "we", "our", "use", "used", "when", "than"}


@dataclass
class CheckResult:
    ok: bool
    reason: str = ""


class QuestionChecker(Protocol):
    name: str

    def check(self, q: Question, sources: list[Chunk]) -> CheckResult: ...


def _words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower().replace("\u2212", "-")) if w not in _STOP}


def _numbers(text: str) -> set[float]:
    return {round(float(x), 6) for x in _NUM.findall(text.replace("\u2212", "-").replace(",", ""))}


def answer_text(q: Question) -> str:
    return q.choices[int(q.answer)] if q.type == "mc" else f"{q.answer:g}"


class HeuristicChecker:
    name = "heuristic"

    def __init__(self, min_overlap: float = 0.6):
        self.min_overlap = min_overlap

    def check(self, q: Question, sources: list[Chunk]) -> CheckResult:
        text = "\n".join(c.text for c in sources)
        if not text.strip():
            return CheckResult(False, "no source text")
        if q.type == "mc":
            norm = [" ".join(c.lower().split()) for c in q.choices]
            if len(set(norm)) != len(norm):
                return CheckResult(False, "two choices are the same")
            key = _words(q.choices[int(q.answer)])
            if not key:
                return CheckResult(False, "correct choice has no checkable words")
            found = len(key & _words(text)) / len(key)
            if found < self.min_overlap:
                return CheckResult(False, f"correct choice not found in the source ({found:.0%} of its words)")
            return CheckResult(True)
        nums = _numbers(text)
        if round(float(q.answer), 6) in nums:
            return CheckResult(True)
        given = _numbers(q.prompt)
        if given and given <= nums:
            return CheckResult(True)
        return CheckResult(False, "numbers in the question or answer don't come from the source")


class JudgeChecker:
    """Wraps any syllabot.judge Judge (e.g. ClaudeJudge)."""

    def __init__(self, judge):
        self.judge = judge
        self.name = f"judge:{getattr(judge, 'name', 'judge')}"

    def check(self, q: Question, sources: list[Chunk]) -> CheckResult:
        from syllabot.judge import JudgeError

        prompt = q.prompt + ("\nChoices: " + " | ".join(q.choices) if q.type == "mc" else "")
        stated = f"The answer is {answer_text(q)}. {q.explanation}"
        try:
            v = self.judge.grade(prompt, answer_text(q), stated, [RetrievedChunk(chunk=c, score=1.0) for c in sources])
        except JudgeError as e:
            return CheckResult(False, f"judge could not grade it: {e}")
        if not v.faithful:
            return CheckResult(False, f"judge: not supported by the source ({v.reasoning})")
        if v.correctness == "incorrect":
            return CheckResult(False, f"judge: answer looks wrong ({v.reasoning})")
        return CheckResult(True)


def get_checker(kind: str, judge_model: str = "") -> QuestionChecker | None:
    if kind == "none":
        return None
    if kind in ("", "heuristic"):
        return HeuristicChecker()
    if kind == "claude":
        from syllabot.judge import ClaudeJudge

        return JudgeChecker(ClaudeJudge(model=judge_model) if judge_model else ClaudeJudge())
    raise ValueError(f"Unknown question check: {kind!r} (expected 'heuristic', 'claude' or 'none')")
