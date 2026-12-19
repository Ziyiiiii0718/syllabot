from pathlib import Path

import pytest

from syllabot.config import Settings
from syllabot.evaluation import _parse_pages, load_eval_set
from syllabot.pipeline import QAEngine, ingest_dir
from syllabot.retrieval import BM25, reciprocal_rank_fusion, tokenize
from syllabot.stats import paired_bootstrap_diff
from syllabot.types import Chunk, RetrievedChunk

from conftest import REPO_ROOT


def _chunk(i: int, text: str) -> Chunk:
    return Chunk(chunk_id=f"d:p{i}:c0", doc_id="d", page=i, text=text)


def test_tokenize_folds_math_letters_and_plurals():
    assert tokenize("The 𝑌 residuals") == ["y", "residual"]
    assert "ss" not in tokenize("class")  # only a plural s is dropped


def test_bm25_ranks_the_keyword_match_first():
    chunks = [_chunk(1, "least squares slope estimate"), _chunk(2, "Box-Cox transformation of the response"),
              _chunk(3, "residual plots and outliers")]
    top = BM25(chunks).search("what is the box cox transformation", 3)
    assert top[0].chunk.page == 2
    assert top[0].score > top[1].score


def test_rrf_rewards_chunks_high_in_either_list():
    a, b, c = (RetrievedChunk(_chunk(i, str(i)), 0.0) for i in (1, 2, 3))
    fused = reciprocal_rank_fusion([[a, b, c], [c, b, a]], top_k=3)
    # a and c tie (1st + 3rd), b is 2nd in both: every score is 1/62 + 1/63 or 2/62
    assert {r.chunk.page for r in fused} == {1, 2, 3}
    assert len(fused) == 3 and len({r.chunk.chunk_id for r in fused}) == 3


@pytest.mark.parametrize("retriever", ["dense", "bm25", "hybrid"])
def test_engine_retrievers(tmp_path, retriever):
    s = Settings()
    s.index_dir = tmp_path
    s.retriever = retriever
    ingest_dir(REPO_ROOT / "examples", s)
    engine = QAEngine.from_settings(s)
    hits = engine.retrieve("degrees of freedom for the slope t test", top_k=3)
    assert hits and hits[0].chunk.doc_id == "sample_notes"
    assert not engine.ask("degrees of freedom for the slope t test").abstained


def test_unknown_retriever(tmp_path):
    s = Settings()
    s.index_dir = tmp_path
    ingest_dir(REPO_ROOT / "examples", s)
    s.retriever = "magic"
    with pytest.raises(ValueError):
        QAEngine.from_settings(s)


def test_gold_pages_in_other_documents(tmp_path):
    assert _parse_pages("12; 13;lecture_04:2") == ([12, 13], [("lecture_04", 2)])
    csv = tmp_path / "q.csv"
    csv.write_text("id,question,gold_doc,gold_pages,answerable\nq1,x?,lec3,9;lec4:2,yes\n", encoding="utf-8")
    assert load_eval_set(csv)[0].gold == {("lec3", 9), ("lec4", 2)}


def test_paired_bootstrap_diff():
    a = [0, 0, 1, 1, 0, 1, 0, 0]
    b = [1, 0, 1, 1, 1, 1, 1, 0]
    diff, lo, hi = paired_bootstrap_diff(a, b)
    assert diff == pytest.approx(3 / 8)
    assert 0 <= lo <= diff <= hi
    assert paired_bootstrap_diff(a, a)[1:] == (0.0, 0.0)
    assert paired_bootstrap_diff([], []) is None
    with pytest.raises(ValueError):
        paired_bootstrap_diff([1], [1, 0])
