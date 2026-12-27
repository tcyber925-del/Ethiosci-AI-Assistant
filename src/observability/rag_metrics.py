"""Metrics for RAG retrieval failure modes and the offline retrieval gate.

Metric names mirror the structured log events they accompany so dashboards and
alerts can be correlated with logs. No learner query text is recorded in any
metric label or emitted log.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.observability.metrics import inc_counter, observe_histogram, set_gauge

# Failure/fallback counters.
RAG_EMBEDDING_SPACE_MISMATCH = "rag.embedding_space_mismatch"
RAG_TOPIC_FILTER_EXCLUDED_ALL = "rag.topic_filter_excluded_all"

RAG_BM25_INDEX_CLEARED = "rag.bm25_index_cleared"
RAG_BM25_BUILT_FROM_STORE = "rag.bm25_built_from_store"
RAG_BM25_BUILD_NO_DOCUMENTS = "rag.bm25_build_no_documents"
RAG_BM25_INDEX_UNREADABLE = "rag.bm25_index_unreadable"
RAG_BM25_INDEX_NOT_FOUND = "rag.bm25_index_not_found"
RAG_BM25_REBUILD_FAILED = "rag.bm25_rebuild_failed"
RAG_BM25_REBUILD_DURATION_MS = "rag.bm25_rebuild_duration_ms"

RAG_RERANKER_BACKEND = "rag.reranker.backend"
RAG_RERANKER_SKIPPED = "rag.reranker_skipped"
RAG_RERANKER_MODEL_LOAD_ERROR = "rag.reranker_model_load_error"
RAG_RERANKER_FAILED_FALLING_BACK = "rag.reranker_failed_falling_back"

# Deterministic retrieval gate metrics.
RAG_EVAL_RECALL_AT_K = "rag.eval.recall_at_k"
RAG_EVAL_MRR = "rag.eval.mrr"
RAG_EVAL_HIT_RATE = "rag.eval.hit_rate"
RAG_EVAL_PASSED = "rag.eval.passed"
RAG_EVAL_REGRESSIONS = "rag.eval.regressions"
RAG_EVAL_BASELINE_RECALL_AT_K = "rag.eval.baseline_recall_at_k"
RAG_EVAL_BASELINE_MRR = "rag.eval.baseline_mrr"

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_BASELINE = _PROJECT_ROOT / "evaluation" / "regression" / "retrieval_baseline.json"
_DEFAULT_REPORT = _PROJECT_ROOT / "evaluation" / "reports" / "rag_retrieval_report.json"
# Weekly scheduled evaluations run on Monday; keep a small buffer so a delayed
# run does not clear the gauges, while an old failed report cannot pin them.
RAG_EVAL_REPORT_MAX_AGE_SECONDS = 8 * 24 * 60 * 60
_FUTURE_CLOCK_SKEW_SECONDS = 5 * 60


def record_embedding_space_mismatch(source: str = "http") -> None:
    inc_counter(RAG_EMBEDDING_SPACE_MISMATCH, {"source": source})


def record_topic_filter_fallback() -> None:
    inc_counter(RAG_TOPIC_FILTER_EXCLUDED_ALL)


def record_bm25_index_cleared() -> None:
    inc_counter(RAG_BM25_INDEX_CLEARED)


def record_bm25_built_from_store() -> None:
    inc_counter(RAG_BM25_BUILT_FROM_STORE)


def record_bm25_no_documents() -> None:
    inc_counter(RAG_BM25_BUILD_NO_DOCUMENTS)


def record_bm25_unreadable() -> None:
    inc_counter(RAG_BM25_INDEX_UNREADABLE)


def record_bm25_not_found() -> None:
    inc_counter(RAG_BM25_INDEX_NOT_FOUND)


def record_bm25_rebuild_failed() -> None:
    inc_counter(RAG_BM25_REBUILD_FAILED)


def record_bm25_rebuild_duration(duration_ms: float) -> None:
    observe_histogram(RAG_BM25_REBUILD_DURATION_MS, duration_ms)


def record_reranker_backend(
    backend: str, gateway_backend: str, enabled: bool, cross_encoder_available: bool
) -> None:
    # An info-style series: value is always 1 and the active mode lives in labels.
    set_gauge(
        RAG_RERANKER_BACKEND,
        1.0,
        {
            "backend": backend,
            "gateway_backend": gateway_backend,
            "enabled": str(bool(enabled)).lower(),
            "cross_encoder_available": str(bool(cross_encoder_available)).lower(),
        },
    )


def record_reranker_skipped(reason: str = "no_cross_encoder_model") -> None:
    inc_counter(RAG_RERANKER_SKIPPED, {"reason": reason})


def record_reranker_model_load_error() -> None:
    inc_counter(RAG_RERANKER_MODEL_LOAD_ERROR)


def record_reranker_fallback(backend: str = "jina") -> None:
    inc_counter(RAG_RERANKER_FAILED_FALLING_BACK, {"backend": backend})


def record_retrieval_eval(report: dict[str, Any]) -> None:
    """Expose a retrieval-gate report as gauges for dashboards/alerts."""
    metrics = report.get("metrics") or {}
    if "recall_at_k" in metrics:
        set_gauge(RAG_EVAL_RECALL_AT_K, float(metrics["recall_at_k"]))
    if "mrr" in metrics:
        set_gauge(RAG_EVAL_MRR, float(metrics["mrr"]))
    if "hit_rate" in metrics:
        set_gauge(RAG_EVAL_HIT_RATE, float(metrics["hit_rate"]))
    set_gauge(RAG_EVAL_PASSED, 1.0 if report.get("passed") else 0.0)
    set_gauge(RAG_EVAL_REGRESSIONS, float(len(report.get("regressions") or [])))

    baseline = report.get("baseline") or {}
    baseline_metrics = baseline.get("metrics") or {}
    if "recall_at_k" in baseline_metrics:
        set_gauge(RAG_EVAL_BASELINE_RECALL_AT_K, float(baseline_metrics["recall_at_k"]))
    if "mrr" in baseline_metrics:
        set_gauge(RAG_EVAL_BASELINE_MRR, float(baseline_metrics["mrr"]))


def publish_rag_eval_baseline_metrics(baseline_path: str | Path | None = None) -> None:
    """Publish committed baseline gauges at app startup for dashboard panels."""
    path = Path(baseline_path) if baseline_path else _DEFAULT_BASELINE
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return
    metrics = data.get("metrics") or {}
    if "recall_at_k" in metrics:
        set_gauge(RAG_EVAL_BASELINE_RECALL_AT_K, float(metrics["recall_at_k"]))
    if "mrr" in metrics:
        set_gauge(RAG_EVAL_BASELINE_MRR, float(metrics["mrr"]))


def _validate_retrieval_eval_report(report: Any) -> dict[str, Any]:
    if not isinstance(report, dict):
        raise ValueError("RAG eval report must be a JSON object")
    metrics = report.get("metrics")
    if not isinstance(metrics, dict):
        raise ValueError("RAG eval report must include a metrics object")
    for key in ("recall_at_k", "mrr", "hit_rate"):
        value = metrics.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"RAG eval report metric {key!r} must be a number")
    if not isinstance(report.get("passed"), bool):
        raise ValueError("RAG eval report must include boolean 'passed'")
    return report


def _report_timestamp(report: dict[str, Any], path: Path | None) -> datetime | None:
    generated_at = report.get("generated_at")
    if isinstance(generated_at, str) and generated_at:
        try:
            parsed = datetime.fromisoformat(generated_at.replace("Z", "+00:00"))
        except ValueError:
            parsed = None
        if parsed is not None:
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed
    if path is not None:
        try:
            return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
        except OSError:
            return None
    return None


def _report_is_fresh(
    report: dict[str, Any],
    path: Path | None,
    max_age_seconds: float,
    now: datetime | None = None,
) -> bool:
    timestamp = _report_timestamp(report, path)
    if timestamp is None:
        return False
    current = now or datetime.now(timezone.utc)
    age = (current - timestamp).total_seconds()
    return -_FUTURE_CLOCK_SKEW_SECONDS <= age <= max_age_seconds


def publish_rag_eval_report(
    report: dict[str, Any],
    *,
    report_path: str | Path | None = None,
    max_age_seconds: float = RAG_EVAL_REPORT_MAX_AGE_SECONDS,
    now: datetime | None = None,
) -> bool:
    """Validate and publish a report only if it is recent.

    Returns ``False`` for expired reports so a stale failed run cannot pin
    ``rag_eval_passed`` at 0 and keep the critical alert firing forever.
    Raises ``ValueError`` for malformed reports.
    """
    validated = _validate_retrieval_eval_report(report)
    path = Path(report_path) if report_path else None
    if not _report_is_fresh(validated, path, max_age_seconds, now=now):
        return False
    record_retrieval_eval(validated)
    return True


def publish_latest_rag_eval_report(
    report_path: str | Path | None = None,
    *,
    max_age_seconds: float = RAG_EVAL_REPORT_MAX_AGE_SECONDS,
    now: datetime | None = None,
) -> bool:
    """Publish the most recent gate report gauges if it exists and is fresh."""
    path = Path(report_path) if report_path else _DEFAULT_REPORT
    try:
        report = json.loads(path.read_text())
    except (OSError, ValueError):
        return False
    try:
        return publish_rag_eval_report(
            report,
            report_path=path,
            max_age_seconds=max_age_seconds,
            now=now,
        )
    except ValueError:
        return False
