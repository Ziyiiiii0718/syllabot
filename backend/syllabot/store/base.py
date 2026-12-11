from __future__ import annotations

from typing import Protocol

import numpy as np

from syllabot.types import Chunk, RetrievedChunk


class VectorStore(Protocol):
    def add(self, chunks: list[Chunk], vectors: np.ndarray) -> None: ...

    def search(self, query_vector: np.ndarray, top_k: int) -> list[RetrievedChunk]: ...

    def __len__(self) -> int: ...
