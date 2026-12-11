from syllabot.ingest import chunk_page, chunk_pages, load_file
from syllabot.ingest.loaders import doc_id_from_path
from syllabot.types import Page

from conftest import SAMPLE


def test_doc_id_from_path(tmp_path):
    assert doc_id_from_path(tmp_path / "STATS 3A03" / "Lecture 5 - Regression.pdf") == "lecture_5_regression"


def test_text_file_keeps_page_numbers():
    pages = load_file(SAMPLE)
    assert [p.page for p in pages] == [1, 2, 3]
    assert all(p.doc_id == "sample_notes" for p in pages)
    assert "degrees of freedom" in pages[1].text


def test_pdf_pages_and_ocr_flag(sample_pdf):
    pages = load_file(sample_pdf)
    assert len(pages) == 3
    assert pages[0].doc_id == "lecture_1"
    assert "sample mean" in pages[0].text
    assert not pages[0].needs_ocr
    assert pages[2].needs_ocr and pages[2].text == ""


def test_chunks_stay_on_one_page_and_respect_size():
    long_para = "word " * 500  # 2500 chars, one paragraph
    page = Page(doc_id="d", page=7, text=f"Intro.\n\n{long_para}")
    chunks = chunk_page(page, chunk_size=800, overlap=100)
    assert len(chunks) >= 4
    assert all(c.page == 7 and c.doc_id == "d" for c in chunks)
    assert all(len(c.text) <= 800 for c in chunks)
    assert len({c.chunk_id for c in chunks}) == len(chunks)


def test_ocr_pages_are_not_chunked():
    pages = [Page("d", 1, "some text here " * 5), Page("d", 2, "", needs_ocr=True)]
    assert {c.page for c in chunk_pages(pages)} == {1}
