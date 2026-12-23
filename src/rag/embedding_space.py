"""Identity of the embedding space shared by the embedder and the vector store.

The embedder can run several backends (OpenRouter, fastembed/ONNX, Ollama) and
each one produces vectors with a different dimension. The pgvector store records
the model and dimension that produced every chunk, then validates query vectors
against the stored space so a provider switch fails loudly instead of silently
comparing incompatible vectors.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.config import settings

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


def validate_query_space(
    query_dimension: int,
    spaces: list[EmbeddingSpace],
    query_model: str | None = None,
) -> None:
    """Raise a clear error when a query vector cannot search the stored index.

    An empty index has no space to compare against. A mixed index is rejected
    because a single distance operator cannot compare vectors of different
    dimensions, and silently skipping the odd rows would corrupt ranking.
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
        stored_models = sorted({space.model for space in spaces if space.model})
        if query_model and stored_models and query_model not in stored_models:
            raise EmbeddingDimensionMismatchError(
                f"Embedding model mismatch: the query was embedded with '{query_model}', "
                f"but the knowledge index was built with {', '.join(stored_models)}. Use "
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


def validate_index_batch(batch_dimension: int | None, spaces: list[EmbeddingSpace]) -> None:
    """Refuse to write vectors that do not fit the stored index.

    ``add_documents`` used to validate only within the incoming batch, so a
    provider switch followed by a partial re-index could poison the whole index
    with a second dimension, breaking retrieval for every grade.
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
