"""FastAPI backend for the Next.js frontend.

Run:  uvicorn syllabot.api:app --reload --port 8000   (from the backend/ folder)
Docs: http://localhost:8000/docs

Deployed (see docs/DEPLOY_zh.md), three settings matter:
  SYLLABOT_API_TOKEN     /ask, /upload, /quest and /rooms need "Authorization: Bearer <token>".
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
from syllabot.quest.api import QuestError, QuestService, make_router
from syllabot.quest.api import bank_version as quest_bank_version
from syllabot.quest.pgstore import QuestStoreError
from syllabot.rooms import RoomError, open_room_store
from syllabot.store import open_store

log = logging.getLogger("syllabot.api")

settings = Settings.from_env()
app = FastAPI(title="Syllabot", version=__version__)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

if not settings.api_token:
    log.warning("SYLLABOT_API_TOKEN is not set: /ask, /upload, /quest and /rooms are open. Fine on localhost only.")

def require_token(authorization: str = Header(default="")) -> None:
    """Bearer-token check. Does nothing when no token is configured (local development)."""
    if not settings.api_token:
        return
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(token.strip(), settings.api_token):
        raise HTTPException(status_code=401, detail="missing or wrong API token")


Auth = [Depends(require_token)]

_engine: QAEngine | None = None

# Quest banks, progress and rooms: files under data/, or Supabase (see Settings.quest_store).
# The database is only reached on the first quest request, so a typo there can't stop /ask.
_quest_db = None
if settings.quest_backend() == "supabase":
    from syllabot.quest.pgstore import QuestDB

    _quest_db = QuestDB(settings.db_url)


@app.exception_handler(QuestStoreError)
def _quest_store_unavailable(request, exc: QuestStoreError):
    log.error("quest store: %s", exc)
    return JSONResponse(status_code=503, content={"detail": str(exc)})


# One QuestService per bank version: uploading a new bank (quest-upload) or regenerating a
# sub-room changes the version, and the next request picks the new bank up without a restart.
_quest: tuple[str, QuestService] | None = None


def get_quest() -> QuestService:
    global _quest
    version = quest_bank_version(settings, _quest_db)
    if _quest is None or _quest[0] != version:
        try:
            _quest = (version, QuestService.from_settings(settings, _quest_db))
        except QuestError as e:  # e.g. no bank in the image: a clear 404, not a 500
            raise HTTPException(e.status, e.detail) from None
    return _quest[1]


app.include_router(make_router(get_quest), dependencies=Auth)

# ---- rooms: one per exam, sub-rooms per unit, each room has its own quest -------------------
rooms = open_room_store(settings, _quest_db)
_room_quests: dict[str, tuple[str, QuestService]] = {}


def get_room_quest(room_id: str) -> QuestService:
    """FastAPI fills room_id from /rooms/{room_id}/quest. Cached per room (one lock each)."""
    try:
        version = rooms.version(room_id)
        cached = _room_quests.get(room_id)
        if cached is None or cached[0] != version:
            _room_quests[room_id] = (version, QuestService(rooms.bank(room_id), rooms.progress(room_id)))
    except RoomError as e:
        raise HTTPException(status_code=404, detail=str(e)) from None
    return _room_quests[room_id][1]


app.include_router(make_router(get_room_quest, prefix="/rooms/{room_id}/quest"), dependencies=Auth)


class NameIn(BaseModel):
    name: str


class GenerateIn(BaseModel):
    per_level: int = 8


def _room_call(fn):
    try:
        return fn()
    except RoomError as e:
        status = 404 if str(e).startswith(("unknown", "bad")) else 400
        raise HTTPException(status_code=status, detail=str(e)) from None


@app.get("/rooms", dependencies=Auth)
def list_rooms() -> list[dict]:
    return [rooms.summary(r.id) for r in rooms.list_rooms()]


@app.post("/rooms", dependencies=Auth)
def create_room(body: NameIn) -> dict:
    return _room_call(lambda: rooms.summary(rooms.create_room(body.name).id))


@app.get("/rooms/{room_id}", dependencies=Auth)
def get_room(room_id: str) -> dict:
    return _room_call(lambda: rooms.summary(room_id))


@app.post("/rooms/{room_id}/subrooms", dependencies=Auth)
def create_subroom(room_id: str, body: NameIn) -> dict:
    return _room_call(lambda: (rooms.create_subroom(room_id, body.name), rooms.summary(room_id))[1])


@app.post("/rooms/{room_id}/subrooms/{sub_id}/materials", dependencies=Auth)
async def add_material(room_id: str, sub_id: str, file: UploadFile = File(...)) -> dict:
    if not settings.allow_upload:
        raise HTTPException(status_code=403, detail="Uploads are off on this server.")
    data = await file.read()
    name = _room_call(lambda: rooms.add_material(room_id, sub_id, file.filename or "upload", data))
    return {"file": name, "room": rooms.summary(room_id)}


@app.delete("/rooms/{room_id}/subrooms/{sub_id}/materials/{filename}", dependencies=Auth)
def remove_material(room_id: str, sub_id: str, filename: str) -> dict:
    return _room_call(lambda: (rooms.remove_material(room_id, sub_id, filename), rooms.summary(room_id))[1])


@app.post("/rooms/{room_id}/subrooms/{sub_id}/generate", dependencies=Auth)
def generate_quest(room_id: str, sub_id: str, body: GenerateIn) -> dict:
    """Writes the sub-room's quest. With SYLLABOT_QUEST_WRITER=claude this calls the API (costs usage)."""
    from syllabot.quest.generate import get_writer
    from syllabot.quest.verify import get_checker

    per_level = max(1, min(body.per_level, 20))
    writer = get_writer(settings.quest_writer, settings.llm_model)
    checker = get_checker(settings.quest_check, settings.judge_model)
    gen = _room_call(lambda: rooms.generate(room_id, sub_id, writer, per_level, settings.chunk_size,
                                            settings.chunk_overlap, checker))
    _room_quests.pop(room_id, None)  # the room's bank changed
    return {
        "writer": settings.quest_writer,
        "files": gen.files,
        "pages": gen.pages,
        "pages_needing_ocr": len(gen.ocr_pages),
        "levels": gen.report.levels,
        "questions": gen.report.questions,
        "dropped": gen.report.dropped,
        "check": settings.quest_check,
        "rejected": [{"prompt": p, "reason": r} for p, r in gen.report.rejected],
        "skipped_docs": gen.report.skipped_docs,
        "room": rooms.summary(room_id),
    }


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
    """Liveness for the host's health check. Cheap, public, and says nothing about the content."""
    return {
        "status": "ok",
        "version": __version__,
        "vector_store": settings.vector_store,
        "auth": bool(settings.api_token),
        "upload": settings.allow_upload,
        "quest_store": settings.quest_backend(),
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
