# data/

Everything in this folder except this README is gitignored, so course files never end up on GitHub.

```
data/
  raw/            put course files here, one folder per course
    STATS3A03/
      lecture01.pdf
      mock_midterm1.pdf
  index/          created by `python -m syllabot ingest` (vectors + chunk text)
  quest/          bank.json (quest questions) and progress.json (coins, stars, goals); see docs/QUEST.md
  rooms/          one folder per exam room: room.json, progress.json, and per sub-room materials/ + bank.json
```

- File names become document ids: `Lecture 5 - Regression.pdf` -> `lecture_5_regression`.
  Use these ids in `eval/questions.csv` (`gold_doc` column).
- Handwritten notes (Notability exports) have no text layer. Ingest lists those pages as
  "need OCR" and skips them for now. OCR is a TODO in `backend/syllabot/ingest/loaders.py`.
- Only use materials you're allowed to use. For a public demo, swap in open materials
  (e.g. MIT OpenCourseWare or an open textbook).
