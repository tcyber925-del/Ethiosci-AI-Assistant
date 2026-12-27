"""Regression tests for lazy BM25 index building inside a running event loop.

The old implementation used `loop.run_until_complete()` from a sync helper,
which raises `RuntimeError: this event loop is already running` under
uvloop (FastAPI). The fix awaits the async `build_bm25_index()` instead.
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from src.retrieval.bm25 import BM25Index


@pytest.fixture
def tmp_index(tmp_path) -> BM25Index:
    return BM25Index(persist_path=str(tmp_path / "bm25.pkl"))


class _StubReranker:
    def rerank(self, query, passages, top_k=3, content_key="content"):
        return passages[:top_k]


def _make_adapter(vector_store: MagicMock, tmp_index: BM25Index):
    from src.retrieval.adapter import VectorStoreAdapter

    embedder = AsyncMock()
    embedder.embed_text.return_value = [0.0] * 384
    return VectorStoreAdapter(
        embedder=embedder,
        vector_store=vector_store,
        bm25_index=tmp_index,
        reranker=_StubReranker(),
    )


def _pg_store(fingerprint: str = "fp-1") -> AsyncMock:
    pg = AsyncMock()
    pg.fingerprint.return_value = fingerprint
    return pg


class TestLazyBm25Build:
    async def test_pgvector_build_awaits_get_all_in_running_loop(self, tmp_index):
        pg = _pg_store()
        pg.get_all.return_value = {
            "documents": [
                "cells are the basic unit of life",
                "dna carries genetic information",
            ],
            "metadatas": [{"grade_level": 10}, {"grade_level": 10}],
            "ids": ["1", "2"],
        }
        vector_store = MagicMock()
        vector_store._get_pg.return_value = pg

        adapter = _make_adapter(vector_store, tmp_index)
        results = await adapter._bm25_search_raw("dna", n_results=5)

        assert results, "BM25 search should return results after lazy build"
        assert tmp_index.exists()
        pg.get_all.assert_awaited_once()

    async def test_build_failure_degrades_to_empty(self, tmp_index):
        vector_store = MagicMock()
        vector_store._get_pg.return_value = _pg_store()

        adapter = _make_adapter(vector_store, tmp_index)
        adapter.build_bm25_index = AsyncMock(side_effect=RuntimeError("boom"))

        results = await adapter._bm25_search_raw("dna", n_results=5)

        assert results == []
        assert not tmp_index.exists()

    async def test_skips_rebuild_when_index_exists(self, tmp_index):
        vector_store = MagicMock()
        vector_store._get_pg.return_value = _pg_store("fp-1")

        adapter = _make_adapter(vector_store, tmp_index)
        adapter.build_bm25_index = AsyncMock()
        tmp_index.build(
            documents=["already built"],
            ids=["0"],
            metadatas=[{}],
            stamp="fp-1",
        )

        await adapter._bm25_search_raw("dna", n_results=5)

        adapter.build_bm25_index.assert_not_awaited()


class TestBm25TopicFilter:
    async def test_bm25_search_filters_by_topic(self, tmp_index):
        tmp_index.build(
            documents=[
                "glucose is a simple sugar carbohydrate",
                "dna carries genetic information",
            ],
            ids=["bio-1", "bio-2"],
            metadatas=[
                {"grade_level": 10, "topic": "3.1 Carbohydrates"},
                {"grade_level": 10, "topic": "4.1 Genetics"},
            ],
            stamp="fp-topic",
        )
        vector_store = MagicMock()
        vector_store._get_pg.return_value = _pg_store("fp-topic")
        adapter = _make_adapter(vector_store, tmp_index)

        results = await adapter._bm25_search_raw(
            "sugar information", n_results=5, topic="carbohydrates"
        )

        # Legacy raw label still matches the normalized query; the other topic is excluded.
        assert [r["doc_id"] for r in results] == ["bio-1"]

    async def test_hybrid_search_applies_topic_to_bm25_leg(self, tmp_index):
        from src.retrieval.adapter import RetrievalFilter

        vector_store = MagicMock()
        vector_store._get_pg.return_value = _pg_store("fp-topic2")
        vector_store.query = AsyncMock(
            return_value={"documents": [], "metadatas": [], "distances": [], "ids": []}
        )
        adapter = _make_adapter(vector_store, tmp_index)
        tmp_index.build(
            documents=["glucose sugar", "dna genetic information"],
            ids=["d1", "d2"],
            metadatas=[{"topic": "3.1 Carbohydrates"}, {"topic": "4.1 Genetics"}],
            stamp="fp-topic2",
        )

        results = await adapter.search(
            "sugar genetic", n_results=5, filter_obj=RetrievalFilter(topic="Genetics")
        )

        assert [r.source_id for r in results] == ["d2"]

class TestStaleIndexInvalidation:
    @staticmethod
    def _mutable_pg(documents: list[str], metadatas: list[dict], ids: list[str]) -> AsyncMock:
        pg = AsyncMock()

        async def get_all():
            return {
                "documents": list(documents),
                "metadatas": list(metadatas),
                "ids": list(ids),
            }

        async def fingerprint():
            # Stands in for pgvector's COUNT(*) + MAX(created_at): a same-count
            # re-ingest changes the newest chunk, so the stamp must change too.
            return f"fp:{len(documents)}:{documents[-1] if documents else ''}"

        pg.get_all.side_effect = get_all
        pg.fingerprint.side_effect = fingerprint
        return pg

    async def test_delete_then_search_returns_no_deleted_chunk(self, tmp_index):
        documents = [
            "dna carries genetic information",
            "cells are the basic unit of life",
        ]
        metadatas = [{"grade_level": 10}, {"grade_level": 10}]
        ids = ["1", "2"]
        pg = self._mutable_pg(documents, metadatas, ids)

        vector_store = MagicMock()
        vector_store._get_pg.return_value = pg
        vector_store.query = AsyncMock(
            return_value={"documents": [], "metadatas": [], "distances": [], "ids": []}
        )

        adapter = _make_adapter(vector_store, tmp_index)
        before = await adapter.search("dna", n_results=5)
        assert any(r.source_id == "1" for r in before)

        # Simulate delete_by_grade / delete_collection removing one chunk.
        documents.pop(0)
        metadatas.pop(0)
        ids.pop(0)

        after = await adapter.search("dna", n_results=5)
        assert all(r.source_id != "1" for r in after)
        assert all("dna" not in r.content for r in after)
        assert pg.get_all.await_count == 2

    async def test_reingest_with_same_count_still_rebuilds(self, tmp_index):
        documents = ["dna carries genetic information"]
        metadatas = [{"grade_level": 10}]
        ids = ["1"]
        pg = self._mutable_pg(documents, metadatas, ids)

        vector_store = MagicMock()
        vector_store._get_pg.return_value = pg
        vector_store.query = AsyncMock(
            return_value={"documents": [], "metadatas": [], "distances": [], "ids": []}
        )

        adapter = _make_adapter(vector_store, tmp_index)
        await adapter.search("dna", n_results=5)

        # Same number of chunks, different content: count alone would miss it.
        documents[0] = "rna carries genetic information"
        ids[0] = "2"

        after = await adapter.search("dna", n_results=5)
        assert all(r.source_id != "1" for r in after)
        assert pg.get_all.await_count == 2


class TestStampPersistence:
    def test_stamp_round_trips_and_detects_staleness(self, tmp_path):
        path = str(tmp_path / "bm25.pkl")
        BM25Index(persist_path=path).build(documents=["dna"], ids=["1"], metadatas=[{}], stamp="v1")

        fresh = BM25Index(persist_path=path)
        assert fresh.is_stale("v2") is True
        assert fresh.stamp == "v1"
        assert fresh.is_stale("v1") is False

    def test_corrupt_pickle_is_treated_as_stale(self, tmp_path):
        path = tmp_path / "bm25.pkl"
        path.write_bytes(b"not a pickle")
        assert BM25Index(persist_path=str(path)).is_stale("v1") is True


class TestHybridSearchDegradation:
    async def test_fingerprint_failure_degrades_instead_of_aborting(self, tmp_index):
        """A broken fingerprint query must not lose the dense results."""
        pg = _pg_store()
        pg.fingerprint.side_effect = RuntimeError("db down")
        vector_store = MagicMock()
        vector_store._get_pg.return_value = pg
        vector_store.query = AsyncMock(
            return_value={
                "documents": ["dense doc"],
                "metadatas": [{}],
                "distances": [0.1],
                "ids": ["d1"],
            }
        )

        adapter = _make_adapter(vector_store, tmp_index)
        results = await adapter.search("dna", n_results=3)

        assert [r.content for r in results] == ["dense doc"]
    async def test_embedding_failure_falls_back_to_bm25(self, tmp_index):
        """A failing embedding provider must not abort retrieval when BM25 works."""
        vector_store = MagicMock()
        vector_store._get_pg.return_value = _pg_store("chroma:0")
        vector_store.query = AsyncMock()

        adapter = _make_adapter(vector_store, tmp_index)
        adapter.embedder.embed_text.side_effect = RuntimeError("embedding provider down")
        tmp_index.build(
            documents=[
                "chlorophyll absorbs light energy during photosynthesis",
                "mitochondria produce ATP through cellular respiration",
            ],
            ids=["bio-1", "bio-2"],
            metadatas=[{"grade_level": 9}, {"grade_level": 9}],
            stamp="chroma:0",
        )

        results = await adapter.search("chlorophyll photosynthesis", n_results=2)

        assert results
        assert "chlorophyll" in results[0].content
        vector_store.query.assert_not_awaited()
        assert adapter._dense_unavailable is True

    async def test_dense_failure_is_not_retried_within_request(self, tmp_index):
        vector_store = MagicMock()
        vector_store._get_pg.return_value = _pg_store("chroma:0")
        vector_store.query = AsyncMock()

        adapter = _make_adapter(vector_store, tmp_index)
        adapter.embedder.embed_text.side_effect = RuntimeError("embedding provider down")
        tmp_index.build(
            documents=["chlorophyll absorbs light"],
            ids=["bio-1"],
            metadatas=[{}],
            stamp="chroma:0",
        )

        await adapter.search("chlorophyll", n_results=1)
        await adapter.search("photosynthesis", n_results=1)

        assert adapter.embedder.embed_text.await_count == 1

    async def test_hybrid_search_builds_bm25_in_running_loop(self, tmp_index):
        pg = _pg_store()
        pg.get_all.return_value = {
            "documents": [
                "cells are the basic unit of life",
                "dna carries genetic information",
            ],
            "metadatas": [{"grade_level": 10}, {"grade_level": 10}],
            "ids": ["1", "2"],
        }
        vector_store = MagicMock()
        vector_store._get_pg.return_value = pg
        vector_store.query = AsyncMock(
            return_value={"documents": [], "metadatas": [], "distances": [], "ids": []}
        )

        adapter = _make_adapter(vector_store, tmp_index)
        results = await adapter.search("dna", n_results=2)

        assert tmp_index.exists()
        pg.get_all.assert_awaited_once()
        assert len(results) >= 1


class TestRerankerOffEventLoop:
    async def test_hybrid_search_runs_reranker_off_event_loop(self, tmp_index):
        import threading

        from src.retrieval.adapter import VectorStoreAdapter

        class _ThreadRecordingReranker:
            def __init__(self):
                self.thread_id = None

            def rerank(self, query, passages, top_k=3, content_key="content"):
                self.thread_id = threading.get_ident()
                return passages[:top_k]

        vector_store = MagicMock()
        vector_store._get_pg.return_value = _pg_store("fp-rerank")
        vector_store.query = AsyncMock(
            return_value={"documents": [], "metadatas": [], "distances": [], "ids": []}
        )
        tmp_index.build(
            documents=["dna carries genetic information"],
            ids=["bio-1"],
            metadatas=[{"grade_level": 10}],
            stamp="fp-rerank",
        )
        reranker = _ThreadRecordingReranker()
        embedder = AsyncMock()
        embedder.embed_text.return_value = [0.0] * 384
        adapter = VectorStoreAdapter(
            embedder=embedder,
            vector_store=vector_store,
            bm25_index=tmp_index,
            reranker=reranker,
        )
        event_loop_thread = threading.get_ident()

        results = await adapter.search("dna information", n_results=1)

        assert results
        assert reranker.thread_id is not None
        assert reranker.thread_id != event_loop_thread
