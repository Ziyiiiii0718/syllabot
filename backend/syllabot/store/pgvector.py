"""Supabase / pgvector store. Stage 1 of the plan (weeks 2-3).

Table layout is in supabase/schema.sql. To finish this:
  1. Create the Supabase project, enable the `vector` extension, run supabase/schema.sql.
  2. Put SUPABASE_DB_URL in .env (Project Settings -> Database -> connection string).
  3. `pip install "psycopg[binary]" pgvector` and fill in the three methods below.
  4. Run the same tests as LocalVectorStore against it (tests/test_store.py), then set
     SYLLABOT_VECTOR_STORE=pgvector.
"""

from __future__ import annotations

import numpy as np

from syllabot.types import Chunk, RetrievedChunk


class PgVectorStore:  # pragma: no cover - not implemented yet
    def __init__(self, db_url: str, embedder_name: str):
        self.db_url = db_url
        self.embedder_name = embedder_name

    def add(self, chunks: list[Chunk], vectors: np.ndarray) -> None:
        # INSERT ... ON CONFLICT (chunk_id) DO UPDATE, one transaction per document
        raise NotImplementedError

    def search(self, query_vector: np.ndarray, top_k: int) -> list[RetrievedChunk]:
        # SELECT ..., 1 - (embedding <=> %s) AS score FROM chunks
        # WHERE embedder = %s ORDER BY embedding <=> %s LIMIT %s
        raise NotImplementedError

    def __len__(self) -> int:
        raise NotImplementedError
