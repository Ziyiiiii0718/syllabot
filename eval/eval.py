"""Run the eval set and print + save the numbers.

Usage (from the repo root, with the backend installed: `pip install -e backend`):

    python eval/eval.py                                   # default: eval/questions.csv, dev split
    python eval/eval.py --questions eval/questions.example.csv --index-from examples
    python eval/eval.py --split test --retrieval-only      # retrieval metrics only, no LLM cost
    python eval/eval.py --judge claude                     # also grade answers with an LLM judge

Every metric is printed with a bootstrap 95% confidence interval (--bootstrap 0 turns them off).

Results go to eval/results/<timestamp>_<embedder>.json so different runs can be compared.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from syllabot.config import Settings
from syllabot.evaluation import evaluate, load_eval_set
from syllabot.judge import get_judge
from syllabot.pipeline import QAEngine, ingest_dir

EVAL_DIR = Path(__file__).resolve().parent


def fmt(x) -> str:
    return "  n/a" if x is None else f"{x:.3f}"


def fmt_ci(res, name: str) -> str:
    ci = res.ci.get(name)
    return "" if ci is None else f"[{ci[0]:.3f}, {ci[1]:.3f}]"


def print_table(res, label: str) -> None:
    pct = f"{res.ci_level:.0%} CI" if res.ci else ""
    print(f"\n== {label} ==")
    print(f"questions: {res.n} ({res.n_answerable} answerable, {res.n_unanswerable} not answerable)")
    print(f"\nretrieval{'':<27}{pct}")
    for k, v in res.retrieval.items():
        print(f"  {k:<33} {fmt(v)}  {fmt_ci(res, k)}")
    if res.abstain_rate_unanswerable is not None or res.citation_precision is not None:
        rows = [
            ("abstain rate (unanswerable)", "abstain_rate_unanswerable", "higher is better"),
            ("false abstain rate (answerable)", "false_abstain_rate_answerable", "lower is better"),
            ("citation precision", "citation_precision", ""),
            ("citation recall", "citation_recall", ""),
            ("answer accuracy (LLM judge)", "answer_accuracy", ""),
            ("faithfulness (LLM judge)", "faithfulness", ""),
        ]
        print("\nanswers")
        for title, name, note in rows:
            value = getattr(res, name)
            print(f"  {title:<33} {fmt(value)}  {fmt_ci(res, name):<16}  {note}".rstrip())
        if res.judge:
            print(f"\njudge: {res.judge}, graded {res.n_judged}, skipped {res.n_judge_errors} (see judge_error)")
        else:
            print("\njudge: off (use --judge claude for answer accuracy and faithfulness)")
    if res.ci and res.n_answerable < 30:
        print(f"\nnote: only {res.n_answerable} answerable questions, so treat the intervals as rough.")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--questions", default=str(EVAL_DIR / "questions.csv"))
    ap.add_argument("--split", default="dev", help="dev, test, or all")
    ap.add_argument("--retrieval-only", action="store_true", help="skip answer generation")
    ap.add_argument("--index-from", help="build a temporary index from this folder instead of data/index")
    ap.add_argument("--out", default=str(EVAL_DIR / "results"))
    ap.add_argument("--judge", help="LLM judge for answers: none or claude (default: SYLLABOT_JUDGE, else none)")
    ap.add_argument("--judge-model", help="judge model (default: SYLLABOT_JUDGE_MODEL, else claude-opus-5-5)")
    ap.add_argument("--bootstrap", type=int, default=2000, help="bootstrap resamples for the CIs, 0 = off")
    ap.add_argument("--seed", type=int, default=0, help="random seed for the bootstrap")
    args = ap.parse_args(argv)

    qpath = Path(args.questions)
    if not qpath.exists():
        print(f"{qpath} not found. Copy eval/questions.example.csv to eval/questions.csv and add your questions.")
        return 1
    items = load_eval_set(qpath, split=None if args.split == "all" else args.split)
    if not items:
        print(f"No questions in split {args.split!r}.")
        return 1

    settings = Settings.from_env()
    if args.judge:
        settings.judge = args.judge
    if args.judge_model:
        settings.judge_model = args.judge_model
    judge = None if args.retrieval_only else get_judge(settings.judge, settings.judge_model)
    with tempfile.TemporaryDirectory() as tmp:
        if args.index_from:
            settings.index_dir = Path(tmp)
            settings.vector_store = "local"  # a throwaway index, never written to Supabase
            ingest_dir(Path(args.index_from), settings)
        engine = QAEngine.from_settings(settings)
        res = evaluate(
            items,
            engine,
            answer=not args.retrieval_only,
            judge=judge,
            n_bootstrap=args.bootstrap,
            seed=args.seed,
        )

    label = f"{qpath.name} [{args.split}] embedder={engine.embedder.name} generator={settings.generator}"
    if judge is not None:
        label += f" judge={judge.name}"
    print_table(res, label)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_path = out_dir / f"{stamp}_{engine.embedder.name.replace('/', '_')}.json"
    payload = {
        "label": label,
        "settings": {k: str(v) for k, v in vars(settings).items()},
        "result": asdict(res),
    }
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nsaved {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
