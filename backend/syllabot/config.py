"""Settings, read from environment variables (and a local .env file if present)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # python-dotenv is optional
    pass

REPO_ROOT = Path(__file__).resolve().parents[2]


@dataclass
class Settings:
    # Where raw course files live (gitignored) and where the local index is saved.
    data_dir: Path = REPO_ROOT / "data"
    index_dir: Path = REPO_ROOT / "data" / "index"

    # "hashing" works offline with no downloads (good for tests and a first run).
    # "sbert" uses a real sentence-transformers model, see EMBEDDING_MODEL.
    embedder: str = "hashing"
    embedding_model: str = "BAAI/bge-small-en-v1.5"

    # "local" = numpy index saved to data/index. "pgvector" = Supabase Postgres (db_url).
    vector_store: str = "local"
    db_url: str = ""

    # "claude" calls the Anthropic API. "extractive" needs no key: it returns the top
    # chunks as the answer, so the whole pipeline can be tested without spending money.
    generator: str = "extractive"
    llm_model: str = "claude-opus-5-5"

    # LLM judge for eval answer accuracy / faithfulness (eval/eval.py only).
    # "none" = off (no API calls), "claude" = grade with judge_model. Needs ANTHROPIC_API_KEY.
    judge: str = "none"
    judge_model: str = "claude-opus-5-5"

    # Quest mode (gamified practice). The bank is written by `python -m syllabot quest-generate`
    # or by hand; progress is one JSON file. Both live in data/ so they stay out of git.
    # With no bank file yet, the API serves examples/quest_bank.example.json.
    quest_bank: Path = REPO_ROOT / "data" / "quest" / "bank.json"
    quest_progress: Path = REPO_ROOT / "data" / "quest" / "progress.json"
    # Where quest banks, progress and rooms are kept: "files" (data/, as above), "supabase"
    # (the SUPABASE_DB_URL database, for hosts whose disk is wiped on restart) or "auto":
    # supabase when the chunks are in Supabase too (vector_store=pgvector and db_url set).
    quest_store: str = "auto"
    # Rooms (one per exam, with sub-rooms per unit) live here, materials included.
    rooms_dir: Path = REPO_ROOT / "data" / "rooms"
    # Who writes quest questions: "offline" (fill-in-the-blank from the text, free) or "claude".
    quest_writer: str = "offline"
    # Self-check of generated questions against their sources: "heuristic" (free), "claude"
    # (the eval LLM judge, costs usage) or "none".
    quest_check: str = "heuristic"

    # Chunking
    chunk_size: int = 800        # characters
    chunk_overlap: int = 100

    # Retrieval + abstention gate 1 (tune this on the eval set!)
    # "dense" = embeddings only, "bm25" = keywords only, "hybrid" = both, merged with RRF.
    retriever: str = "dense"
    fusion_depth: int = 50   # hybrid: how deep each ranking goes before fusing
    rrf_k: int = 60          # hybrid: reciprocal rank fusion constant
    top_k: int = 5
    min_score: float = 0.15

    # --- Web API (deployment) ---
    # Browser origins allowed to call the API directly (comma-separated in the env var).
    cors_origins: tuple[str, ...] = ("http://localhost:3000",)
    # When set, /ask and /upload need "Authorization: Bearer <token>". Leave it empty only on
    # your own machine: a deployed backend without it lets anyone read your course chunks.
    api_token: str = ""
    # /upload stores whatever is sent. Turn it off on a public host and ingest from your
    # laptop with `python -m syllabot ingest` instead.
    allow_upload: bool = True
    max_upload_mb: int = 25

    @classmethod
    def from_env(cls) -> "Settings":
        s = cls()
        env = os.environ
        if "SYLLABOT_DATA_DIR" in env:
            s.data_dir = Path(env["SYLLABOT_DATA_DIR"])
            s.index_dir = s.data_dir / "index"
            s.quest_bank = s.data_dir / "quest" / "bank.json"
            s.quest_progress = s.data_dir / "quest" / "progress.json"
            s.rooms_dir = s.data_dir / "rooms"
        if "SYLLABOT_INDEX_DIR" in env:
            s.index_dir = Path(env["SYLLABOT_INDEX_DIR"])
        if "SYLLABOT_QUEST_BANK" in env:
            s.quest_bank = Path(env["SYLLABOT_QUEST_BANK"])
        if "SYLLABOT_QUEST_PROGRESS" in env:
            s.quest_progress = Path(env["SYLLABOT_QUEST_PROGRESS"])
        if "SYLLABOT_ROOMS_DIR" in env:
            s.rooms_dir = Path(env["SYLLABOT_ROOMS_DIR"])
        s.quest_store = env.get("SYLLABOT_QUEST_STORE", s.quest_store).strip().lower()
        s.quest_writer = env.get("SYLLABOT_QUEST_WRITER", s.quest_writer)
        s.quest_check = env.get("SYLLABOT_QUEST_CHECK", s.quest_check)
        s.embedder = env.get("SYLLABOT_EMBEDDER", s.embedder)
        s.embedding_model = env.get("SYLLABOT_EMBEDDING_MODEL", s.embedding_model)
        s.vector_store = env.get("SYLLABOT_VECTOR_STORE", s.vector_store)
        s.db_url = env.get("SUPABASE_DB_URL", s.db_url)
        s.generator = env.get("SYLLABOT_GENERATOR", s.generator)
        s.llm_model = env.get("SYLLABOT_LLM_MODEL", s.llm_model)
        s.judge = env.get("SYLLABOT_JUDGE", s.judge)
        s.judge_model = env.get("SYLLABOT_JUDGE_MODEL", s.judge_model)
        s.chunk_size = int(env.get("SYLLABOT_CHUNK_SIZE", s.chunk_size))
        s.chunk_overlap = int(env.get("SYLLABOT_CHUNK_OVERLAP", s.chunk_overlap))
        s.retriever = env.get("SYLLABOT_RETRIEVER", s.retriever)
        s.fusion_depth = int(env.get("SYLLABOT_FUSION_DEPTH", s.fusion_depth))
        s.rrf_k = int(env.get("SYLLABOT_RRF_K", s.rrf_k))
        s.top_k = int(env.get("SYLLABOT_TOP_K", s.top_k))
        s.min_score = float(env.get("SYLLABOT_MIN_SCORE", s.min_score))
        if "SYLLABOT_CORS_ORIGINS" in env:
            s.cors_origins = tuple(
                o.strip().rstrip("/") for o in env["SYLLABOT_CORS_ORIGINS"].split(",") if o.strip()
            )
        s.api_token = env.get("SYLLABOT_API_TOKEN", s.api_token).strip()
        if "SYLLABOT_ALLOW_UPLOAD" in env:
            s.allow_upload = _truthy(env["SYLLABOT_ALLOW_UPLOAD"])
        s.max_upload_mb = int(env.get("SYLLABOT_MAX_UPLOAD_MB", s.max_upload_mb))
        return s

    def quest_backend(self) -> str:
        """Where quest data lives, "files" or "supabase", with "auto" resolved."""
        if self.quest_store in ("files", "local"):
            return "files"
        if self.quest_store == "supabase":
            return "supabase"
        if self.quest_store != "auto":
            raise ValueError(f"SYLLABOT_QUEST_STORE must be files, supabase or auto, not {self.quest_store!r}")
        return "supabase" if self.vector_store == "pgvector" and self.db_url else "files"


def _truthy(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "on"}
