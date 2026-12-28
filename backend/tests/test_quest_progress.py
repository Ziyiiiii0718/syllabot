from datetime import date, timedelta

import pytest

from syllabot.quest.progress import Progress, load_progress

D = date(2026, 12, 19)


def test_coins_wrong_book_and_review():
    p = Progress()
    out = p.record_answer("L1-0", True, today=D)
    assert out.coins_gained == 15 and p.coins == 15      # 10 + 5 first-time bonus
    assert p.record_answer("L1-0", True, today=D).coins_gained == 10
    out = p.record_answer("L1-1", False, today=D)
    assert out.coins_gained == 0 and out.in_wrong_book and p.wrong_book == ["L1-1"]
    p.record_answer("L1-1", False, today=D)
    assert p.wrong_book == ["L1-1"]                       # no duplicates
    out = p.record_answer("L1-1", True, review=True, today=D)
    assert out.coins_gained == 5 and p.wrong_book == ["L1-1"]   # not due yet: stays in the book
    assert (p.total_answered, p.total_correct) == (5, 3)
    assert p.attempts == {"L1-0": 2, "L1-1": 3}


def test_forgetting_curve_1_3_7_days():
    p = Progress()
    p.record_answer("q", False, today=D)
    assert p.due_reviews(today=D) == [] and p.due_reviews(today=D + timedelta(days=1)) == ["q"]
    day = D + timedelta(days=1)
    p.record_answer("q", True, review=True, today=day)          # passed the 1-day check
    assert p.reviews["q"].due == (day + timedelta(days=3)).isoformat()
    p.record_answer("q", True, review=True, today=day + timedelta(days=1))   # early: no change
    assert p.reviews["q"].stage == 1
    day += timedelta(days=3)
    p.record_answer("q", True, review=True, today=day)          # passed the 3-day check
    assert p.reviews["q"].due == (day + timedelta(days=7)).isoformat()
    p.record_answer("q", False, today=day + timedelta(days=2))  # missed again: back to 1 day
    assert p.reviews["q"].stage == 0
    day += timedelta(days=3)
    for gap in (0, 3, 7):
        day += timedelta(days=gap)
        p.record_answer("q", True, review=True, today=day)
    assert p.wrong_book == [] and p.reviews == {}


def test_due_reviews_most_overdue_first():
    p = Progress()
    p.record_answer("late", False, today=D - timedelta(days=5))
    p.record_answer("soon", False, today=D - timedelta(days=1))
    p.record_answer("new", False, today=D)
    assert p.due_reviews(today=D) == ["late", "soon"]


def test_levels_stars_unlock_and_revive():
    p = Progress()
    ids = ["L1", "L2", "B1"]
    assert p.unlocked(ids, "L1") and not p.unlocked(ids, "L2")
    assert not p.finish_level("L1", 0).cleared
    assert p.coins == 0
    res = p.finish_level("L1", 2)
    assert res.cleared and res.best_stars == 2 and p.coins == 30
    p.finish_level("L1", 3)
    assert p.levels["L1"].best_stars == 3 and p.coins == 30   # first-clear bonus only once
    p.finish_level("L1", 1)
    assert p.levels["L1"].best_stars == 3
    assert p.unlocked(ids, "L2") and not p.unlocked(ids, "B1")
    p.unlock_all = True
    assert p.unlocked(ids, "B1")
    assert p.revive() and p.coins == 0 and not p.revive()


def test_streak_and_daily_bonus():
    p = Progress()
    p.record_answer("a", True, today=D - timedelta(days=2))
    p.record_answer("a", True, today=D - timedelta(days=1))
    assert p.streak(today=D) == 2                          # today has no answer yet
    before = p.coins
    out = p.record_answer("a", False, today=D)
    assert p.streak(today=D) == 3 and out.streak_bonus == 15 and p.coins == before + 15
    assert p.record_answer("a", False, today=D).streak_bonus == 0   # once per day
    assert p.streak(today=D + timedelta(days=2)) == 0


def test_goals_and_chests():
    p = Progress()
    p.record_answer("x", True, today=D)                    # answered before the goal: doesn't count
    g = p.add_goal("correct", 2, "  买一杯奶茶  ", today=D)
    assert g.reward == "买一杯奶茶" and p.goal_value(g) == 0
    with pytest.raises(ValueError):
        p.open_chest(g.id, today=D)
    assert p.record_answer("y", True, today=D).goals_ready == []
    assert p.record_answer("z", True, today=D).goals_ready == [g.id]
    coins = p.coins
    assert p.open_chest(g.id, today=D).claimed and p.coins == coins + 50
    with pytest.raises(ValueError):
        p.open_chest(g.id, today=D)

    t = p.add_goal("minutes", 30, "看一集剧", today=D)
    p.add_study_seconds(29 * 60 + 59, today=D)
    assert not p.goal_ready(t)
    p.add_study_seconds(1, today=D)
    assert p.goal_ready(t) and p.days[D.isoformat()].seconds == 1800

    for bad in [("steps", 5, "x"), ("correct", 0, "x"), ("correct", 5, "   ")]:
        with pytest.raises(ValueError):
            p.add_goal(*bad)
    p.remove_goal(t.id)
    assert [x.id for x in p.goals] == [g.id]


def test_save_and_load(tmp_path):
    path = tmp_path / "quest" / "progress.json"
    assert load_progress(path).coins == 0
    p = Progress()
    p.record_answer("L1-0", False, today=D)
    p.finish_level("L1", 3)
    p.add_goal("correct", 10, "蛋糕", today=D)
    p.save(path)
    q = load_progress(path)
    assert q.to_dict() == p.to_dict()
    assert list(path.parent.iterdir()) == [path]           # no temp files left behind
