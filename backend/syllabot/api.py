"""FastAPI backend for the Next.js frontend.

Run:  uvicorn syllabot.api:app --reload --port 8000   (from the backend/ folder)
Docs: http://localhost:8000/docs

Deployed (see docs/DEPLOY_zh.md), three settings matter:
  SYLLABOT_API_TOKEN     /ask and /upload need "Authorization: Bearer <token>".
  SYLLABOT_CORS_ORIGINS  browser origins allowed to call the API directly.
  SYLLABOT_ALLOW_UPLOAD  false on a public host; ingest from your laptop instead.
"""

from __future__ import annotations

import hmac
import logging
import tempfile
from pathlib import Path

from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from syllabot import __version__
from syllabot.config import Settings
from syllabot.embeddings import get_embedder
from syllabot.generation import get_generator
from syllabot.ingest.loaders import SUPPORTED_SUFFIXES
from syllabot.pipeline import QAEngine, ingest_paths
from syllabot.store import open_store

log = logging.getLogger("syllabot.api")

settings = Settings.from_env()
app = FastAPI(title="Syllabot", version=__version__)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

if not settings.api_token:
    log.warning("SYLLABOT_API_TOKEN is not set: /ask and /upload are open. Fine on localhost only.")

_engine: QAEngine | None = None


def get_engine() -> QAEngine:
    """Open the store once; a local index starts empty if nothing has been ingested yet."""
    global _engine
    if _engine is None:
        embedder = get_embedder(settings.embedder, settings.embedding_model)
        store = open_store(settings, embedder.name)
        _engine = QAEngine(store, embedder, get_generator(settings.generator, settings.llm_model), settings)
    return _engine


def require_token(authorization: str = Header(default="")) -> None:
    """Bearer-token check. Does nothing when no token is configured (local development)."""
    if not settings.api_token:
        return
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(token.strip(), settings.api_token):
        raise HTTPException(status_code=401, detail="missing or wrong API token")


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
    """Liveness for the host's health check. Cheap, public, and says nothing about the content."""
    return {
        "status": "ok",
        "version": __version__,
        "vector_store": settings.vector_store,
        "auth": bool(settings.api_token),
        "upload": settings.allow_upload,
    }


@app.get("/ready", dependencies=[Depends(require_token)])
def ready():
    """Readiness: opens the store (and the database, for pgvector) and counts chunks."""
    try:
        engine = get_engine()
        return {"status": "ok", "chunks": len(engine.store), "embedder": engine.embedder.name}
    except Exception as exc:  # report, don't crash: the host shows this in its logs
        log.exception("store not ready")
        return JSONResponse(status_code=503, content={"status": "error", "detail": type(exc).__name__})


@app.post("/ask", response_model=AskResponse, dependencies=[Depends(require_token)])
def ask(req: AskRequest) -> AskResponse:
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="question is empty")
    if len(req.question) > 2000:
        raise HTTPException(status_code=400, detail="question is too long (2000 characters max)")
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


@app.post("/upload", dependencies=[Depends(require_token)])
async def upload(file: UploadFile = File(...)) -> dict:
    if not settings.allow_upload:
        raise HTTPException(
            status_code=403,
            detail="Uploads are off on this server. Ingest from your computer: python -m syllabot ingest",
        )
    name = Path(file.filename or "upload").name
    if Path(name).suffix.lower() not in SUPPORTED_SUFFIXES:
        raise HTTPException(status_code=400, detail=f"Unsupported file type. Use one of {sorted(SUPPORTED_SUFFIXES)}")
    limit = settings.max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(status_code=413, detail=f"File is larger than {settings.max_upload_mb} MB")
    engine = get_engine()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / name
        path.write_bytes(data)
        report = ingest_paths([path], engine.store, engine.embedder, settings)
    engine.store.save(settings.index_dir)
    return {"file": name, "pages": report.pages, "chunks": report.chunks, "pages_needing_ocr": len(report.ocr_pages)}
