"""Embedding-space identity and dimension validation (#146).

The embedder can switch between backends with different vector sizes, so the
pgvector store records which model produced each chunk and rejects queries that
do not match the stored space instead of casting mismatched vectors.
"""

import uuid

import pytest

import src.rag.pgvector_store as pg_module
from src.config import settings
from src.rag.embedder import Embedder
from src.rag.embedding_space import (
    LOCAL_EMBEDDING_MODEL,
    EmbeddingDimensionMismatchError,
    EmbeddingSpace,
    validate_embedding_batch,
    validate_index_batch,
    validate_query_space,
)
from src.rag.pgvector_store import PGVectorStore


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows

    def all(self):
        return self._rows


class _Session:
    def __init__(self, profile_rows=(), query_rows=(), query_error=None):
        self.profile_rows = list(profile_rows)
        self.query_rows = list(query_rows)
        self.query_error = query_error
        self.added = []
        self.executed = []

    async def execute(self, statement, params=None):
        sql = str(statement)
        self.executed.append((sql, params))
        if "GROUP BY" in sql:
            return _Result(self.profile_rows)
        if self.query_error is not None:
            raise self.query_error
        return _Result(self.query_rows)

    def add(self, obj):
        self.added.append(obj)

    async def commit(self):
        pass


class _SessionCtx:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, *exc):
        return False


def _install_factory(monkeypatch, session):
    monkeypatch.setattr(pg_module, "async_session_factory", lambda: lambda: _SessionCtx(session))


@pytest.fixture(autouse=True)
def _reset_space_profile_cache():
    """Keep the process-wide space cache from leaking between tests."""
    pg_module._clear_space_profile_cache()
    yield
    pg_module._clear_space_profile_cache()


class TestEmbeddingSpaceValidation:
    def test_matching_query_is_accepted(self):
        validate_query_space(384, [EmbeddingSpace(384, "mini", 10)])

    def test_empty_index_is_accepted(self):
        validate_query_space(384, [])

    def test_mismatch_names_both_dimensions_and_model(self):
        with pytest.raises(EmbeddingDimensionMismatchError) as exc:
            validate_query_space(384, [EmbeddingSpace(2048, "nemotron", 7)])
        message = str(exc.value)
        assert "384" in message
        assert "2048" in message
        assert "nemotron" in message
        assert "reingest" in message.lower()

    def test_mixed_index_is_rejected(self):
        with pytest.raises(EmbeddingDimensionMismatchError, match="mixed"):
            validate_query_space(
                384,
                [EmbeddingSpace(384, "mini", 1), EmbeddingSpace(2048, "nemotron", 2)],
            )

    def test_empty_query_is_rejected(self):
        with pytest.raises(EmbeddingDimensionMismatchError, match="empty"):
            validate_query_space(0, [])

    def test_batch_returns_shared_dimension(self):
        assert validate_embedding_batch([[0.0] * 3, [1.0] * 3]) == 3

    def test_batch_rejects_mixed_dimensions(self):
        with pytest.raises(EmbeddingDimensionMismatchError, match="mixed"):
            validate_embedding_batch([[0.0] * 3, [1.0] * 4])

    def test_batch_rejects_empty_vector(self):
        with pytest.raises(EmbeddingDimensionMismatchError, match="empty"):
            validate_embedding_batch([[]])

    def test_index_batch_accepts_matching_store(self):
        validate_index_batch(384, [EmbeddingSpace(384, "mini", 5)])

    def test_index_batch_rejects_other_dimension(self):
        with pytest.raises(EmbeddingDimensionMismatchError, match="Refusing to add"):
            validate_index_batch(768, [EmbeddingSpace(384, "mini", 5)])

    def test_index_batch_rejects_mixed_store(self):
        with pytest.raises(EmbeddingDimensionMismatchError, match="mixed"):
            validate_index_batch(
                384, [EmbeddingSpace(384, "mini", 1), EmbeddingSpace(2048, "nemotron", 1)]
            )

    def test_query_rejects_multiple_models_with_same_dimension(self):
        with pytest.raises(EmbeddingDimensionMismatchError, match="multiple"):
            validate_query_space(
                384,
                [EmbeddingSpace(384, "mini", 1), EmbeddingSpace(384, "other-model", 1)],
            )

    def test_index_batch_rejects_same_dimension_different_model(self):
        with pytest.raises(EmbeddingDimensionMismatchError, match="Refusing to add vectors"):
            validate_index_batch(
                384, [EmbeddingSpace(384, "mini", 5)], batch_model="other-model"
            )

    def test_index_batch_allows_legacy_rows_without_model(self):
        # Explicit policy: rows that predate model metadata cannot constrain
        # the check; they are backfilled when re-ingested.
        validate_index_batch(384, [EmbeddingSpace(384, None, 5)], batch_model="mini")

    def test_query_allows_legacy_rows_without_model(self):
        validate_query_space(384, [EmbeddingSpace(384, None, 5)], query_model="mini")


class TestAddDocumentsMetadata:
    async def test_records_model_and_dimension(self, monkeypatch):
        session = _Session()
        _install_factory(monkeypatch, session)
        store = PGVectorStore()

        await store.add_documents(
            texts=["hello"],
            embeddings=[[0.1] * 384],
            metadatas=[{"source_file": "biology.pdf"}],
            ids=["chunk-1"],
            embedding_model="sentence-transformers/all-MiniLM-L6-v2",
        )

        assert len(session.added) == 1
        metadata = session.added[0].embedding_metadata
        assert metadata["embedding_model"] == "sentence-transformers/all-MiniLM-L6-v2"
        assert metadata["embedding_dimension"] == 384

    async def test_per_chunk_model_wins_over_default(self, monkeypatch):
        session = _Session()
        _install_factory(monkeypatch, session)
        store = PGVectorStore()

        await store.add_documents(
            texts=["hello"],
            embeddings=[[0.1] * 768],
            metadatas=[{"embedding_model": "nomic-embed-text"}],
            ids=["chunk-1"],
            embedding_model="default-model",
        )

        metadata = session.added[0].embedding_metadata
        assert metadata["embedding_model"] == "nomic-embed-text"
        assert metadata["embedding_dimension"] == 768

    async def test_mixed_batch_is_rejected_before_storage(self, monkeypatch):
        session = _Session()
        _install_factory(monkeypatch, session)
        store = PGVectorStore()

        with pytest.raises(EmbeddingDimensionMismatchError):
            await store.add_documents(
                texts=["a", "b"],
                embeddings=[[0.1] * 384, [0.1] * 768],
                metadatas=[{}, {}],
                ids=["1", "2"],
            )
        assert session.added == []

    async def test_rejects_batch_dimension_differing_from_store(self, monkeypatch):
        session = _Session(profile_rows=[(384, "mini", 5)])
        _install_factory(monkeypatch, session)
        store = PGVectorStore()

        with pytest.raises(EmbeddingDimensionMismatchError, match="Refusing to add"):
            await store.add_documents(
                texts=["hello"],
                embeddings=[[0.1] * 768],
                metadatas=[{}],
                ids=["chunk-1"],
            )
        assert session.added == []

    async def test_rejects_same_dimension_different_model(self, monkeypatch):
        session = _Session(profile_rows=[(384, "mini", 5)])
        _install_factory(monkeypatch, session)
        store = PGVectorStore()

        with pytest.raises(EmbeddingDimensionMismatchError, match="Refusing to add vectors"):
            await store.add_documents(
                texts=["hello"],
                embeddings=[[0.1] * 384],
                metadatas=[{}],
                ids=["chunk-1"],
                embedding_model="other-model",
            )
        assert session.added == []

    async def test_rejects_batch_mixing_per_chunk_models(self, monkeypatch):
        session = _Session()
        _install_factory(monkeypatch, session)
        store = PGVectorStore()

        with pytest.raises(EmbeddingDimensionMismatchError, match="multiple models"):
            await store.add_documents(
                texts=["a", "b"],
                embeddings=[[0.1] * 384, [0.1] * 384],
                metadatas=[{"embedding_model": "mini"}, {"embedding_model": "other"}],
                ids=["1", "2"],
            )
        assert session.added == []


class TestQueryDimensionValidation:
    async def test_query_mismatch_raises_before_similarity_search(self, monkeypatch):
        session = _Session(profile_rows=[(2048, "nemotron", 7)])
        _install_factory(monkeypatch, session)
        store = PGVectorStore()

        with pytest.raises(EmbeddingDimensionMismatchError) as exc:
            await store.query([0.1] * 384)

        assert "384" in str(exc.value)
        assert "2048" in str(exc.value)
        # Only the profile query ran; no distance query was issued.
        assert len(session.executed) == 1

    async def test_query_uses_actual_dimension_in_cast(self, monkeypatch):
        chunk_id = uuid.uuid4()
        session = _Session(
            profile_rows=[(384, "mini", 1)],
            query_rows=[(chunk_id, "content", '{"subject": "biology"}', None, 0.25)],
        )
        _install_factory(monkeypatch, session)
        store = PGVectorStore()

        result = await store.query([0.1] * 384, n_results=3)

        assert result["documents"] == ["content"]
        assert result["distances"] == [0.25]
        assert result["ids"] == [str(chunk_id)]
        distance_sql = session.executed[-1][0]
        assert "vector(384)" in distance_sql
        assert "vector(2048)" not in distance_sql

    async def test_query_rejects_mixed_store(self, monkeypatch):
        session = _Session(profile_rows=[(384, "mini", 1), (2048, "nemotron", 1)])
        _install_factory(monkeypatch, session)
        store = PGVectorStore()

        with pytest.raises(EmbeddingDimensionMismatchError, match="mixed"):
            await store.query([0.1] * 384)

    async def test_query_rejects_same_dimension_different_model(self, monkeypatch):
        session = _Session(profile_rows=[(384, "mini", 1)])
        _install_factory(monkeypatch, session)
        store = PGVectorStore()

        with pytest.raises(EmbeddingDimensionMismatchError, match="model mismatch"):
            await store.query([0.1] * 384, query_model="other-model")

    async def test_query_allows_legacy_store_without_model(self, monkeypatch):
        session = _Session(profile_rows=[(384, None, 1)], query_rows=[])
        _install_factory(monkeypatch, session)
        store = PGVectorStore()

        # Explicit legacy policy: unknown stored model cannot block the query.
        result = await store.query([0.1] * 384, query_model="mini")
        assert result["documents"] == []


class TestEmbeddingSpaceCache:
    async def test_profile_is_cached_between_reads(self, monkeypatch):
        session = _Session(profile_rows=[(384, "mini", 1)])
        _install_factory(monkeypatch, session)
        store = PGVectorStore()

        assert await store.embedding_dimension() == 384
        assert await store.embedding_dimension() == 384

        profile_calls = [sql for sql, _ in session.executed if "GROUP BY" in sql]
        assert len(profile_calls) == 1

    async def test_cache_is_shared_across_collection_names(self, monkeypatch):
        # The SQL has no collection predicate (one physical table), so the
        # cache key must not pretend collection names isolate the profile.
        session = _Session(profile_rows=[(384, "mini", 1)])
        _install_factory(monkeypatch, session)

        await PGVectorStore(collection_name="a").embedding_dimension()
        await PGVectorStore(collection_name="b").embedding_dimension()

        profile_calls = [sql for sql, _ in session.executed if "GROUP BY" in sql]
        assert len(profile_calls) == 1

    async def test_write_invalidates_cache(self, monkeypatch):
        session = _Session(profile_rows=[(384, "mini", 1)])
        _install_factory(monkeypatch, session)
        store = PGVectorStore()

        await store.embedding_dimension()
        await store.add_documents(
            texts=["x"],
            embeddings=[[0.1] * 384],
            metadatas=[{}],
            ids=["1"],
            embedding_model="mini",
        )
        await store.embedding_dimension()

        # One read before, one fresh read inside the write transaction (the
        # cached profile may predate another process's commit), one after.
        profile_calls = [sql for sql, _ in session.executed if "GROUP BY" in sql]
        assert len(profile_calls) == 3

    async def test_write_reads_profile_fresh_under_lock(self, monkeypatch):
        session = _Session(profile_rows=[(384, "mini", 1)])
        _install_factory(monkeypatch, session)
        store = PGVectorStore()

        # Prime the cache with the old single-model profile.
        await store.embedding_dimension()
        # Another process committed a second model in the same dimension.
        session.profile_rows = [(384, "mini", 1), (384, "other-model", 1)]

        with pytest.raises(EmbeddingDimensionMismatchError, match="multiple"):
            await store.add_documents(
                texts=["x"],
                embeddings=[[0.1] * 384],
                metadatas=[{}],
                ids=["1"],
                embedding_model="mini",
            )
        assert session.added == []
        # The advisory lock ran before the fresh profile read.
        lock_calls = [sql for sql, _ in session.executed if "pg_advisory_xact_lock" in sql]
        assert len(lock_calls) == 1

    async def test_expired_cache_is_reloaded(self, monkeypatch):
        session = _Session(profile_rows=[(384, "mini", 1)])
        _install_factory(monkeypatch, session)
        store = PGVectorStore()

        await store.embedding_dimension()
        timestamp, spaces = pg_module._space_profile_cache[pg_module._SPACE_CACHE_KEY]
        pg_module._space_profile_cache[pg_module._SPACE_CACHE_KEY] = (
            timestamp - pg_module._SPACE_CACHE_TTL_SECONDS - 1,
            spaces,
        )
        await store.embedding_dimension()

        profile_calls = [sql for sql, _ in session.executed if "GROUP BY" in sql]
        assert len(profile_calls) == 2

    async def test_stale_cached_profile_cast_failure_becomes_mismatch(self, monkeypatch):
        session = _Session(
            profile_rows=[(384, "mini", 1)],
            query_error=RuntimeError("expected 384 dimensions, not 768 for vector"),
        )
        _install_factory(monkeypatch, session)
        store = PGVectorStore()

        # Cache the old profile, then simulate another process adding a 768-d
        # vector: the cached validation passes but the CAST fails.
        await store.embedding_dimension()
        with pytest.raises(EmbeddingDimensionMismatchError, match="changed while querying"):
            await store.query([0.1] * 384)
        # The stale profile is dropped so the next request re-reads it.
        assert pg_module._SPACE_CACHE_KEY not in pg_module._space_profile_cache

    async def test_non_dimension_query_error_is_not_relabelled(self, monkeypatch):
        session = _Session(
            profile_rows=[(384, "mini", 1)],
            query_error=RuntimeError("connection reset by peer"),
        )
        _install_factory(monkeypatch, session)
        store = PGVectorStore()

        with pytest.raises(RuntimeError, match="connection reset"):
            await store.query([0.1] * 384)


class TestEmbeddingDimensionLookup:
    async def test_returns_stored_dimension(self, monkeypatch):
        session = _Session(profile_rows=[(768, "nomic-embed-text", 3)])
        _install_factory(monkeypatch, session)
        assert await PGVectorStore().embedding_dimension() == 768

    async def test_empty_index_falls_back_to_config(self, monkeypatch):
        session = _Session(profile_rows=[])
        _install_factory(monkeypatch, session)
        assert await PGVectorStore().embedding_dimension() == settings.embedding_dimension


class TestEmbedderIdentity:
    def test_default_model_is_local_without_openrouter(self, monkeypatch):
        from unittest.mock import MagicMock

        monkeypatch.setattr(settings, "openrouter_api_key", None)
        embedder = Embedder(router=MagicMock())
        assert embedder.model_name == LOCAL_EMBEDDING_MODEL

    async def test_openrouter_embedding_records_model_and_dimension(self, monkeypatch):
        from unittest.mock import AsyncMock

        monkeypatch.setattr(settings, "openrouter_api_key", "test-key")
        router = AsyncMock()
        router.generate_embeddings.return_value = [[0.1] * 8]
        embedder = Embedder(router=router)

        embedding = await embedder.embed_text("hello")

        assert embedding == [0.1] * 8
        assert embedder.model_name == settings.openrouter_embed_model
        assert embedder.dimension == 8

    async def test_records_model_actually_used_after_router_fallback(self, monkeypatch):
        from unittest.mock import AsyncMock

        monkeypatch.setattr(settings, "openrouter_api_key", "test-key")
        router = AsyncMock()
        router.last_embedding_model = settings.ollama_embed_model
        router.generate_embeddings.return_value = [[0.1] * 8]
        embedder = Embedder(router=router)

        await embedder.embed_text("hello")

        # The configured label says OpenRouter; the router fell back to Ollama.
        assert embedder.model_name == settings.ollama_embed_model

    async def test_empty_batch_does_not_claim_a_backend(self, monkeypatch):
        from unittest.mock import AsyncMock

        monkeypatch.setattr(settings, "openrouter_api_key", "test-key")
        router = AsyncMock()
        router.generate_embeddings.return_value = []
        embedder = Embedder(router=router)

        await embedder.embed_batch([])

        # No vectors were produced, so the configured fallback stays in place.
        assert embedder.model_name == settings.openrouter_embed_model

    async def test_concurrent_embedding_identity_is_isolated(self, monkeypatch):
        import asyncio
        import contextvars

        monkeypatch.setattr(settings, "openrouter_api_key", "test-key")

        class _ContextRouter:
            """Router whose model identity is context-local, like the real one."""

            def __init__(self):
                self._var = contextvars.ContextVar("stub_models", default=())

            @property
            def last_embedding_models(self):
                return list(self._var.get())

            @property
            def last_embedding_model(self):
                models = self._var.get()
                return models[-1] if models else None

            async def generate_embeddings(self, texts):
                model = f"model-{texts[0]}"
                await asyncio.sleep(0)
                self._var.set((model,))
                return [[0.1] * 4]

        embedder = Embedder(router=_ContextRouter())

        async def _embed_and_read(tag: str) -> str:
            await embedder.embed_text(tag)
            # Interleave with the sibling task before reading the identity.
            await asyncio.sleep(0)
            return embedder.model_name

        first, second = await asyncio.gather(_embed_and_read("a"), _embed_and_read("b"))

        # Instance state would let one task overwrite the other's model.
        assert first == "model-a"
        assert second == "model-b"


class _ModelTrackingRouter:
    """Router stub that reports a different model on each successive call."""

    def __init__(self, models):
        self._models = list(models)
        self.calls = 0
        self.last_embedding_model = None
        self.last_embedding_models: list[str] = []

    def _next_model(self):
        model = self._models[min(self.calls, len(self._models) - 1)]
        self.calls += 1
        self.last_embedding_model = model
        return model

    async def generate_embeddings(self, texts):
        model = self._next_model()
        self.last_embedding_models = [model] * len(texts)
        return [[0.1] * 4 for _ in texts]

    async def generate_embedding(self, text, ollama_only=False):
        model = self._next_model()
        self.last_embedding_models = [model]
        return [0.1] * 4


class TestEmbedderBatchModelTracking:
    async def test_batch_records_the_single_model_used(self, monkeypatch):
        monkeypatch.setattr(settings, "openrouter_api_key", "test-key")
        embedder = Embedder(router=_ModelTrackingRouter(["model-a"]))

        await embedder.embed_batch(["a", "b"], batch_size=1)

        assert embedder.model_name == "model-a"

    async def test_batch_rejects_mid_batch_model_change(self, monkeypatch):
        monkeypatch.setattr(settings, "openrouter_api_key", "test-key")
        embedder = Embedder(router=_ModelTrackingRouter(["model-a", "model-b"]))

        with pytest.raises(EmbeddingDimensionMismatchError, match="multiple models"):
            await embedder.embed_batch(["a", "b"], batch_size=1)

    async def test_fallback_rejects_mid_batch_model_change(self, monkeypatch):
        monkeypatch.setattr(settings, "openrouter_api_key", "test-key")
        embedder = Embedder(router=_ModelTrackingRouter(["model-a", "model-b"]))

        with pytest.raises(EmbeddingDimensionMismatchError, match="multiple models"):
            await embedder._embed_with_fallback(["a", "b"])

    async def test_ollama_batch_rejects_mid_batch_model_change(self):
        embedder = Embedder(
            router=_ModelTrackingRouter(["model-a", "model-b"]), force_ollama=True
        )

        with pytest.raises(EmbeddingDimensionMismatchError, match="multiple models"):
            await embedder.embed_batch(["a", "b"])

    async def test_ollama_path_does_not_try_openrouter(self):
        from unittest.mock import AsyncMock

        router = AsyncMock()
        router.generate_embedding.return_value = [0.1] * 4
        router.last_embedding_models = [settings.ollama_embed_model]
        embedder = Embedder(router=router, force_ollama=True)

        await embedder.embed_text("hello")

        router.generate_embedding.assert_awaited_once_with("hello", ollama_only=True)
        router.generate_embeddings.assert_not_called()


class TestRetrievalGatewayModelValidation:
    async def test_gateway_passes_query_model(self, monkeypatch):
        from unittest.mock import AsyncMock

        from src.core.retrieval.gateway import RetrievalGateway

        monkeypatch.setattr(settings, "enable_reranker", False)
        embedder = AsyncMock()
        embedder.embed_text.return_value = [0.1] * 384
        embedder.model_name = "model-a"
        store = AsyncMock()
        store.query.return_value = {
            "documents": [],
            "metadatas": [],
            "distances": [],
            "ids": [],
        }
        gateway = RetrievalGateway(
            embedder=embedder, vector_store=store, registry=AsyncMock(), reranker=None
        )

        await gateway.search("question", workspace_id=None, limit=10)

        store.query.assert_awaited_once_with([0.1] * 384, n_results=30, query_model="model-a")


class TestDiagramEmbeddingMismatch:
    async def test_generate_tutor_diagram_reraises_embedding_mismatch(self):
        from src.agents.diagram_tutor_integration import generate_tutor_diagram

        class _FailingAgent:
            async def generate(self, **kwargs):
                raise EmbeddingDimensionMismatchError("dimension mismatch")

        with pytest.raises(EmbeddingDimensionMismatchError):
            await generate_tutor_diagram(
                question="What is a cell?",
                topic="cells",
                grade_level=10,
                db_session=None,
                diagram_agent=_FailingAgent(),
            )

