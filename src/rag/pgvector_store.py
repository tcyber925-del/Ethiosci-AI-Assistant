import json
import re
import time
import uuid
from typing import Optional

import structlog
from sqlalchemy import text as sa_text

from src.config import settings
from src.database.models import KnowledgeEmbedding
from src.database.session import async_session_factory
from src.rag.embedding_space import (
    EmbeddingDimensionMismatchError,
    EmbeddingSpace,
    configured_embedding_model,
    validate_embedding_batch,
    validate_index_batch,
    validate_query_space,
)

logger = structlog.get_logger()

# Metadata keys are interpolated into SQL, so only plain identifiers are
# accepted; anything else is rejected instead of reaching the statement.
_METADATA_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _translate_where(where: dict, params: dict) -> str:
    """Translate a Chroma-style filter into a SQL predicate.

    Supports ``$eq`` conditions, ``$and`` and ``$or`` groups, matching the
    subset of the Chroma filter language used by the retrieval adapters.
    """
    clauses: list[str] = []
    for key, condition in where.items():
        if key in ("$and", "$or"):
            if not isinstance(condition, list) or not condition:
                raise ValueError(f"{key} requires a non-empty list of filters")
            joiner = " AND " if key == "$and" else " OR "
            subclauses = [_translate_where(cond, params) for cond in condition]
            clauses.append(f"({joiner.join(subclauses)})")
            continue
        if not isinstance(condition, dict) or "$eq" not in condition:
            raise ValueError(f"Unsupported where condition for {key!r}: {condition!r}")
        if not _METADATA_KEY_RE.match(key):
            raise ValueError(f"Unsupported metadata key: {key!r}")
        value = condition["$eq"]
        param = key if key not in params else f"{key}_{len(params)}"
        if key == "subject":
            # Legacy chunks lack the subject field - they are all biology.
            clauses.append(
                "COALESCE(NULLIF(knowledge_embeddings.metadata->>'subject', ''), "
                f"'biology') = :{param}"
            )
            params[param] = str(value)
            continue
        if key == "workspace_id":
            # Ownership lives on the Knowledge Object, not the chunk metadata.
            # The KML gateway uses this pseudo-key to keep the vector query
            # inside one workspace instead of scoping after hydration.
            if str(value):
                try:
                    uuid.UUID(str(value))
                except ValueError:
                    # A malformed id cannot own any object. Match nothing
                    # instead of letting PostgreSQL raise on the uuid cast.
                    logger.warning("invalid_workspace_id_filter")
                    clauses.append("FALSE")
                    continue
                clauses.append(
                    "EXISTS (SELECT 1 FROM knowledge_objects AS ko_scope "
                    "WHERE ko_scope.id = knowledge_embeddings.knowledge_object_id "
                    f"AND ko_scope.workspace_id = CAST(:{param} AS uuid))"
                )
                params[param] = str(value)
            else:
                # Empty means "global": no workspace owns the object.
                clauses.append(
                    "NOT EXISTS (SELECT 1 FROM knowledge_objects AS ko_scope "
                    "WHERE ko_scope.id = knowledge_embeddings.knowledge_object_id "
                    "AND ko_scope.workspace_id IS NOT NULL)"
                )
            continue
        clauses.append(f"COALESCE(knowledge_embeddings.metadata->>'{key}', '') = :{param}")
        params[param] = str(value)
    if not clauses:
        raise ValueError("Empty where clause")
    return " AND ".join(clauses)


# Group the vectors currently stored by their actual dimension and the model
# recorded when they were written. array_length() is the ground truth for
# legacy rows that predate the metadata fields.
_EMBEDDING_SPACE_SQL = sa_text(
    """
    SELECT array_length(embedding, 1) AS dimension,
           NULLIF(metadata->>'embedding_model', '') AS model,
           COUNT(*) AS chunk_count
    FROM knowledge_embeddings
    WHERE embedding IS NOT NULL
    GROUP BY 1, 2
    ORDER BY 1
    """
)

# The aggregate scans every row, so it must not run on each retrieval. Cache it
# for the whole table: pgvector keeps a single physical `knowledge_embeddings`
# table, so the profile is global even when callers pass different
# collection names (the SQL has no collection predicate). Local writes
# invalidate immediately, and the TTL bounds how long another process's writes
# can stay invisible. A query that still hits a stale dimension after the TTL
# is converted into an EmbeddingDimensionMismatchError instead of a raw cast
# 500 (see `query`).
_SPACE_CACHE_KEY = "knowledge_embeddings"
_SPACE_CACHE_TTL_SECONDS = 60.0
_space_profile_cache: dict[str, tuple[float, list[EmbeddingSpace]]] = {}

# Serializes writers across processes so two concurrent add_documents calls
# cannot both validate against the pre-write profile and create a mixed index.
_EMBEDDING_INDEX_LOCK_KEY = 0x454D4245  # "EMBE"


def _clear_space_profile_cache() -> None:
    _space_profile_cache.clear()


# The BM25 staleness check asks for the fingerprint on every hybrid search.
# A short TTL keeps that from becoming a full-table aggregate per query. The
# trade-off: an ingest/delete from another process can leave a deleted chunk
# retrievable through BM25 for up to this window. The cache is per store
# instance, which bounds but does not eliminate that window.
_FINGERPRINT_TTL_SECONDS = 15.0


def _parse_metadata(raw) -> dict:
    if isinstance(raw, dict):
        meta = dict(raw)
    elif isinstance(raw, str):
        if not raw:
            meta = {}
        else:
            try:
                parsed = json.loads(raw)
                meta = parsed if isinstance(parsed, dict) else {}
            except (ValueError, TypeError):
                meta = {}
    else:
        meta = {}
    # Legacy chunks predate the subject field — they are all biology
    meta.setdefault("subject", "biology")
    return meta


class PGVectorStore:
    """PostgreSQL pgvector-backed vector store for curriculum retrieval.

    This is the sole vector backend behind ``VectorStore`` and
    ``VectorStoreAdapter``. Uses cosine distance (<=>) for similarity search.
    """

    def __init__(self, collection_name: str = None):
        self.collection_name = collection_name or settings.collection_name
        # Per-store cache: a module-level value would leak between databases
        # and collections and could not be invalidated per store.
        self._fingerprint_cache: tuple[float, str] | None = None

    def _invalidate_fingerprint_cache(self) -> None:
        self._fingerprint_cache = None

    async def add_documents(
        self,
        texts: list[str],
        embeddings: list[list[float]],
        metadatas: list[dict],
        ids: list[str],
        embedding_model: str | None = None,
    ):
        factory = async_session_factory()
        n = len(texts)
        if not (len(embeddings) == len(metadatas) == len(ids) == n):
            logger.warning(
                "add_documents_length_mismatch",
                texts=len(texts),
                embeddings=len(embeddings),
                metadatas=len(metadatas),
                ids=len(ids),
            )
            n = min(len(texts), len(embeddings), len(metadatas), len(ids))
        # Reject a batch that mixes dimensions before it reaches the index.
        incoming_dimension = validate_embedding_batch(embeddings[:n])
        resolved_model = embedding_model or configured_embedding_model()
        # A per-chunk override must not smuggle a second model into one batch.
        chunk_models = sorted(
            {metadatas[i].get("embedding_model") or resolved_model for i in range(n)}
        )
        if len(chunk_models) > 1:
            raise EmbeddingDimensionMismatchError(
                "Embedding batch mixes vectors from multiple models "
                f"{chunk_models}; embed the whole batch with one model."
            )
        if chunk_models:
            resolved_model = chunk_models[0]
        async with factory() as session:
            # Serialize writers: the profile read below must not race another
            # process's commit between validation and insert.
            await self._acquire_write_lock(session)
            # Also refuse to mix with what is already stored: a provider switch
            # plus a partial re-index must fail here, not on the next read.
            # Read fresh (not the cache) so another process's just-committed
            # vectors are visible under the lock.
            validate_index_batch(
                incoming_dimension,
                await self._load_embedding_spaces(session, use_cache=False),
                batch_model=resolved_model,
            )
            for i in range(n):
                text = texts[i]
                emb = embeddings[i]
                meta = metadatas[i]
                ko_id = meta.get("knowledge_object_id")
                embedding = KnowledgeEmbedding(
                    id=uuid.uuid4(),
                    knowledge_object_id=uuid.UUID(ko_id) if ko_id else None,
                    chunk_index=meta.get("chunk_index", i),
                    content=text,
                    embedding=emb,
                    embedding_metadata={
                        "source_file": meta.get("source_file", ""),
                        "grade_level": meta.get("grade_level", 0),
                        "subject": meta.get("subject", "biology"),
                        "topic": meta.get("topic", ""),
                        "unit": meta.get("unit", ""),
                        "section": meta.get("section", ""),
                        "subtopic": meta.get("subtopic", ""),
                        "source_type": meta.get("source_type", ""),
                        "heading": meta.get("heading", ""),
                        "page_number": meta.get("page_number", 0),
                        "chunk_index": meta.get("chunk_index", i),
                        # KMAS layer (platform/curriculum/organization/workspace/
                        # personal/memory/external); empty for legacy chunks.
                        "layer": meta.get("layer", ""),
                        # Which embedding space produced this chunk. Queries
                        # are validated against these fields.
                        "embedding_model": meta.get("embedding_model") or resolved_model,
                        "embedding_dimension": len(emb),
                    },
                )
                session.add(embedding)
            await session.commit()
        _space_profile_cache.pop(_SPACE_CACHE_KEY, None)
        self._invalidate_fingerprint_cache()
        logger.info("vectors_added_pgvector", count=n, embedding_model=resolved_model)

    async def _acquire_write_lock(self, session) -> None:
        """Take a transaction-scoped advisory lock, on PostgreSQL only.

        The lock is released automatically at commit/rollback. Non-Postgres
        backends (tests use SQLite) have no advisory locks and are skipped.
        """
        bind = session.get_bind() if hasattr(session, "get_bind") else None
        dialect = getattr(getattr(bind, "dialect", None), "name", None)
        if dialect is not None and dialect != "postgresql":
            return
        await session.execute(
            sa_text("SELECT pg_advisory_xact_lock(:key)"),
            {"key": _EMBEDDING_INDEX_LOCK_KEY},
        )

    async def _load_embedding_spaces(self, session, use_cache: bool = True) -> list[EmbeddingSpace]:
        cached = _space_profile_cache.get(_SPACE_CACHE_KEY)
        if use_cache and cached and (time.monotonic() - cached[0]) < _SPACE_CACHE_TTL_SECONDS:
            return list(cached[1])
        result = await session.execute(_EMBEDDING_SPACE_SQL)
        spaces: list[EmbeddingSpace] = []
        for row in result.fetchall():
            if row[0] is None:
                continue
            spaces.append(
                EmbeddingSpace(
                    dimension=int(row[0]),
                    model=row[1],
                    count=int(row[2] or 0),
                )
            )
        _space_profile_cache[_SPACE_CACHE_KEY] = (time.monotonic(), spaces)
        return spaces

    async def embedding_spaces(self) -> list[EmbeddingSpace]:
        """Profile of the embedding spaces stored in the index (for startup logs)."""
        factory = async_session_factory()
        async with factory() as session:
            return await self._load_embedding_spaces(session)

    async def embedding_dimension(self) -> int:
        """Dimension of the stored vectors, for callers that need a placeholder.

        Falls back to the configured dimension on an empty index and refuses a
        mixed index, where no single placeholder could be correct.
        """
        factory = async_session_factory()
        async with factory() as session:
            spaces = await self._load_embedding_spaces(session)
        dimensions = {space.dimension for space in spaces}
        if not dimensions:
            return settings.embedding_dimension
        dimension = next(iter(dimensions))
        validate_query_space(dimension, spaces)
        return dimension

    async def query(
        self,
        query_embedding: list[float],
        n_results: int = 5,
        where: Optional[dict] = None,
        query_model: str | None = None,
    ) -> dict:
        factory = async_session_factory()
        query_dimension = len(query_embedding)
        emb_str = f"[{','.join(str(x) for x in query_embedding)}]"

        wheres = ["1=1"]
        params = {"query_vec": emb_str, "limit": n_results}
        if where:
            # to_chroma_where() returns a single filter dict or a group such as
            # {"$and": [filter, ...]}; $or groups come from the KML gateway.
            wheres.append(_translate_where(where, params))

        async with factory() as session:
            spaces = await self._load_embedding_spaces(session)
            validate_query_space(query_dimension, spaces, query_model=query_model)
            # The stored dimension is authoritative; the global
            # EMBEDDING_DIMENSION setting may be stale after a provider switch.
            dimension = query_dimension
            sql = sa_text(
                f"""
                SELECT id, content, metadata, knowledge_object_id,
                       CAST(embedding AS vector({dimension}))
                           <=> CAST(:query_vec AS vector({dimension})) AS distance
                FROM knowledge_embeddings
                WHERE {" AND ".join(wheres)}
                ORDER BY distance
                LIMIT :limit
                """
            )
            try:
                result = await session.execute(sql, params)
                rows = result.fetchall()
            except Exception as exc:
                # The profile is cached for up to 60s; another process may have
                # added vectors in a new dimension in that window, so the CAST
                # above can hit a PostgreSQL dimension error. Re-label it as the
                # intended mismatch (409) instead of a raw 500, and drop the stale
                # profile so the next request re-reads it.
                message = str(getattr(exc, "orig", exc)).lower()
                if "vector" in message or "dimension" in message:
                    _space_profile_cache.pop(_SPACE_CACHE_KEY, None)
                    raise EmbeddingDimensionMismatchError(
                        "The knowledge index changed while querying: another process "
                        "added vectors with a different embedding dimension after the "
                        "cached profile was read. Retry the request, or re-embed the "
                        "corpus with one model (scripts/reingest_all.py)."
                    ) from exc
                raise

        metadatas = []
        for r in rows:
            meta = _parse_metadata(r[2])
            if r[3]:
                meta["knowledge_object_id"] = str(r[3])
            metadatas.append(meta)

        return {
            "documents": [r[1] for r in rows],
            "metadatas": metadatas,
            "distances": [float(r[4]) for r in rows],
            "ids": [str(r[0]) for r in rows],
        }

    async def get_all(self) -> dict:
        """Fetch all documents + metadatas + ids (for BM25 index building)."""
        factory = async_session_factory()
        async with factory() as session:
            result = await session.execute(
                sa_text(
                    "SELECT id, content, metadata FROM knowledge_embeddings ORDER BY created_at"
                )
            )
            rows = result.all()
        documents = [r[1] for r in rows]
        metadatas = [_parse_metadata(r[2]) for r in rows]
        ids = [str(r[0]) for r in rows]
        return {"documents": documents, "metadatas": metadatas, "ids": ids}

    async def fingerprint(self) -> str:
        """Cheap signature of the stored chunks, used to detect stale BM25 indexes.

        A count alone misses "delete one grade, add another" re-ingestion, so
        include the newest ``created_at`` as well. Cached briefly: this runs on
        every hybrid search and the aggregate has no index to lean on.
        """
        cached = self._fingerprint_cache
        now = time.monotonic()
        if cached is not None and now - cached[0] < _FINGERPRINT_TTL_SECONDS:
            return cached[1]
        factory = async_session_factory()
        async with factory() as session:
            result = await session.execute(
                sa_text(
                    "SELECT COUNT(*), COALESCE(MAX(created_at)::text, '') FROM knowledge_embeddings"
                )
            )
            count, newest = result.one()
        value = f"pgvector:{count}:{newest}"
        self._fingerprint_cache = (now, value)
        return value

    async def delete_collection(self):
        factory = async_session_factory()
        async with factory() as session:
            await session.execute(sa_text("DELETE FROM knowledge_embeddings"))
            await session.commit()
        _space_profile_cache.pop(_SPACE_CACHE_KEY, None)
        self._invalidate_fingerprint_cache()
        logger.info("pgvector_collection_cleared")

    async def delete_by_grade(self, grade_level: int) -> int:
        factory = async_session_factory()
        async with factory() as session:
            result = await session.execute(
                sa_text("DELETE FROM knowledge_embeddings WHERE metadata->>'grade_level' = :grade"),
                {"grade": str(grade_level)},
            )
            await session.commit()
        _space_profile_cache.pop(_SPACE_CACHE_KEY, None)
        self._invalidate_fingerprint_cache()
        logger.info("pgvector_grade_cleared", grade_level=grade_level, deleted=result.rowcount)
        return result.rowcount

    async def count_async(self) -> int:
        factory = async_session_factory()
        async with factory() as session:
            result = await session.execute(sa_text("SELECT COUNT(*) FROM knowledge_embeddings"))
            return result.scalar() or 0

    def count(self) -> int:
        import asyncio

        try:
            asyncio.get_running_loop()
            raise RuntimeError("count() is sync; use count_async() in async context")
        except RuntimeError:
            pass
        return asyncio.run(self.count_async())
