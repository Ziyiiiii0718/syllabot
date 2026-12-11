# Syllabot

A study assistant that answers questions **only from your own course materials**, cites the
page every answer comes from, and says so when the materials don't cover a question.

The goal of the project is measurable retrieval quality: a hand-labelled eval set, a baseline,
and a fine-tuned embedding model that beats the baseline with confidence intervals.

> Status: early scaffold. The pipeline runs end to end on a sample file; see the roadmap below.

## How it works

```
 PDF / notes ──> parse by page ──> chunk ──> embed ──> vector store
                 (doc_id, page)                         (local numpy -> Supabase pgvector)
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
| Vector store | local numpy index now, Supabase pgvector next (`supabase/schema.sql`) |
| Generation | Claude API (`claude-opus-5-5`), or a free extractive mode for testing |
| Backend | FastAPI (`/ask`, `/upload`, `/health`) |
| Frontend | Next.js + TypeScript |
| Eval | `eval/eval.py`: recall@k, MRR, abstention, citation precision/recall |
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

Web app:

```bash
cd backend && uvicorn syllabot.api:app --reload --port 8000
cd frontend && npm install && npm run dev  # http://localhost:3000
```

## Project layout

```
backend/
  syllabot/
    ingest/loaders.py    PDF/text -> pages, OCR hook for handwritten notes
    ingest/chunking.py   pages -> chunks that never cross a page
    embeddings.py        hashing (offline) and sentence-transformers embedders
    store/local.py       numpy vector store saved to data/index
    store/pgvector.py    Supabase store (TODO)
    generation.py        prompt, Claude call, [S#] citation parsing
    pipeline.py          ingest + QAEngine with the two abstention gates
    evaluation.py        eval-set loader and metrics
    api.py               FastAPI app
    cli.py               python -m syllabot ingest | ask
  tests/
frontend/                Next.js app (upload + ask + sources)
eval/                    eval.py, question template, how to label
supabase/schema.sql      tables for pgvector
data/                    your course files and the index (gitignored)
examples/                a tiny sample file written for this repo
```

## Roadmap

- [x] Scaffold: parsing by page, chunking, local index, citations, two abstention gates, eval metrics, API, minimal UI
- [ ] **Stage 0**: pick course materials, write the first 20 eval questions (~20% unanswerable)
- [ ] **Stage 1 (MVP)**: real embeddings, Supabase pgvector, Claude answers, click a citation to open the page, LLM-judge answer accuracy, tune the abstention threshold, baseline table in this README
- [ ] OCR / vision transcription for handwritten notes, compared on the eval set
- [ ] **Stage 2**: synthetic question generation, hard-negative mining, fine-tune the embedder (Colab notebook), BM25 vs baseline vs fine-tuned with bootstrap 95% CIs
- [ ] **Stage 3+**: hybrid search + reranking, or a calibrated "is this answer supported?" classifier

## Results

_Baseline and fine-tuned numbers go here once the eval set exists._

## Notes on materials

Course slides usually belong to the instructor. Raw course files stay in `data/` (gitignored)
and are never committed. A public demo should use open materials instead. This is a study
tool for reviewing material, not for assignments or exams.
