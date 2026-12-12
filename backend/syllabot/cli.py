"""Command line: `python -m syllabot ingest <folder>`, `ask "<question>"` and `init-db`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from syllabot.config import Settings


def cmd_ingest(args, settings: Settings) -> int:
    from syllabot.pipeline import ingest_dir

    source = Path(args.source) if args.source else settings.data_dir / "raw"
    if not source.exists():
        print(f"Folder not found: {source}. Put your course files in data/raw/ (see data/README.md).")
        return 1
    report = ingest_dir(source, settings)
    target = "Supabase (pgvector)" if settings.vector_store == "pgvector" else settings.index_dir
    print(f"Indexed {report.files} files, {report.pages} pages, {report.chunks} chunks -> {target}")
    if report.ocr_pages:
        shown = ", ".join(f"{d} p.{p}" for d, p in report.ocr_pages[:10])
        more = f" (+{len(report.ocr_pages) - 10} more)" if len(report.ocr_pages) > 10 else ""
        print(f"Skipped {len(report.ocr_pages)} pages with no text layer (need OCR): {shown}{more}")
    return 0


def cmd_ask(args, settings: Settings) -> int:
    from syllabot.pipeline import QAEngine

    engine = QAEngine.from_settings(settings)
    answer = engine.ask(args.question)
    print(answer.text)
    if answer.citations:
        print("\nSources: " + ", ".join(f"{c.doc_id} p.{c.page}" for c in answer.citations))
    if args.verbose:
        print("\nRetrieved:")
        for r in answer.retrieved:
            print(f"  {r.score:.3f}  {r.chunk.chunk_id}")
        if answer.reason:
            print(f"Abstained because: {answer.reason}")
    return 0


def cmd_init_db(args, settings: Settings) -> int:
    from syllabot.store.pgvector import init_db

    if not settings.db_url:
        print("Set SUPABASE_DB_URL in .env first (see .env.example).")
        return 1
    init_db(settings.db_url)
    print("Database ready: vector extension, documents and chunks tables.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="syllabot", description="Syllabot: course Q&A assistant")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ingest = sub.add_parser("ingest", help="index a folder of PDFs / text files")
    p_ingest.add_argument("source", nargs="?", help="folder to index (default: data/raw)")

    p_ask = sub.add_parser("ask", help="ask a question")
    p_ask.add_argument("question")
    p_ask.add_argument("-v", "--verbose", action="store_true", help="show retrieved chunks and scores")

    sub.add_parser("init-db", help="create the pgvector tables in SUPABASE_DB_URL (safe to re-run)")

    args = parser.parse_args(argv)
    settings = Settings.from_env()
    return {"ingest": cmd_ingest, "ask": cmd_ask, "init-db": cmd_init_db}[args.command](args, settings)


if __name__ == "__main__":
    sys.exit(main())
