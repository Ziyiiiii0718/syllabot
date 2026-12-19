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
| gold_pages | page(s) that answer it, `12` or `12;13`. A page in another file is `doc_id:page`, e.g. `9;unit4_lec4_f26:2`. Empty if not answerable |
| answer_key | short reference answer |
| answerable | `yes` / `no`. Make about 20% `no` (outside the materials) |
| difficulty | `verbatim` (same words as the notes), `paraphrase`, `multi_page` |
| split | `dev` for tuning, `test` held out. Stage 2 never trains on `test` questions or their documents |

Don't put assignment or exam questions in here (academic integrity).

Slides are often built up one bullet at a time, so the same fact sits on several consecutive
pages. List every page that has the answer as gold, or recall will count a correct page as a miss.

## 2. Run

```bash
python -m syllabot ingest                 # build data/index from data/raw
python eval/eval.py                       # dev split, full answers
python eval/eval.py --retrieval-only      # free: retrieval metrics only
python eval/eval.py --split test          # final numbers only
python eval/eval.py --judge claude        # also grade answers with an LLM judge (costs API calls)
```

Compare retrieval setups on the same questions (free, no API calls):

```bash
python eval/compare.py --data data/raw/STATS3A03 --split all \
    --setup "baseline: " --setup "bm25: retriever=bm25" --setup "hybrid: retriever=hybrid"
```

It prints every metric with its 95% CI and the paired difference against the first setup.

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
- **answer accuracy** (LLM judge): judge grades each answer against `answer_key` as correct (1),
  partially correct (0.5) or incorrect (0). Averaged over all answerable questions, and a wrong
  refusal counts as 0, so this is the end-to-end number
- **faithfulness** (LLM judge): share of graded answers whose every claim is supported by the
  retrieved excerpts (judged against the excerpts only, not the judge's own knowledge)

Results are saved to `eval/results/` as JSON, including each judge verdict and its reasoning
under `per_question`.

## LLM judge

Off by default, so the eval stays free and runs with no API key. To turn it on:

1. Put `ANTHROPIC_API_KEY=...` in `.env` (Claude Console, set a spending limit there).
2. Run `python eval/eval.py --judge claude`, or set `SYLLABOT_JUDGE=claude` in `.env`.
   `--judge-model` / `SYLLABOT_JUDGE_MODEL` picks the model (default `claude-opus-5-5`).

It makes one API call per answerable question that the system answered (refusals score 0 with no
call), so 30 questions is about 30 short calls. Structured outputs force a JSON verdict. If the
judge declines to grade an item, that item is skipped and counted under "skipped", not marked wrong.

Before quoting judge numbers, read ~20 verdicts in the results JSON and check you agree with them.
If you disagree often, fix the `answer_key`s or the prompt in `backend/syllabot/judge.py` first.

To plug in a different grader, pass any object with a `name` and a
`grade(question, answer_key, answer, retrieved) -> JudgeVerdict` method to `evaluate(..., judge=...)`.

## Confidence intervals

Every metric is printed with a 95% percentile bootstrap interval: the questions are resampled with
replacement 2000 times and the metric is recomputed each time. With 30 questions a recall of 0.80
can easily be anywhere from about 0.63 to 0.93, so report the interval next to the number.

- `--bootstrap N` sets the number of resamples (`0` turns intervals off), `--seed` makes them reproducible
- Intervals are saved in the results JSON under `result.ci`
- A metric that is the same on every question (all hits, say) gets a zero-width interval. That
  means the sample shows no spread, not that the number is certain
- To compare two systems, look at the **paired** difference (`eval/compare.py`,
  `syllabot.stats.paired_bootstrap_diff`): it resamples questions once for both systems, so how
  hard each question is cancels out. Its interval is much tighter than two separate intervals,
  and if it excludes 0 the difference is real for questions like these
