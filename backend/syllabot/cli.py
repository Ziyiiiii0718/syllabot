"""Command line: `python -m syllabot ingest <folder>`, `ask "<question>"`, `init-db`, `check-db`,
`quest-generate` and `quest-upload`."""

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
    print("Database ready: vector extension, documents, chunks and quest tables, row level security on.")
    return 0


def cmd_check_db(args, settings: Settings) -> int:
    from syllabot.store.pgvector import check_db

    if not settings.db_url:
        print("Set SUPABASE_DB_URL in .env first (see .env.example).")
        return 1
    results = check_db(settings.db_url)
    for name, ok in results:
        print(f"  [{'ok' if ok else 'FAIL'}] {name}")
    failed = [name for name, ok in results if not ok]
    if failed:
        print("Some checks failed. Run `python -m syllabot init-db`, then check again.")
        return 1
    print("All checks passed.")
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


def cmd_quest_upload(args, settings: Settings) -> int:
    from syllabot.quest.bank import BankError
    from syllabot.quest.convert import load_bank_file

    source = Path(args.file).expanduser()
    if not source.exists():
        print(f"File not found: {source}")
        return 1
    try:
        bank = load_bank_file(source, course=args.course)
    except BankError as e:
        print(f"Can't read {source.name}: {e}")
        return 1
    n_questions = sum(len(lv.questions) for lv in bank.levels)
    print(f"Read {n_questions} questions in {len(bank.levels)} levels ({bank.course or 'no course name'}).")
    if args.out:
        bank.save(Path(args.out).expanduser())
        print(f"Saved the converted bank -> {args.out}")
    if args.dry_run:
        print("Dry run: nothing uploaded.")
        return 0
    if bool(args.room) != bool(args.subroom):
        print("Give both --room and --subroom, or neither (neither = the /quest page).")
        return 1
    if not settings.db_url:
        print("Set SUPABASE_DB_URL in .env first (see .env.example).")
        return 1

    from syllabot.quest.pgstore import MAIN, QuestDB, QuestStoreError
    from syllabot.rooms import PgRoomStore, RoomError

    db = QuestDB(settings.db_url)
    try:
        if not db.tables_ready():
            print("The quest tables aren't in Supabase yet. Run `python -m syllabot init-db` first (safe to re-run).")
            return 1
        if not args.room:
            db.put_bank(MAIN, bank.to_dict())
            print("Uploaded to Supabase as the /quest bank. Open the quest page and refresh.")
            return 0
        rooms = PgRoomStore(db)
        room = rooms.find_room(args.room) or rooms.create_room(args.room)
        sub = next((s for s in room.subrooms if s.id == args.subroom or s.name.lower() == args.subroom.strip().lower()), None)
        sub = sub or rooms.create_subroom(room.id, args.subroom)
        rooms.save_subroom_bank(room.id, sub.id, bank)
        print(f"Uploaded to Supabase as room '{room.name}' / sub-room '{sub.name}' (/rooms/{room.id}).")
        return 0
    except (QuestStoreError, RoomError) as e:
        print(e)
        return 1
    finally:
        db.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="syllabot", description="Syllabot: course Q&A assistant")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ingest = sub.add_parser("ingest", help="index a folder of PDFs / text files")
    p_ingest.add_argument("source", nargs="?", help="folder to index (default: data/raw)")

    p_ask = sub.add_parser("ask", help="ask a question")
    p_ask.add_argument("question")
    p_ask.add_argument("-v", "--verbose", action="store_true", help="show retrieved chunks and scores")

    sub.add_parser("init-db", help="create the pgvector tables in SUPABASE_DB_URL (safe to re-run)")
    sub.add_parser("check-db", help="check SUPABASE_DB_URL: extension, tables, row level security (read-only)")

    p_quest = sub.add_parser("quest-generate", help="write quest questions from the local index (offline, or with Claude: costs API usage)")
    p_quest.add_argument("--per-level", type=int, default=8, help="questions to ask for per document (default 8)")
    p_quest.add_argument("--course", default="", help="course name shown in the quest page")
    p_quest.add_argument("--out", help="where to write the bank (default data/quest/bank.json)")
    p_quest.add_argument("--check", choices=["heuristic", "claude", "none"], help="self-check questions against their sources (default SYLLABOT_QUEST_CHECK or heuristic; claude costs usage)")
    p_quest.add_argument("--writer", choices=["offline", "claude"], help="offline = free fill-in-the-blank; claude = real questions, costs API usage (default SYLLABOT_QUEST_WRITER or offline)")

    p_up = sub.add_parser("quest-upload", help="put a question bank in Supabase for the deployed quest page (run init-db once first)")
    p_up.add_argument("file", help="a bank .json (backend schema) or the quest page's questions.js")
    p_up.add_argument("--room", help="put it in this room (name or id; created if missing) instead of /quest")
    p_up.add_argument("--subroom", help="the room's sub-room (name or id; created if missing), e.g. 'Unit 4'")
    p_up.add_argument("--course", help="course name shown on the quest page (default: from the file)")
    p_up.add_argument("--out", help="also save the converted bank as JSON here")
    p_up.add_argument("--dry-run", action="store_true", help="only read and check the file; upload nothing")

    args = parser.parse_args(argv)
    settings = Settings.from_env()
    commands = {"ingest": cmd_ingest, "ask": cmd_ask, "init-db": cmd_init_db, "check-db": cmd_check_db,
                "quest-generate": cmd_quest_generate, "quest-upload": cmd_quest_upload}
    return commands[args.command](args, settings)


if __name__ == "__main__":
    sys.exit(main())
