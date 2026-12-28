"""Deployment settings: API token, CORS origins, upload switch, health/ready endpoints."""

from __future__ import annotations

import importlib

import pytest
from fastapi.testclient import TestClient

from conftest import SAMPLE
from syllabot.config import Settings

TOKEN = "test-token-123"


def make_client(monkeypatch, tmp_path, **env) -> TestClient:
    monkeypatch.setenv("SYLLABOT_DATA_DIR", str(tmp_path))
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    import syllabot.api as api

    api = importlib.reload(api)  # Settings are read at import time
    return TestClient(api.app)


def auth(token: str = TOKEN) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_settings_from_env(monkeypatch):
    monkeypatch.setenv("SYLLABOT_CORS_ORIGINS", "https://a.vercel.app/, http://localhost:3000 ,")
    monkeypatch.setenv("SYLLABOT_API_TOKEN", "  abc  ")
    monkeypatch.setenv("SYLLABOT_ALLOW_UPLOAD", "false")
    monkeypatch.setenv("SYLLABOT_MAX_UPLOAD_MB", "5")
    s = Settings.from_env()
    assert s.cors_origins == ("https://a.vercel.app", "http://localhost:3000")
    assert s.api_token == "abc"
    assert s.allow_upload is False
    assert s.max_upload_mb == 5


def test_defaults_are_local_dev(monkeypatch):
    for key in ["SYLLABOT_CORS_ORIGINS", "SYLLABOT_API_TOKEN", "SYLLABOT_ALLOW_UPLOAD"]:
        monkeypatch.delenv(key, raising=False)
    s = Settings.from_env()
    assert s.cors_origins == ("http://localhost:3000",)
    assert s.api_token == ""
    assert s.allow_upload is True


def test_health_is_public_and_cheap(monkeypatch, tmp_path):
    client = make_client(monkeypatch, tmp_path, SYLLABOT_API_TOKEN=TOKEN)
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["auth"] is True
    assert "chunks" not in body  # nothing about the content without the token


def test_token_required(monkeypatch, tmp_path):
    client = make_client(monkeypatch, tmp_path, SYLLABOT_API_TOKEN=TOKEN)
    q = {"question": "What does R^2 measure?"}
    assert client.post("/ask", json=q).status_code == 401
    assert client.post("/ask", json=q, headers=auth("wrong")).status_code == 401
    assert client.get("/ready").status_code == 401
    assert client.post("/ask", json=q, headers=auth()).status_code == 200
    assert client.get("/ready", headers=auth()).json()["chunks"] == 0


def test_upload_needs_token_and_can_be_turned_off(monkeypatch, tmp_path):
    client = make_client(monkeypatch, tmp_path, SYLLABOT_API_TOKEN=TOKEN, SYLLABOT_ALLOW_UPLOAD="false")
    with SAMPLE.open("rb") as f:
        files = {"file": ("sample_notes.txt", f.read(), "text/plain")}
    assert client.post("/upload", files=files).status_code == 401
    r = client.post("/upload", files=files, headers=auth())
    assert r.status_code == 403 and "ingest" in r.json()["detail"]


def test_upload_size_limit(monkeypatch, tmp_path):
    client = make_client(monkeypatch, tmp_path, SYLLABOT_MAX_UPLOAD_MB="1")
    big = b"x" * (1024 * 1024 + 10)
    assert client.post("/upload", files={"file": ("big.txt", big, "text/plain")}).status_code == 413


def test_cors_only_for_configured_origins(monkeypatch, tmp_path):
    client = make_client(monkeypatch, tmp_path, SYLLABOT_CORS_ORIGINS="https://syllabot.vercel.app")
    pre = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "authorization,content-type"}
    ok = client.options("/ask", headers={"Origin": "https://syllabot.vercel.app", **pre})
    assert ok.headers.get("access-control-allow-origin") == "https://syllabot.vercel.app"
    bad = client.options("/ask", headers={"Origin": "https://evil.example", **pre})
    assert "access-control-allow-origin" not in bad.headers


def test_ready_reports_503_when_store_fails(monkeypatch, tmp_path):
    client = make_client(monkeypatch, tmp_path, SYLLABOT_VECTOR_STORE="pgvector", SUPABASE_DB_URL="")
    r = client.get("/ready")
    assert r.status_code == 503 and r.json()["status"] == "error"
    assert client.get("/health").status_code == 200  # liveness doesn't depend on the database


@pytest.fixture(autouse=True)
def _reload_api_after(monkeypatch):
    """Other test files import syllabot.api with default settings; restore them afterwards."""
    yield
    monkeypatch.undo()
    import syllabot.api as api

    importlib.reload(api)


def test_quest_and_rooms_need_token(monkeypatch, tmp_path):
    pytest.importorskip("fastapi")
    import importlib

    from fastapi.testclient import TestClient

    monkeypatch.setenv("SYLLABOT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SYLLABOT_API_TOKEN", "secret")
    monkeypatch.setenv("SYLLABOT_ALLOW_UPLOAD", "false")
    import syllabot.api as api

    client = TestClient(importlib.reload(api).app)
    for path in ("/quest/state", "/rooms"):
        assert client.get(path).status_code == 401
        assert client.get(path, headers={"Authorization": "Bearer secret"}).status_code == 200
    auth = {"Authorization": "Bearer secret"}
    room = client.post("/rooms", json={"name": "3A03 Final"}, headers=auth).json()
    sub = client.post(f"/rooms/{room['id']}/subrooms", json={"name": "Unit 4"}, headers=auth).json()
    sub_id = sub["subrooms"][0]["id"]
    r = client.post(f"/rooms/{room['id']}/subrooms/{sub_id}/materials", headers=auth,
                    files={"file": ("a.txt", b"hello", "text/plain")})
    assert r.status_code == 403
