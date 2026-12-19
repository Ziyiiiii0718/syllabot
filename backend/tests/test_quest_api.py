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
    assert r["reward"] == "奶茶" and r["progress"]["wrong_book"] == []

    assert client.post("/quest/study", json={"seconds": 120}).json()["progress"]["study_minutes"] == 2
    assert client.post("/quest/settings", json={"unlock_all": True}).json()["progress"]["unlock_all"]
