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


class StubJudge:
    """Marks every answer correct except q003, which it can't grade."""

    name = "stub"

    def __init__(self):
        self.calls = []

    def grade(self, question, answer_key, answer, retrieved):
        from syllabot.judge import JudgeError, JudgeVerdict

        self.calls.append(question)
        if "funnel" in question:
            raise JudgeError("declined")
        return JudgeVerdict(correctness="correct", faithful=len(self.calls) % 2 == 1)


def test_evaluate_reports_bootstrap_cis(engine):
    res = evaluate(load_eval_set(EXAMPLE), engine)
    for name in ["recall@1", "recall@5", "mrr", "false_abstain_rate_answerable", "citation_precision"]:
        lo, hi = res.ci[name]
        value = res.retrieval.get(name, getattr(res, name, None))
        assert lo <= value <= hi
    assert res.answer_accuracy is None and "answer_accuracy" not in res.ci  # judge is off by default
    assert evaluate(load_eval_set(EXAMPLE), engine, n_bootstrap=0).ci == {}


def test_evaluate_with_judge(engine):
    judge = StubJudge()
    res = evaluate(load_eval_set(EXAMPLE), engine, judge=judge)
    # 5 answerable questions, none abstained with the extractive generator; one judge error
    assert len(judge.calls) == 5
    assert res.n_judged == 4 and res.n_judge_errors == 1
    assert res.answer_accuracy == 1.0
    assert res.faithfulness == 0.5
    assert "answer_accuracy" in res.ci and "faithfulness" in res.ci
    row = next(r for r in res.per_question if r["id"] == "q003")
    assert row["judge_error"] == "declined"


def test_judge_not_called_for_retrieval_only(engine):
    judge = StubJudge()
    res = evaluate(load_eval_set(EXAMPLE), engine, answer=False, judge=judge)
    assert judge.calls == [] and res.answer_accuracy is None
