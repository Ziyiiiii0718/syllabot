"""FastAPI backend for the Next.js frontend.

Run:  uvicorn syllabot.api:app --reload --port 8000   (from the backend/ folder)
Docs: http://localhost:8000/docs
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from syllabot.config import Settings
from syllabot.embeddings import get_embedder
from syllabot.generation import get_generator
from syllabot.ingest.loaders import SUPPORTED_SUFFIXES
from syllabot.pipeline import QAEngine, ingest_paths
from syllabot.quest.api import QuestService, make_router
from syllabot.store import open_store

settings = Settings.from_env()
app = FastAPI(title="Syllabot", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_engine: QAEngine | None = None
_quest: QuestService | None = None


def get_quest() -> QuestService:
    global _quest
    if _quest is None:
        _quest = QuestService.from_settings(settings)
    return _quest


app.include_router(make_router(get_quest))


def get_engine() -> QAEngine:
    """Open the store once; a local index starts empty if nothing has been ingested yet."""
    global _engine
    if _engine is None:
        embedder = get_embedder(settings.embedder, settings.embedding_model)
        store = open_store(settings, embedder.name)
        _engine = QAEngine(store, embedder, get_generator(settings.generator, settings.llm_model), settings)
    return _engine


class AskRequest(BaseModel):
    question: str


class CitationOut(BaseModel):
    doc_id: str
    page: int


class SourceOut(BaseModel):
    doc_id: str
    page: int
    score: float
    text: str


class AskResponse(BaseModel):
    answer: str
    abstained: bool
    citations: list[CitationOut]
    sources: list[SourceOut]


@app.get("/health")
def health() -> dict:
    engine = get_engine()
    return {"status": "ok", "chunks": len(engine.store), "embedder": engine.embedder.name}


@app.post("/ask", response_model=AskResponse)
def ask(req: AskRequest) -> AskResponse:
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="question is empty")
    ans = get_engine().ask(req.question)
    return AskResponse(
        answer=ans.text,
        abstained=ans.abstained,
        citations=[CitationOut(doc_id=c.doc_id, page=c.page) for c in ans.citations],
        sources=[
            SourceOut(doc_id=r.chunk.doc_id, page=r.chunk.page, score=r.score, text=r.chunk.text)
            for r in ans.retrieved
        ],
    )


@app.post("/upload")
async def upload(file: UploadFile = File(...)) -> dict:
    name = Path(file.filename or "upload").name
    if Path(name).suffix.lower() not in SUPPORTED_SUFFIXES:
        raise HTTPException(status_code=400, detail=f"Unsupported file type. Use one of {sorted(SUPPORTED_SUFFIXES)}")
    engine = get_engine()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / name
        path.write_bytes(await file.read())
        report = ingest_paths([path], engine.store, engine.embedder, settings)
    engine.store.save(settings.index_dir)
    return {"file": name, "pages": report.pages, "chunks": report.chunks, "pages_needing_ocr": len(report.ocr_pages)}
