"""Write quest questions from ingested course chunks.

One level per document (lecture slides, a practice set, ...). For each document we send its
chunks, numbered [S1], [S2] ..., to a question writer and ask for multiple-choice and numeric
questions, each with an answer, a short explanation and the [S#] tags it is based on. Tags are
mapped back to (doc_id, page), like Q&A citations, and any question that cites nothing, cites a
tag that doesn't exist, or has an invalid answer is dropped. Documents whose name looks like a
practice set / assignment / exam become "boss" levels.

The writer is pluggable (anything with `write(doc_id, excerpts, n)` returning parsed JSON).
OfflineQuestionWriter (the default, SYLLABOT_QUEST_WRITER=offline) makes fill-in-the-blank
questions with no API; ClaudeQuestionWriter (=claude) writes real questions and costs usage.
Generated questions are a draft: check them against the materials before relying on them, the
same way the eval set is hand-checked.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Iterable, Protocol

from syllabot.quest.bank import BankError, Level, Question, QuestionBank
from syllabot.quest.verify import QuestionChecker
from syllabot.types import Chunk, Citation

BOSS_PATTERN = re.compile(r"practice|assignment|exam|midterm|quiz|problem|solution", re.I)

WRITER_SYSTEM_PROMPT = """You write practice questions for a university student from their own \
course materials. Use ONLY the numbered excerpts. Do not use outside knowledge.

Rules:
- Mix multiple-choice questions (3 or 4 choices, exactly one correct) and numeric questions \
whose answer is a single number computed from numbers in the excerpts.
- Test understanding: interpretations, when to use which method, and short calculations.
- Each question must list the excerpt tags it is based on, e.g. ["S2"].
- For a numeric question give a sensible absolute tolerance for rounding.
- The explanation says in one to three sentences why the answer is right.
- Write math in plain Unicode (β̂₁, σ², √, ≤), not LaTeX.
- If the excerpts have too little content for a question, write fewer questions."""

QUESTIONS_SCHEMA = {
    "type": "object",
    "properties": {
        "questions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": ["mc", "num"]},
                    "prompt": {"type": "string"},
                    "choices": {"type": "array", "items": {"type": "string"}},
                    "answer": {"type": "number"},
                    "tol": {"type": "number"},
                    "explanation": {"type": "string"},
                    "sources": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["type", "prompt", "choices", "answer", "tol", "explanation", "sources"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["questions"],
    "additionalProperties": False,
}

_TAG = re.compile(r"^\[?S(\d+)\]?$")


class QuestionWriter(Protocol):
    def write(self, doc_id: str, excerpts: str, n: int) -> dict: ...


def format_excerpts(chunks: list[Chunk]) -> str:
    return "\n\n".join(f"[S{i}] (source: {c.doc_id}, page {c.page})\n{c.text}" for i, c in enumerate(chunks, start=1))


def build_writer_message(doc_id: str, excerpts: str, n: int) -> str:
    return f"Document: {doc_id}\n\nExcerpts:\n\n{excerpts}\n\nWrite up to {n} questions."


def parse_questions(data: dict, chunks: list[Chunk], level_id: str) -> tuple[list[Question], int]:
    """Turn the writer's JSON into validated Questions. Returns (questions, number dropped)."""
    out: list[Question] = []
    dropped = 0
    for raw in data.get("questions", []) if isinstance(data, dict) else []:
        try:
            sources: list[Citation] = []
            for tag in raw.get("sources", []):
                m = _TAG.match(str(tag).strip())
                idx = int(m.group(1)) - 1 if m else -1
                if not 0 <= idx < len(chunks):
                    raise BankError(f"unknown source tag {tag!r}")
                c = Citation(doc_id=chunks[idx].doc_id, page=chunks[idx].page)
                if c not in sources:
                    sources.append(c)
            if not sources:
                raise BankError("question cites no excerpt")
            qtype = raw["type"]
            answer = raw["answer"]
            if qtype == "mc":
                if float(answer) != int(answer):
                    raise BankError("mc answer must be a whole index")
                answer = int(answer)
            q = Question(
                id=f"{level_id}-{len(out)}",
                type=qtype,
                prompt=str(raw["prompt"]).strip(),
                answer=answer,
                explanation=str(raw.get("explanation", "")).strip(),
                choices=[str(c) for c in raw.get("choices", [])] if qtype == "mc" else [],
                tol=max(0.0, float(raw.get("tol", 0.0))) if qtype == "num" else 0.0,
                sources=sources,
            )
            q.validate()
            out.append(q)
        except (BankError, KeyError, TypeError, ValueError):
            dropped += 1
    return out, dropped


@dataclass
class GenerationReport:
    levels: int = 0
    questions: int = 0
    dropped: int = 0
    skipped_docs: list[str] = field(default_factory=list)   # no valid questions came back
    rejected: list[tuple[str, str]] = field(default_factory=list)  # (prompt, reason) dropped by the self-check


def group_by_doc(chunks: Iterable[Chunk]) -> dict[str, list[Chunk]]:
    groups: dict[str, list[Chunk]] = defaultdict(list)
    for c in chunks:
        groups[c.doc_id].append(c)
    for doc_chunks in groups.values():
        doc_chunks.sort(key=lambda c: (c.page, c.chunk_id))
    return dict(sorted(groups.items()))


def build_bank(
    chunks: Iterable[Chunk],
    writer: QuestionWriter,
    per_level: int = 8,
    max_chunks: int = 40,
    course: str = "",
    checker: QuestionChecker | None = None,
) -> tuple[QuestionBank, GenerationReport]:
    """Regular levels come first (in document-name order), then boss levels.

    With a checker, each question is checked against the excerpts it cites and dropped if it
    fails (listed in report.rejected); kept questions record checker.name in verified_by."""
    report = GenerationReport()
    regular: list[Level] = []
    bosses: list[Level] = []
    for doc_id, doc_chunks in group_by_doc(chunks).items():
        doc_chunks = doc_chunks[:max_chunks]
        is_boss = bool(BOSS_PATTERN.search(doc_id))
        level_id = ("B" if is_boss else "L") + str(len(bosses if is_boss else regular) + 1)
        data = writer.write(doc_id, format_excerpts(doc_chunks), per_level)
        questions, dropped = parse_questions(data, doc_chunks, level_id)
        report.dropped += dropped
        if checker is not None:
            kept = []
            for q in questions:
                cited = {(s.doc_id, s.page) for s in q.sources}
                result = checker.check(q, [c for c in doc_chunks if (c.doc_id, c.page) in cited])
                if result.ok:
                    q.verified_by = checker.name
                    kept.append(q)
                else:
                    report.rejected.append((q.prompt[:120], result.reason))
            for i, q in enumerate(kept):
                q.id = f"{level_id}-{i}"
            questions = kept
        if not questions:
            report.skipped_docs.append(doc_id)
            continue
        level = Level(id=level_id, title=doc_id, kind="boss" if is_boss else "level", source_docs=[doc_id], questions=questions)
        (bosses if is_boss else regular).append(level)
        report.questions += len(questions)
    bank = QuestionBank(levels=regular + bosses, course=course).validate() if regular or bosses else QuestionBank(levels=[], course=course)
    report.levels = len(bank.levels)
    return bank, report


class ClaudeQuestionWriter:
    """Writes questions with Claude via the Anthropic API. Needs ANTHROPIC_API_KEY.

    Structured outputs guarantee JSON matching QUESTIONS_SCHEMA. One request per document.
    """

    def __init__(self, model: str = "claude-opus-5-5", effort: str = "medium", client=None):
        if client is None:
            import anthropic

            client = anthropic.Anthropic()
        self.client = client
        self.model = model
        self.effort = effort

    def write(self, doc_id: str, excerpts: str, n: int) -> dict:
        response = self.client.beta.messages.create(
            model=self.model,
            max_tokens=32000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=WRITER_SYSTEM_PROMPT,
            output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": QUESTIONS_SCHEMA}},
            messages=[{"role": "user", "content": build_writer_message(doc_id, excerpts, n)}],
        )
        if response.stop_reason in ("refusal", "max_tokens"):
            return {"questions": []}
        text = "".join(b.text for b in response.content if b.type == "text").strip()
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {"questions": []}


_EXCERPT = re.compile(r"^\[S(\d+)\] \(source: [^\n]*\)\n(.*?)(?=\n\n\[S\d+\] \(source: |\Z)", re.S | re.M)
_WORD = re.compile(r"[A-Za-z][A-Za-z\-]{5,}")
_STOP = {
    "because", "between", "should", "however", "therefore", "following", "example", "another",
    "without", "through", "different", "whether", "itself", "before", "after", "these", "those",
    "course", "materials", "distributed", "shared", "public", "consent", "instructor", "credit",
    "department", "university", "solution", "solutions", "lecture", "provide",
}


class OfflineQuestionWriter:
    """No API, no cost: fill-in-the-blank questions cut from the excerpts themselves.

    It picks sentences, blanks out one content word, and uses other words from the same
    document as wrong choices. Good enough to try rooms and quests end to end; switch to
    SYLLABOT_QUEST_WRITER=claude for real questions.
    """

    def __init__(self, seed: int = 0):
        import random

        self.rng = random.Random(seed)

    def write(self, doc_id: str, excerpts: str, n: int) -> dict:
        blocks = [(int(m.group(1)), m.group(2)) for m in _EXCERPT.finditer(excerpts)]
        vocab = sorted({w.lower() for _, t in blocks for w in _WORD.findall(t) if w.lower() not in _STOP})
        split = [(tag, [" ".join(x.split()) for x in re.split(r"(?<=[.!?])\s+|\n+", text)]) for tag, text in blocks]
        seen: dict[str, int] = {}
        for _, sents in split:
            for x in set(sents):
                seen[x] = seen.get(x, 0) + 1
        candidates = []
        for tag, sents in split:
            for sent in sents:
                words = [w for w in _WORD.findall(sent) if w.lower() not in _STOP]
                # skip repeated headers/footers ("Page 4 of 6") and fragments
                if seen.get(sent, 0) > 2 or re.search(r"\bpage \d+ of \d+\b", sent, re.I):
                    continue
                if 40 <= len(sent) <= 240 and len(sent.split()) >= 6 and words:
                    candidates.append((tag, sent, words))
        self.rng.shuffle(candidates)
        questions, used = [], set()
        for tag, sent, words in candidates:
            if len(questions) >= n:
                break
            word = max(words, key=len)
            if sent in used:
                continue
            wrong = [w for w in vocab if w != word.lower()]
            if len(wrong) < 3:
                continue
            choices = self.rng.sample(wrong, 3) + [word.lower()]
            self.rng.shuffle(choices)
            used.add(sent)
            blanked = re.sub(rf"\b{re.escape(word)}\b", "_____", sent, count=1)
            questions.append({
                "type": "mc",
                "prompt": f"Fill in the blank: “{blanked}”",
                "choices": choices,
                "answer": choices.index(word.lower()),
                "tol": 0,
                "explanation": f"The material says: “{sent}”",
                "sources": [f"S{tag}"],
            })
        return {"questions": questions}


def get_writer(kind: str, model: str = "") -> QuestionWriter:
    if kind in ("", "offline"):
        return OfflineQuestionWriter()
    if kind == "claude":
        return ClaudeQuestionWriter(model=model) if model else ClaudeQuestionWriter()
    raise ValueError(f"Unknown question writer: {kind!r} (expected 'offline' or 'claude')")
