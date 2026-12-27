"""Cross-encoder reranker for re-scoring retrieved passages.

Uses sentence-transformers cross-encoder to re-rank (query, passage) pairs
with much higher accuracy than bi-encoder embeddings alone.

The deployed image intentionally omits sentence-transformers/torch (512 MB host
budget), so the effective backend is resolved explicitly at startup instead of
failing silently on the first retrieval.
"""

import importlib.util
import sys
import threading
import time

import structlog

from src.config import settings
from src.observability.rag_metrics import (
    record_reranker_backend,
    record_reranker_model_load_error,
    record_reranker_skipped,
)

logger = structlog.get_logger()

DEFAULT_RERANKER_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"

BACKEND_CROSS_ENCODER = "cross_encoder"
BACKEND_JINA = "jina"
BACKEND_NONE = "none"

# Transient model-load failures (e.g. offline download) are retried only after
# this cooldown, so every retrieval does not retry a failing load synchronously.
_LOAD_RETRY_COOLDOWN_SECONDS = 60.0

_cross_encoder_models: dict[str, object] = {}
# Missing dependencies / import failures are permanent for that model name, so
# they are cached. Transient model-load errors use a bounded cooldown so a
# failure for one model cannot disable another model.
_cross_encoder_failed_models: set[str] = set()
_cross_encoder_load_failures: dict[str, float] = {}
_cross_encoder_lock = threading.Lock()


def cross_encoder_available() -> bool:
    """Whether sentence-transformers is importable, without importing torch."""
    if sys.modules.get("sentence_transformers") is not None:
        return True
    try:
        return importlib.util.find_spec("sentence_transformers") is not None
    except (ImportError, ValueError):
        return False


def resolve_reranker_backend() -> str:
    """Reranker backend available to the sync ``Reranker`` (adapter path).

    The hosted Jina reranker is async and lives in ``RetrievalGateway``, so it
    is reported separately by :func:`log_reranker_backend` rather than claimed
    here where it would never run.
    """
    if not settings.enable_reranker:
        return BACKEND_NONE
    if cross_encoder_available():
        return BACKEND_CROSS_ENCODER
    return BACKEND_NONE


def gateway_reranker_backend() -> str:
    """Reranker backend available to the async ``RetrievalGateway`` path."""
    if settings.enable_reranker and settings.jina_api_key:
        return BACKEND_JINA
    return BACKEND_NONE


def log_reranker_backend() -> str:
    """Log which rerankers (if any) are active at startup.

    Reports the adapter and gateway paths separately, so operators do not
    mistake dense/BM25 fusion for cross-encoder reranking (or assume the
    adapter can use the hosted Jina reranker, which only the gateway calls).
    """
    backend = resolve_reranker_backend()
    gateway_backend = gateway_reranker_backend()
    fields = {
        "backend": backend,
        "gateway_backend": gateway_backend,
        "enabled": settings.enable_reranker,
        "cross_encoder_available": cross_encoder_available(),
        "jina_configured": bool(settings.jina_api_key),
    }
    record_reranker_backend(
        backend=backend,
        gateway_backend=gateway_backend,
        enabled=settings.enable_reranker,
        cross_encoder_available=bool(fields["cross_encoder_available"]),
    )
    if backend == BACKEND_NONE and gateway_backend == BACKEND_NONE and settings.enable_reranker:
        logger.warning("reranker_backend", **fields)
    else:
        logger.info("reranker_backend", **fields)
    return backend


def reset_cross_encoder_cache() -> None:
    """Drop cached models and negative results (tests, or after config changes)."""
    with _cross_encoder_lock:
        _cross_encoder_models.clear()
        _cross_encoder_failed_models.clear()
        _cross_encoder_load_failures.clear()


def _get_or_create_cross_encoder(model_name: str = DEFAULT_RERANKER_MODEL):
    if not settings.enable_reranker:
        logger.debug("reranker_disabled_by_config")
        return None
    with _cross_encoder_lock:
        cached = _cross_encoder_models.get(model_name)
        if cached is not None:
            return cached
        if model_name in _cross_encoder_failed_models:
            return None
        failed_at = _cross_encoder_load_failures.get(model_name)
        if (
            failed_at is not None
            and time.monotonic() - failed_at < _LOAD_RETRY_COOLDOWN_SECONDS
        ):
            return None
        if not cross_encoder_available():
            _cross_encoder_failed_models.add(model_name)
            logger.warning(
                "reranker_cross_encoder_unavailable",
                model=model_name,
                reason="sentence_transformers is not installed",
                gateway_backend=gateway_reranker_backend(),
            )
            return None
        try:
            from sentence_transformers import CrossEncoder
        except ImportError:
            _cross_encoder_failed_models.add(model_name)
            logger.warning(
                "reranker_cross_encoder_unavailable",
                model=model_name,
                reason="sentence_transformers import failed",
                gateway_backend=gateway_reranker_backend(),
            )
            return None
        try:
            model = CrossEncoder(model_name)
        except Exception as e:
            _cross_encoder_load_failures[model_name] = time.monotonic()
            record_reranker_model_load_error()
            logger.error("reranker_model_load_error", model=model_name, error=str(e))
            return None
        _cross_encoder_models[model_name] = model
        _cross_encoder_load_failures.pop(model_name, None)
        logger.info(
            "reranker_model_loaded",
            model=model_name,
            backend=BACKEND_CROSS_ENCODER,
        )
        return model


class Reranker:
    """Cross-encoder reranker for passage re-scoring."""

    def __init__(self, model_name: str = DEFAULT_RERANKER_MODEL):
        self.model_name = model_name

    def _get_model(self):
        return _get_or_create_cross_encoder(self.model_name)

    def rerank(
        self,
        query: str,
        passages: list[dict],
        top_k: int = 3,
        content_key: str = "content",
    ) -> list[dict]:
        """Re-rank passages by relevance to query using cross-encoder.

        Args:
            query: The search query.
            passages: List of dicts with at least a content key.
            top_k: Number of top results to return.
            content_key: Key in passage dict containing the text.

        Returns:
            Re-ranked list of passages with updated scores. When no model is
            available the passages are returned in their original order.
        """
        if not passages:
            return []

        model = self._get_model()
        if model is None:
            record_reranker_skipped("no_cross_encoder_model")
            logger.debug(
                "reranker_skipped",
                reason="no_cross_encoder_model",
                input_count=len(passages),
            )
            return passages[:top_k]

        pairs = [(query, p[content_key]) for p in passages]
        scores = model.predict(pairs)

        scored = []
        for i, passage in enumerate(passages):
            passage_copy = dict(passage)
            passage_copy["rerank_score"] = float(scores[i])
            passage_copy["score"] = float(scores[i])
            scored.append(passage_copy)

        scored.sort(key=lambda x: x["rerank_score"], reverse=True)
        result = scored[:top_k]

        logger.info(
            "reranker_applied",
            backend=BACKEND_CROSS_ENCODER,
            query_preview=query[:50],
            input_count=len(passages),
            output_count=len(result),
        )
        return result
