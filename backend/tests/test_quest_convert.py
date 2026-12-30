"""Reading the quest page's questions.js and quest-upload's file handling. No database needed."""

import json

import pytest

from syllabot.cli import main
from syllabot.config import Settings
from syllabot.quest.bank import BankError, check_answer
from syllabot.quest.convert import bank_from_quest_page, load_bank_file, parse_quest_page

from conftest import REPO_ROOT

PAGE = r"""// DEMO 101 question bank for the Syllabot quest page.
/* not course material */
window.QUEST_LEVELS = [
  {
    id: "L1", kind: "level", title: "入门", en: "Basics", src: "Lec 1",
    qs: [
      { type: "mc", q: "Pick 'b' (it's \"two\")", choices: ["a", 'b', "c\u00e9",], answer: 1,
        exp: "b is right // not a comment", src: "Lec 1 · p.3" },
      { type: "num", q: "1/4 = ?", answer: .25, tol: 1e-3, exp: "" },
    ],
  },
  { id: "BA", kind: "boss", title: "Boss", en: "boss", qs: [ { type: "num", q: "−2?", answer: -2, exp: "x" } ] },
];
"""


def test_parse_js_literal():
    levels = parse_quest_page(PAGE)
    assert [lv["id"] for lv in levels] == ["L1", "BA"]
    q0, q1 = levels[0]["qs"]
    assert q0["q"] == "Pick 'b' (it's \"two\")" and q0["choices"] == ["a", "b", "cé"]
    assert q0["exp"] == "b is right // not a comment"
    assert q1["answer"] == 0.25 and q1["tol"] == 0.001 and isinstance(levels[1]["qs"][0]["answer"], int)


def test_convert_to_backend_bank():
    bank = bank_from_quest_page(parse_quest_page(PAGE), course="DEMO")
    assert bank.course == "DEMO"
    assert [(lv.id, lv.kind, lv.title) for lv in bank.levels] == [("L1", "level", "入门 · Basics"), ("BA", "boss", "Boss")]
    q = bank.question("L1-0")
    assert q.type == "mc" and q.answer == 1 and q.explanation == "b is right // not a comment\n来源：Lec 1 · p.3"
    assert q.sources == []                       # the page's sources have no page numbers
    assert check_answer(bank.question("L1-1"), "1/4") and check_answer(bank.question("BA-0"), "−2")


def test_load_bank_file_js_and_json(tmp_path):
    js = tmp_path / "questions.js"
    js.write_text(PAGE, encoding="utf-8")
    bank = load_bank_file(js)
    assert bank.course == "DEMO 101"             # from the file's first comment
    out = tmp_path / "bank.json"
    bank.save(out)
    again = load_bank_file(out, course="Renamed")
    assert again.course == "Renamed" and again.to_dict()["levels"] == bank.to_dict()["levels"]
    example = load_bank_file(REPO_ROOT / "examples" / "quest_bank.example.json")
    assert example.levels and example.question("L1-0").sources


@pytest.mark.parametrize("text,msg", [
    ("const x = 1;", "QUEST_LEVELS"),
    ('window.QUEST_LEVELS = [{ id: "L1", qs: [{ type: "mc", q: "?", choices: ["a", "b"], answer: 5 }] }];', "index"),
    ('window.QUEST_LEVELS = [{ id: "L1", qs: [{ type: "mc", q: "?", choices: ["a", "b"] answer: 1 }] }];', "line 1"),
    ('window.QUEST_LEVELS = [{ id: "L1", qs: [{ type: "num", q: "unclosed }] }];', "string"),
])
def test_bad_files_are_clear_errors(tmp_path, text, msg):
    path = tmp_path / "questions.js"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(BankError, match=msg):
        load_bank_file(path)


def test_cli_dry_run_writes_converted_bank(tmp_path, capsys):
    js = tmp_path / "questions.js"
    js.write_text(PAGE, encoding="utf-8")
    out = tmp_path / "bank.json"
    assert main(["quest-upload", str(js), "--dry-run", "--out", str(out)]) == 0
    assert "Read 3 questions in 2 levels" in capsys.readouterr().out
    assert json.loads(out.read_text(encoding="utf-8"))["levels"][0]["questions"][0]["id"] == "L1-0"


def test_cli_needs_db_url_and_both_room_flags(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("SUPABASE_DB_URL", raising=False)
    js = tmp_path / "questions.js"
    js.write_text(PAGE, encoding="utf-8")
    assert main(["quest-upload", str(js)]) == 1
    assert "SUPABASE_DB_URL" in capsys.readouterr().out
    assert main(["quest-upload", str(js), "--room", "Final"]) == 1
    assert main(["quest-upload", str(tmp_path / "missing.js")]) == 1


def test_quest_store_setting(monkeypatch):
    s = Settings()
    assert s.quest_backend() == "files"
    s.vector_store, s.db_url = "pgvector", "postgresql://x"
    assert s.quest_backend() == "supabase"      # auto: quest data follows the chunks
    s.quest_store = "files"
    assert s.quest_backend() == "files"
    s.quest_store = "nope"
    with pytest.raises(ValueError):
        s.quest_backend()
    monkeypatch.setenv("SYLLABOT_QUEST_STORE", " Supabase ")
    assert Settings.from_env().quest_backend() == "supabase"
