"""Quest banks, progress and rooms in Postgres (SYLLABOT_QUEST_STORE=supabase).

Skipped unless SYLLABOT_TEST_DB_URL points at a scratch Postgres with pgvector, e.g.

    SYLLABOT_TEST_DB_URL=postgresql://postgres@localhost:5432/syllabot_test pytest tests/test_quest_supabase.py

Each test gets its own schema (dropped afterwards), so the real tables are never touched.
"""

from __future__ import annotations

import importlib
import os
import threading
import uuid
from urllib.parse import quote

import pytest

from syllabot.cli import main
from syllabot.quest.pgstore import MAIN, PgProgress, QuestDB, QuestStoreError
from syllabot.store.pgvector import check_db, connect, init_db

from conftest import REPO_ROOT

TEST_DB_URL = os.environ.get("SYLLABOT_TEST_DB_URL", "")
pytestmark = pytest.mark.skipif(not TEST_DB_URL, reason="set SYLLABOT_TEST_DB_URL to run against Postgres")

PAGE = """// DEMO question bank
window.QUEST_LEVELS = [
  { id: "L1", kind: "level", title: "One", qs: [
      { type: "mc", q: "Pick b", choices: ["a", "b"], answer: 1, exp: "b" },
      { type: "num", q: "2+2", answer: 4, tol: 0, exp: "4" } ] },
  { id: "L2", kind: "level", title: "Two", qs: [ { type: "num", q: "3*3", answer: 9, exp: "9" } ] }
];
"""


def _schema_url(schema: str, with_public: bool = True) -> str:
    """public stays on the path so the vector type (installed there) resolves."""
    path = f"{schema},public" if with_public else schema
    sep = "&" if "?" in TEST_DB_URL else "?"
    return f"{TEST_DB_URL}{sep}options={quote(f'-c search_path={path}')}"


@pytest.fixture
def scratch():
    """A database URL whose tables live in a fresh schema."""
    schema = f"quest_test_{uuid.uuid4().hex[:10]}"
    with connect(TEST_DB_URL) as conn:
        conn.execute(f"create schema {schema}")
    yield _schema_url(schema)
    with connect(TEST_DB_URL) as conn:
        conn.execute(f"drop schema {schema} cascade")


@pytest.fixture
def db_url(scratch):
    init_db(scratch)
    return scratch


@pytest.fixture
def client_for(tmp_path, monkeypatch, db_url):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    monkeypatch.setenv("SYLLABOT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SYLLABOT_VECTOR_STORE", "pgvector")
    monkeypatch.setenv("SUPABASE_DB_URL", db_url)
    monkeypatch.delenv("SYLLABOT_QUEST_STORE", raising=False)
    monkeypatch.delenv("SYLLABOT_API_TOKEN", raising=False)

    def make():
        import syllabot.api as api

        return TestClient(importlib.reload(api).app)

    return make


def test_init_db_twice_and_check(db_url):
    init_db(db_url)                                   # idempotent
    results = dict(check_db(db_url))
    assert all(results.values()), results
    assert {"quest_banks table exists", "quest_rooms: row level security on (REST API blocked)"} <= set(results)


def test_main_quest_lives_in_the_database(client_for, db_url, tmp_path, monkeypatch):
    client = client_for()
    assert client.get("/health").json()["quest_store"] == "supabase"
    assert client.get("/quest/state").json()["example_bank"]          # nothing uploaded yet

    js = tmp_path / "questions.js"
    js.write_text(PAGE, encoding="utf-8")
    monkeypatch.setenv("SUPABASE_DB_URL", db_url)
    assert main(["quest-upload", str(js)]) == 0

    s = client.get("/quest/state").json()                              # same app, no restart
    assert not s["example_bank"] and s["course"] == "DEMO"
    assert [lv["id"] for lv in s["levels"]] == ["L1", "L2"]
    r = client.post("/quest/answer", json={"question_id": "L1-1", "response": "5"}).json()
    assert not r["correct"] and r["progress"]["wrong_book"] == ["L1-1"]
    assert client.post("/quest/finish", json={"level_id": "L1", "hearts_left": 2}).json()["cleared"]

    # a restart (new app, empty disk) keeps the bank and the progress
    client = client_for()
    s = client.get("/quest/state").json()
    assert s["progress"]["wrong_book"] == ["L1-1"] and s["levels"][1]["unlocked"]
    assert not (tmp_path / "quest").exists()                           # nothing written to disk


def test_rooms_live_in_the_database(client_for, db_url, tmp_path, monkeypatch):
    client = client_for()
    room = client.post("/rooms", json={"name": "3A03 Final"}).json()
    assert room["id"] == "3a03-final"
    room = client.post("/rooms/3a03-final/subrooms", json={"name": "Unit 4"}).json()
    assert room["subrooms"][0]["id"] == "unit-4"
    up = client.post("/rooms/3a03-final/subrooms/unit-4/materials", files={"file": ("a.txt", b"x")})
    assert up.status_code == 400 and "quest-upload" in up.json()["detail"]
    assert client.post("/rooms/3a03-final/subrooms/unit-4/generate", json={}).status_code == 400
    assert client.get("/rooms/3a03-final/quest/state").json()["levels"] == []

    js = tmp_path / "questions.js"
    js.write_text(PAGE, encoding="utf-8")
    monkeypatch.setenv("SUPABASE_DB_URL", db_url)
    assert main(["quest-upload", str(js), "--room", "3A03 Final", "--subroom", "Unit 4"]) == 0
    assert main(["quest-upload", str(js), "--room", "Midterm 2", "--subroom", "Unit 5"]) == 0   # created

    s = client.get("/rooms/3a03-final/quest/state").json()             # picked up without a restart
    assert [lv["id"] for lv in s["levels"]] == ["unit-4:L1", "unit-4:L2"]
    r = client.post("/rooms/3a03-final/quest/answer", json={"question_id": "unit-4:L1-0", "response": 1}).json()
    assert r["correct"] and r["progress"]["total_correct"] == 1
    assert client.get("/quest/state").json()["progress"]["total_correct"] == 0   # rooms keep their own

    client = client_for()
    rooms = client.get("/rooms").json()
    assert [(r["id"], r["subrooms"][0]["questions"]) for r in rooms] == [("3a03-final", 3), ("midterm-2", 3)]
    assert client.get("/rooms/3a03-final/quest/state").json()["progress"]["total_correct"] == 1
    assert client.get("/rooms/nope/quest/state").status_code == 404


def test_progress_updates_do_not_overwrite_each_other(db_url):
    """Two server processes (two connections) answering at once: every answer is counted."""
    dbs = [QuestDB(db_url), QuestDB(db_url)]
    stores = [PgProgress(db, MAIN) for db in dbs]

    def play(store, n):
        for i in range(n):
            store.update(lambda p: (p.record_answer(f"q{i}", True), {})[1])

    threads = [threading.Thread(target=play, args=(s, 15)) for s in stores]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert stores[0].load().total_answered == 30
    for db in dbs:
        db.close()


def test_reconnects_after_the_connection_drops(db_url):
    db = QuestDB(db_url)
    db.put_bank(MAIN, {"course": "x", "levels": []})
    db._conn.close()                                   # the pooler closed it
    assert db.get_bank(MAIN) == {"course": "x", "levels": []}
    db.close()


def test_missing_tables_are_a_clear_503(scratch, tmp_path, monkeypatch):
    scratch = scratch.replace(quote(",public"), "")   # only the empty schema, even if public has the tables
    with pytest.raises(QuestStoreError, match="init-db"):
        QuestDB(scratch).get_bank(MAIN)
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    import syllabot.api as api

    monkeypatch.setenv("SYLLABOT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SYLLABOT_VECTOR_STORE", "pgvector")
    monkeypatch.setenv("SUPABASE_DB_URL", scratch)    # schema without the tables
    client = TestClient(importlib.reload(api).app)
    r = client.get("/quest/state")
    assert r.status_code == 503 and "init-db" in r.json()["detail"]
    assert client.get("/health").status_code == 200


def test_schema_file_is_what_init_db_runs():
    sql = (REPO_ROOT / "supabase" / "schema.sql").read_text()
    for table in ("quest_banks", "quest_progress", "quest_rooms"):
        assert f"create table if not exists {table}" in sql
        assert f"alter table {table}" in sql and "enable row level security" in sql
