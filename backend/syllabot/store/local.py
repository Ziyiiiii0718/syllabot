"""A tiny numpy vector store, saved as two files in data/index/.

Brute-force cosine search is fine for a few thousand chunks (one course is ~1-3k).
It keeps the project runnable before Supabase is set up, and eval.py can use it to
compare embedding models quickly.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

import numpy as np

from syllabot.types import Chunk, RetrievedChunk


class LocalVectorStore:
    def __init__(self, embedder_name: str = ""):
        self.embedder_name = embedder_name
        self.chunks: list[Chunk] = []
        self.vectors = np.zeros((0, 0), dtype=np.float32)

    def __len__(self) -> int:
        return len(self.chunks)

    def add(self, chunks: list[Chunk], vectors: np.ndarray) -> None:
        if len(chunks) != len(vectors):
            raise ValueError("chunks and vectors must have the same length")
        if not chunks:
            return
        # Re-ingesting a document replaces its old chunks.
        new_docs = {c.doc_id for c in chunks}
        keep = [i for i, c in enumerate(self.chunks) if c.doc_id not in new_docs]
        self.chunks = [self.chunks[i] for i in keep] + list(chunks)
        old = self.vectors[keep] if len(self.vectors) else np.zeros((0, vectors.shape[1]), np.float32)
        self.vectors = np.vstack([old, vectors.astype(np.float32)])

    def search(self, query_vector: np.ndarray, top_k: int) -> list[RetrievedChunk]:
        if not self.chunks:
            return []
        scores = self.vectors @ query_vector.astype(np.float32)
        top = np.argsort(-scores)[:top_k]
        return [RetrievedChunk(chunk=self.chunks[i], score=float(scores[i])) for i in top]

    # --- persistence -------------------------------------------------------------
    def save(self, index_dir: Path) -> None:
        index_dir.mkdir(parents=True, exist_ok=True)
        np.save(index_dir / "vectors.npy", self.vectors)
        meta = {"embedder": self.embedder_name, "chunks": [asdict(c) for c in self.chunks]}
        (index_dir / "chunks.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")

    @classmethod
    def load(cls, index_dir: Path) -> "LocalVectorStore":
        meta_path = index_dir / "chunks.json"
        if not meta_path.exists():
            raise FileNotFoundError(f"No index at {index_dir}. Run `python -m syllabot ingest` first.")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        store = cls(embedder_name=meta.get("embedder", ""))
        store.chunks = [Chunk(**c) for c in meta["chunks"]]
        store.vectors = np.load(index_dir / "vectors.npy")
        return store
