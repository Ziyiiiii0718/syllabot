"""Compare retrieval setups on the same eval set, with paired bootstrap intervals.

Each setup is a name plus settings overrides. The script builds one throwaway index per
(embedder, chunk size, overlap) it needs, runs every setup on the same questions, and prints
each metric with its 95% CI plus the paired difference against the first setup.

    python eval/compare.py --questions eval/questions.csv --data data/raw/STATS3A03 \\
        --setup "baseline: " \\
        --setup "bm25: retriever=bm25" \\
        --setup "hybrid: retriever=hybrid" \\
        --setup "hybrid-400: retriever=hybrid chunk_size=400 chunk_overlap=50"

Settings you can override: embedder, embedding_model, retriever, chunk_size, chunk_overlap,
top_k, min_score, fusion_depth, rrf_k. Answers use the free extractive generator, so this costs
nothing; use eval.py with --judge for answer accuracy.

Writes one JSON with every setup's numbers and per-question ranks to --out.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path

from syllabot.config import Settings
from syllabot.evaluation import evaluate, load_eval_set
from syllabot.pipeline import QAEngine, ingest_dir
from syllabot.stats import paired_bootstrap_diff

EVAL_DIR = Path(__file__).resolve().parent
INDEX_KEYS = ("embedder", "embedding_model", "chunk_size", "chunk_overlap")
METRICS = ("recall@1", "recall@5", "recall@10", "mrr")


def parse_setup(text: str, base: Settings) -> tuple[str, Settings]:
    name, _, rest = text.partition(":")
    s = replace(base)
    for pair in rest.split():
        key, _, value = pair.partition("=")
        if not hasattr(s, key):
            raise SystemExit(f"unknown setting {key!r} in setup {name!r}")
        current = getattr(s, key)
        setattr(s, key, type(current)(value))
    return name.strip(), s


def per_question(res, metric: str) -> list[float]:
    """The per-question values behind a retrieval metric, in question order."""
    ranks = [row["gold_rank"] for row in res.per_question if row["answerable"]]
    if metric == "mrr":
        return [1.0 / r if r else 0.0 for r in ranks]
    k = int(metric.split("@")[1])
    return [1.0 if r and r <= k else 0.0 for r in ranks]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--questions", default=str(EVAL_DIR / "questions.csv"))
    ap.add_argument("--data", required=True, help="folder of course files to index")
    ap.add_argument("--setup", action="append", required=True, help='"name: key=value key=value"')
    ap.add_argument("--split", default="dev", help="dev, test, or all")
    ap.add_argument("--bootstrap", type=int, default=2000)
    ap.add_argument("--out", default=str(EVAL_DIR / "results"))
    args = ap.parse_args(argv)

    items = load_eval_set(Path(args.questions), split=None if args.split == "all" else args.split)
    base = Settings.from_env()
    base.vector_store = "local"
    setups = [parse_setup(t, base) for t in args.setup]

    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        built: dict[tuple, Path] = {}
        for name, s in setups:
            key = tuple(getattr(s, k) for k in INDEX_KEYS)
            if key not in built:
                built[key] = Path(tmp) / f"index{len(built)}"
                ingest_dir(Path(args.data), replace(s, index_dir=built[key]))
            s.index_dir = built[key]
            engine = QAEngine.from_settings(s)
            results[name] = evaluate(items, engine, n_bootstrap=args.bootstrap)
            print(f"ran {name}", file=sys.stderr)

    first = setups[0][0]
    n_ans = results[first].n_answerable
    print(f"\n{Path(args.questions).name} [{args.split}]: {len(items)} questions, {n_ans} answerable")
    print(f"diff = paired difference vs {first!r}, with 95% CI\n")
    header = f"{'setup':<16}" + "".join(f"{m:>26}" for m in METRICS) + f"{'abstain(unans)':>16}{'false abstain':>15}"
    print(header)
    for name, _ in setups:
        res = results[name]
        cells = []
        for m in METRICS:
            lo, hi = res.ci.get(m, (float("nan"),) * 2)
            cells.append(f"{res.retrieval[m]:.3f} [{lo:.2f},{hi:.2f}]")
        ab = res.abstain_rate_unanswerable
        fa = res.false_abstain_rate_answerable
        print(f"{name:<16}" + "".join(f"{c:>26}" for c in cells)
              + f"{'n/a' if ab is None else f'{ab:.2f}':>16}{'n/a' if fa is None else f'{fa:.2f}':>15}")
    print()
    diffs = {}
    for name, _ in setups[1:]:
        diffs[name] = {}
        cells = []
        for m in METRICS:
            d = paired_bootstrap_diff(per_question(results[first], m), per_question(results[name], m),
                                      n_resamples=args.bootstrap)
            diffs[name][m] = d
            cells.append("n/a" if d is None else f"{d[0]:+.3f} [{d[1]:+.2f},{d[2]:+.2f}]")
        print(f"{'diff ' + name:<16}" + "".join(f"{c:>26}" for c in cells))

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{datetime.now():%Y%m%d-%H%M%S}_compare_{args.split}.json"
    payload = {
        "questions": str(args.questions),
        "split": args.split,
        "setups": {name: {k: str(v) for k, v in vars(s).items()} for name, s in setups},
        "results": {name: asdict(r) for name, r in results.items()},
        "paired_diff_vs_first": diffs,
    }
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nsaved {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
