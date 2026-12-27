"""Identity of the embedding space shared by the embedder and the vector store.

The embedder can run several backends (OpenRouter, fastembed/ONNX, Ollama) and
each one produces vectors with a different dimension. The pgvector store records
the model and dimension that produced every chunk, then validates query vectors
against the stored space so a provider switch fails loudly instead of silently
comparing incompatible vectors.
"""

from __future__ import annotations

from dataclasses import dataclass

import structlog

from src.config import settings

logger = structlog.get_logger()

LOCAL_EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"


class EmbeddingDimensionMismatchError(ValueError):
    """A query or batch embedding does not fit the stored embedding space."""


@dataclass(frozen=True)
class EmbeddingSpace:
    """One (dimension, model) combination present in the vector store."""

    dimension: int
    model: str | None = None
    count: int = 0


def configured_embedding_model(force_ollama: bool = False) -> str:
    """Best-effort name of the embedding model the configuration selects.

    Used when a caller does not pass the model explicitly. The embedder reports
    the model it actually used, which is always preferable.
    """
    if force_ollama:
        return settings.ollama_embed_model
    if settings.openrouter_api_key:
        return settings.openrouter_embed_model
    return LOCAL_EMBEDDING_MODEL


def describe_spaces(spaces: list[EmbeddingSpace]) -> str:
    """Human-readable summary of the embedding spaces found in the store."""
    parts: list[str] = []
    for space in sorted(spaces, key=lambda s: (s.dimension, s.model or "")):
        label = f"{space.dimension}-dimensional"
        if space.model:
            label += f" vectors from '{space.model}'"
        else:
            label += " vectors from an unknown model"
        if space.count:
            label += f" ({space.count} chunks)"
        parts.append(label)
    return "; ".join(parts)


def _single_known_model(spaces: list[EmbeddingSpace], action: str) -> str | None:
    """Return the one model recorded in the index, rejecting a multi-model index.

    ``None`` means every stored row is legacy data without model metadata.
    """
    models = sorted({space.model for space in spaces if space.model})
    if len(models) > 1:
        raise EmbeddingDimensionMismatchError(
            "Embedding index is inconsistent: it contains vectors from multiple "
            f"embedding models {models} ({describe_spaces(spaces)}). Two models can "
            "share a dimension but still produce incomparable vectors. Re-ingest the "
            f"corpus with a single embedding model before {action} "
            "(scripts/reingest_all.py)."
        )
    return models[0] if models else None


def validate_query_space(
    query_dimension: int,
    spaces: list[EmbeddingSpace],
    query_model: str | None = None,
) -> None:
    """Raise a clear error when a query vector cannot search the stored index.

    An empty index has no space to compare against. A mixed index is rejected
    because a single distance operator cannot compare vectors of different
    dimensions, and silently skipping the odd rows would corrupt ranking.

    Model policy: an index may hold only one known model, and a query that
    reports a model must match it even when the dimensions agree. Legacy rows
    whose ``embedding_model`` is ``None`` predate the metadata; they are
    treated as unknown and do not constrain the comparison (they are
    backfilled the next time they are re-ingested).
    """
    if query_dimension <= 0:
        raise EmbeddingDimensionMismatchError(
            "Query embedding is empty; cannot search the knowledge index."
        )
    if not spaces:
        return

    dimensions = sorted({space.dimension for space in spaces})
    if len(dimensions) > 1:
        raise EmbeddingDimensionMismatchError(
            "Embedding index is inconsistent: it contains vectors with mixed "
            f"dimensions {dimensions} ({describe_spaces(spaces)}). Re-ingest the "
            "corpus with a single embedding model before querying "
            "(scripts/reingest_all.py)."
        )

    stored_dimension = dimensions[0]
    if query_dimension == stored_dimension:
        stored_model = _single_known_model(spaces, "querying")
        if query_model and stored_model and query_model != stored_model:
            raise EmbeddingDimensionMismatchError(
                f"Embedding model mismatch: the query was embedded with '{query_model}', "
                f"but the knowledge index was built with {stored_model}. Use "
                "the model that produced the index, or re-embed the corpus with the "
                "current model (scripts/reingest_all.py) before querying."
            )
        return

    query_label = f"{query_dimension}-dimensional"
    if query_model:
        query_label += f" (model '{query_model}')"
    raise EmbeddingDimensionMismatchError(
        f"Embedding dimension mismatch: the query vector is {query_label}, but the "
        f"knowledge index contains {describe_spaces(spaces)}. Use the embedding "
        "model that produced the index, or re-embed the corpus with the current "
        "model (scripts/reingest_all.py) before querying."
    )


def validate_index_batch(
    batch_dimension: int | None,
    spaces: list[EmbeddingSpace],
    batch_model: str | None = None,
) -> None:
    """Refuse to write vectors that do not fit the stored index.

    ``add_documents`` used to validate only within the incoming batch, so a
    provider switch followed by a partial re-index could poison the whole index
    with a second dimension, breaking retrieval for every grade. Dimensions
    alone are not enough: two models can share a dimension while producing
    incomparable vectors, so the incoming model is checked too.

    Legacy rows (``embedding_model`` is ``None``) do not constrain the check;
    ``batch_model`` of ``None`` means the caller could not report a model and
    the dimension check applies alone.
    """
    if batch_dimension is None or not spaces:
        return
    dimensions = sorted({space.dimension for space in spaces})
    if len(dimensions) > 1:
        raise EmbeddingDimensionMismatchError(
            "Embedding index is inconsistent: it contains vectors with mixed "
            f"dimensions {dimensions} ({describe_spaces(spaces)}). Re-ingest the "
            "corpus with a single embedding model before adding more vectors "
            "(scripts/reingest_all.py)."
        )
    stored_dimension = dimensions[0]
    if batch_dimension != stored_dimension:
        raise EmbeddingDimensionMismatchError(
            f"Refusing to add {batch_dimension}-dimensional vectors to an index that "
            f"holds {describe_spaces(spaces)}. Re-embed the corpus with one model, or "
            "clear the collection first (scripts/reingest_all.py)."
        )
    stored_model = _single_known_model(spaces, "adding more vectors")
    if batch_model and stored_model and batch_model != stored_model:
        raise EmbeddingDimensionMismatchError(
            f"Refusing to add vectors from '{batch_model}' to an index built with "
            f"'{stored_model}' ({describe_spaces(spaces)}). Re-embed the corpus with "
            "one model, or clear the collection first (scripts/reingest_all.py)."
        )


def validate_embedding_batch(embeddings: list[list[float]]) -> int | None:
    """Return the shared dimension of a batch, rejecting mixed or empty vectors."""
    if not embeddings:
        return None
    dimensions = {len(embedding) for embedding in embeddings}
    if 0 in dimensions:
        raise EmbeddingDimensionMismatchError(
            "Cannot store an empty embedding vector; the embedding provider returned no values."
        )
    if len(dimensions) > 1:
        raise EmbeddingDimensionMismatchError(
            "Embedding batch contains vectors with mixed dimensions "
            f"{sorted(dimensions)}; a single batch must come from one embedding model."
        )
    return dimensions.pop()


async def log_embedding_space_profile(vector_store=None) -> dict:
    """Log the configured and stored embedding-space profile at startup.

    Only model/dimension/chunk-count metadata is logged; no learner query text
    or vector values are included. Database failures are reported as a field
    instead of crashing startup.
    """
    configured_model = configured_embedding_model()
    configured_dimension = settings.embedding_dimension
    spaces: list[EmbeddingSpace] = []
    stored_error: str | None = None
    try:
        if vector_store is None:
            from src.rag.pgvector_store import PGVectorStore

            vector_store = PGVectorStore()
        getter = getattr(vector_store, "embedding_spaces", None)
        if getter is not None:
            spaces = await getter()
        else:
            # Test doubles/adapters may wrap the pgvector store.
            pg_store = vector_store._get_pg() if hasattr(vector_store, "_get_pg") else None
            if pg_store is not None and hasattr(pg_store, "embedding_spaces"):
                spaces = await pg_store.embedding_spaces()
    except Exception as exc:  # noqa: BLE001 - startup must not fail on profile read
        stored_error = type(exc).__name__

    dimensions = sorted({space.dimension for space in spaces})
    stored_models = sorted({space.model for space in spaces if space.model})
    stored_fields = {
        "dimension": dimensions[0] if len(dimensions) == 1 else None,
        "dimensions": dimensions,
        "models": stored_models,
        "chunk_count": sum(space.count for space in spaces),
    }
    configured_model_in_store = configured_model in stored_models if stored_models else None
    fields = {
        "configured_model": configured_model,
        "configured_dimension": configured_dimension,
        "configured_model_in_store": configured_model_in_store,
        "stored_profile": describe_spaces(spaces),
        "stored_spaces": [
            {"dimension": space.dimension, "model": space.model, "chunks": space.count}
            for space in sorted(spaces, key=lambda item: (item.dimension, item.model or ""))
        ],
        **stored_fields,
    }
    if stored_error is not None:
        fields["stored_error"] = stored_error

    inconsistent = len(dimensions) > 1 or len(stored_models) > 1
    if inconsistent or configured_model_in_store is False or stored_error is not None:
        logger.warning("embedding_space_profile", **fields)
    else:
        logger.info("embedding_space_profile", **fields)
    return fields
