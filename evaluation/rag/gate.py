"""Deterministic retrieval-regression gate.

The gate runs a fixed query set over the curriculum corpus snapshot with the
production BM25 implementation and checks that the expected source ids still
rank in the top ``k``. It is the offline half of the RAG evaluation: it runs in
CI with no embedding provider, database or reranker model, and it fails when a
change to tokenization, BM25, chunk ids or result merging regresses retrieval.

Dense embeddings and the cross-encoder reranker are intentionally not part of
this gate (they need external models). ``retrieval_path`` in the report always
states which path actually ran. See ``docs/rag-evaluation.md``.
"""

from __future__ import annotations

import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from evaluation.rag.corpus import (
    DEFAULT_VECTOR_DB,
    CorpusChunk,
    RetrievalGateError,
    load_chroma_corpus,
)
from src.observability.rag_metrics import record_retrieval_eval
from src.retrieval.bm25 import BM25Index

RETRIEVAL_PATH = "bm25"
DENSE_SKIPPED_REASON = (
    "Dense embeddings and cross-encoder reranking need an embedding provider/model; "
    "the offline gate exercises the BM25 sparse path only."
)
MRR_TOLERANCE = 0.05

DEFAULT_DATASET = Path(__file__).resolve().parents[1] / "datasets" / "retrieval.json"
DEFAULT_BASELINE = Path(__file__).resolve().parents[1] / "regression" / "retrieval_baseline.json"


def _load_json(path: str | Path) -> Any:
    with open(path) as handle:
        return json.load(handle)


def load_retrieval_dataset(path: str | Path = DEFAULT_DATASET) -> dict[str, Any]:
    """Load and validate the fixed query set.

    Raises:
        RetrievalGateError: the file is missing or malformed.
    """
    dataset_path = Path(path)
    if not dataset_path.exists():
        raise RetrievalGateError(f"Retrieval dataset not found: {dataset_path}")
    data = _load_json(dataset_path)
    if not isinstance(data, dict) or not isinstance(data.get("cases"), list) or not data["cases"]:
        raise RetrievalGateError(f"Retrieval dataset has no cases: {dataset_path}")

    seen: set[str] = set()
    for case in data["cases"]:
        case_id = case.get("id")
        if not case_id or case_id in seen:
            raise RetrievalGateError(f"Retrieval case ids must be unique and non-empty: {case!r}")
        seen.add(case_id)
        if not case.get("query"):
            raise RetrievalGateError(f"Retrieval case {case_id!r} has no query")
        expected = case.get("expected_source_ids")
        if not expected:
            raise RetrievalGateError(f"Retrieval case {case_id!r} has no expected_source_ids")
    return data


def _build_index(chunks: list[CorpusChunk]) -> BM25Index:
    with tempfile.TemporaryDirectory() as tmp_dir:
        index = BM25Index(persist_path=str(Path(tmp_dir) / "bm25.pkl"))
        index.build(
            documents=[chunk.document for chunk in chunks],
            ids=[chunk.id for chunk in chunks],
            metadatas=[chunk.metadata for chunk in chunks],
        )
    return index


def _case_metrics(expected: list[str], ranked: list[str]) -> dict[str, float]:
    hits = [source_id for source_id in expected if source_id in ranked]
    reciprocal_rank = 0.0
    for source_id in hits:
        reciprocal_rank = max(reciprocal_rank, 1.0 / (ranked.index(source_id) + 1))
    return {
        "recall_at_k": len(hits) / len(expected),
        "reciprocal_rank": reciprocal_rank,
        "hit": 1.0 if hits else 0.0,
        "hits": hits,
    }


def evaluate_retrieval(
    dataset: dict[str, Any],
    chunks: list[CorpusChunk],
    k: int | None = None,
) -> dict[str, Any]:
    """Score every fixed query against the corpus with BM25."""
    raw_k = dataset.get("k") if k is None else k
    if raw_k is None:
        raw_k = 5
    try:
        top_k = int(raw_k)
    except (TypeError, ValueError) as exc:
        raise RetrievalGateError(f"invalid k: {raw_k!r}") from exc
    if top_k < 1:
        raise RetrievalGateError(f"k must be >= 1, got {top_k}")
    known_ids = {chunk.id for chunk in chunks}
    unknown = sorted(
        {
            source_id
            for case in dataset["cases"]
            for source_id in case["expected_source_ids"]
            if source_id not in known_ids
        }
    )
    if unknown:
        raise RetrievalGateError(
            "Expected source ids are not in the corpus snapshot: " + ", ".join(unknown[:10])
        )

    index = _build_index(chunks)
    cases: list[dict[str, Any]] = []
    # Score the whole corpus, then break score ties by source id. Truncating
    # inside BM25Index first would leave tie membership dependent on corpus row
    # order, which is exactly the nondeterminism this gate must not have.
    for case in dataset["cases"]:
        results = index.search(case["query"], n_results=len(chunks))
        ranked = [
            result["doc_id"] for result in sorted(results, key=lambda r: (-r["score"], r["doc_id"]))
        ][:top_k]
        metrics = _case_metrics(case["expected_source_ids"], ranked)
        cases.append(
            {
                "id": case["id"],
                "query": case["query"],
                "expected_source_ids": case["expected_source_ids"],
                "retrieved_source_ids": ranked,
                "recall_at_k": metrics["recall_at_k"],
                "reciprocal_rank": metrics["reciprocal_rank"],
                "hit": bool(metrics["hit"]),
            }
        )

    count = max(len(cases), 1)
    return {
        "retrieval_path": RETRIEVAL_PATH,
        "dense_skipped_reason": DENSE_SKIPPED_REASON,
        "k": top_k,
        "corpus_chunks": len(chunks),
        "cases": cases,
        "metrics": {
            "recall_at_k": sum(case["recall_at_k"] for case in cases) / count,
            "mrr": sum(case["reciprocal_rank"] for case in cases) / count,
            "hit_rate": sum(1.0 for case in cases if case["hit"]) / count,
        },
    }


def compare_to_baseline(
    report: dict[str, Any],
    baseline: dict[str, Any],
    mrr_tolerance: float = MRR_TOLERANCE,
) -> list[str]:
    """Return human-readable regressions against the stored baseline."""
    regressions: list[str] = []
    baseline_metrics = baseline.get("metrics", {})

    recall = report["metrics"]["recall_at_k"]
    baseline_recall = baseline_metrics.get("recall_at_k", 0.0)
    if recall + 1e-9 < baseline_recall:
        regressions.append(
            f"aggregate recall@{report['k']} dropped from {baseline_recall:.3f} to {recall:.3f}"
        )

    mrr = report["metrics"]["mrr"]
    baseline_mrr = baseline_metrics.get("mrr", 0.0)
    if mrr + mrr_tolerance + 1e-9 < baseline_mrr:
        regressions.append(
            f"aggregate MRR dropped from {baseline_mrr:.3f} to {mrr:.3f} "
            f"(tolerance {mrr_tolerance:.2f})"
        )

    baseline_cases = baseline.get("cases", {})
    current_ids = {case["id"] for case in report["cases"]}
    # A case deleted from the dataset must not silently vanish from the gate.
    for removed in sorted(set(baseline_cases) - current_ids):
        regressions.append(f"{removed}: case was removed since the baseline")

    if baseline.get("k") is not None and baseline["k"] != report["k"]:
        regressions.append(
            f"k changed from {baseline['k']} to {report['k']}; recall and MRR are not comparable"
        )
    if baseline.get("retrieval_path") and baseline["retrieval_path"] != report["retrieval_path"]:
        regressions.append(
            f"retrieval path changed from {baseline['retrieval_path']} "
            f"to {report['retrieval_path']}"
        )

    for case in report["cases"]:
        baseline_case = baseline_cases.get(case["id"])
        if baseline_case is None:
            regressions.append(f"{case['id']}: case is missing from the baseline")
        elif case["recall_at_k"] + 1e-9 < baseline_case.get("recall_at_k", 0.0):
            regressions.append(
                f"{case['id']}: recall@{report['k']} dropped from "
                f"{baseline_case['recall_at_k']:.3f} to {case['recall_at_k']:.3f}"
            )
        elif case["reciprocal_rank"] + 1e-9 < baseline_case.get("reciprocal_rank", 0.0):
            # The aggregate MRR tolerance can hide one case's rank dropping.
            regressions.append(
                f"{case['id']}: reciprocal rank dropped from "
                f"{baseline_case['reciprocal_rank']:.3f} to {case['reciprocal_rank']:.3f}"
            )
    return regressions


def _baseline_payload(report: dict[str, Any]) -> dict[str, Any]:
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "retrieval_path": report["retrieval_path"],
        "corpus_chunks": report["corpus_chunks"],
        "k": report["k"],
        "metrics": report["metrics"],
        "cases": {
            case["id"]: {
                "recall_at_k": case["recall_at_k"],
                "reciprocal_rank": case["reciprocal_rank"],
            }
            for case in report["cases"]
        },
    }


def run_retrieval_gate(
    dataset_path: str | Path = DEFAULT_DATASET,
    db_path: str | Path = DEFAULT_VECTOR_DB,
    baseline_path: str | Path = DEFAULT_BASELINE,
    k: int | None = None,
    save_baseline: bool = False,
) -> dict[str, Any]:
    """Run the gate and return a report with ``passed`` and ``regressions``."""
    dataset = load_retrieval_dataset(dataset_path)
    chunks = load_chroma_corpus(db_path)
    report = evaluate_retrieval(dataset, chunks, k=k)

    baseline_file = Path(baseline_path)
    baseline = _load_json(baseline_file) if baseline_file.exists() else None
    report["baseline"] = baseline

    if save_baseline:
        baseline_file.parent.mkdir(parents=True, exist_ok=True)
        with open(baseline_file, "w") as handle:
            json.dump(_baseline_payload(report), handle, indent=2)
            handle.write("\n")
        report["regressions"] = []
        report["passed"] = True
        record_retrieval_eval(report)
        return report

    if baseline is None:
        regressions = [f"no baseline found at {baseline_file}"]
    else:
        regressions = compare_to_baseline(report, baseline)
    report["regressions"] = regressions
    report["passed"] = not regressions
    record_retrieval_eval(report)
    return report


def write_retrieval_report(
    report: dict[str, Any],
    report_dir: str | Path = "evaluation/reports",
) -> Path:
    """Persist the gate report as JSON with a timestamp and return its path."""
    payload = {
        **report,
        "generated_at": report.get("generated_at") or datetime.now(timezone.utc).isoformat(),
    }
    path = Path(report_dir) / "rag_retrieval_report.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as handle:
        json.dump(payload, handle, indent=2)
        handle.write("\n")
    return path
