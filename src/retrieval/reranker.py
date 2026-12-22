"""Cross-encoder reranker for re-scoring retrieved passages.

Uses sentence-transformers cross-encoder to re-rank (query, passage) pairs
with much higher accuracy than bi-encoder embeddings alone.

The deployed image intentionally omits sentence-transformers/torch (512 MB host
budget), so the effective backend is resolved explicitly at startup instead of
failing silently on the first retrieval.
"""

import importlib.util
import sys

import structlog

from src.config import settings

logger = structlog.get_logger()

DEFAULT_RERANKER_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"

BACKEND_CROSS_ENCODER = "cross_encoder"
BACKEND_JINA = "jina"
BACKEND_NONE = "none"

_cross_encoder_model = None


def cross_encoder_available() -> bool:
    """Whether sentence-transformers is importable, without importing torch."""
    if sys.modules.get("sentence_transformers") is not None:
        return True
    try:
        return importlib.util.find_spec("sentence_transformers") is not None
    except (ImportError, ValueError):
        return False


def resolve_reranker_backend() -> str:
    """Return the effective reranker backend: cross_encoder, jina, or none."""
    if not settings.enable_reranker:
        return BACKEND_NONE
    if cross_encoder_available():
        return BACKEND_CROSS_ENCODER
    if settings.jina_api_key:
        return BACKEND_JINA
    return BACKEND_NONE


def log_reranker_backend() -> str:
    """Log which reranker (if any) is active at startup.

    Warns when reranking is enabled but no backend can run, so operators do not
    mistake dense/BM25 fusion for cross-encoder reranking.
    """
    backend = resolve_reranker_backend()
    fields = {
        "backend": backend,
        "enabled": settings.enable_reranker,
        "cross_encoder_available": cross_encoder_available(),
        "jina_configured": bool(settings.jina_api_key),
    }
    if backend == BACKEND_NONE and settings.enable_reranker:
        logger.warning("reranker_backend", **fields)
    else:
        logger.info("reranker_backend", **fields)
    return backend


def _get_or_create_cross_encoder(model_name: str = DEFAULT_RERANKER_MODEL):
    global _cross_encoder_model
    if not settings.enable_reranker:
        logger.info("reranker_disabled_by_config")
        return None
    if _cross_encoder_model is None:
        if not cross_encoder_available():
            logger.warning(
                "reranker_cross_encoder_unavailable",
                reason="sentence_transformers is not installed",
                fallback=BACKEND_JINA if settings.jina_api_key else BACKEND_NONE,
            )
            return None
        try:
            from sentence_transformers import CrossEncoder

            _cross_encoder_model = CrossEncoder(model_name)
            logger.info(
                "reranker_model_loaded",
                model=model_name,
                backend=BACKEND_CROSS_ENCODER,
            )
        except ImportError:
            logger.warning(
                "reranker_cross_encoder_unavailable",
                reason="sentence_transformers import failed",
            )
        except Exception as e:
            logger.error("reranker_model_load_error", error=str(e))
    return _cross_encoder_model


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
            logger.info(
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
