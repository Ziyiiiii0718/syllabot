from syllabot.generation import ABSTAIN_TOKEN, parse_citations, render_citations
from syllabot.types import Chunk, RetrievedChunk


def test_answer_has_page_citation(engine):
    ans = engine.ask("How many degrees of freedom does the t test for the slope have?")
    assert not ans.abstained
    assert ans.citations and ans.citations[0].page == 2
    assert "[sample_notes, p.2]" in ans.text


def test_gate1_abstains_on_unrelated_question(engine):
    engine.settings.min_score = 0.99
    ans = engine.ask("What is the capital of France?")
    assert ans.abstained and "min_score" in ans.reason


def test_gate2_abstains_when_generator_says_so(engine):
    class Refuser:
        def generate(self, question, retrieved):
            return ABSTAIN_TOKEN

    engine.generator = Refuser()
    ans = engine.ask("What is the slope estimate?")
    assert ans.abstained and ans.reason == "generator abstained"


def test_citation_tags_map_to_pages():
    retrieved = [
        RetrievedChunk(Chunk("x:p3:c0", "x", 3, "..."), 0.9),
        RetrievedChunk(Chunk("y:p8:c0", "y", 8, "..."), 0.8),
    ]
    text = "First fact [S2]. Second fact [S1][S2]. Bad tag [S9]."
    assert [(c.doc_id, c.page) for c in parse_citations(text, retrieved)] == [("y", 8), ("x", 3)]
    assert render_citations(text, retrieved) == "First fact [y, p.8]. Second fact [x, p.3][y, p.8]. Bad tag ."
