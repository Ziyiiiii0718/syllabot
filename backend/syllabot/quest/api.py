"""Quest mode over HTTP.

QuestService does the work (pure Python, tested without FastAPI). make_router() wraps it in
FastAPI routes; it is mounted twice by syllabot.api:
  /quest/...                      the single quest: the bank uploaded to Supabase or
                                  data/quest/bank.json (see Settings.quest_store), else the example bank
  /rooms/{room_id}/quest/...      a room's quest, built from its sub-rooms

The server keeps the answers: state() sends questions without answers, and answer() checks a
response and returns the explanation. Hearts are per run, so the page tracks them and reports
how many were left in finish().
"""

from __future__ import annotations

from pathlib import Path
from threading import Lock
from typing import Callable, Literal, Protocol

from pydantic import BaseModel, Field

from syllabot.config import REPO_ROOT, Settings
from syllabot.quest.bank import QuestionBank, check_answer, load_bank
from syllabot.quest.progress import FileProgress, Progress

EXAMPLE_BANK = REPO_ROOT / "examples" / "quest_bank.example.json"


class QuestError(Exception):
    """Maps to an HTTP error: status 400 (bad request) or 404 (unknown id)."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


class ProgressStore(Protocol):
    def load(self) -> Progress: ...
    def update(self, fn: Callable[[Progress], dict]) -> tuple[Progress, dict]: ...


def _example_bank(settings: Settings) -> QuestionBank:
    if not EXAMPLE_BANK.exists():
        where = "in Supabase" if settings.quest_backend() == "supabase" else f"at {settings.quest_bank.name}"
        raise QuestError(
            404,
            f"No question bank {where} (and no example bank on this server). "
            "Upload one with `python -m syllabot quest-upload`, make one with `quest-generate`, or use a room.",
        )
    return load_bank(EXAMPLE_BANK)


def bank_version(settings: Settings, db=None) -> str:
    """Changes when the /quest bank changes, so the API can reload it without a restart."""
    if settings.quest_backend() == "supabase":
        from syllabot.quest.pgstore import MAIN, QuestDB

        return "db:" + (db or QuestDB(settings.db_url)).bank_version(MAIN)
    path = settings.quest_bank
    return f"file:{path.stat().st_mtime_ns}" if path.exists() else "example"


def summary(p: Progress, bank: QuestionBank | None = None) -> dict:
    wrong = list(p.wrong_book)
    if bank is not None:  # questions can disappear when a sub-room's quest is regenerated
        known = {q.id for lv in bank.levels for q in lv.questions}
        wrong = [q for q in wrong if q in known]
    return {
        "due_reviews": [q for q in p.due_reviews() if q in wrong],
        "coins": p.coins,
        "streak": p.streak(),
        "total_correct": p.total_correct,
        "total_answered": p.total_answered,
        "study_minutes": p.study_seconds // 60,
        "wrong_book": wrong,
        "unlock_all": p.unlock_all,
        "goals": [{**g.__dict__, "value": p.goal_value(g), "ready": p.goal_ready(g)} for g in p.goals],
    }


def weak_topics(p: Progress, bank: QuestionBank) -> list[dict]:
    """One row per level (a lecture or practice set): accuracy so far and questions still in the
    wrong-answer book, weakest first. Levels never played come last."""
    rows = []
    for lv in bank.levels:
        ids = [q.id for q in lv.questions]
        attempts = sum(p.attempts.get(q, 0) for q in ids)
        correct = sum(p.correct_counts.get(q, 0) for q in ids)
        rows.append({
            "level_id": lv.id,
            "title": lv.title,
            "group": lv.group,
            "attempts": attempts,
            "accuracy": round(correct / attempts, 3) if attempts else None,
            "in_wrong_book": sum(1 for q in ids if q in p.wrong_book),
            "questions": len(ids),
        })
    return sorted(rows, key=lambda r: (r["accuracy"] is None, r["accuracy"] or 0, -r["in_wrong_book"]))


class QuestService:
    """A bank plus its progress (a JSON file or a row in Supabase), with a lock so two requests
    in this process can't interleave a read-modify-write."""

    def __init__(self, bank: QuestionBank, progress: "ProgressStore | Path | str", example: bool = False):
        self.bank = bank
        self.example = example
        self.progress = FileProgress(progress) if isinstance(progress, (str, Path)) else progress
        self.lock = Lock()

    @classmethod
    def from_settings(cls, settings: Settings, db=None) -> "QuestService":
        """The /quest page's bank: the uploaded one (Supabase) or data/quest/bank.json (files);
        the example bank if there is none yet."""
        if settings.quest_backend() == "supabase":
            from syllabot.quest.pgstore import MAIN, PgProgress, QuestDB

            db = db or QuestDB(settings.db_url)
            data = db.get_bank(MAIN)
            progress = PgProgress(db, MAIN)
            if data is not None:
                return cls(QuestionBank.from_dict(data), progress)
            return cls(_example_bank(settings), progress, example=True)
        if settings.quest_bank.exists():
            return cls(load_bank(settings.quest_bank), settings.quest_progress)
        return cls(_example_bank(settings), settings.quest_progress, example=True)

    def _update(self, fn: Callable[[Progress], dict]) -> dict:
        with self.lock:
            p, out = self.progress.update(fn)
        out["progress"] = summary(p, self.bank)
        return out

    def state(self) -> dict:
        p = self.progress.load()
        groups: dict[str, list[str]] = {}
        for lv in self.bank.levels:
            groups.setdefault(lv.group, []).append(lv.id)
        return {
            "course": self.bank.course,
            "example_bank": self.example,
            "levels": [
                {
                    "id": lv.id,
                    "title": lv.title,
                    "kind": lv.kind,
                    "group": lv.group,
                    "unlocked": p.unlocked(groups[lv.group], lv.id),
                    "cleared": lv.id in p.levels and p.levels[lv.id].cleared,
                    "stars": p.levels[lv.id].best_stars if lv.id in p.levels else 0,
                    "questions": [q.public() for q in lv.questions],
                }
                for lv in self.bank.levels
            ],
            "topics": weak_topics(p, self.bank),
            "progress": summary(p, self.bank),
        }

    def answer(self, question_id: str, response, review: bool = False) -> dict:
        try:
            q = self.bank.question(question_id)
        except KeyError:
            raise QuestError(404, "unknown question") from None
        ok = check_answer(q, response)

        def fn(p: Progress) -> dict:
            out = p.record_answer(q.id, ok, review=review)
            return {
                "correct": ok,
                "answer": q.answer,
                "choices": q.choices,
                "explanation": q.explanation,
                "sources": [s.__dict__ for s in q.sources],
                "coins_gained": out.coins_gained,
                "streak_bonus": out.streak_bonus,
                "goals_ready": out.goals_ready,
            }

        return self._update(fn)

    def finish(self, level_id: str, hearts_left: int) -> dict:
        try:
            self.bank.level(level_id)
        except KeyError:
            raise QuestError(404, "unknown level") from None
        if not 0 <= hearts_left <= 3:
            raise QuestError(400, "hearts_left must be 0..3")

        def fn(p: Progress) -> dict:
            res = p.finish_level(level_id, hearts_left)
            return {"cleared": res.cleared, "best_stars": res.best_stars}

        return self._update(fn)

    def revive(self) -> dict:
        def fn(p: Progress) -> dict:
            if not p.revive():
                raise QuestError(400, "not enough coins")
            return {}

        return self._update(fn)

    def study(self, seconds: int) -> dict:
        if not 0 <= seconds <= 3600:
            raise QuestError(400, "seconds must be 0..3600")
        return self._update(lambda p: (p.add_study_seconds(seconds), {})[1])

    def add_goal(self, kind: str, target: int, reward: str) -> dict:
        def fn(p: Progress) -> dict:
            try:
                p.add_goal(kind, target, reward)
            except ValueError as e:
                raise QuestError(400, str(e)) from None
            return {}

        return self._update(fn)

    def remove_goal(self, goal_id: str) -> dict:
        return self._update(lambda p: (p.remove_goal(goal_id), {})[1])

    def open_chest(self, goal_id: str) -> dict:
        def fn(p: Progress) -> dict:
            try:
                g = p.open_chest(goal_id)
            except KeyError:
                raise QuestError(404, "unknown goal") from None
            except ValueError as e:
                raise QuestError(400, str(e)) from None
            return {"reward": g.reward}

        return self._update(fn)

    def set_unlock_all(self, on: bool) -> dict:
        def fn(p: Progress) -> dict:
            p.unlock_all = bool(on)
            return {}

        return self._update(fn)


# Request bodies. Kept at module level: with `from __future__ import annotations`, FastAPI
# can only resolve body types it can find in the module, otherwise it reads them as query params.
class AnswerIn(BaseModel):
    question_id: str
    response: int | float | str
    review: bool = False

class FinishIn(BaseModel):
    level_id: str
    hearts_left: int = Field(ge=0, le=3)

class GoalIn(BaseModel):
    kind: Literal["correct", "minutes"]
    target: int = Field(gt=0, le=100000)
    reward: str = Field(min_length=1, max_length=60)

class StudyIn(BaseModel):
    seconds: int = Field(ge=0, le=3600)

class SettingsIn(BaseModel):
    unlock_all: bool


def make_router(get_service: Callable, prefix: str = "/quest"):
    """get_service is a FastAPI dependency returning the QuestService (it may take path params,
    e.g. room_id, which FastAPI fills from the prefix)."""
    from fastapi import APIRouter, Depends, HTTPException
    def call(fn):
        try:
            return fn()
        except QuestError as e:
            raise HTTPException(e.status, e.detail) from None

    r = APIRouter(prefix=prefix, tags=["quest"])
    Svc = Depends(get_service)

    @r.get("/state")
    def state(svc: QuestService = Svc) -> dict:
        return svc.state()

    @r.post("/answer")
    def answer(body: AnswerIn, svc: QuestService = Svc) -> dict:
        return call(lambda: svc.answer(body.question_id, body.response, body.review))

    @r.post("/finish")
    def finish(body: FinishIn, svc: QuestService = Svc) -> dict:
        return call(lambda: svc.finish(body.level_id, body.hearts_left))

    @r.post("/revive")
    def revive(svc: QuestService = Svc) -> dict:
        return call(svc.revive)

    @r.post("/study")
    def study(body: StudyIn, svc: QuestService = Svc) -> dict:
        return call(lambda: svc.study(body.seconds))

    @r.post("/goals")
    def add_goal(body: GoalIn, svc: QuestService = Svc) -> dict:
        return call(lambda: svc.add_goal(body.kind, body.target, body.reward))

    @r.delete("/goals/{goal_id}")
    def delete_goal(goal_id: str, svc: QuestService = Svc) -> dict:
        return call(lambda: svc.remove_goal(goal_id))

    @r.post("/goals/{goal_id}/open")
    def open_chest(goal_id: str, svc: QuestService = Svc) -> dict:
        return call(lambda: svc.open_chest(goal_id))

    @r.post("/settings")
    def settings_(body: SettingsIn, svc: QuestService = Svc) -> dict:
        return call(lambda: svc.set_unlock_all(body.unlock_all))

    return r
