from syllabot.evaluation import evaluate, load_eval_set, mrr, recall_at_k

from conftest import REPO_ROOT

EXAMPLE = REPO_ROOT / "eval" / "questions.example.csv"


def test_metric_math():
    ranks = [1, 3, None, 2]
    assert recall_at_k(ranks, 1) == 0.25
    assert recall_at_k(ranks, 3) == 0.75
    assert abs(mrr(ranks) - (1 + 1 / 3 + 0 + 1 / 2) / 4) < 1e-9


def test_load_example_eval_set():
    items = load_eval_set(EXAMPLE)
    assert len(items) == 6
    assert sum(not i.answerable for i in items) == 1
    assert items[2].gold == {("sample_notes", 3)}
    assert {i.split for i in items} == {"dev", "test"}
    assert len(load_eval_set(EXAMPLE, split="test")) == 2


def test_evaluate_end_to_end(engine):
    items = load_eval_set(EXAMPLE)
    res = evaluate(items, engine)
    assert res.n == 6 and res.n_answerable == 5
    assert 0.0 <= res.retrieval["recall@1"] <= res.retrieval["recall@5"] <= 1.0
    assert res.retrieval["recall@5"] == 1.0  # only 3 pages, so top-5 always covers them
    assert len(res.per_question) == 6
