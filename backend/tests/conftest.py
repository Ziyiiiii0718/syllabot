from pathlib import Path

import pytest

from syllabot.config import Settings
from syllabot.embeddings import HashingEmbedder
from syllabot.generation import ExtractiveGenerator
from syllabot.pipeline import QAEngine, ingest_paths
from syllabot.store import LocalVectorStore

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE = REPO_ROOT / "examples" / "sample_notes.txt"


@pytest.fixture
def settings(tmp_path) -> Settings:
    s = Settings()
    s.data_dir = tmp_path
    s.index_dir = tmp_path / "index"
    return s


@pytest.fixture
def engine(settings) -> QAEngine:
    embedder = HashingEmbedder()
    store = LocalVectorStore(embedder_name=embedder.name)
    ingest_paths([SAMPLE], store, embedder, settings)
    return QAEngine(store, embedder, ExtractiveGenerator(), settings)


@pytest.fixture
def sample_pdf(tmp_path) -> Path:
    """A 3-page PDF: two text pages and one blank page (stands in for a handwritten page)."""
    import pymupdf

    path = tmp_path / "Lecture 1.pdf"
    doc = pymupdf.open()
    for text in ["The sample mean is the sum of the values divided by n.", "The sample variance divides by n - 1.", ""]:
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text)
    doc.save(path)
    doc.close()
    return path
