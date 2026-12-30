"""Quest banks, progress and rooms in Supabase Postgres (SYLLABOT_QUEST_STORE=supabase).

A host like Render's free plan wipes its disk on every restart, and course questions can't go
in a public repo, so on the deployed server quest data lives in the same database as the
chunks (SUPABASE_DB_URL). Three tables, created by `python -m syllabot init-db`
(supabase/schema.sql), each one JSON document per row in the same shape the files use:

    quest_banks     bank_key      'main' (the /quest page) or 'room/<room_id>/<sub_id>'
    quest_progress  progress_key  'main' or 'room/<room_id>'
    quest_rooms     room_id       name, created, sub-rooms in order

Banks get there with `python -m syllabot quest-upload <file>`, run on your own computer.

One connection is kept open and used by one request at a time (a lock), which is plenty for
one person's study site. If the pooler drops it, the next call reconnects and tries once more.
Progress updates lock their row (select ... for update), so two answers can't overwrite each other.
"""

from __future__ import annotations

import json
import logging
from threading import Lock
from typing import Callable

from syllabot.quest.progress import Progress

log = logging.getLogger("syllabot.quest")

MAIN = "main"
TABLES = ("quest_banks", "quest_progress", "quest_rooms")


class QuestStoreError(RuntimeError):
    """The quest database can't be used (missing tables, no URL). Shown to the user as a 503."""


def room_bank_key(room_id: str, sub_id: str) -> str:
    return f"room/{room_id}/{sub_id}"


def room_progress_key(room_id: str) -> str:
    return f"room/{room_id}"


class QuestDB:
    def __init__(self, db_url: str = "", conn=None):
        """Pass db_url to connect when first needed, or an open psycopg connection (tests).
        Nothing connects until the first query, so a server without the URL still starts."""
        self.db_url = db_url
        self._conn = conn
        self._lock = Lock()

    # ---- connection --------------------------------------------------------------------
    def _connect(self):
        from syllabot.store.pgvector import connect

        return connect(self.db_url)

    def _run(self, fn: Callable):
        """Run fn(conn) inside a transaction. Reconnect and retry once if the connection broke."""
        import psycopg

        with self._lock:
            for attempt in (1, 2):
                if self._conn is None or self._conn.closed:
                    if not self.db_url:
                        raise QuestStoreError(
                            "Quest data is set to live in Supabase, but SUPABASE_DB_URL isn't set (see .env.example)."
                        )
                    self._conn = self._connect()
                try:
                    with self._conn.transaction():
                        return fn(self._conn)
                except psycopg.errors.UndefinedTable:
                    raise QuestStoreError(
                        "The quest tables aren't in Supabase yet. Run `python -m syllabot init-db` on your computer."
                    ) from None
                except psycopg.OperationalError:
                    if attempt == 2 or not self.db_url:
                        raise
                    log.warning("quest database connection lost, reconnecting")
                    try:
                        self._conn.close()
                    except Exception:
                        pass
                    self._conn = None

    def tables_ready(self) -> bool:
        def fn(c):
            return all(c.execute("select to_regclass(%s) is not null", (t,)).fetchone()[0] for t in TABLES)

        return self._run(fn)

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()

    # ---- banks -------------------------------------------------------------------------
    def get_bank(self, key: str) -> dict | None:
        row = self._run(lambda c: c.execute("select bank from quest_banks where bank_key = %s", (key,)).fetchone())
        return row[0] if row else None

    def put_bank(self, key: str, bank: dict) -> None:
        self._run(lambda c: c.execute(
            """
            insert into quest_banks (bank_key, course, bank, updated_at) values (%s, %s, %s::jsonb, now())
            on conflict (bank_key) do update
              set course = excluded.course, bank = excluded.bank, updated_at = now()
            """,
            (key, str(bank.get("course", "")), json.dumps(bank, ensure_ascii=False)),
        ))

    def delete_bank(self, key: str) -> None:
        self._run(lambda c: c.execute("delete from quest_banks where bank_key = %s", (key,)))

    def bank_version(self, key_or_prefix: str, prefix: bool = False) -> str:
        """Changes whenever a matching bank is saved: lets the API notice an upload without a restart."""
        if prefix:
            sql = ("select coalesce(string_agg(bank_key || '@' || updated_at::text, ',' order by bank_key), '')"
                   " from quest_banks where left(bank_key, length(%s)) = %s")
            args = (key_or_prefix, key_or_prefix)
        else:
            sql = "select coalesce((select updated_at::text from quest_banks where bank_key = %s), '')"
            args = (key_or_prefix,)
        return self._run(lambda c: c.execute(sql, args).fetchone()[0])

    # ---- progress ----------------------------------------------------------------------
    def get_progress(self, key: str) -> dict | None:
        row = self._run(lambda c: c.execute(
            "select progress from quest_progress where progress_key = %s", (key,)).fetchone())
        return row[0] if row else None

    def update_progress(self, key: str, fn: Callable[[dict | None], dict]):
        """Read the row with a lock, let fn change it, write it back, all in one transaction.
        fn returns (new progress dict, anything); the anything is returned."""

        def tx(c):
            # Make sure the row exists so `for update` has something to lock.
            c.execute(
                "insert into quest_progress (progress_key, progress) values (%s, '{}'::jsonb)"
                " on conflict (progress_key) do nothing",
                (key,),
            )
            current = c.execute(
                "select progress from quest_progress where progress_key = %s for update", (key,)
            ).fetchone()[0]
            new, out = fn(current or None)
            c.execute(
                "update quest_progress set progress = %s::jsonb, updated_at = now() where progress_key = %s",
                (json.dumps(new, ensure_ascii=False), key),
            )
            return out

        return self._run(tx)

    # ---- rooms -------------------------------------------------------------------------
    def room_ids(self) -> list[str]:
        rows = self._run(lambda c: c.execute("select room_id from quest_rooms order by room_id").fetchall())
        return [r[0] for r in rows]

    def get_room(self, room_id: str) -> dict | None:
        row = self._run(lambda c: c.execute("select room from quest_rooms where room_id = %s", (room_id,)).fetchone())
        return row[0] if row else None

    def put_room(self, room_id: str, room: dict) -> None:
        self._run(lambda c: c.execute(
            """
            insert into quest_rooms (room_id, room, updated_at) values (%s, %s::jsonb, now())
            on conflict (room_id) do update set room = excluded.room, updated_at = now()
            """,
            (room_id, json.dumps(room, ensure_ascii=False)),
        ))

    def room_version(self, room_id: str) -> str:
        room = self._run(lambda c: c.execute(
            "select coalesce((select updated_at::text from quest_rooms where room_id = %s), '')", (room_id,)
        ).fetchone()[0])
        return room + "|" + self.bank_version(f"room/{room_id}/", prefix=True)


class PgProgress:
    """One progress document in quest_progress. Same interface as progress.FileProgress."""

    def __init__(self, db: QuestDB, key: str):
        self.db = db
        self.key = key

    def load(self) -> Progress:
        d = self.db.get_progress(self.key)
        return Progress.from_dict(d) if d else Progress()

    def update(self, fn: Callable[[Progress], dict]) -> tuple[Progress, dict]:
        latest: dict = {}

        def change(current: dict | None):
            p = Progress.from_dict(current) if current else Progress()
            out = fn(p)
            latest["p"] = p
            return p.to_dict(), out

        out = self.db.update_progress(self.key, change)
        return latest["p"], out
