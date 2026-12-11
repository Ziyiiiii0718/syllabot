"""Answer generation with citations.

The model sees the retrieved chunks numbered [S1], [S2], ... and must cite them after each
sentence. We map those tags back to (doc_id, page), which is more reliable than asking the
model to copy file names and page numbers itself. If the sources don't support an answer,
the model replies with ABSTAIN_TOKEN (abstention gate 2).
"""

from __future__ import annotations

import re
from typing import Protocol

from syllabot.types import Citation, RetrievedChunk

ABSTAIN_TOKEN = "NOT_IN_MATERIALS"

SYSTEM_PROMPT = f"""You are a study assistant for a university course. Answer the student's \
question using ONLY the numbered course excerpts provided.

Rules:
- After every sentence that uses an excerpt, cite it with its tag, e.g. [S2]. Cite several \
tags if needed, e.g. [S1][S3].
- Do not use outside knowledge, even if you know the answer.
- If the excerpts do not contain enough information to answer, reply with exactly \
{ABSTAIN_TOKEN} and nothing else.
- Keep answers short and clear. Write math in plain text or LaTeX."""

_TAG = re.compile(r"\[S(\d+)\]")


def format_sources(retrieved: list[RetrievedChunk]) -> str:
    blocks = []
    for i, r in enumerate(retrieved, start=1):
        c = r.chunk
        blocks.append(f"[S{i}] (source: {c.doc_id}, page {c.page})\n{c.text}")
    return "\n\n".join(blocks)


def build_user_message(question: str, retrieved: list[RetrievedChunk]) -> str:
    return f"Course excerpts:\n\n{format_sources(retrieved)}\n\nQuestion: {question}"


def parse_citations(text: str, retrieved: list[RetrievedChunk]) -> list[Citation]:
    """Map [S#] tags to unique (doc_id, page) pairs, in order of first use. Bad tags are ignored."""
    seen: set[tuple[str, int]] = set()
    out: list[Citation] = []
    for m in _TAG.finditer(text):
        idx = int(m.group(1)) - 1
        if 0 <= idx < len(retrieved):
            c = retrieved[idx].chunk
            key = (c.doc_id, c.page)
            if key not in seen:
                seen.add(key)
                out.append(Citation(doc_id=c.doc_id, page=c.page))
    return out


def render_citations(text: str, retrieved: list[RetrievedChunk]) -> str:
    """Turn [S2] into [lecture_05, p.12] for display."""

    def repl(m: re.Match) -> str:
        idx = int(m.group(1)) - 1
        if 0 <= idx < len(retrieved):
            c = retrieved[idx].chunk
            return f"[{c.doc_id}, p.{c.page}]"
        return ""

    return _TAG.sub(repl, text)


class Generator(Protocol):
    def generate(self, question: str, retrieved: list[RetrievedChunk]) -> str: ...


class ExtractiveGenerator:
    """No LLM: returns the best chunk with its tag. Lets you run everything with no API key."""

    def generate(self, question: str, retrieved: list[RetrievedChunk]) -> str:
        if not retrieved:
            return ABSTAIN_TOKEN
        top = retrieved[0].chunk.text.strip().replace("\n", " ")
        if len(top) > 400:
            top = top[:400].rsplit(" ", 1)[0] + " ..."
        return f"{top} [S1]"


class ClaudeGenerator:
    """Calls the Anthropic API. Needs ANTHROPIC_API_KEY (see .env.example)."""

    def __init__(self, model: str = "claude-opus-5-5", max_tokens: int = 4000):
        import anthropic

        self.client = anthropic.Anthropic()
        self.model = model
        self.max_tokens = max_tokens

    def generate(self, question: str, retrieved: list[RetrievedChunk]) -> str:
        response = self.client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": build_user_message(question, retrieved)}],
        )
        if response.stop_reason == "refusal":
            return ABSTAIN_TOKEN
        return "".join(b.text for b in response.content if b.type == "text").strip()


def get_generator(kind: str, model: str = "") -> Generator:
    if kind == "extractive":
        return ExtractiveGenerator()
    if kind == "claude":
        return ClaudeGenerator(model=model) if model else ClaudeGenerator()
    raise ValueError(f"Unknown generator: {kind!r} (expected 'extractive' or 'claude')")
