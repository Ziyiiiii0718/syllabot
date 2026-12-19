"""Ranking chunks for a question: dense (embeddings), BM25 (keywords), or hybrid (both).

Lecture slides are full of exact terms (Box-Cox, heteroscedasticity, delta method) that a
small embedding model can blur, while keyword search misses paraphrases. Hybrid runs both and
merges the two rankings with reciprocal rank fusion (RRF): each chunk scores
sum(1 / (rrf_k + rank)) over the rankings it appears in, so a chunk near the top of either
list rises. RRF only looks at ranks, so the two score scales never need to be compared.

BM25 is built from the chunk texts of the local index, in memory (a course is a few thousand
chunks, so this takes well under a second).
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter

import numpy as np

from syllabot.embeddings import _STOPWORDS
from syllabot.types import Chunk, RetrievedChunk

_TOKEN = re.compile(r"[a-z0-9]+")
RETRIEVERS = ("dense", "bm25", "hybrid")


def tokenize(text: str) -> list[str]:
    """Lowercase words, with math letters folded to ASCII (NFKC turns 𝑌 into Y).

    A tiny stemmer drops a plural "s" so "residuals" matches "residual".
    """
    text = unicodedata.normalize("NFKC", text).lower()
    out = []
    for w in _TOKEN.findall(text):
        if w in _STOPWORDS:
            continue
        if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        out.append(w)
    return out


class BM25:
    """Okapi BM25 over a fixed list of chunks."""

    def __init__(self, chunks: list[Chunk], k1: float = 1.5, b: float = 0.75):
        self.chunks = chunks
        self.k1, self.b = k1, b
        self.docs = [Counter(tokenize(c.text)) for c in chunks]
        self.lengths = np.array([sum(d.values()) for d in self.docs], dtype=float)
        self.avg_len = float(self.lengths.mean()) if len(self.lengths) else 0.0
        df: Counter = Counter()
        for d in self.docs:
            df.update(d.keys())
        n = len(chunks)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, query: str) -> np.ndarray:
        out = np.zeros(len(self.docs))
        if not self.docs:
            return out
        norm = self.k1 * (1 - self.b + self.b * self.lengths / (self.avg_len or 1.0))
        for term in set(tokenize(query)):
            idf = self.idf.get(term)
            if idf is None:
                continue
            tf = np.array([d.get(term, 0) for d in self.docs], dtype=float)
            out += idf * tf * (self.k1 + 1) / (tf + norm)
        return out

    def search(self, query: str, top_k: int) -> list[RetrievedChunk]:
        s = self.scores(query)
        top = np.argsort(-s, kind="stable")[:top_k]
        return [RetrievedChunk(chunk=self.chunks[i], score=float(s[i])) for i in top]


def reciprocal_rank_fusion(rankings: list[list[RetrievedChunk]], top_k: int, rrf_k: int = 60) -> list[RetrievedChunk]:
    """Merge rankings. Returns each chunk once, with its fused score, best first."""
    fused: dict[str, float] = {}
    first_seen: dict[str, RetrievedChunk] = {}
    for ranking in rankings:
        for rank, r in enumerate(ranking, start=1):
            cid = r.chunk.chunk_id
            fused[cid] = fused.get(cid, 0.0) + 1.0 / (rrf_k + rank)
            first_seen.setdefault(cid, r)
    order = sorted(fused, key=lambda cid: -fused[cid])[:top_k]
    return [RetrievedChunk(chunk=first_seen[cid].chunk, score=fused[cid]) for cid in order]
