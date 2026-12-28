# Quest mode

A game layer for studying: each lecture is a level and each practice set is a boss level.
Answer questions to clear levels, earn coins and stars, and set your own rewards that unlock
treasure chests ("100 correct answers → bubble tea").

## Pieces

| File | What it does |
|---|---|
| `backend/syllabot/quest/bank.py` | Question bank schema (levels → questions), JSON load/save with validation, answer checking (`1/4`, `−0.5` and tolerances work) |
| `backend/syllabot/quest/progress.py` | Coins, hearts → stars, level unlocking, wrong-answer book, daily streak, study time, goals and chests. Saved to `data/quest/progress.json` (or Supabase) |
| `backend/syllabot/quest/pgstore.py` | Banks, progress and rooms in Supabase Postgres (see "Where quest data lives") |
| `backend/syllabot/quest/convert.py` | Reads a bank file for `quest-upload`: backend `.json`, or the standalone quest page's `questions.js` |
| `backend/syllabot/quest/generate.py` | Writes questions from ingested chunks. One level per document; every question must cite the `[S#]` excerpts it came from or it is dropped. Writers: `offline` (free fill-in-the-blank, default) or `claude` |
| `backend/syllabot/quest/verify.py` | Self-check: each generated question is checked against the pages it cites before it can enter a level (`heuristic` default, or the eval LLM judge) |
| `backend/syllabot/quest/api.py` | `QuestService` (state, answer, finish, revive, study, goals, settings, weak-topic map) and FastAPI routes under `/quest` and `/rooms/{room_id}/quest` |
| `backend/syllabot/rooms.py` | Rooms (one per exam) and sub-rooms (one per unit): materials, generation, the room's merged quest |
| `frontend/app/quest/QuestBoard.tsx` | The game board: level map grouped by sub-room, play screen, chests, review, weak spots |
| `frontend/app/quest/page.tsx`, `frontend/app/rooms/` | `/quest` (single quest), `/rooms` (list, new room), `/rooms/<id>` (sub-rooms, uploads, generate, the room's board) |
| `examples/quest_bank.example.json` | A tiny bank from `examples/sample_notes.txt`, served when you have no bank yet |

## Where quest data lives

| `SYLLABOT_QUEST_STORE` | Banks, progress, rooms |
|---|---|
| `auto` (default) | `supabase` when the chunks are in Supabase (`SYLLABOT_VECTOR_STORE=pgvector` and `SUPABASE_DB_URL` set), else `files` |
| `files` | `data/quest/bank.json`, `data/quest/progress.json`, `data/rooms/` |
| `supabase` | tables `quest_banks`, `quest_progress`, `quest_rooms` in the `SUPABASE_DB_URL` database (`backend/syllabot/quest/pgstore.py`) |

The deployed server uses Supabase: its disk is wiped on every restart, and course questions
can't go in the public repo. Run `python -m syllabot init-db` once to add the tables, then put a
bank there from your own computer:

```bash
python -m syllabot quest-upload bank.json                                     # the /quest page
python -m syllabot quest-upload bank.json --room "3A03 Final" --subroom "Unit 4"   # a room (created if missing)
python -m syllabot quest-upload questions.js --dry-run --out bank.json        # convert the standalone page's file
```

`quest-upload` reads a bank in the schema below (`.json`) or the standalone quest page's
`questions.js` (`quest/convert.py`). The API notices a new bank on the next request; no restart.
Rooms kept in Supabase have no materials (uploads are off on the server), so a sub-room's quest
comes from `quest-upload --room ... --subroom ...` rather than the Generate button.
Progress updates lock their row, so two answers at once can't overwrite each other.

## Rules

- Correct: +10 coins, +5 more the first time a question is answered correctly
- Wrong: the question goes into the wrong-answer book, and in a level you lose a heart (3 per run)
- Forgetting curve: a missed question comes back 1 day later; each correct answer on or after its
  due day moves it to the next gap (1 → 3 → 7 days); passing the 7-day check clears it. Missing it
  again starts over. "Today's reviews" plays what's due, most overdue first
- Finish with hearts left to clear the level; stars = hearts left; first clear +30 coins
- The next level unlocks when the previous one is cleared (or turn on "unlock every level")
- Wrong-answer review: no hearts, +5 coins
- Streak: days in a row with at least one answer; on day 2+ the first answer gives 5 × streak (max 35) coins
- Goals count from the moment you set them; open the chest when it's reached for +50 coins
- Revive after losing all hearts for 30 coins

## Rooms

A room is one exam ("3A03 Final"); it holds sub-rooms, one per unit ("Unit 4"). Drop slides and
practice problems into a sub-room and press Generate: Syllabot reads that sub-room's files, writes
one level per document (practice sets, assignments, exams and solutions become boss levels),
self-checks each question against the pages it cites, and saves the sub-room's quest. The room's
board shows every sub-room's levels; levels unlock in order inside each sub-room, and coins,
stars, the wrong-answer book, streak and chests are counted for the whole room.

Everything lives in `data/rooms/` (gitignored): `room.json`, `progress.json`, and per sub-room
`materials/` and `bank.json`. Regenerating a sub-room replaces its questions; the room's progress
stays.

| Setting | Default | |
|---|---|---|
| `SYLLABOT_QUEST_WRITER` | `offline` | `claude` writes real questions (costs API usage) |
| `SYLLABOT_QUEST_CHECK` | `heuristic` | `claude` uses the eval LLM judge (costs usage), `none` turns it off |
| `SYLLABOT_ROOMS_DIR` | `data/rooms` | |

The offline writer only blanks out a word from a sentence in the slides. It lets you try rooms
end to end for free, but the questions are much weaker than Claude's.

## Weak spots

The board lists levels (lectures / practice sets) by accuracy, weakest first, with how many of
their questions are still in the wrong-answer book.

## Self-check

Generated questions record their source document and page. Before a question enters a level,
a checker reads it next to those pages:

- `heuristic` (free): a multiple-choice answer's key words must appear in the cited text and the
  choices must all differ; a numeric answer, or every number in its prompt, must appear in it.
- `claude`: the eval LLM judge (`syllabot/judge.py`) must say the answer and explanation are
  faithful to the excerpts.

Dropped questions are listed in the generate report. A check filters; it can't prove a question
right, so read generated questions before trusting them.

## Later: themes

Ziyi wants more looks than the Mario-like one (planned, not built). The plan: keep colours, fonts,
borders and the sprites (blocks, chest, hearts) behind CSS variables and a small sprite map in
`quest.css`, and add a theme switcher (stored with the room's progress) so a room can use, say, a
pastel, pixel or space theme without touching the game logic.

## Making a bank from your course

```bash
python -m syllabot ingest data/raw/STATS3A03        # local index
python -m syllabot quest-generate --course "STATS 3A03" --writer claude --check heuristic   # claude costs usage
```

This writes `data/quest/bank.json` (gitignored, like all course material). Generated questions are
a draft: read them against the slides before you trust them, the same way the eval set is checked.
You can also write a bank by hand in the same JSON format (see `bank.py`).

Then run the backend and frontend as usual and open http://localhost:3000/quest, or use rooms at
http://localhost:3000/rooms instead.

## Why the server keeps the answers

`/quest/state` sends questions without answers or explanations; `/quest/answer` checks the
response and returns the explanation and the source pages. That keeps the page honest and means
the same checking code is used by tests, the API and (later) the eval tooling.
