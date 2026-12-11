"""Turn files into pages of text, keeping (doc_id, page) for citations.

Supported now:
  - .pdf  (PyMuPDF, one Page per PDF page)
  - .txt / .md  (split on form-feed characters or "=== page N ===" markers, else one page)

Handwritten notes (e.g. Notability exports) are PDFs with no text layer. Those pages come
back with needs_ocr=True and empty text, so they are visible in `syllabot ingest` output instead
of silently disappearing. OCR (or a vision model) plugs in through `ocr_page` later.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable, Iterable

from syllabot.types import Page

SUPPORTED_SUFFIXES = {".pdf", ".txt", ".md"}

# A page with fewer real characters than this is treated as "no text layer".
MIN_TEXT_CHARS = 20

_PAGE_MARKER = re.compile(r"^=+\s*page\s+(\d+)\s*=+\s*$", re.IGNORECASE | re.MULTILINE)


def doc_id_from_path(path: Path) -> str:
    """'data/raw/STATS 3A03/Lecture 5.pdf' -> 'lecture_5'. Stable and URL-safe."""
    stem = path.stem.lower()
    stem = re.sub(r"[^a-z0-9]+", "_", stem).strip("_")
    return stem or "doc"


def load_pdf(path: Path, doc_id: str | None = None, ocr: Callable | None = None) -> list[Page]:
    import pymupdf

    doc_id = doc_id or doc_id_from_path(path)
    pages: list[Page] = []
    with pymupdf.open(path) as pdf:
        for i, pdf_page in enumerate(pdf, start=1):
            text = pdf_page.get_text("text").strip()
            needs_ocr = len(text.replace(" ", "")) < MIN_TEXT_CHARS
            if needs_ocr and ocr is not None:
                text = ocr(pdf_page).strip()
                needs_ocr = len(text) < MIN_TEXT_CHARS
            pages.append(Page(doc_id=doc_id, page=i, text=text, needs_ocr=needs_ocr))
    return pages


def load_text(path: Path, doc_id: str | None = None) -> list[Page]:
    doc_id = doc_id or doc_id_from_path(path)
    raw = path.read_text(encoding="utf-8", errors="replace")

    if _PAGE_MARKER.search(raw):
        parts = _PAGE_MARKER.split(raw)
        # split() gives [before, num, text, num, text, ...]
        pages = [
            Page(doc_id=doc_id, page=int(num), text=text.strip())
            for num, text in zip(parts[1::2], parts[2::2])
        ]
    elif "\f" in raw:
        pages = [Page(doc_id=doc_id, page=i, text=t.strip()) for i, t in enumerate(raw.split("\f"), 1)]
    else:
        pages = [Page(doc_id=doc_id, page=1, text=raw.strip())]
    return [p for p in pages if p.text]


def ocr_page(pdf_page) -> str:  # pragma: no cover - placeholder
    """TODO (handwritten notes): render the page to an image and run OCR or a vision model.

    Options to try and compare on the eval set:
      1. pytesseract on pdf_page.get_pixmap(dpi=200)   (free, weak on handwriting + math)
      2. Claude vision: send the page image, ask for a faithful transcription in LaTeX/Markdown
    Keep whatever you pick behind this one function so eval.py can compare them.
    """
    raise NotImplementedError("OCR for handwritten pages is not implemented yet")


def load_file(path: Path, ocr: Callable | None = None) -> list[Page]:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return load_pdf(path, ocr=ocr)
    if suffix in {".txt", ".md"}:
        return load_text(path)
    raise ValueError(f"Unsupported file type: {path.name}")


def iter_files(root: Path) -> Iterable[Path]:
    """All supported files under root, skipping the index folder and hidden files."""
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES and not p.name.startswith("."):
            if "index" in p.relative_to(root).parts:
                continue
            yield p
