"""Eval set format + metrics. eval/eval.py is the command-line wrapper around this.

Eval CSV columns (see eval/questions.example.csv):
  id           unique id, e.g. q001
  question     what a student would ask
  course       e.g. STATS3A03
  gold_doc     doc_id of the file that answers it (file name, lowercased, see doc_id_from_path)
  gold_pages   page numbers separated by ";" e.g. "12;13". Empty if not answerable.
               A page in another document is written doc_id:page, e.g. "12;lecture_04:2",
               for facts that more than one file covers.
  answer_key   short reference answer (graded against by the LLM judge, see judge.py)
  answerable   yes / no. ~20% should be "no" to test abstention.
  difficulty   verbatim / paraphrase / multi_page
  split        dev / test. Never train (stage 2) on test questions or their documents.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path

from syllabot.judge import Judge, JudgeError
from syllabot.stats import DEFAULT_CONFIDENCE, DEFAULT_RESAMPLES, bootstrap_ci
from syllabot.types import Answer, RetrievedChunk

REQUIRED_COLUMNS = {"id", "question", "gold_doc", "gold_pages", "answerable"}


@dataclass
class EvalItem:
    id: str
    question: str
    gold_doc: str
    gold_pages: list[int]
    answerable: bool
    extra_gold: list[tuple[str, int]] = field(default_factory=list)  # pages in other documents
    course: str = ""
    answer_key: str = ""
    difficulty: str = ""
    split: str = "dev"

    @property
    def gold(self) -> set[tuple[str, int]]:
        return {(self.gold_doc, p) for p in self.gold_pages} | set(self.extra_gold)


def _yes(value: str) -> bool:
    return value.strip().lower() in {"yes", "y", "true", "1", "是"}


def _parse_pages(text: str) -> tuple[list[int], list[tuple[str, int]]]:
    """"12;13;lecture_04:2" -> ([12, 13], [("lecture_04", 2)])."""
    pages, extra = [], []
    for token in text.replace(",", ";").split(";"):
        token = token.strip()
        if not token:
            continue
        if ":" in token:
            doc, page = token.rsplit(":", 1)
            extra.append((doc.strip(), int(page)))
        else:
            pages.append(int(token))
    return pages, extra


def load_eval_set(path: Path, split: str | None = None) -> list[EvalItem]:
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        missing = REQUIRED_COLUMNS - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"{path} is missing columns: {sorted(missing)}")
        items = []
        for row in reader:
            pages, extra = _parse_pages(row.get("gold_pages") or "")
            item = EvalItem(
                id=row["id"].strip(),
                question=row["question"].strip(),
                gold_doc=(row.get("gold_doc") or "").strip(),
                gold_pages=pages,
                extra_gold=extra,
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
    # LLM judge (None when no judge was used). Accuracy is end to end over answerable questions:
    # a wrong refusal scores 0. Faithfulness is over the answers the judge graded.
    answer_accuracy: float | None = None
    faithfulness: float | None = None
    judge: str = ""
    n_judged: int = 0
    n_judge_errors: int = 0
    # metric name -> [low, high] bootstrap interval, e.g. ci["recall@5"] = [0.71, 0.93]
    ci: dict = field(default_factory=dict)
    ci_level: float = DEFAULT_CONFIDENCE
    per_question: list[dict] = field(default_factory=list)


def _mean(xs: list[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


def evaluate(
    items: list[EvalItem],
    engine,
    ks=(1, 5, 10),
    answer: bool = True,
    judge: Judge | None = None,
    n_bootstrap: int = DEFAULT_RESAMPLES,
    ci_level: float = DEFAULT_CONFIDENCE,
    seed: int | None = 0,
) -> EvalResult:
    """Run retrieval (always) and full answering (if answer=True) for every item.

    judge: optional LLM judge (see judge.py). Only used when answer=True.
    n_bootstrap: resamples for the confidence intervals; 0 turns them off.
    """
    res = EvalResult(n=len(items), ci_level=ci_level, judge=judge.name if judge else "")
    ranks: list[int | None] = []
    abstain_unans, abstain_ans = [], []
    cit_p, cit_r = [], []
    accuracy, faithful = [], []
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
                if judge is not None:
                    if ans.abstained:
                        accuracy.append(0.0)  # refused a question the materials answer
                    else:
                        try:
                            v = judge.grade(item.question, item.answer_key, ans.text, ans.retrieved)
                        except JudgeError as e:
                            res.n_judge_errors += 1
                            row["judge_error"] = str(e)
                        else:
                            res.n_judged += 1
                            accuracy.append(v.score)
                            faithful.append(1.0 if v.faithful else 0.0)
                            row["judge_correctness"] = v.correctness
                            row["judge_faithful"] = v.faithful
                            row["judge_reasoning"] = v.reasoning
            else:
                abstain_unans.append(ans.abstained)
        res.per_question.append(row)

    res.n_answerable = sum(1 for i in items if i.answerable)
    res.n_unanswerable = res.n - res.n_answerable

    # One list of per-question values per metric. Each reported number is the mean of its list,
    # and its bootstrap interval resamples the same list.
    samples: dict[str, list[float]] = {}
    for k in ks:
        samples[f"recall@{k}"] = [1.0 if r is not None and r <= k else 0.0 for r in ranks]
    samples["mrr"] = [1.0 / r if r is not None else 0.0 for r in ranks]
    res.retrieval = {name: (_mean(v) if v else 0.0) for name, v in samples.items()}

    if answer:
        answer_samples = {
            "abstain_rate_unanswerable": [float(a) for a in abstain_unans],
            "false_abstain_rate_answerable": [float(a) for a in abstain_ans],
            "citation_precision": cit_p,
            "citation_recall": cit_r,
        }
        if judge is not None:
            answer_samples["answer_accuracy"] = accuracy
            answer_samples["faithfulness"] = faithful
        for name, values in answer_samples.items():
            setattr(res, name, _mean(values))
        samples.update(answer_samples)

    for name, values in samples.items():
        interval = bootstrap_ci(values, n_resamples=n_bootstrap, confidence=ci_level, seed=seed)
        if interval is not None:
            res.ci[name] = list(interval)
    return res
