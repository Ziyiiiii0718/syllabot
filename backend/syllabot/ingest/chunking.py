"""Split pages into chunks. Chunks never cross a page boundary, so every chunk has one page number."""

from __future__ import annotations

import re

from syllabot.types import Chunk, Page

_PARAGRAPH_SPLIT = re.compile(r"\n\s*\n")


def chunk_page(page: Page, chunk_size: int = 800, overlap: int = 100) -> list[Chunk]:
    """Pack paragraphs into chunks of about `chunk_size` characters.

    A paragraph longer than chunk_size is cut into windows with `overlap` characters shared
    between neighbours, so a sentence that straddles a cut is still findable.
    """
    if overlap >= chunk_size:
        raise ValueError("overlap must be smaller than chunk_size")

    paragraphs = [p.strip() for p in _PARAGRAPH_SPLIT.split(page.text) if p.strip()]
    pieces: list[str] = []
    for para in paragraphs:
        if len(para) <= chunk_size:
            pieces.append(para)
        else:
            step = chunk_size - overlap
            pieces.extend(para[i : i + chunk_size] for i in range(0, len(para), step) if para[i : i + chunk_size].strip())

    chunks_text: list[str] = []
    current = ""
    for piece in pieces:
        if current and len(current) + 2 + len(piece) > chunk_size:
            chunks_text.append(current)
            current = piece
        else:
            current = f"{current}\n\n{piece}" if current else piece
    if current:
        chunks_text.append(current)

    return [
        Chunk(
            chunk_id=f"{page.doc_id}:p{page.page}:c{i}",
            doc_id=page.doc_id,
            page=page.page,
            text=text,
        )
        for i, text in enumerate(chunks_text)
    ]


def chunk_pages(pages: list[Page], chunk_size: int = 800, overlap: int = 100) -> list[Chunk]:
    chunks: list[Chunk] = []
    for page in pages:
        if page.needs_ocr or not page.text:
            continue
        chunks.extend(chunk_page(page, chunk_size, overlap))
    return chunks
