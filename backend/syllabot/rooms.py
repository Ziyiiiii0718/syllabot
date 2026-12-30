"""Rooms: one room per exam (e.g. "3A03 Final"), with a sub-room per unit (e.g. "Unit 4").

Drop slides and practice problems into a sub-room, then generate: Syllabot reads that sub-room's
files, writes a quest from them (one level per document, practice sets become boss levels) and
saves it as the sub-room's bank. A room's quest is all its sub-rooms' banks together, and
coins, stars, the wrong-answer book, streak and reward chests are tracked per room.

On disk (all under data/rooms/, gitignored like every course file):

    data/rooms/<room_id>/room.json               name, created, sub-rooms in order
    data/rooms/<room_id>/progress.json           the room's quest progress
    data/rooms/<room_id>/<sub_id>/materials/     the files you dropped in
    data/rooms/<room_id>/<sub_id>/bank.json      questions generated from them

With SYLLABOT_QUEST_STORE=supabase (the deployed server), PgRoomStore keeps room.json, the
sub-rooms' banks and progress in Supabase instead (quest/pgstore.py). It holds no materials:
uploads are off there, so a sub-room gets its quest from `python -m syllabot quest-upload
<bank> --room ... --subroom ...` run on your computer.

Ids are URL-safe slugs made from the names ("3A03 Final" -> "3a03-final"; a name with no
letters or digits, e.g. Chinese only, becomes "room-1" / "sub-1"). The name is kept as typed.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

from syllabot.ingest import chunk_pages, load_file
from syllabot.ingest.loaders import SUPPORTED_SUFFIXES
from syllabot.quest.bank import Level, QuestionBank, load_bank
from syllabot.quest.progress import FileProgress
from syllabot.quest.generate import GenerationReport, QuestionWriter, build_bank
from syllabot.quest.verify import QuestionChecker

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,59}$")
MAX_NAME = 60
MAX_FILE_BYTES = 50 * 1024 * 1024


class RoomError(ValueError):
    """Bad input: unknown room, bad name, unsupported file, nothing to generate from."""


@dataclass
class SubRoom:
    id: str
    name: str
    created: str = ""


@dataclass
class Room:
    id: str
    name: str
    created: str = ""
    subrooms: list[SubRoom] = field(default_factory=list)

    def subroom(self, sub_id: str) -> SubRoom:
        for s in self.subrooms:
            if s.id == sub_id:
                return s
        raise RoomError(f"unknown sub-room {sub_id!r}")


@dataclass
class SubRoomGeneration:
    report: GenerationReport
    files: int
    pages: int
    ocr_pages: list[tuple[str, int]]


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40].strip("-")


def _clean_name(name: str) -> str:
    name = " ".join(str(name).split())
    if not name:
        raise RoomError("give it a name")
    return name[:MAX_NAME]


def _unique(base: str, taken: set[str], fallback: str) -> str:
    """base if free, else base-2, base-3 ...; a name with no slug becomes fallback-1, fallback-2 ..."""
    if base and base not in taken:
        return base
    stem, i = (base, 2) if base else (fallback, 1)
    while f"{stem}-{i}" in taken:
        i += 1
    return f"{stem}-{i}"


def safe_filename(filename: str) -> str:
    """Keep only the last path part and tame odd characters; refuse unsupported types."""
    name = Path(str(filename).replace("\\", "/")).name
    stem, suffix = Path(name).stem, Path(name).suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise RoomError(f"unsupported file type {suffix or '(none)'}; use one of {sorted(SUPPORTED_SUFFIXES)}")
    stem = re.sub(r"[^\w\- .()]+", "_", stem).strip(" .") or "file"
    return stem[:100] + suffix


class RoomStore:
    """Rooms on disk under `root`. PgRoomStore overrides the storage hooks (the `_read_*`,
    `_write_*`, `_room_ids`, `progress` and `version` methods) to use Supabase instead."""

    def __init__(self, root: Path):
        self.root = Path(root)

    # ---- paths -----------------------------------------------------------------------------
    def _room_dir(self, room_id: str) -> Path:
        if not ID_RE.match(room_id or ""):
            raise RoomError(f"bad room id {room_id!r}")
        return self.root / room_id

    def _sub_dir(self, room_id: str, sub_id: str) -> Path:
        if not ID_RE.match(sub_id or ""):
            raise RoomError(f"bad sub-room id {sub_id!r}")
        return self._room_dir(room_id) / sub_id

    def progress_path(self, room_id: str) -> Path:
        return self._room_dir(room_id) / "progress.json"

    # ---- storage hooks ---------------------------------------------------------------------
    def _room_ids(self) -> list[str]:
        if not self.root.exists():
            return []
        return [p.name for p in sorted(self.root.iterdir()) if (p / "room.json").exists()]

    def _taken_ids(self) -> set[str]:
        return {p.name for p in self.root.iterdir()} if self.root.exists() else set()

    def _read_room(self, room_id: str) -> dict | None:
        path = self._room_dir(room_id) / "room.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def _write_room(self, room: Room) -> None:
        d = self._room_dir(room.id)
        d.mkdir(parents=True, exist_ok=True)
        (d / "room.json").write_text(json.dumps(asdict(room), ensure_ascii=False, indent=1), encoding="utf-8")

    def _read_subbank(self, room_id: str, sub_id: str) -> QuestionBank | None:
        path = self._sub_dir(room_id, sub_id) / "bank.json"
        return load_bank(path) if path.exists() else None

    def _write_subbank(self, room_id: str, sub_id: str, bank: QuestionBank) -> None:
        bank.save(self._sub_dir(room_id, sub_id) / "bank.json")

    def progress(self, room_id: str):
        """The room's progress, for QuestService."""
        return FileProgress(self.progress_path(room_id))

    def version(self, room_id: str) -> str:
        """Changes when the room's quest changes (a sub-room added or a bank saved)."""
        d = self._room_dir(room_id)
        files = [d / "room.json"] + [d / s.id / "bank.json" for s in self.get(room_id).subrooms]
        return ",".join(str(f.stat().st_mtime_ns) if f.exists() else "-" for f in files)

    # ---- rooms -----------------------------------------------------------------------------
    def list_rooms(self) -> list[Room]:
        rooms = [self.get(rid) for rid in self._room_ids()]
        return sorted(rooms, key=lambda r: (r.created, r.id))

    def get(self, room_id: str) -> Room:
        self._room_dir(room_id)  # validates the id
        d = self._read_room(room_id)
        if d is None:
            raise RoomError(f"unknown room {room_id!r}")
        return Room(id=d["id"], name=d["name"], created=d.get("created", ""),
                    subrooms=[SubRoom(**s) for s in d.get("subrooms", [])])

    def _save(self, room: Room) -> None:
        self._write_room(room)

    def create_room(self, name: str) -> Room:
        name = _clean_name(name)
        room = Room(id=_unique(slugify(name), self._taken_ids(), "room"), name=name, created=date.today().isoformat())
        self._save(room)
        return room

    def find_room(self, name_or_id: str) -> Room | None:
        """A room by id, or by name (case and spacing ignored)."""
        key = " ".join(str(name_or_id).split()).lower()
        for r in self.list_rooms():
            if r.id == name_or_id or r.name.lower() == key:
                return r
        return None

    def create_subroom(self, room_id: str, name: str) -> SubRoom:
        room = self.get(room_id)
        name = _clean_name(name)
        sub = SubRoom(id=_unique(slugify(name), {s.id for s in room.subrooms}, "sub"), name=name,
                      created=date.today().isoformat())
        room.subrooms.append(sub)
        self._sub_dir(room_id, sub.id)  # validates the id
        self._save(room)
        return sub

    # ---- materials -------------------------------------------------------------------------
    def add_material(self, room_id: str, sub_id: str, filename: str, data: bytes) -> str:
        self.get(room_id).subroom(sub_id)
        if len(data) > MAX_FILE_BYTES:
            raise RoomError("file is larger than 50 MB")
        name = safe_filename(filename)
        folder = self._sub_dir(room_id, sub_id) / "materials"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)
        return name

    def materials(self, room_id: str, sub_id: str) -> list[str]:
        folder = self._sub_dir(room_id, sub_id) / "materials"
        if not folder.exists():
            return []
        return sorted(p.name for p in folder.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES)

    def remove_material(self, room_id: str, sub_id: str, filename: str) -> None:
        self.get(room_id).subroom(sub_id)
        name = Path(filename).name
        path = self._sub_dir(room_id, sub_id) / "materials" / name
        if name not in self.materials(room_id, sub_id):
            raise RoomError(f"no file {name!r} in this sub-room")
        path.unlink()

    # ---- quests ----------------------------------------------------------------------------
    def generate(self, room_id: str, sub_id: str, writer: QuestionWriter, per_level: int = 8,
                 chunk_size: int = 800, chunk_overlap: int = 100,
                 checker: QuestionChecker | None = None) -> SubRoomGeneration:
        """Read the sub-room's files, write its quest, and save it (replacing any earlier one)."""
        room = self.get(room_id)
        sub = room.subroom(sub_id)
        files = [self._sub_dir(room_id, sub_id) / "materials" / n for n in self.materials(room_id, sub_id)]
        if not files:
            raise RoomError("put some slides or practice problems in this sub-room first")
        pages = [p for f in files for p in load_file(f)]
        chunks = chunk_pages(pages, chunk_size, chunk_overlap)
        if not chunks:
            raise RoomError("no readable text in these files (handwritten pages need OCR, which isn't done yet)")
        bank, report = build_bank(chunks, writer, per_level=per_level, course=f"{room.name} · {sub.name}", checker=checker)
        self.save_subroom_bank(room_id, sub_id, bank)
        return SubRoomGeneration(report=report, files=len(files), pages=len(pages),
                                 ocr_pages=[(p.doc_id, p.page) for p in pages if p.needs_ocr])

    def save_subroom_bank(self, room_id: str, sub_id: str, bank: QuestionBank) -> QuestionBank:
        """Make a bank this sub-room's quest (replacing any earlier one). Level and question ids
        get the sub-room's id in front ("unit-4:L1-0") so they stay unique across the room."""
        room = self.get(room_id)
        sub = room.subroom(sub_id)
        prefix = f"{sub_id}:"
        for lv in bank.levels:
            lv.id = lv.id if lv.id.startswith(prefix) else prefix + lv.id
            lv.group = sub_id
            for q in lv.questions:
                q.id = q.id if q.id.startswith(prefix) else prefix + q.id
        if not bank.course:
            bank.course = f"{room.name} · {sub.name}"
        bank.validate()
        self._write_subbank(room_id, sub_id, bank)
        return bank

    def subroom_bank(self, room_id: str, sub_id: str) -> QuestionBank | None:
        return self._read_subbank(room_id, sub_id)

    def bank(self, room_id: str) -> QuestionBank:
        """All sub-rooms' quests in sub-room order. Empty if nothing has been generated yet."""
        room = self.get(room_id)
        levels: list[Level] = []
        for sub in room.subrooms:
            b = self.subroom_bank(room_id, sub.id)
            if b:
                for lv in b.levels:
                    lv.group = sub.id
                levels.extend(b.levels)
        return QuestionBank(levels=levels, course=room.name).validate()

    def summary(self, room_id: str) -> dict:
        room = self.get(room_id)
        subs = []
        for s in room.subrooms:
            b = self.subroom_bank(room_id, s.id)
            subs.append({
                "id": s.id, "name": s.name, "created": s.created,
                "materials": self.materials(room_id, s.id),
                "levels": len(b.levels) if b else 0,
                "questions": sum(len(lv.questions) for lv in b.levels) if b else 0,
            })
        return {"id": room.id, "name": room.name, "created": room.created, "subrooms": subs}


class PgRoomStore(RoomStore):
    """Rooms in Supabase (quest_rooms, quest_banks, quest_progress). No materials: uploads are off
    on the server, and a sub-room's quest comes from `python -m syllabot quest-upload`."""

    UPLOAD_HINT = ("Adding files and generating quests happen on your computer for rooms kept in Supabase: "
                   "make a bank there, then `python -m syllabot quest-upload <bank> --room <room> --subroom <unit>`.")

    def __init__(self, db):
        super().__init__(Path("/nonexistent-rooms"))  # paths are only used to validate ids
        self.db = db

    def _room_ids(self) -> list[str]:
        return self.db.room_ids()

    def _taken_ids(self) -> set[str]:
        return set(self.db.room_ids())

    def _read_room(self, room_id: str) -> dict | None:
        return self.db.get_room(room_id)

    def _write_room(self, room: Room) -> None:
        self.db.put_room(room.id, asdict(room))

    def _read_subbank(self, room_id: str, sub_id: str) -> QuestionBank | None:
        from syllabot.quest.pgstore import room_bank_key

        self._sub_dir(room_id, sub_id)
        data = self.db.get_bank(room_bank_key(room_id, sub_id))
        return QuestionBank.from_dict(data) if data is not None else None

    def _write_subbank(self, room_id: str, sub_id: str, bank: QuestionBank) -> None:
        from syllabot.quest.pgstore import room_bank_key

        self._sub_dir(room_id, sub_id)
        self.db.put_bank(room_bank_key(room_id, sub_id), bank.to_dict())

    def progress(self, room_id: str):
        from syllabot.quest.pgstore import PgProgress, room_progress_key

        self._room_dir(room_id)
        return PgProgress(self.db, room_progress_key(room_id))

    def version(self, room_id: str) -> str:
        self._room_dir(room_id)
        return self.db.room_version(room_id)

    def materials(self, room_id: str, sub_id: str) -> list[str]:
        return []

    def add_material(self, room_id: str, sub_id: str, filename: str, data: bytes) -> str:
        raise RoomError(self.UPLOAD_HINT)

    def remove_material(self, room_id: str, sub_id: str, filename: str) -> None:
        raise RoomError(self.UPLOAD_HINT)

    def generate(self, *args, **kwargs) -> SubRoomGeneration:
        raise RoomError(self.UPLOAD_HINT)


def open_room_store(settings, db=None) -> RoomStore:
    """Rooms on disk, or in Supabase when settings.quest_backend() == "supabase"."""
    if settings.quest_backend() == "supabase":
        from syllabot.quest.pgstore import QuestDB

        return PgRoomStore(db or QuestDB(settings.db_url))
    return RoomStore(settings.rooms_dir)
