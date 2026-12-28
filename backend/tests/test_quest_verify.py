from syllabot.judge import JudgeError, JudgeVerdict
from syllabot.quest.bank import Question
from syllabot.quest.generate import build_bank
from syllabot.quest.verify import HeuristicChecker, JudgeChecker, get_checker
from syllabot.types import Chunk

SRC = [Chunk("d:p1:c0", "d", 1, "Poisson counts have equal mean and variance, so the square root "
             "transformation stabilizes the variance. The weights were 10, 6, 2 and 1.")]


def mc(answer=1, choices=("log(Y)", "square root", "Y squared")):
    return Question(id="q", type="mc", prompt="Which transformation?", choices=list(choices), answer=answer)


def num(answer, prompt="What is the first weight?"):
    return Question(id="q", type="num", prompt=prompt, answer=answer, tol=0.01)


def test_heuristic_checker():
    c = HeuristicChecker()
    assert c.check(mc(1), SRC).ok
    assert not c.check(mc(2), SRC).ok                                  # "Y squared" isn't in the text
    assert not c.check(mc(1, ("square root", "Square  root", "log")), SRC).ok   # duplicate choices
    assert c.check(num(10), SRC).ok
    assert c.check(num(19, "Add the weights 10, 6, 2 and 1."), SRC).ok  # computed from given numbers
    assert not c.check(num(42), SRC).ok
    assert not c.check(mc(1), []).ok


class FakeJudge:
    name = "fake"

    def __init__(self, verdict=None, error=False):
        self.verdict, self.error, self.calls = verdict, error, []

    def grade(self, question, answer_key, answer, retrieved):
        self.calls.append((question, answer_key, answer, [r.chunk.text for r in retrieved]))
        if self.error:
            raise JudgeError("declined")
        return self.verdict


def test_judge_checker_uses_faithfulness():
    good = FakeJudge(JudgeVerdict("correct", True))
    assert JudgeChecker(good).check(mc(1), SRC).ok
    q, key, ans, texts = good.calls[0]
    assert "Choices: log(Y) | square root" in q and key == "square root" and "square root" in ans and texts == [SRC[0].text]
    assert not JudgeChecker(FakeJudge(JudgeVerdict("correct", False))).check(mc(1), SRC).ok
    assert not JudgeChecker(FakeJudge(JudgeVerdict("incorrect", True))).check(mc(1), SRC).ok
    assert not JudgeChecker(FakeJudge(error=True)).check(mc(1), SRC).ok


def test_build_bank_drops_questions_that_fail_the_check():
    class Writer:
        def write(self, doc_id, excerpts, n):
            q = {"type": "mc", "prompt": "Which?", "choices": ["log(Y)", "square root", "Y squared"], "tol": 0,
                 "explanation": "", "sources": ["S1"]}
            return {"questions": [dict(q, answer=2), dict(q, answer=1)]}

    bank, report = build_bank(SRC, Writer(), checker=HeuristicChecker())
    [q] = bank.levels[0].questions
    assert q.id == "L1-0" and q.answer == 1 and q.verified_by == "heuristic"
    assert len(report.rejected) == 1 and "not found" in report.rejected[0][1]


def test_get_checker():
    assert get_checker("none") is None
    assert get_checker("heuristic").name == "heuristic"
