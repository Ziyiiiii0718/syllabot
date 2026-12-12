"""The end-to-end flow: ingest files into an index, and answer questions from it."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from syllabot.config import Settings
from syllabot.embeddings import Embedder, embed_queries, get_embedder
from syllabot.generation import ABSTAIN_TOKEN, Generator, get_generator, parse_citations, render_citations
from syllabot.ingest import chunk_pages, iter_files, load_file
from syllabot.store import LocalVectorStore, VectorStore, open_store
from syllabot.types import Answer, Page


@dataclass
class IngestReport:
    files: int
    pages: int
    chunks: int
    ocr_pages: list[tuple[str, int]]  # pages skipped because they need OCR


def ingest_paths(paths: list[Path], store: VectorStore, embedder: Embedder, settings: Settings) -> IngestReport:
    all_pages: list[Page] = []
    for path in paths:
        all_pages.extend(load_file(path))
    chunks = chunk_pages(all_pages, settings.chunk_size, settings.chunk_overlap)
    if chunks:
        store.add(chunks, embedder.embed([c.text for c in chunks]))
    return IngestReport(
        files=len(paths),
        pages=len(all_pages),
        chunks=len(chunks),
        ocr_pages=[(p.doc_id, p.page) for p in all_pages if p.needs_ocr],
    )


def ingest_dir(source_dir: Path, settings: Settings) -> IngestReport:
    """Index every supported file under source_dir into the configured store (local or pgvector)."""
    embedder = get_embedder(settings.embedder, settings.embedding_model)
    if settings.vector_store == "local":
        # The local index is rebuilt from scratch, so deleted files and old embedders disappear.
        store: VectorStore = LocalVectorStore(embedder_name=embedder.name)
    else:
        # pgvector keeps other documents and other embedders; re-ingested documents are replaced.
        store = open_store(settings, embedder.name)
    report = ingest_paths(list(iter_files(source_dir)), store, embedder, settings)
    store.save(settings.index_dir)
    return report


class QAEngine:
    def __init__(self, store: VectorStore, embedder: Embedder, generator: Generator, settings: Settings):
        if store.embedder_name and store.embedder_name != embedder.name:
            raise ValueError(
                f"Index was built with {store.embedder_name!r} but the current embedder is "
                f"{embedder.name!r}. Re-run ingest or change SYLLABOT_EMBEDDER."
            )
        self.store = store
        self.embedder = embedder
        self.generator = generator
        self.settings = settings

    @classmethod
    def from_settings(cls, settings: Settings) -> "QAEngine":
        embedder = get_embedder(settings.embedder, settings.embedding_model)
        store = open_store(settings, embedder.name, create=False)
        return cls(store, embedder, get_generator(settings.generator, settings.llm_model), settings)

    def retrieve(self, question: str, top_k: int | None = None):
        qv = embed_queries(self.embedder, [question])[0]
        return self.store.search(qv, top_k or self.settings.top_k)

    def ask(self, question: str) -> Answer:
        retrieved = self.retrieve(question)

        # Gate 1: nothing similar enough in the materials -> don't even call the LLM.
        best = retrieved[0].score if retrieved else 0.0
        if best < self.settings.min_score:
            return Answer(
                text="I couldn't find this in the course materials.",
                citations=[],
                abstained=True,
                retrieved=retrieved,
                reason=f"retrieval score {best:.3f} < min_score {self.settings.min_score}",
            )

        raw = self.generator.generate(question, retrieved)

        # Gate 2: the model says the excerpts don't support an answer.
        if ABSTAIN_TOKEN in raw:
            return Answer(
                text="I couldn't find this in the course materials.",
                citations=[],
                abstained=True,
                retrieved=retrieved,
                reason="generator abstained",
            )

        return Answer(
            text=render_citations(raw, retrieved),
            citations=parse_citations(raw, retrieved),
            abstained=False,
            retrieved=retrieved,
        )
