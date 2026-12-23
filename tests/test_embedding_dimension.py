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
    def __init__(self, profile_rows=(), query_rows=()):
        self.profile_rows = list(profile_rows)
        self.query_rows = list(query_rows)
        self.added = []
        self.executed = []

    async def execute(self, statement, params=None):
        sql = str(statement)
        self.executed.append((sql, params))
        if "GROUP BY" in sql:
            return _Result(self.profile_rows)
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
        embedder._last_model = None

        await embedder.embed_batch([])

        assert embedder._last_model is None
