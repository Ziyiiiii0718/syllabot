"""Small data types shared across the pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Page:
    """One page of a source document."""

    doc_id: str          # e.g. "stats3a03_lecture05"
    page: int            # 1-indexed page number, matches what you see in a PDF viewer
    text: str
    needs_ocr: bool = False  # True when the page has no text layer (handwritten / scanned)


@dataclass
class Chunk:
    """A piece of a page that gets embedded and retrieved."""

    chunk_id: str        # f"{doc_id}:p{page}:c{index}"
    doc_id: str
    page: int
    text: str
    metadata: dict = field(default_factory=dict)


@dataclass
class RetrievedChunk:
    chunk: Chunk
    score: float         # cosine similarity, higher is better


@dataclass
class Citation:
    doc_id: str
    page: int


@dataclass
class Answer:
    text: str
    citations: list[Citation]
    abstained: bool
    retrieved: list[RetrievedChunk]
    reason: str = ""     # why we abstained, for debugging / eval
