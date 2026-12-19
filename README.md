# Syllabot

A study assistant that answers questions **only from your own course materials**, cites the
page every answer comes from, and says so when the materials don't cover a question.

The goal of the project is measurable retrieval quality: a hand-labelled eval set, a baseline,
and a fine-tuned embedding model that beats the baseline with confidence intervals.

> Status: early scaffold. The pipeline runs end to end on a sample file; see the roadmap below.

A detailed step-by-step walkthrough of how the project was built (in Chinese, with an English
interview Q&A and a glossary) is in [docs/WALKTHROUGH_zh.md](docs/WALKTHROUGH_zh.md).

## How it works

```
 PDF / notes ──> parse by page ──> chunk ──> embed ──> vector store
                 (doc_id, page)                         (local numpy or Supabase pgvector)
                                                              │
 question ──> embed ──> top-k chunks ──> gate 1: best score < threshold? ──> "not in the materials"
                                              │ no
                                              v
                                 LLM answers from the chunks only, citing [S1], [S2] ...
                                              │
                         gate 2: model says NOT_IN_MATERIALS? ──> "not in the materials"
                                              │ no
                                              v
                              answer with [lecture_05, p.12] citations
```

| Part | Tech |
|---|---|
| Parsing | PyMuPDF (one record per page; pages with no text layer are flagged for OCR) |
| Embeddings | sentence-transformers, baseline `BAAI/bge-small-en-v1.5`; an offline hashing embedder for tests |
| Vector store | local numpy index (default) or Supabase pgvector (`SYLLABOT_VECTOR_STORE=pgvector`) |
| Generation | Claude API (`claude-opus-5-5`), or a free extractive mode for testing |
| Backend | FastAPI (`/ask`, `/upload`, `/health`) |
| Frontend | Next.js + TypeScript |
| Eval | `eval/eval.py`: recall@k, MRR, abstention, citation precision/recall, optional LLM-judge accuracy and faithfulness, bootstrap 95% CIs on every metric |
| Fine-tuning (stage 2) | PyTorch + sentence-transformers, MultipleNegativesRankingLoss with hard negatives |

## Quick start

Needs Python 3.10+ and Node 18+.

```bash
# backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
pip install -e .
pytest                                   # should all pass

# try it on the bundled sample (no API key, no model download)
cd ..
python -m syllabot ingest examples
python -m syllabot ask -v "How many degrees of freedom does the slope t test have?"
python eval/eval.py --questions eval/questions.example.csv --index-from examples --split all
```

Use your own materials:

```bash
cp .env.example .env                     # add ANTHROPIC_API_KEY, set SYLLABOT_GENERATOR=claude
mkdir -p data/raw/STATS3A03              # put PDFs here (gitignored)
python -m syllabot ingest                # indexes data/raw
python -m syllabot ask "..."
```

Real embeddings: `pip install -r backend/requirements-ml.txt`, then `SYLLABOT_EMBEDDER=sbert` and re-run ingest.

### Supabase (pgvector)

The local index is fine for one course on one laptop. Use Supabase when the web app should
read the same index from anywhere. One database holds several embedding models side by side
(rows are keyed by `embedder`), so the baseline and a fine-tuned model can be compared on the
same data.

1. Create a free project at supabase.com. In **Connect**, copy the **Session pooler**
   connection string (it works on IPv4 networks; the direct one is IPv6-only).
2. Install the driver and point Syllabot at the database:

   ```bash
   pip install -r backend/requirements-pg.txt
   # in .env
   SYLLABOT_VECTOR_STORE=pgvector
   SUPABASE_DB_URL=postgresql://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres
   ```

3. Create the tables, then ingest and ask as usual:

   ```bash
   python -m syllabot init-db               # runs supabase/schema.sql, safe to re-run
   python -m syllabot ingest                # chunks go to Supabase instead of data/index
   python -m syllabot ask "..."
   ```

Re-ingesting a document replaces its old chunks for that embedder; other documents and other
embedders are left alone. `eval/eval.py --index-from` always builds a throwaway local index, so
experiments never write to Supabase.

To run the pgvector tests against a real database (they are skipped otherwise), use a scratch
database, not the one with your index:

```bash
SYLLABOT_TEST_DB_URL=postgresql://... pytest tests/test_pgvector.py
```

### Web app


```bash
cd backend && uvicorn syllabot.api:app --reload --port 8000
cd frontend && npm install && npm run dev  # http://localhost:3000
```

The browser only talks to the Next.js server (`/api/ask`, `/api/upload`), which forwards
requests to FastAPI with the API token added server-side (`frontend/lib/backend.ts`).

### Deploy

Frontend on Vercel, API on Render (Docker, `render.yaml`), vectors in Supabase pgvector.
Step-by-step checklist (in Chinese): [`docs/DEPLOY_zh.md`](docs/DEPLOY_zh.md). The deployment
keeps course content private:

- the whole site sits behind a password (`SITE_PASSWORD`, `frontend/middleware.ts`);
- the API needs a bearer token (`SYLLABOT_API_TOKEN`) for `/ask`, `/upload` and `/ready`;
  `/health` is public and says nothing about the content;
- uploads are off on the server (`SYLLABOT_ALLOW_UPLOAD=false`); course files are ingested
  from your own machine straight into Supabase;
- row level security is on for both tables, so Supabase's public REST API can't read them
  (`python -m syllabot check-db` or `supabase/check.sql` verifies this).

## Project layout

```
backend/
  syllabot/
    ingest/loaders.py    PDF/text -> pages, OCR hook for handwritten notes
    ingest/chunking.py   pages -> chunks that never cross a page
    embeddings.py        hashing (offline) and sentence-transformers embedders
    store/local.py       numpy vector store saved to data/index
    store/pgvector.py    Supabase / pgvector store (same interface)
    generation.py        prompt, Claude call, [S#] citation parsing
    pipeline.py          ingest + QAEngine with the two abstention gates
    evaluation.py        eval-set loader and metrics
    judge.py             LLM judge for answer accuracy + faithfulness (off by default)
    stats.py             bootstrap confidence intervals
    api.py               FastAPI app (/ask, /upload, /health, /ready, token check)
    cli.py               python -m syllabot ingest | ask | init-db | check-db
  tests/
  Dockerfile             API container (build from the repo root)
frontend/                Next.js app (upload + ask + sources)
  app/api/               server-side proxy routes that add the API token
  middleware.ts          password gate for the whole site
eval/                    eval.py, question template, how to label
supabase/schema.sql      tables for pgvector + row level security (`python -m syllabot init-db` runs it)
supabase/check.sql       read-only check of the database setup (`python -m syllabot check-db`)
render.yaml              Render Blueprint for the API
docs/DEPLOY_zh.md        deployment checklist
data/                    your course files and the index (gitignored)
examples/                a tiny sample file written for this repo
```

## Roadmap

- [x] Scaffold: parsing by page, chunking, local index, citations, two abstention gates, eval metrics, API, minimal UI
- [ ] **Stage 0**: pick course materials, write the first 20 eval questions (~20% unanswerable)
- [x] Supabase pgvector store, selectable with `SYLLABOT_VECTOR_STORE=pgvector`
- [x] LLM judge for answer accuracy and faithfulness (`--judge claude`, off by default), bootstrap 95% CIs on every eval metric
- [x] Deployment config: Dockerfile, Render Blueprint, password-protected Vercel frontend, API token, RLS check (not deployed yet)
- [ ] **Stage 1 (MVP)**: real embeddings, Claude answers, click a citation to open the page, spot-check the LLM judge by hand, tune the abstention threshold, baseline table in this README
- [ ] OCR / vision transcription for handwritten notes, compared on the eval set
- [ ] **Stage 2**: synthetic question generation, hard-negative mining, fine-tune the embedder (Colab notebook), BM25 vs baseline vs fine-tuned with paired bootstrap CIs on the differences
- [ ] **Stage 3+**: hybrid search + reranking, or a calibrated "is this answer supported?" classifier

## Results

_Baseline and fine-tuned numbers go here once the eval set exists._

## Notes on materials

Course slides usually belong to the instructor. Raw course files stay in `data/` (gitignored)
and are never committed. A public demo should use open materials instead. This is a study
tool for reviewing material, not for assignments or exams.
