"""PgVectorStore tests.

The first group needs no database. The second group runs against a real Postgres with the
pgvector extension and is skipped unless SYLLABOT_TEST_DB_URL is set, e.g.

    SYLLABOT_TEST_DB_URL=postgresql://postgres@localhost:5432/syllabot_test pytest tests/test_pgvector.py

Point it at a scratch database (a local Postgres, or a separate Supabase project), not the
one holding your real index. Tests only touch rows they create, and delete them afterwards.
"""

from __future__ import annotations

import os
import uuid

import numpy as np
import pytest

from syllabot.config import Settings
from syllabot.embeddings import HashingEmbedder
from syllabot.generation import ExtractiveGenerator
from syllabot.pipeline import QAEngine, ingest_paths
from syllabot.store import open_store
from syllabot.store.pgvector import PgVectorStore, to_vector_literal
from syllabot.types import Chunk

from conftest import SAMPLE

TEST_DB_URL = os.environ.get("SYLLABOT_TEST_DB_URL", "")


# --- no database needed ---------------------------------------------------------------


def test_vector_literal():
    assert to_vector_literal(np.array([0.5, -1.0, 0.25], dtype=np.float32)) == "[0.5,-1,0.25]"


def test_settings_and_factory(monkeypatch):
    monkeypatch.setenv("SYLLABOT_VECTOR_STORE", "pgvector")
    monkeypatch.delenv("SUPABASE_DB_URL", raising=False)
    s = Settings.from_env()
    assert s.vector_store == "pgvector" and s.db_url == ""
    with pytest.raises(ValueError, match="SUPABASE_DB_URL"):
        open_store(s, "hashing-1024")

    s.vector_store = "nope"
    with pytest.raises(ValueError, match="Unknown vector store"):
        open_store(s, "hashing-1024")


class _FakeResult:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0]


class _FakeConn:
    """Records SQL and returns canned rows, so search() can be checked without Postgres."""

    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def execute(self, sql, params=()):
        self.calls.append((sql, params))
        return _FakeResult(self.rows)

    def commit(self):
        pass


def test_search_maps_rows_without_db():
    conn = _FakeConn([("lec1:p4:c0", "lec1", 4, "the slope", {"src": "pdf"}, 0.83)])
    store = PgVectorStore(embedder_name="hashing-1024", conn=conn)
    hits = store.search(np.ones(3, dtype=np.float32) / np.sqrt(3), top_k=2)

    assert len(hits) == 1
    assert hits[0].chunk.page == 4 and hits[0].chunk.doc_id == "lec1"
    assert hits[0].chunk.metadata == {"src": "pdf"}
    assert hits[0].score == pytest.approx(0.83)
    sql, params = conn.calls[0]
    assert "where embedder = %s and dim = %s" in sql
    assert params[1:3] == ("hashing-1024", 3) and params[-1] == 2


# --- real Postgres + pgvector ---------------------------------------------------------

live = pytest.mark.skipif(not TEST_DB_URL, reason="set SYLLABOT_TEST_DB_URL to run against Postgres")


@pytest.fixture
def pg():
    pytest.importorskip("psycopg")
    from syllabot.store.pgvector import connect, init_db

    init_db(TEST_DB_URL)
    tag = uuid.uuid4().hex[:8]
    conn = connect(TEST_DB_URL)
    yield conn, tag
    conn.rollback()
    with conn.transaction():
        conn.execute("delete from chunks where embedder like %s", (f"%-{tag}",))
        conn.execute("delete from documents where doc_id like %s", (f"%_{tag}",))
    conn.close()


def _chunks(doc_id, texts):
    return [Chunk(chunk_id=f"{doc_id}:p{i}:c0", doc_id=doc_id, page=i, text=t) for i, t in enumerate(texts, 1)]


@live
def test_live_add_search_reingest(pg):
    conn, tag = pg
    emb = HashingEmbedder()
    store = PgVectorStore(embedder_name=f"{emb.name}-{tag}", conn=conn)
    doc = f"lecture_{tag}"
    chunks = _chunks(doc, ["the slope of the regression line", "a recipe for banana bread"])
    chunks[0].metadata = {"kind": "slides"}
    store.add(chunks, emb.embed([c.text for c in chunks]))
    assert len(store) == 2

    top = store.search(emb.embed(["regression slope"])[0], top_k=2)
    assert [h.chunk.page for h in top] == [1, 2]
    assert top[0].score > top[1].score
    assert top[0].chunk.metadata == {"kind": "slides"}

    # Re-ingesting a document replaces its chunks instead of duplicating them.
    again = _chunks(doc, ["only one page now"])
    store.add(again, emb.embed([c.text for c in again]))
    assert len(store) == 1


@live
def test_live_embedders_are_kept_apart(pg):
    conn, tag = pg
    doc = f"notes_{tag}"
    chunks = _chunks(doc, ["sampling distribution of the mean"])
    small, big = HashingEmbedder(dim=64), HashingEmbedder(dim=1024)
    store_small = PgVectorStore(embedder_name=f"{small.name}-{tag}", conn=conn)
    store_big = PgVectorStore(embedder_name=f"{big.name}-{tag}", conn=conn)
    store_small.add(chunks, small.embed([c.text for c in chunks]))
    store_big.add(chunks, big.embed([c.text for c in chunks]))

    # Same chunk_id, different models and vector sizes, both stored and searchable.
    assert len(store_small) == 1 and len(store_big) == 1
    assert store_small.search(small.embed(["sampling"])[0], 5)[0].chunk.doc_id == doc
    assert store_big.search(big.embed(["sampling"])[0], 5)[0].chunk.doc_id == doc


@live
def test_live_end_to_end_answer_cites_page(pg, settings):
    conn, tag = pg
    emb = HashingEmbedder()
    store = PgVectorStore(embedder_name=f"{emb.name}-{tag}", conn=conn)

    # ingest the sample file under a unique doc id so the test can clean up after itself
    from syllabot.ingest import chunk_pages, load_file

    pages = load_file(SAMPLE)
    for p in pages:
        p.doc_id = f"sample_notes_{tag}"
    chunks = chunk_pages(pages, settings.chunk_size, settings.chunk_overlap)
    store.add(chunks, emb.embed([c.text for c in chunks]))

    class _Emb(HashingEmbedder):
        def __init__(self):
            super().__init__()
            self.name = f"{emb.name}-{tag}"

    engine = QAEngine(store, _Emb(), ExtractiveGenerator(), settings)
    ans = engine.ask("How many degrees of freedom does the t test for the slope have?")
    assert not ans.abstained
    assert ans.citations[0].page == 2


def test_ingest_paths_accepts_any_store(settings):
    """ingest_paths only uses add(); a minimal store stands in for pgvector."""

    class ListStore:
        embedder_name = "hashing-1024"

        def __init__(self):
            self.chunks = []

        def add(self, chunks, vectors):
            self.chunks.extend(chunks)

    store = ListStore()
    report = ingest_paths([SAMPLE], store, HashingEmbedder(), settings)
    assert report.chunks == len(store.chunks) > 0
