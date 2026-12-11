# Evaluation

Every number on the resume comes from here, so the eval set matters more than the UI.

## 1. Write questions

Copy the example and add your own:

```bash
cp eval/questions.example.csv eval/questions.csv   # questions.csv is gitignored
```

| column | what to put |
|---|---|
| id | q001, q002, ... |
| question | what a student would actually ask |
| course | e.g. STATS3A03 |
| gold_doc | document id (file name, lowercased, see data/README.md) |
| gold_pages | page(s) that answer it, `12` or `12;13`. Empty if not answerable |
| answer_key | short reference answer |
| answerable | `yes` / `no`. Make about 20% `no` (outside the materials) |
| difficulty | `verbatim` (same words as the notes), `paraphrase`, `multi_page` |
| split | `dev` for tuning, `test` held out. Stage 2 never trains on `test` questions or their documents |

Don't put assignment or exam questions in here (academic integrity).

## 2. Run

```bash
python -m syllabot ingest                 # build data/index from data/raw
python eval/eval.py                       # dev split, full answers
python eval/eval.py --retrieval-only      # free: retrieval metrics only
python eval/eval.py --split test          # final numbers only
```

Try it on the bundled sample first:

```bash
python eval/eval.py --questions eval/questions.example.csv --index-from examples --split all
```

## Metrics

- **recall@k**: share of answerable questions whose gold page is in the top k retrieved chunks
- **MRR**: mean of 1/rank of the first gold page
- **abstain rate**: share of unanswerable questions where the system said "not in the materials"
- **false abstain rate**: share of answerable questions it wrongly refused
- **citation precision / recall**: cited pages vs gold pages
- **answer accuracy**: TODO, LLM judge against `answer_key` (spot-check 20 by hand)

Results are saved to `eval/results/` as JSON. TODO: bootstrap 95% CIs for stage 2.
