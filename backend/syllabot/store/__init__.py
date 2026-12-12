from __future__ import annotations

from syllabot.config import Settings
from syllabot.store.base import VectorStore
from syllabot.store.local import LocalVectorStore


def open_store(settings: Settings, embedder_name: str, create: bool = True) -> VectorStore:
    """The store chosen by SYLLABOT_VECTOR_STORE ("local" or "pgvector").

    For "local", create=False raises FileNotFoundError when nothing has been ingested yet.
    """
    kind = settings.vector_store
    if kind == "local":
        try:
            return LocalVectorStore.load(settings.index_dir)
        except FileNotFoundError:
            if not create:
                raise
            return LocalVectorStore(embedder_name=embedder_name)
    if kind == "pgvector":
        from syllabot.store.pgvector import PgVectorStore

        return PgVectorStore(settings.db_url, embedder_name=embedder_name)
    raise ValueError(f"Unknown vector store: {kind!r} (expected 'local' or 'pgvector')")


__all__ = ["LocalVectorStore", "VectorStore", "open_store"]
