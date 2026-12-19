# Quest mode

A game layer for studying: each lecture is a level and each practice set is a boss level.
Answer questions to clear levels, earn coins and stars, and set your own rewards that unlock
treasure chests ("100 correct answers → bubble tea").

## Pieces

| File | What it does |
|---|---|
| `backend/syllabot/quest/bank.py` | Question bank schema (levels → questions), JSON load/save with validation, answer checking (`1/4`, `−0.5` and tolerances work) |
| `backend/syllabot/quest/progress.py` | Coins, hearts → stars, level unlocking, wrong-answer book, daily streak, study time, goals and chests. Saved to `data/quest/progress.json` |
| `backend/syllabot/quest/generate.py` | Writes questions from ingested chunks with Claude. One level per document; every question must cite the `[S#]` excerpts it came from or it is dropped |
| `backend/syllabot/quest/api.py` | FastAPI routes under `/quest` (state, answer, finish, revive, study, goals, settings) |
| `frontend/app/quest/page.tsx` | The game page at `/quest`: level map, play screen, chests, wrong-answer review |
| `examples/quest_bank.example.json` | A tiny bank from `examples/sample_notes.txt`, served when you have no bank yet |

## Rules

- Correct: +10 coins, +5 more the first time a question is answered correctly
- Wrong: the question goes into the wrong-answer book, and in a level you lose a heart (3 per run)
- Finish with hearts left to clear the level; stars = hearts left; first clear +30 coins
- The next level unlocks when the previous one is cleared (or turn on "unlock every level")
- Wrong-answer review: no hearts, +5 coins, a correct answer removes the question from the book
- Streak: days in a row with at least one answer; on day 2+ the first answer gives 5 × streak (max 35) coins
- Goals count from the moment you set them; open the chest when it's reached for +50 coins
- Revive after losing all hearts for 30 coins

## Making a bank from your course

```bash
python -m syllabot ingest data/raw/STATS3A03        # local index
python -m syllabot quest-generate --course "STATS 3A03" --per-level 8   # calls the API, costs usage
```

This writes `data/quest/bank.json` (gitignored, like all course material). Generated questions are
a draft: read them against the slides before you trust them, the same way the eval set is checked.
You can also write a bank by hand in the same JSON format (see `bank.py`).

Then run the backend and frontend as usual and open http://localhost:3000/quest.

## Why the server keeps the answers

`/quest/state` sends questions without answers or explanations; `/quest/answer` checks the
response and returns the explanation and the source pages. That keeps the page honest and means
the same checking code is used by tests, the API and (later) the eval tooling.
