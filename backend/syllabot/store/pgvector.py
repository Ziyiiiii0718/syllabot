"""Supabase / pgvector store, with the same interface as LocalVectorStore.

Setup (details in the README):
  1. `pip install -r requirements-pg.txt`  (psycopg 3)
  2. Put SUPABASE_DB_URL in .env (Supabase -> Connect -> Session pooler connection string).
  3. `python -m syllabot init-db` (or paste supabase/schema.sql into the SQL editor).
  4. Set SYLLABOT_VECTOR_STORE=pgvector and run `python -m syllabot ingest`.

Vectors are sent as pgvector text literals ('[0.1,0.2,...]'::vector), so the only driver
dependency is psycopg; the `pgvector` Python package isn't needed.

Rows are keyed by (chunk_id, embedder): each embedding model sees only its own rows, so the
baseline and a fine-tuned model can share one database.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from syllabot.config import REPO_ROOT
from syllabot.types import Chunk, RetrievedChunk

SCHEMA_PATH = REPO_ROOT / "supabase" / "schema.sql"
CHECK_PATH = REPO_ROOT / "supabase" / "check.sql"


def to_vector_literal(vector: np.ndarray) -> str:
    """np.array([0.1, 0.2]) -> '[0.1,0.2]', the text form pgvector accepts."""
    return "[" + ",".join(f"{float(x):.7g}" for x in np.asarray(vector).ravel()) + "]"


def connect(db_url: str):
    import psycopg

    # prepare_threshold=None: no server-side prepared statements, so the Supabase
    # transaction pooler (port 6543) works as well as the session pooler.
    return psycopg.connect(db_url, prepare_threshold=None)


def init_db(db_url: str, schema_path: Path = SCHEMA_PATH) -> None:
    """Create the extension, tables and indexes (idempotent)."""
    with connect(db_url) as conn:
        conn.execute(schema_path.read_text(encoding="utf-8"))


def check_db(db_url: str, check_path: Path = CHECK_PATH) -> list[tuple[str, bool]]:
    """Run supabase/check.sql (read-only). Returns (check name, passed) rows."""
    with connect(db_url) as conn:
        rows = conn.execute(check_path.read_text(encoding="utf-8")).fetchall()
    return [(str(name), bool(ok)) for name, ok in rows]


class PgVectorStore:
    def __init__(self, db_url: str = "", embedder_name: str = "", conn=None):
        """Pass db_url to connect, or an open psycopg connection (tests do this)."""
        if conn is None and not db_url:
            raise ValueError(
                "SYLLABOT_VECTOR_STORE=pgvector needs SUPABASE_DB_URL (see .env.example)."
            )
        self.embedder_name = embedder_name
        if conn is None:
            conn = connect(db_url)
            exists = conn.execute("select to_regclass('chunks') is not null").fetchone()[0]
            conn.commit()
            if not exists:
                conn.close()
                raise RuntimeError("No `chunks` table in this database yet. Run `python -m syllabot init-db` first.")
        self.conn = conn

    def __len__(self) -> int:
        row = self.conn.execute(
            "select count(*) from chunks where embedder = %s", (self.embedder_name,)
        ).fetchone()
        self.conn.commit()
        return int(row[0])

    def add(self, chunks: list[Chunk], vectors: np.ndarray) -> None:
        """Insert chunks. Re-ingesting a document replaces its old chunks (for this embedder)."""
        if len(chunks) != len(vectors):
            raise ValueError("chunks and vectors must have the same length")
        if not chunks:
            return

        pages_per_doc: dict[str, int] = {}
        for c in chunks:
            pages_per_doc[c.doc_id] = max(pages_per_doc.get(c.doc_id, 0), c.page)

        rows = [
            (
                c.chunk_id,
                self.embedder_name,
                c.doc_id,
                c.page,
                c.text,
                json.dumps(c.metadata or {}),
                int(np.asarray(v).size),
                to_vector_literal(v),
            )
            for c, v in zip(chunks, vectors)
        ]

        # One transaction: either the whole batch lands or nothing changes.
        with self.conn.transaction():
            with self.conn.cursor() as cur:
                cur.executemany(
                    """
                    insert into documents (doc_id, title, num_pages) values (%s, %s, %s)
                    on conflict (doc_id) do update
                      set num_pages = greatest(coalesce(documents.num_pages, 0), excluded.num_pages)
                    """,
                    [(doc, doc, n) for doc, n in pages_per_doc.items()],
                )
                cur.execute(
                    "delete from chunks where embedder = %s and doc_id = any(%s)",
                    (self.embedder_name, list(pages_per_doc)),
                )
                cur.executemany(
                    """
                    insert into chunks (chunk_id, embedder, doc_id, page, content, metadata, dim, embedding)
                    values (%s, %s, %s, %s, %s, %s::jsonb, %s, %s::vector)
                    """,
                    rows,
                )

    def search(self, query_vector: np.ndarray, top_k: int) -> list[RetrievedChunk]:
        q = to_vector_literal(query_vector)
        rows = self.conn.execute(
            """
            select chunk_id, doc_id, page, content, metadata, 1 - (embedding <=> %s::vector) as score
            from chunks
            where embedder = %s and dim = %s
            order by embedding <=> %s::vector
            limit %s
            """,
            (q, self.embedder_name, int(np.asarray(query_vector).size), q, top_k),
        ).fetchall()
        self.conn.commit()
        return [
            RetrievedChunk(
                chunk=Chunk(chunk_id=cid, doc_id=doc, page=page, text=text, metadata=meta or {}),
                score=float(score),
            )
            for cid, doc, page, text, meta, score in rows
        ]

    def delete_document(self, doc_id: str) -> None:
        with self.conn.transaction():
            self.conn.execute(
                "delete from chunks where embedder = %s and doc_id = %s", (self.embedder_name, doc_id)
            )

    def save(self, index_dir: Path | None = None) -> None:
        """Nothing to do: every add() is already committed. Kept so callers can treat stores alike."""

    def close(self) -> None:
        self.conn.close()
