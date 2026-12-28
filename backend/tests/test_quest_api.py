import importlib

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SYLLABOT_DATA_DIR", str(tmp_path))   # no bank there -> example bank
    import syllabot.api as api

    api = importlib.reload(api)
    return TestClient(api.app)


def test_quest_flow(client):
    s = client.get("/quest/state").json()
    assert s["example_bank"] and [lv["unlocked"] for lv in s["levels"]] == [True, False, False]
    assert "answer" not in s["levels"][0]["questions"][0]

    r = client.post("/quest/answer", json={"question_id": "L1-0", "response": 1}).json()
    assert r["correct"] and r["coins_gained"] == 15 and r["sources"] == [{"doc_id": "sample_notes", "page": 1}]
    r = client.post("/quest/answer", json={"question_id": "L1-2", "response": "4"}).json()
    assert not r["correct"] and r["answer"] == 3 and r["progress"]["wrong_book"] == ["L1-2"]
    assert client.post("/quest/answer", json={"question_id": "nope", "response": 1}).status_code == 404

    r = client.post("/quest/finish", json={"level_id": "L1", "hearts_left": 2}).json()
    assert r["cleared"] and r["best_stars"] == 2
    assert client.get("/quest/state").json()["levels"][1]["unlocked"]

    g = client.post("/quest/goals", json={"kind": "correct", "target": 1, "reward": "奶茶"}).json()["progress"]["goals"][0]
    assert client.post(f"/quest/goals/{g['id']}/open").status_code == 400
    client.post("/quest/answer", json={"question_id": "L1-2", "response": "3", "review": True})
    r = client.post(f"/quest/goals/{g['id']}/open").json()
    assert r["reward"] == "奶茶" and r["progress"]["wrong_book"] == ["L1-2"]  # stays until its 1-day review is due

    assert client.post("/quest/study", json={"seconds": 120}).json()["progress"]["study_minutes"] == 2
    assert client.post("/quest/settings", json={"unlock_all": True}).json()["progress"]["unlock_all"]


def test_rooms_flow(client):
    from conftest import SAMPLE

    assert client.get("/rooms").json() == []
    room = client.post("/rooms", json={"name": "3A03 Final"}).json()
    assert room["id"] == "3a03-final"
    room = client.post("/rooms/3a03-final/subrooms", json={"name": "Unit 4"}).json()
    assert room["subrooms"][0]["id"] == "unit-4"
    assert client.get("/rooms/nope").status_code == 404
    assert client.get("/rooms/3a03-final/quest/state").json()["levels"] == []

    with SAMPLE.open("rb") as f:
        r = client.post("/rooms/3a03-final/subrooms/unit-4/materials", files={"file": ("notes.txt", f, "text/plain")})
    assert r.status_code == 200 and r.json()["room"]["subrooms"][0]["materials"] == ["notes.txt"]
    bad = client.post("/rooms/3a03-final/subrooms/unit-4/materials", files={"file": ("x.docx", b"hi", "application/octet-stream")})
    assert bad.status_code == 400

    gen = client.post("/rooms/3a03-final/subrooms/unit-4/generate", json={"per_level": 4}).json()
    assert gen["writer"] == "offline" and gen["check"] == "heuristic" and gen["questions"] > 0

    state = client.get("/rooms/3a03-final/quest/state").json()
    assert state["levels"][0]["group"] == "unit-4" and state["levels"][0]["unlocked"]
    qid = state["levels"][0]["questions"][0]["id"]
    r = client.post("/rooms/3a03-final/quest/answer", json={"question_id": qid, "response": 99}).json()
    assert not r["correct"] and r["progress"]["wrong_book"] == [qid] and r["progress"]["due_reviews"] == []
    # the room's progress is separate from the single quest's
    assert client.get("/quest/state").json()["progress"]["wrong_book"] == []
    assert client.delete("/rooms/3a03-final/subrooms/unit-4/materials/notes.txt").status_code == 200


def test_missing_bank_is_a_clear_404_not_a_500(tmp_path, monkeypatch):
    """A server with neither a bank nor the example bank (e.g. examples/ left out of an image)."""
    import syllabot.quest.api as quest_api

    monkeypatch.setenv("SYLLABOT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(quest_api, "EXAMPLE_BANK", tmp_path / "missing.json")
    import syllabot.api as api

    api = importlib.reload(api)
    client = TestClient(api.app, raise_server_exceptions=False)
    r = client.get("/quest/state")
    assert r.status_code == 404 and "question bank" in r.json()["detail"]
    assert client.get("/rooms").status_code == 200  # rooms don't need the global bank


def test_example_bank_is_in_the_docker_image():
    """The Dockerfile must copy examples/ so the quest page's fallback bank exists."""
    from conftest import REPO_ROOT

    dockerfile = (REPO_ROOT / "backend" / "Dockerfile").read_text()
    assert "COPY examples examples" in dockerfile
    ignored = (REPO_ROOT / ".dockerignore").read_text().split()
    assert "examples/" not in ignored and "examples" not in ignored
