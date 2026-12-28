from syllabot.quest.generate import build_bank, format_excerpts, parse_questions
from syllabot.types import Chunk


def chunk(doc, page, i=0, text="text"):
    return Chunk(chunk_id=f"{doc}:p{page}:c{i}", doc_id=doc, page=page, text=text)


class StubWriter:
    """Returns one good mc, one good num, and three bad questions for every document."""

    def __init__(self):
        self.calls = []

    def write(self, doc_id, excerpts, n):
        self.calls.append((doc_id, excerpts, n))
        good_mc = {"type": "mc", "prompt": "Pick", "choices": ["a", "b", "c"], "answer": 2, "tol": 0, "explanation": "e", "sources": ["S2", "[S2]"]}
        good_num = {"type": "num", "prompt": "How many?", "choices": [], "answer": 1.5, "tol": 0.01, "explanation": "e", "sources": ["S1"]}
        no_source = dict(good_mc, sources=[])
        bad_tag = dict(good_mc, sources=["S9"])
        bad_index = dict(good_mc, answer=5)
        return {"questions": [good_mc, no_source, good_num, bad_tag, bad_index]}


def test_parse_questions_keeps_only_grounded_valid_ones():
    chunks = [chunk("lec1", 1), chunk("lec1", 4)]
    qs, dropped = parse_questions(StubWriter().write("lec1", "", 5), chunks, "L1")
    assert dropped == 3
    assert [q.id for q in qs] == ["L1-0", "L1-1"]
    assert qs[0].answer == 2 and [(s.doc_id, s.page) for s in qs[0].sources] == [("lec1", 4)]
    assert qs[1].type == "num" and qs[1].choices == [] and qs[1].tol == 0.01


def test_build_bank_levels_then_bosses():
    chunks = [chunk("unit4_lec2", 3), chunk("unit4_lec1", 2), chunk("unit4_lec1", 1), chunk("practice_wls", 1, text="WLS")]
    writer = StubWriter()
    bank, report = build_bank(chunks, writer, per_level=5, course="STATS")
    assert [(lv.id, lv.kind, lv.title) for lv in bank.levels] == [
        ("L1", "level", "unit4_lec1"), ("L2", "level", "unit4_lec2"), ("B1", "boss", "practice_wls")]
    # one-chunk documents have no [S2], so their mc question is dropped as ungrounded
    assert report.levels == 3 and report.questions == 4 and report.dropped == 11
    # chunks are sent in page order and numbered from S1
    doc, excerpts, n = writer.calls[1]
    assert n == 5 and excerpts.index("[S1] (source: unit4_lec1, page 1)") < excerpts.index("[S2] (source: unit4_lec1, page 2)")
    assert bank.question("B1-0").sources[0].doc_id == "practice_wls"


def test_docs_with_no_valid_questions_are_reported():
    class Empty:
        def write(self, doc_id, excerpts, n):
            return {"questions": [{"type": "mc", "prompt": "x"}]}

    bank, report = build_bank([chunk("lec1", 1)], Empty())
    assert bank.levels == [] and report.skipped_docs == ["lec1"] and report.dropped == 1


def test_format_excerpts_numbers_from_one():
    assert format_excerpts([chunk("d", 7, text="hello")]) == "[S1] (source: d, page 7)\nhello"
