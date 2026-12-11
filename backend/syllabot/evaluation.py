"""Eval set format + metrics. eval/eval.py is the command-line wrapper around this.

Eval CSV columns (see eval/questions.example.csv):
  id           unique id, e.g. q001
  question     what a student would ask
  course       e.g. STATS3A03
  gold_doc     doc_id of the file that answers it (file name, lowercased, see doc_id_from_path)
  gold_pages   page numbers separated by ";" e.g. "12;13". Empty if not answerable.
  answer_key   short reference answer (used by the LLM judge later)
  answerable   yes / no. ~20% should be "no" to test abstention.
  difficulty   verbatim / paraphrase / multi_page
  split        dev / test. Never train (stage 2) on test questions or their documents.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path

from syllabot.types import Answer, RetrievedChunk

REQUIRED_COLUMNS = {"id", "question", "gold_doc", "gold_pages", "answerable"}


@dataclass
class EvalItem:
    id: str
    question: str
    gold_doc: str
    gold_pages: list[int]
    answerable: bool
    course: str = ""
    answer_key: str = ""
    difficulty: str = ""
    split: str = "dev"

    @property
    def gold(self) -> set[tuple[str, int]]:
        return {(self.gold_doc, p) for p in self.gold_pages}


def _yes(value: str) -> bool:
    return value.strip().lower() in {"yes", "y", "true", "1", "是"}


def load_eval_set(path: Path, split: str | None = None) -> list[EvalItem]:
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        missing = REQUIRED_COLUMNS - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"{path} is missing columns: {sorted(missing)}")
        items = []
        for row in reader:
            pages = [int(p) for p in (row.get("gold_pages") or "").replace(",", ";").split(";") if p.strip()]
            item = EvalItem(
                id=row["id"].strip(),
                question=row["question"].strip(),
                gold_doc=(row.get("gold_doc") or "").strip(),
                gold_pages=pages,
                answerable=_yes(row["answerable"]),
                course=(row.get("course") or "").strip(),
                answer_key=(row.get("answer_key") or "").strip(),
                difficulty=(row.get("difficulty") or "").strip(),
                split=(row.get("split") or "dev").strip() or "dev",
            )
            if item.answerable and not item.gold:
                raise ValueError(f"{item.id}: answerable questions need gold_doc and gold_pages")
            items.append(item)
    return [i for i in items if split is None or i.split == split]


# --- retrieval metrics --------------------------------------------------------------

def first_hit_rank(retrieved: list[RetrievedChunk], gold: set[tuple[str, int]]) -> int | None:
    """1-based rank of the first retrieved chunk whose (doc, page) is a gold page."""
    for rank, r in enumerate(retrieved, start=1):
        if (r.chunk.doc_id, r.chunk.page) in gold:
            return rank
    return None


def recall_at_k(ranks: list[int | None], k: int) -> float:
    if not ranks:
        return 0.0
    return sum(1 for r in ranks if r is not None and r <= k) / len(ranks)


def mrr(ranks: list[int | None]) -> float:
    if not ranks:
        return 0.0
    return sum(1.0 / r for r in ranks if r is not None) / len(ranks)


# --- answer-level metrics ---------------------------------------------------------

def citation_scores(answer: Answer, gold: set[tuple[str, int]]) -> tuple[float, float]:
    """(precision, recall) of cited pages against gold pages."""
    cited = {(c.doc_id, c.page) for c in answer.citations}
    if not cited:
        return 0.0, 0.0
    hits = len(cited & gold)
    return hits / len(cited), hits / len(gold) if gold else 0.0


@dataclass
class EvalResult:
    n: int = 0
    n_answerable: int = 0
    n_unanswerable: int = 0
    retrieval: dict = field(default_factory=dict)
    abstain_rate_unanswerable: float | None = None
    false_abstain_rate_answerable: float | None = None
    citation_precision: float | None = None
    citation_recall: float | None = None
    answer_accuracy: float | None = None  # TODO: LLM judge vs answer_key
    per_question: list[dict] = field(default_factory=list)


def evaluate(items: list[EvalItem], engine, ks=(1, 5, 10), answer: bool = True) -> EvalResult:
    """Run retrieval (always) and full answering (if answer=True) for every item."""
    res = EvalResult(n=len(items))
    ranks: list[int | None] = []
    abstain_unans, abstain_ans = [], []
    cit_p, cit_r = [], []
    max_k = max(ks)

    for item in items:
        retrieved = engine.retrieve(item.question, top_k=max_k)
        row: dict = {"id": item.id, "answerable": item.answerable, "difficulty": item.difficulty}
        if item.answerable:
            rank = first_hit_rank(retrieved, item.gold)
            ranks.append(rank)
            row["gold_rank"] = rank
        row["top_score"] = retrieved[0].score if retrieved else None

        if answer:
            ans = engine.ask(item.question)
            row["abstained"] = ans.abstained
            row["answer"] = ans.text
            if item.answerable:
                abstain_ans.append(ans.abstained)
                if not ans.abstained:
                    p, r = citation_scores(ans, item.gold)
                    cit_p.append(p)
                    cit_r.append(r)
                    row["citation_precision"], row["citation_recall"] = p, r
            else:
                abstain_unans.append(ans.abstained)
        res.per_question.append(row)

    res.n_answerable = sum(1 for i in items if i.answerable)
    res.n_unanswerable = res.n - res.n_answerable
    res.retrieval = {f"recall@{k}": recall_at_k(ranks, k) for k in ks}
    res.retrieval["mrr"] = mrr(ranks)

    def mean(xs):
        return sum(xs) / len(xs) if xs else None

    if answer:
        res.abstain_rate_unanswerable = mean(abstain_unans)
        res.false_abstain_rate_answerable = mean(abstain_ans)
        res.citation_precision = mean(cit_p)
        res.citation_recall = mean(cit_r)
    return res
