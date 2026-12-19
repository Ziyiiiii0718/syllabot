"""Command line: `python -m syllabot ingest <folder>`, `ask "<question>"`, `init-db` and `quest-generate`."""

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


def cmd_quest_generate(args, settings: Settings) -> int:
    from syllabot.quest.generate import build_bank, get_writer
    from syllabot.quest.verify import get_checker
    from syllabot.store import open_store

    try:
        store = open_store(settings, "", create=False)
    except FileNotFoundError as e:
        print(e)
        return 1
    chunks = getattr(store, "chunks", None)
    if chunks is None:
        print("quest-generate reads the local index for now. Run with SYLLABOT_VECTOR_STORE=local.")
        return 1
    writer = get_writer(args.writer or settings.quest_writer, settings.llm_model)
    checker = get_checker(args.check or settings.quest_check, settings.judge_model)
    bank, report = build_bank(chunks, writer, per_level=args.per_level, course=args.course, checker=checker)
    out = Path(args.out) if args.out else settings.quest_bank
    bank.save(out)
    print(f"Wrote {report.questions} questions in {report.levels} levels -> {out}")
    if report.dropped:
        print(f"Dropped {report.dropped} questions that cited no excerpt or had an invalid answer.")
    if report.rejected:
        print(f"Self-check dropped {len(report.rejected)} questions it couldn't tie to the source:")
        for prompt, reason in report.rejected[:10]:
            print(f"  - {prompt[:70]} ({reason})")
    if report.skipped_docs:
        print("No questions for: " + ", ".join(report.skipped_docs))
    print("Check the questions against the materials before you rely on them.")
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

    p_quest = sub.add_parser("quest-generate", help="write quest questions from the local index (offline, or with Claude: costs API usage)")
    p_quest.add_argument("--per-level", type=int, default=8, help="questions to ask for per document (default 8)")
    p_quest.add_argument("--course", default="", help="course name shown in the quest page")
    p_quest.add_argument("--out", help="where to write the bank (default data/quest/bank.json)")
    p_quest.add_argument("--check", choices=["heuristic", "claude", "none"], help="self-check questions against their sources (default SYLLABOT_QUEST_CHECK or heuristic; claude costs usage)")
    p_quest.add_argument("--writer", choices=["offline", "claude"], help="offline = free fill-in-the-blank; claude = real questions, costs API usage (default SYLLABOT_QUEST_WRITER or offline)")

    args = parser.parse_args(argv)
    settings = Settings.from_env()
    return {"ingest": cmd_ingest, "ask": cmd_ask, "init-db": cmd_init_db, "quest-generate": cmd_quest_generate}[args.command](args, settings)


if __name__ == "__main__":
    sys.exit(main())
