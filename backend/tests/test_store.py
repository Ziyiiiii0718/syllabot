import numpy as np

from syllabot.embeddings import HashingEmbedder
from syllabot.store import LocalVectorStore
from syllabot.types import Chunk


def make_chunks(doc_id, texts):
    return [Chunk(chunk_id=f"{doc_id}:p{i}:c0", doc_id=doc_id, page=i, text=t) for i, t in enumerate(texts, 1)]


def test_embeddings_are_normalised():
    v = HashingEmbedder().embed(["hello world", "regression slope"])
    assert np.allclose(np.linalg.norm(v, axis=1), 1.0, atol=1e-5)


def test_search_save_load_and_reingest(tmp_path):
    emb = HashingEmbedder()
    store = LocalVectorStore(emb.name)
    chunks = make_chunks("a", ["the slope of the regression line", "a recipe for banana bread"])
    store.add(chunks, emb.embed([c.text for c in chunks]))

    top = store.search(emb.embed(["regression slope"])[0], top_k=1)[0]
    assert top.chunk.page == 1

    store.save(tmp_path)
    loaded = LocalVectorStore.load(tmp_path)
    assert len(loaded) == 2 and loaded.embedder_name == emb.name

    # Re-ingesting doc "a" replaces its chunks instead of duplicating them.
    again = make_chunks("a", ["only one page now"])
    loaded.add(again, emb.embed([c.text for c in again]))
    assert len(loaded) == 1
