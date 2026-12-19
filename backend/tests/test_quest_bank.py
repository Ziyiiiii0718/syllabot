import json

import pytest

from syllabot.quest.bank import BankError, QuestionBank, check_answer, load_bank, parse_number
from conftest import REPO_ROOT

EXAMPLE = REPO_ROOT / "examples" / "quest_bank.example.json"


def test_example_bank_loads_and_hides_answers():
    bank = load_bank(EXAMPLE)
    assert [lv.kind for lv in bank.levels] == ["level", "level", "boss"]
    q = bank.question("L1-0")
    assert bank.level_of("L1-0").id == "L1"
    assert "answer" not in q.public() and q.public()["choices"] == q.choices
    assert q.sources[0].page == 1


def test_check_answer_mc_and_numeric():
    bank = load_bank(EXAMPLE)
    assert check_answer(bank.question("L1-0"), 1)
    assert not check_answer(bank.question("L1-0"), 0)
    assert not check_answer(bank.question("L1-0"), "nope")
    r2 = bank.question("B1-1")
    assert check_answer(r2, "0.75") and check_answer(r2, "3/4") and check_answer(r2, 0.7505)
    assert not check_answer(r2, "0.8") and not check_answer(r2, "")


@pytest.mark.parametrize("text,value", [("−0.5", -0.5), ("1/4", 0.25), ("1,000", 1000.0), (" 2.5 ", 2.5), ("x", None), ("1/0", None), ("inf", None)])
def test_parse_number(text, value):
    assert parse_number(text) == value


def bank_dict(**q):
    base = {"id": "a", "type": "mc", "prompt": "p", "choices": ["x", "y"], "answer": 0}
    base.update(q)
    return {"levels": [{"id": "L1", "questions": [base]}]}


@pytest.mark.parametrize(
    "bad",
    [
        {"answer": 2},
        {"answer": True},
        {"choices": ["only one"]},
        {"type": "essay"},
        {"type": "num", "answer": "7"},
        {"prompt": "  "},
    ],
)
def test_bad_questions_are_rejected(bad):
    with pytest.raises(BankError):
        QuestionBank.from_dict(bank_dict(**bad))


def test_duplicate_ids_rejected():
    d = bank_dict()
    d["levels"].append({"id": "L2", "questions": d["levels"][0]["questions"]})
    with pytest.raises(BankError):
        QuestionBank.from_dict(d)


def test_save_round_trip(tmp_path):
    bank = load_bank(EXAMPLE)
    out = tmp_path / "bank.json"
    bank.save(out)
    again = load_bank(out)
    assert json.loads(out.read_text(encoding="utf-8"))["course"] == bank.course
    assert again.question("B1-1").answer == 0.75
