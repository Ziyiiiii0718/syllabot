import pytest

from syllabot.quest.api import QuestError, QuestService
from syllabot.quest.generate import OfflineQuestionWriter
from syllabot.quest.verify import HeuristicChecker
from syllabot.rooms import RoomError, RoomStore, safe_filename, slugify
from conftest import SAMPLE


def test_ids_and_filenames():
    assert slugify("3A03 Final") == "3a03-final"
    assert slugify("期末") == ""
    assert safe_filename("../../etc/Lecture 1.PDF") == "Lecture 1.pdf"
    with pytest.raises(RoomError):
        safe_filename("notes.docx")


def test_rooms_and_subrooms(tmp_path):
    store = RoomStore(tmp_path)
    assert store.list_rooms() == []
    room = store.create_room("  3A03   Final ")
    assert (room.id, room.name) == ("3a03-final", "3A03 Final")
    assert store.create_room("3A03 Final").id == "3a03-final-2"
    assert store.create_room("期末考试").id == "room-1"
    unit4 = store.create_subroom(room.id, "Unit 4")
    assert unit4.id == "unit-4" and store.create_subroom(room.id, "第四单元").id == "sub-1"
    assert [r.id for r in store.list_rooms()] == ["3a03-final", "3a03-final-2", "room-1"]
    with pytest.raises(RoomError):
        store.get("../etc")
    with pytest.raises(RoomError):
        store.create_subroom(room.id, "   ")
    with pytest.raises(RoomError):
        store.add_material(room.id, "nope", "a.txt", b"x")


def test_generate_a_room_quest_offline(tmp_path):
    store = RoomStore(tmp_path)
    room = store.create_room("3A03 Final")
    unit = store.create_subroom(room.id, "Unit 4")
    other = store.create_subroom(room.id, "Unit 5")
    with pytest.raises(RoomError):
        store.generate(room.id, unit.id, OfflineQuestionWriter())      # no files yet
    name = store.add_material(room.id, unit.id, "Regression notes.txt", SAMPLE.read_bytes())
    assert store.materials(room.id, unit.id) == [name]

    gen = store.generate(room.id, unit.id, OfflineQuestionWriter(), per_level=4, checker=HeuristicChecker())
    assert gen.files == 1 and gen.pages == 3 and gen.report.questions > 0
    bank = store.bank(room.id)
    assert bank.course == "3A03 Final"
    lv = bank.levels[0]
    assert lv.id.startswith("unit-4:") and lv.group == "unit-4"
    q = lv.questions[0]
    assert q.id.startswith("unit-4:") and q.verified_by == "heuristic" and q.sources[0].doc_id == "regression_notes"
    s = store.summary(room.id)
    assert s["subrooms"][0]["questions"] == gen.report.questions and s["subrooms"][1]["levels"] == 0

    # the room's quest: progress is per room, levels unlock in order inside each sub-room
    store.add_material(room.id, other.id, "more.txt", SAMPLE.read_bytes())
    store.generate(room.id, other.id, OfflineQuestionWriter(seed=1), per_level=4)
    svc = QuestService(store.bank(room.id), store.progress_path(room.id))
    state = svc.state()
    firsts = {}
    for level in state["levels"]:
        firsts.setdefault(level["group"], level["unlocked"])
    assert firsts == {"unit-4": True, "unit-5": True}
    qid = state["levels"][0]["questions"][0]["id"]
    out = svc.answer(qid, 99)
    assert not out["correct"] and out["progress"]["wrong_book"] == [qid]
    assert state["topics"][0]["group"] in ("unit-4", "unit-5")
    assert store.progress_path(room.id).exists()
    with pytest.raises(QuestError):
        svc.answer("nope", 1)

    store.remove_material(room.id, unit.id, name)
    assert store.materials(room.id, unit.id) == []
