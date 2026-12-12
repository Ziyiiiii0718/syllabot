"""Run the eval set and print + save the numbers.

Usage (from the repo root, with the backend installed: `pip install -e backend`):

    python eval/eval.py                                   # default: eval/questions.csv, dev split
    python eval/eval.py --questions eval/questions.example.csv --index-from examples
    python eval/eval.py --split test --retrieval-only      # retrieval metrics only, no LLM cost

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
from syllabot.pipeline import QAEngine, ingest_dir

EVAL_DIR = Path(__file__).resolve().parent


def fmt(x) -> str:
    return "  n/a" if x is None else f"{x:.3f}"


def print_table(res, label: str) -> None:
    print(f"\n== {label} ==")
    print(f"questions: {res.n} ({res.n_answerable} answerable, {res.n_unanswerable} not answerable)")
    print("\nretrieval")
    for k, v in res.retrieval.items():
        print(f"  {k:<10} {fmt(v)}")
    if res.abstain_rate_unanswerable is not None or res.citation_precision is not None:
        print("\nanswers")
        print(f"  abstain rate (unanswerable)     {fmt(res.abstain_rate_unanswerable)}   higher is better")
        print(f"  false abstain rate (answerable) {fmt(res.false_abstain_rate_answerable)}   lower is better")
        print(f"  citation precision              {fmt(res.citation_precision)}")
        print(f"  citation recall                 {fmt(res.citation_recall)}")
        print(f"  answer accuracy (LLM judge)     {fmt(res.answer_accuracy)}   TODO")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--questions", default=str(EVAL_DIR / "questions.csv"))
    ap.add_argument("--split", default="dev", help="dev, test, or all")
    ap.add_argument("--retrieval-only", action="store_true", help="skip answer generation")
    ap.add_argument("--index-from", help="build a temporary index from this folder instead of data/index")
    ap.add_argument("--out", default=str(EVAL_DIR / "results"))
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
    with tempfile.TemporaryDirectory() as tmp:
        if args.index_from:
            settings.index_dir = Path(tmp)
            settings.vector_store = "local"  # a throwaway index, never written to Supabase
            ingest_dir(Path(args.index_from), settings)
        engine = QAEngine.from_settings(settings)
        res = evaluate(items, engine, answer=not args.retrieval_only)

    label = f"{qpath.name} [{args.split}] embedder={engine.embedder.name} generator={settings.generator}"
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
