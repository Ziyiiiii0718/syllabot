"""FastAPI routes for quest mode, mounted at /quest by syllabot.api.

The server keeps the answers: /quest/state sends questions without answers, and /quest/answer
checks a response and returns the explanation. Hearts are per run, so the page tracks them and
reports how many were left in /quest/finish.
"""

from __future__ import annotations

from pathlib import Path
from threading import Lock
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from syllabot.config import REPO_ROOT, Settings
from syllabot.quest.bank import QuestionBank, check_answer, load_bank
from syllabot.quest.progress import Progress, load_progress

EXAMPLE_BANK = REPO_ROOT / "examples" / "quest_bank.example.json"


class QuestService:
    """Bank + progress file, with a lock so two requests can't interleave a read-modify-write."""

    def __init__(self, bank: QuestionBank, progress_path: Path, example: bool = False):
        self.bank = bank
        self.example = example
        self.progress_path = progress_path
        self.lock = Lock()

    @classmethod
    def from_settings(cls, settings: Settings) -> "QuestService":
        path = settings.quest_bank if settings.quest_bank.exists() else EXAMPLE_BANK
        return cls(load_bank(path), settings.quest_progress, example=path == EXAMPLE_BANK)

    def load(self) -> Progress:
        return load_progress(self.progress_path)

    def state(self) -> dict:
        p = self.load()
        ids = [lv.id for lv in self.bank.levels]
        return {
            "course": self.bank.course,
            "example_bank": self.example,
            "levels": [
                {
                    "id": lv.id,
                    "title": lv.title,
                    "kind": lv.kind,
                    "unlocked": p.unlocked(ids, lv.id),
                    "cleared": lv.id in p.levels and p.levels[lv.id].cleared,
                    "stars": p.levels[lv.id].best_stars if lv.id in p.levels else 0,
                    "questions": [q.public() for q in lv.questions],
                }
                for lv in self.bank.levels
            ],
            "progress": summary(p),
        }


def summary(p: Progress) -> dict:
    return {
        "coins": p.coins,
        "streak": p.streak(),
        "total_correct": p.total_correct,
        "total_answered": p.total_answered,
        "study_minutes": p.study_seconds // 60,
        "wrong_book": list(p.wrong_book),
        "unlock_all": p.unlock_all,
        "goals": [
            {**g.__dict__, "value": p.goal_value(g), "ready": p.goal_ready(g)} for g in p.goals
        ],
    }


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


def make_router(service_factory) -> APIRouter:
    """service_factory() returns the QuestService (opened lazily, like the Q&A engine)."""
    r = APIRouter(prefix="/quest", tags=["quest"])

    def run(fn):
        svc = service_factory()
        with svc.lock:
            p = svc.load()
            out = fn(svc, p)
            p.save(svc.progress_path)
        return out

    @r.get("/state")
    def state() -> dict:
        return service_factory().state()

    @r.post("/answer")
    def answer(body: AnswerIn) -> dict:
        def fn(svc: QuestService, p: Progress) -> dict:
            try:
                q = svc.bank.question(body.question_id)
            except KeyError:
                raise HTTPException(404, "unknown question") from None
            ok = check_answer(q, body.response)
            out = p.record_answer(q.id, ok, review=body.review)
            return {
                "correct": ok,
                "answer": q.answer,
                "choices": q.choices,
                "explanation": q.explanation,
                "sources": [s.__dict__ for s in q.sources],
                "coins_gained": out.coins_gained,
                "streak_bonus": out.streak_bonus,
                "goals_ready": out.goals_ready,
                "progress": summary(p),
            }

        return run(fn)

    @r.post("/finish")
    def finish(body: FinishIn) -> dict:
        def fn(svc: QuestService, p: Progress) -> dict:
            try:
                svc.bank.level(body.level_id)
            except KeyError:
                raise HTTPException(404, "unknown level") from None
            res = p.finish_level(body.level_id, body.hearts_left)
            return {"cleared": res.cleared, "best_stars": res.best_stars, "progress": summary(p)}

        return run(fn)

    @r.post("/revive")
    def revive() -> dict:
        def fn(svc: QuestService, p: Progress) -> dict:
            if not p.revive():
                raise HTTPException(400, "not enough coins")
            return {"progress": summary(p)}

        return run(fn)

    @r.post("/study")
    def study(body: StudyIn) -> dict:
        return run(lambda svc, p: (p.add_study_seconds(body.seconds), {"progress": summary(p)})[1])

    @r.post("/goals")
    def add_goal(body: GoalIn) -> dict:
        def fn(svc: QuestService, p: Progress) -> dict:
            try:
                p.add_goal(body.kind, body.target, body.reward)
            except ValueError as e:
                raise HTTPException(400, str(e)) from None
            return {"progress": summary(p)}

        return run(fn)

    @r.delete("/goals/{goal_id}")
    def delete_goal(goal_id: str) -> dict:
        return run(lambda svc, p: (p.remove_goal(goal_id), {"progress": summary(p)})[1])

    @r.post("/goals/{goal_id}/open")
    def open_chest(goal_id: str) -> dict:
        def fn(svc: QuestService, p: Progress) -> dict:
            try:
                g = p.open_chest(goal_id)
            except KeyError:
                raise HTTPException(404, "unknown goal") from None
            except ValueError as e:
                raise HTTPException(400, str(e)) from None
            return {"reward": g.reward, "progress": summary(p)}

        return run(fn)

    @r.post("/settings")
    def settings_(body: SettingsIn) -> dict:
        def fn(svc: QuestService, p: Progress) -> dict:
            p.unlock_all = body.unlock_all
            return {"progress": summary(p)}

        return run(fn)

    return r
