"""LLM-as-judge grading for eval answers. Off by default (SYLLABOT_JUDGE=none).

For each answerable question the system actually answered, a judge model reads:
  - the question
  - the reference answer from the eval CSV (answer_key)
  - the retrieved course excerpts the answer was written from
  - the system's answer
and returns two grades:
  - correctness: correct / partially_correct / incorrect against answer_key (scored 1 / 0.5 / 0)
  - faithful: is every claim in the answer supported by the retrieved excerpts?

The judge is pluggable: anything with a `grade(...)` method that returns a JudgeVerdict works,
so tests use a stub and the default eval run makes no API calls. Spot-check ~20 verdicts by hand
before trusting the numbers (see eval/README.md).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Protocol

from syllabot.generation import format_sources
from syllabot.types import RetrievedChunk

CORRECTNESS_SCORES = {"correct": 1.0, "partially_correct": 0.5, "incorrect": 0.0}

JUDGE_SYSTEM_PROMPT = """You grade answers from a study assistant for a university course. \
You are given a student's question, a reference answer written by the course's student, the \
course excerpts the assistant was shown, and the assistant's answer.

Give two independent grades.

correctness: compare the assistant's answer with the reference answer.
- "correct": it contains the key facts of the reference answer and nothing that contradicts it. \
Different wording, notation or extra correct detail is fine.
- "partially_correct": it gets part of the reference answer right but misses or garbles a key part.
- "incorrect": it is wrong, contradicts the reference answer, or does not answer the question.

faithful: true if every factual claim in the assistant's answer is supported by the excerpts. \
Judge only against the excerpts, not your own knowledge. Citation tags like \
[lecture_05, p.12] are not claims.

Keep the reasoning to one or two sentences."""

VERDICT_SCHEMA = {
    "type": "object",
    "properties": {
        "reasoning": {"type": "string"},
        "correctness": {"type": "string", "enum": list(CORRECTNESS_SCORES)},
        "faithful": {"type": "boolean"},
    },
    "required": ["reasoning", "correctness", "faithful"],
    "additionalProperties": False,
}


@dataclass
class JudgeVerdict:
    correctness: str        # one of CORRECTNESS_SCORES
    faithful: bool
    reasoning: str = ""

    @property
    def score(self) -> float:
        return CORRECTNESS_SCORES[self.correctness]


class JudgeError(Exception):
    """The judge could not grade one answer (refusal, unparseable output). The eval skips that item."""


class Judge(Protocol):
    name: str

    def grade(
        self, question: str, answer_key: str, answer: str, retrieved: list[RetrievedChunk]
    ) -> JudgeVerdict: ...


def build_judge_message(question: str, answer_key: str, answer: str, retrieved: list[RetrievedChunk]) -> str:
    excerpts = format_sources(retrieved) if retrieved else "(none)"
    return (
        f"<question>\n{question}\n</question>\n\n"
        f"<reference_answer>\n{answer_key or '(none given)'}\n</reference_answer>\n\n"
        f"<excerpts>\n{excerpts}\n</excerpts>\n\n"
        f"<assistant_answer>\n{answer}\n</assistant_answer>"
    )


def parse_verdict(text: str) -> JudgeVerdict:
    try:
        data = json.loads(text)
        verdict = JudgeVerdict(
            correctness=str(data["correctness"]),
            faithful=bool(data["faithful"]),
            reasoning=str(data.get("reasoning", "")),
        )
    except (json.JSONDecodeError, KeyError, TypeError) as e:
        raise JudgeError(f"could not parse judge output: {text[:200]!r}") from e
    if verdict.correctness not in CORRECTNESS_SCORES:
        raise JudgeError(f"unknown correctness grade {verdict.correctness!r}")
    return verdict


class ClaudeJudge:
    """Grades with Claude via the Anthropic API. Needs ANTHROPIC_API_KEY (see .env.example).

    One request per graded answer. Structured outputs guarantee the reply is JSON matching
    VERDICT_SCHEMA. If the model declines (stop_reason "refusal"), the API retries on a fallback
    model ("fallbacks": "default"); if that declines too, the item is skipped, not counted wrong.
    """

    def __init__(self, model: str = "claude-opus-5-5", effort: str = "medium", client=None):
        if client is None:
            import anthropic

            client = anthropic.Anthropic()
        self.client = client
        self.model = model
        self.effort = effort
        self.name = f"claude:{model}"

    def grade(
        self, question: str, answer_key: str, answer: str, retrieved: list[RetrievedChunk]
    ) -> JudgeVerdict:
        response = self.client.beta.messages.create(
            model=self.model,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=JUDGE_SYSTEM_PROMPT,
            output_config={
                "effort": self.effort,
                "format": {"type": "json_schema", "schema": VERDICT_SCHEMA},
            },
            messages=[{"role": "user", "content": build_judge_message(question, answer_key, answer, retrieved)}],
        )
        if response.stop_reason == "refusal":
            raise JudgeError("judge model declined to grade this item")
        if response.stop_reason == "max_tokens":
            raise JudgeError("judge output was cut off (max_tokens)")
        text = "".join(b.text for b in response.content if b.type == "text").strip()
        return parse_verdict(text)


def get_judge(kind: str, model: str = "") -> Judge | None:
    """None means no judge: answer accuracy and faithfulness are reported as n/a."""
    if kind in ("", "none"):
        return None
    if kind == "claude":
        return ClaudeJudge(model=model) if model else ClaudeJudge()
    raise ValueError(f"Unknown judge: {kind!r} (expected 'none' or 'claude')")
