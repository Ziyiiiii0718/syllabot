from __future__ import annotations

from pathlib import Path
from typing import Protocol

import numpy as np

from syllabot.types import Chunk, RetrievedChunk


class VectorStore(Protocol):
    embedder_name: str

    def add(self, chunks: list[Chunk], vectors: np.ndarray) -> None: ...

    def search(self, query_vector: np.ndarray, top_k: int) -> list[RetrievedChunk]: ...

    def save(self, index_dir: Path) -> None: ...

    def __len__(self) -> int: ...
