"""Progress and reward rules for quest mode, kept as one JSON document: data/quest/progress.json
(FileProgress) or a row in Supabase (quest.pgstore.PgProgress).

The rules (same as the standalone quest page):
- correct answer: +10 coins, +5 more the first time that question is ever answered correctly
- wrong answer: the question goes into the wrong-answer book; in a level it also costs a heart
- the wrong-answer book follows a forgetting curve: a missed question is due again 1 day later;
  each correct answer on or after its due day moves it to the next gap (1 -> 3 -> 7 days), and
  passing the 7-day check takes it out of the book. Missing it again starts over at 1 day.
  Answering it right before it is due is fine practice but doesn't move it along.
- review mode (playing the wrong-answer book): no hearts, +5 coins
- a level is cleared if you finish it with at least one heart; stars = hearts left (max 3);
  first clear +30 coins. A level unlocks when the one before it is cleared (or unlock_all).
- daily streak: consecutive days with at least one answer; on the first answer of a day with a
  streak of 2+, bonus 5 x min(streak, 7) coins (once per day)
- goals: "correct" (answers right) or "minutes" (study time), counted from when the goal is set;
  when reached the chest can be opened, which shows the reward you wrote and gives +50 coins
- reviving after losing all hearts costs 30 coins

Every method takes an optional `today` so tests can control the calendar.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from pathlib import Path

COIN_CORRECT = 10
COIN_FIRST_CORRECT = 5
COIN_REVIEW = 5
COIN_FIRST_CLEAR = 30
COIN_CHEST = 50
REVIVE_COST = 30
MAX_HEARTS = 3
GOAL_KINDS = ("correct", "minutes")
REVIEW_GAPS = (1, 3, 7)    # days between reviews of a missed question


@dataclass
class Goal:
    id: str
    kind: str          # "correct" or "minutes"
    target: int
    reward: str        # written by the player, shown when the chest opens
    base: int          # total correct answers / study seconds when the goal was set
    created: str = ""
    claimed: bool = False
    claimed_on: str = ""


@dataclass
class LevelResult:
    cleared: bool = False
    best_stars: int = 0
    plays: int = 0


@dataclass
class ReviewItem:
    stage: int = 0     # index into REVIEW_GAPS of the gap now being waited out
    due: str = ""      # "YYYY-MM-DD": the day it should come back


@dataclass
class DayStats:
    answered: int = 0
    correct: int = 0
    seconds: int = 0


@dataclass
class AnswerOutcome:
    correct: bool
    coins_gained: int
    streak_bonus: int
    in_wrong_book: bool
    goals_ready: list[str]   # goals whose chest became openable with this answer


@dataclass
class Progress:
    coins: int = 0
    total_answered: int = 0
    total_correct: int = 0
    study_seconds: int = 0
    correct_counts: dict[str, int] = field(default_factory=dict)   # question id -> times correct
    wrong_book: list[str] = field(default_factory=list)            # question ids, oldest first
    reviews: dict[str, ReviewItem] = field(default_factory=dict)   # schedule for wrong_book ids
    attempts: dict[str, int] = field(default_factory=dict)         # question id -> times answered
    levels: dict[str, LevelResult] = field(default_factory=dict)
    days: dict[str, DayStats] = field(default_factory=dict)        # "YYYY-MM-DD" -> stats
    bonus_days: list[str] = field(default_factory=list)
    goals: list[Goal] = field(default_factory=list)
    unlock_all: bool = False

    # ---- answers -------------------------------------------------------------------------
    def record_answer(self, qid: str, correct: bool, review: bool = False, today: date | None = None) -> AnswerOutcome:
        was_ready = {g.id for g in self.goals if self.goal_ready(g)}
        day_key = (today or date.today()).isoformat()
        day = self.days.setdefault(day_key, DayStats())
        first_today = day.answered == 0
        day.answered += 1
        self.total_answered += 1
        self.attempts[qid] = self.attempts.get(qid, 0) + 1
        today_d = today or date.today()
        gained = 0
        if correct:
            day.correct += 1
            self.total_correct += 1
            if review:
                gained = COIN_REVIEW
            else:
                gained = COIN_CORRECT + (COIN_FIRST_CORRECT if self.correct_counts.get(qid, 0) == 0 else 0)
            self.correct_counts[qid] = self.correct_counts.get(qid, 0) + 1
            item = self.reviews.get(qid)
            if qid in self.wrong_book and item and item.due <= today_d.isoformat():
                item.stage += 1
                if item.stage >= len(REVIEW_GAPS):
                    self.wrong_book = [x for x in self.wrong_book if x != qid]
                    del self.reviews[qid]
                else:
                    item.due = (today_d + timedelta(days=REVIEW_GAPS[item.stage])).isoformat()
        else:
            if qid not in self.wrong_book:
                self.wrong_book.append(qid)
            self.reviews[qid] = ReviewItem(stage=0, due=(today_d + timedelta(days=REVIEW_GAPS[0])).isoformat())
        self.coins += gained

        bonus = 0
        if first_today and day_key not in self.bonus_days:
            s = self.streak(today)
            if s >= 2:
                bonus = 5 * min(s, 7)
                self.coins += bonus
                self.bonus_days.append(day_key)
        return AnswerOutcome(
            correct=correct,
            coins_gained=gained,
            streak_bonus=bonus,
            in_wrong_book=qid in self.wrong_book,
            goals_ready=[g.id for g in self.goals if self.goal_ready(g) and g.id not in was_ready],
        )

    def due_reviews(self, today: date | None = None) -> list[str]:
        """Wrong-book questions whose review day has come, the most overdue first."""
        day = (today or date.today()).isoformat()
        due = [q for q in self.wrong_book if q not in self.reviews or self.reviews[q].due <= day]
        return sorted(due, key=lambda q: self.reviews[q].due if q in self.reviews else "")

    # ---- levels --------------------------------------------------------------------------
    def finish_level(self, level_id: str, hearts_left: int) -> LevelResult:
        res = self.levels.setdefault(level_id, LevelResult())
        res.plays += 1
        if hearts_left > 0:
            if not res.cleared:
                self.coins += COIN_FIRST_CLEAR
            res.cleared = True
            res.best_stars = max(res.best_stars, min(hearts_left, MAX_HEARTS))
        return res

    def unlocked(self, level_ids: list[str], level_id: str) -> bool:
        i = level_ids.index(level_id)
        if self.unlock_all or i == 0:
            return True
        prev = self.levels.get(level_ids[i - 1])
        return bool(prev and prev.cleared)

    def revive(self) -> bool:
        if self.coins < REVIVE_COST:
            return False
        self.coins -= REVIVE_COST
        return True

    # ---- time and streak -----------------------------------------------------------------
    def add_study_seconds(self, seconds: int, today: date | None = None) -> None:
        seconds = max(0, int(seconds))
        self.study_seconds += seconds
        self.days.setdefault((today or date.today()).isoformat(), DayStats()).seconds += seconds

    def streak(self, today: date | None = None) -> int:
        """Consecutive days with at least one answer, ending today (or yesterday if today has none yet)."""
        d = today or date.today()
        if not (self.days.get(d.isoformat()) and self.days[d.isoformat()].answered):
            d -= timedelta(days=1)
        n = 0
        while self.days.get(d.isoformat()) and self.days[d.isoformat()].answered:
            n += 1
            d -= timedelta(days=1)
        return n

    # ---- goals and chests ----------------------------------------------------------------
    def add_goal(self, kind: str, target: int, reward: str, today: date | None = None) -> Goal:
        if kind not in GOAL_KINDS:
            raise ValueError(f"goal kind must be one of {GOAL_KINDS}")
        if int(target) <= 0:
            raise ValueError("target must be positive")
        reward = reward.strip()[:60]
        if not reward:
            raise ValueError("write a reward for yourself")
        goal = Goal(
            id=f"g{time.time_ns()}",
            kind=kind,
            target=int(target),
            reward=reward,
            base=self.study_seconds if kind == "minutes" else self.total_correct,
            created=(today or date.today()).isoformat(),
        )
        self.goals.append(goal)
        return goal

    def goal_value(self, g: Goal) -> int:
        if g.kind == "minutes":
            return max(0, (self.study_seconds - g.base) // 60)
        return max(0, self.total_correct - g.base)

    def goal_ready(self, g: Goal) -> bool:
        return not g.claimed and self.goal_value(g) >= g.target

    def open_chest(self, goal_id: str, today: date | None = None) -> Goal:
        g = next((g for g in self.goals if g.id == goal_id), None)
        if g is None:
            raise KeyError(f"unknown goal {goal_id!r}")
        if g.claimed:
            raise ValueError("this chest is already open")
        if not self.goal_ready(g):
            raise ValueError(f"not yet: {self.goal_value(g)}/{g.target}")
        g.claimed = True
        g.claimed_on = (today or date.today()).isoformat()
        self.coins += COIN_CHEST
        return g

    def remove_goal(self, goal_id: str) -> None:
        self.goals = [g for g in self.goals if g.id != goal_id]

    # ---- persistence ---------------------------------------------------------------------
    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Progress":
        p = cls()
        for k in ("coins", "total_answered", "total_correct", "study_seconds", "unlock_all"):
            if k in d:
                setattr(p, k, d[k])
        p.correct_counts = {str(k): int(v) for k, v in d.get("correct_counts", {}).items()}
        p.wrong_book = [str(x) for x in d.get("wrong_book", [])]
        p.reviews = {k: ReviewItem(**v) for k, v in d.get("reviews", {}).items()}
        p.attempts = {str(k): int(v) for k, v in d.get("attempts", {}).items()}
        p.levels = {k: LevelResult(**v) for k, v in d.get("levels", {}).items()}
        p.days = {k: DayStats(**v) for k, v in d.get("days", {}).items()}
        p.bonus_days = [str(x) for x in d.get("bonus_days", [])]
        p.goals = [Goal(**g) for g in d.get("goals", [])]
        return p

    def save(self, path: Path) -> None:
        """Write atomically so a crash mid-write can't corrupt the file."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".progress-", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)


class FileProgress:
    """Progress kept in one JSON file. QuestService talks to this or to quest.pgstore.PgProgress."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def load(self) -> Progress:
        return load_progress(self.path)

    def update(self, fn) -> tuple[Progress, dict]:
        """Load, let fn change it (fn returns what the caller wants back), save. The caller locks."""
        p = load_progress(self.path)
        out = fn(p)
        p.save(self.path)
        return p, out


def load_progress(path: Path) -> Progress:
    path = Path(path)
    if not path.exists():
        return Progress()
    return Progress.from_dict(json.loads(path.read_text(encoding="utf-8")))
