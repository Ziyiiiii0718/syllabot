import importlib

from fastapi.testclient import TestClient

from conftest import SAMPLE


def test_upload_then_ask(tmp_path, monkeypatch):
    monkeypatch.setenv("SYLLABOT_DATA_DIR", str(tmp_path))
    import syllabot.api as api

    api = importlib.reload(api)  # pick up the env var
    client = TestClient(api.app)

    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/ready").json()["chunks"] == 0

    with SAMPLE.open("rb") as f:
        r = client.post("/upload", files={"file": ("sample_notes.txt", f, "text/plain")})
    assert r.status_code == 200 and r.json()["pages"] == 3

    r = client.post("/ask", json={"question": "What does R^2 measure?"})
    body = r.json()
    assert r.status_code == 200
    assert not body["abstained"]
    assert body["citations"][0]["page"] == 3

    assert client.post("/upload", files={"file": ("x.docx", b"hi", "application/octet-stream")}).status_code == 400
