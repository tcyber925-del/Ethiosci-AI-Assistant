# RAG evaluation and retrieval regression gate

Two layers evaluate retrieval. They are deliberately separate: one is
deterministic and runs in CI, the other is semantic, optional and needs an LLM.

| Layer | Entry point | Needs | In CI |
|-------|-------------|-------|-------|
| Retrieval regression gate | `python -m evaluation.rag` | `rank-bm25` only | Yes (via pytest) |
| Ragas / heuristic QA eval | `python -m src.evaluation.ragas_test` | optional `ragas` + `datasets` | No |

Both report the path that actually ran, so a heuristic score is never
presented as a Ragas score.

## Retrieval regression gate

`evaluation/rag/` runs a fixed query set over the curriculum corpus snapshot
that is checked in at `data/vectors_new/chroma.sqlite3` and compares the result
with `evaluation/regression/retrieval_baseline.json`.

- **Corpus** (`evaluation/rag/corpus.py`): reads documents and metadata straight
  from the Chroma SQLite file (no `chromadb`, Postgres or embedding provider
  needed). Only the `METADATA` segment of the `ethiobio_curriculum` collection is
  read, which avoids stale copies left by earlier index rebuilds. The snapshot
  currently holds 1,276 chunks from Grades 9-12.
- **Fixed queries** (`evaluation/datasets/retrieval.json`): each case has a
  `query` and `expected_source_ids` (vector-store embedding ids). Cases with a
  `gold_id` also map to the shared gold set in `data/evaluation/gold_set.json`.
- **Gate** (`evaluation/rag/gate.py`): indexes the corpus with the production
  `BM25Index` from `src/retrieval/bm25.py`, retrieves the top `k` (default 5),
  and scores recall@k, reciprocal rank and hit rate. Score ties are broken by
  source id so results do not depend on SQLite row order.

The report always states `retrieval_path` (`bm25`) and why the dense path was
skipped. Dense embeddings and the cross-encoder reranker need an embedding
provider and model weights, which CI does not have.

### Commands

```bash
# Run the gate (writes evaluation/reports/rag_retrieval_report.json)
python -m evaluation.rag

# Through the evaluation CLI
python -m evaluation.run_all --rag

# Tests, including the gate against the committed baseline
pytest tests/evaluation/test_rag_retrieval_gate.py -v
```

`python -m evaluation.rag` exits non-zero on a regression. The pytest test is
part of the normal CI test job, so a retrieval regression fails CI.

### Current baseline

Recorded in `evaluation/regression/retrieval_baseline.json`:

| Metric | Baseline |
|--------|----------|
| recall@5 | 1.000 |
| MRR | 0.833 |
| hit rate@5 | 1.000 |

Every expected source id is retrieved in the top 5. Three cases (enzymes,
meiosis, ecosystem) have their best expected chunk at rank 2, contributing a
reciprocal rank of 0.5 each, which is why MRR is below 1.

### When to update the baseline

Update only for an intentional change, such as re-ingesting the corpus or
deliberately changing the query set:

```bash
python -m evaluation.rag --save-baseline
```

Review the diff of `evaluation/regression/retrieval_baseline.json` in the pull
request. A drop without an explained cause is a regression, not a new baseline.

`evaluation/run_all.py --all --save-baseline` deliberately does **not** update
the RAG baseline (it would hide a regression in the same run that checks it);
use `--rag --save-baseline` explicitly.

### Scope and limits

The gate covers tokenization, BM25 scoring, source-id mapping and result
ordering over a real curriculum snapshot. It cannot catch:

- embedding-model or dense-index regressions (no provider in CI);
- cross-encoder reranker regressions (no model weights in CI);
- ingestion/chunking regressions, unless the corpus snapshot is rebuilt.

For those, run the Ragas evaluation below against a live stack, or rebuild the
snapshot and refresh the baseline as part of the ingestion change.

## Observability and alerts

`python -m evaluation.rag` writes a timestamped report
(`generated_at`) and records the gate result as Prometheus gauges
(`rag_eval_recall_at_k`, `rag_eval_mrr`, `rag_eval_hit_rate`,
`rag_eval_passed`, `rag_eval_regressions`) in its own process. Because that
CLI process exits immediately, deployed metrics come from the scheduled
**Agent Evaluation** workflow (`.github/workflows/evaluate.yml`): it runs the
gate, then posts the report JSON to the deployed admin endpoint via
`POST /admin/rag-eval-report` with `X-API-Key: $INTERNAL_API_KEY`. The API
records the gauges in its own registry, where Prometheus scrapes `/metrics`.
The workflow still fails when the gate reports a regression, while the posted
`rag_eval_passed=0` and regression count drive the alerts.

The app publishes the committed baseline at startup
(`rag_eval_baseline_recall_at_k`, `rag_eval_baseline_mrr`) and only republishes
a local `evaluation/reports/rag_retrieval_report.json` if it is fresh. Reports
older than 8 days (by `generated_at`, or file mtime for legacy reports) are
ignored by both startup and the admin endpoint, so a stale failed report
cannot pin `rag_eval_passed=0` and keep `RagEvalGateFailed` firing. See
`docs/runbook.md` for the alert thresholds and the full RAG observability
table.

## Ragas and the heuristic fallback

`src/evaluation/ragas_test.py` measures faithfulness, answer relevancy, context
recall and context precision. `ragas` and `datasets` are optional, undeclared
dependencies installed on demand; without them the harness falls back to
heuristic scoring and reports that path.

```bash
uv pip install ragas datasets     # optional, not a declared dependency
python -m src.evaluation.ragas_test
```

Every result carries a `method` key:

| `method` | Meaning |
|----------|---------|
| `ragas` | Ragas metrics ran. |
| `heuristic` | Ragas/datasets missing; word-overlap fallback ran, with `fallback_reason`. |
| `error` | Ragas raised; `error` has the message. |

The heuristic fallback scores faithfulness and answer relevancy by word overlap
and **reports 0.0 for context recall and context precision** because it cannot
judge them. It is a smoke check, not a retrieval-quality measurement; use the
retrieval gate above for retrieval regressions.
