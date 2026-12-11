"""Embedding models. All return L2-normalised float32 vectors, so dot product = cosine similarity.

HashingEmbedder   offline, no download, deterministic. Bag of words + character trigrams hashed
                  into a fixed-size vector. Weak, but good enough for tests and a smoke run.
SBERTEmbedder     a real sentence-transformers model (baseline: bge-small-en-v1.5). Stage 2 of
                  the plan fine-tunes this model and loads it from a local path the same way.
"""

from __future__ import annotations

import hashlib
import re
from typing import Protocol

import numpy as np

_TOKEN = re.compile(r"[a-z0-9]+")

# Common English words carry no topic signal and swamp a bag-of-words vector.
_STOPWORDS = set(
    "a an and are as at be by can do does for from has have how i if in is it its of on or "
    "that the this to under use used we what when where which why will with you your".split()
)


class Embedder(Protocol):
    name: str
    dim: int

    def embed(self, texts: list[str]) -> np.ndarray: ...


def _normalise(vectors: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return (vectors / norms).astype(np.float32)


class HashingEmbedder:
    def __init__(self, dim: int = 1024):
        self.dim = dim
        self.name = f"hashing-{dim}"

    def _features(self, text: str) -> list[tuple[str, float]]:
        """Whole words (weight 1) plus character trigrams (weight 0.2) so 'residual' ~ 'residuals'."""
        words = [w for w in _TOKEN.findall(text.lower()) if w not in _STOPWORDS]
        feats = [(w, 1.0) for w in words]
        for w in words:
            padded = f"#{w}#"
            feats.extend((padded[i : i + 3], 0.2) for i in range(len(padded) - 2))
        return feats

    def embed(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for row, text in enumerate(texts):
            for feat, weight in self._features(text):
                h = int.from_bytes(hashlib.md5(feat.encode()).digest()[:4], "little")
                out[row, h % self.dim] += weight
        out = np.log1p(out)  # dampen words that repeat a lot in one chunk
        return _normalise(out)


class SBERTEmbedder:
    """Needs `pip install -r requirements-ml.txt` (sentence-transformers + torch)."""

    # bge models want this prefix on queries (not on passages).
    QUERY_PREFIX = {"BAAI/bge-small-en-v1.5": "Represent this sentence for searching relevant passages: "}

    def __init__(self, model_name: str):
        from sentence_transformers import SentenceTransformer

        self.model = SentenceTransformer(model_name)
        self.name = model_name
        self.dim = self.model.get_sentence_embedding_dimension()
        self._query_prefix = self.QUERY_PREFIX.get(model_name, "")

    def embed(self, texts: list[str]) -> np.ndarray:
        vecs = self.model.encode(texts, normalize_embeddings=True, convert_to_numpy=True)
        return vecs.astype(np.float32)

    def embed_queries(self, texts: list[str]) -> np.ndarray:
        return self.embed([self._query_prefix + t for t in texts])


def embed_queries(embedder: Embedder, texts: list[str]) -> np.ndarray:
    """Use the query-specific path when the model has one."""
    fn = getattr(embedder, "embed_queries", None)
    return fn(texts) if fn else embedder.embed(texts)


def get_embedder(kind: str, model_name: str = "") -> Embedder:
    if kind == "hashing":
        return HashingEmbedder()
    if kind == "sbert":
        return SBERTEmbedder(model_name)
    raise ValueError(f"Unknown embedder: {kind!r} (expected 'hashing' or 'sbert')")
