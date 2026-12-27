from uuid import UUID

import pytest

from src.core.retrieval.models import (
    EvidencePackage,
    EvidenceSource,
    RetrievalResult,
    RoutingPlan,
    SourceCitation,
    TextMatch,
)


class TestRetrievalModels:
    def test_retrieval_result_defaults(self):
        r = RetrievalResult(ko_id="1", title="T", content_type="pdf", score=0.9, matches=[])
        assert r.workspace_id is None
        assert r.enrichment is None

    def test_evidence_source_has_citation(self):
        c = SourceCitation(ko_id="1", title="T", chunk_excerpt="excerpt", confidence_badge="high")
        s = EvidenceSource(
            ko_id="1",
            title="T",
            content="content",
            chunk_index=0,
            confidence=0.95,
            citation=c,
        )
        assert s.citation.confidence_badge == "high"

    def test_evidence_package_defaults(self):
        p = EvidencePackage(query="q", sources=[], total_results=0)
        assert p.degraded is False

    def test_routing_plan(self):
        p = RoutingPlan(layers=["workspace"], primary_source="kml", strategy="hybrid")
        assert p.primary_source == "kml"
        # Depth defaults to "all layers" so a caller-supplied multi-layer plan
        # is not silently truncated to its first layer.
        assert p.depth == 0
        assert p.threshold == pytest.approx(0.0)

    def test_text_match(self):
        m = TextMatch(text="cell biology", chunk_index=0, score=0.95)
        assert m.text == "cell biology"


class TestTrustRanker:
    def test_rerank_keeps_all_results(self):
        from src.core.retrieval.ranking import TrustRanker

        ranker = TrustRanker()
        results = [
            RetrievalResult(
                ko_id="1",
                title="A",
                content_type="pdf",
                score=0.5,
                matches=[TextMatch(text="a", chunk_index=0, score=0.5)],
            ),
            RetrievalResult(
                ko_id="2",
                title="B",
                content_type="txt",
                score=0.8,
                matches=[TextMatch(text="b", chunk_index=0, score=0.8)],
            ),
        ]
        ranked = ranker.rerank(results, workspace_id=None)
        assert len(ranked) == 2

    def test_rerank_sorts_by_score_descending(self):
        from src.core.retrieval.ranking import TrustRanker

        ranker = TrustRanker()
        results = [
            RetrievalResult(
                ko_id="1",
                title="A",
                content_type="pdf",
                score=0.5,
                matches=[TextMatch(text="a", chunk_index=0, score=0.5)],
            ),
            RetrievalResult(
                ko_id="2",
                title="B",
                content_type="txt",
                score=0.8,
                matches=[TextMatch(text="b", chunk_index=0, score=0.8)],
            ),
            RetrievalResult(
                ko_id="3",
                title="C",
                content_type="pdf",
                score=0.6,
                matches=[TextMatch(text="c", chunk_index=0, score=0.6)],
            ),
        ]
        ranked = ranker.rerank(results, workspace_id=None)
        scores = [r.score for r in ranked]
        assert scores == sorted(scores, reverse=True)

    def test_rerank_boosts_enriched_results(self):
        from src.core.retrieval.ranking import TrustRanker

        ranker = TrustRanker()
        results = [
            RetrievalResult(
                ko_id="1",
                title="A",
                content_type="pdf",
                score=0.7,
                matches=[TextMatch(text="a", chunk_index=0, score=0.7)],
            ),
            RetrievalResult(
                ko_id="2",
                title="B",
                content_type="txt",
                score=0.7,
                matches=[TextMatch(text="b", chunk_index=0, score=0.7)],
                enrichment={"content_class": "lesson"},
            ),
        ]
        ranked = ranker.rerank(results, workspace_id=None)
        assert ranked[0].ko_id == "2"
        expected = 0.7 + 0.05 + 0.03
        assert ranked[0].score == expected

    def test_rerank_boosts_workspace_match(self):
        from src.core.retrieval.ranking import TrustRanker

        ranker = TrustRanker()
        ws = "ws-1"
        results = [
            RetrievalResult(
                ko_id="1",
                title="A",
                content_type="pdf",
                score=0.7,
                matches=[TextMatch(text="a", chunk_index=0, score=0.7)],
                workspace_id="ws-2",
            ),
            RetrievalResult(
                ko_id="2",
                title="B",
                content_type="txt",
                score=0.7,
                matches=[TextMatch(text="b", chunk_index=0, score=0.7)],
                workspace_id=ws,
            ),
        ]
        ranked = ranker.rerank(results, workspace_id=ws)
        assert ranked[0].ko_id == "2"

    def test_rerank_clamps_boosted_score_to_one(self):
        from src.core.retrieval.ranking import TrustRanker

        ranker = TrustRanker()
        results = [
            RetrievalResult(
                ko_id="1",
                title="A",
                content_type="pdf",
                score=0.99,
                matches=[TextMatch(text="a", chunk_index=0, score=0.99)],
                enrichment={"content_class": "lesson"},
            ),
        ]
        ranked = ranker.rerank(results, workspace_id=None)
        assert ranked[0].score == 1.0


class TestRetrievalGateway:
    async def test_search_returns_results(self):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway

        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(
            return_value={
                "documents": ["cell biology", "dna structure"],
                "metadatas": [
                    {"knowledge_object_id": "ko-1", "chunk_index": 0},
                    {"knowledge_object_id": "ko-1", "chunk_index": 1},
                ],
                "distances": [0.1, 0.2],
                "ids": ["ko-1:chunk:0", "ko-1:chunk:1"],
            }
        )
        mock_registry = AsyncMock()
        mock_registry.get.return_value = MagicMock(
            id="ko-1",
            title="Cell Biology",
            content_type="pdf",
            workspace_id="",
            metadata={},
        )

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        results = await gateway.search(q="biology", workspace_id=None, limit=10)
        assert len(results) == 1
        assert results[0].ko_id == "ko-1"
        assert results[0].title == "Cell Biology"

    async def test_search_returns_empty_for_no_matches(self):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway

        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(
            return_value={"documents": [], "metadatas": [], "distances": [], "ids": []}
        )

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=AsyncMock(),
        )
        results = await gateway.search(q="nothing", workspace_id=None, limit=10)
        assert results == []

    async def test_search_filters_by_workspace(self):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway

        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(
            return_value={
                "documents": ["cell biology"],
                "metadatas": [{"knowledge_object_id": "ko-1", "chunk_index": 0}],
                "distances": [0.1],
                "ids": ["ko-1:chunk:0"],
            }
        )
        mock_registry = AsyncMock()
        mock_registry.get.return_value = MagicMock(
            id="ko-1",
            title="Cell Biology",
            content_type="pdf",
            workspace_id="ws-2",
            metadata={},
        )

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        results = await gateway.search(q="biology", workspace_id="ws-1", limit=10)
        assert len(results) == 0

    async def test_search_returns_enrichment_in_result(self):
        import json
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway

        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(
            return_value={
                "documents": ["cell biology"],
                "metadatas": [{"knowledge_object_id": "ko-1", "chunk_index": 0}],
                "distances": [0.1],
                "ids": ["ko-1:chunk:0"],
            }
        )
        enrichment_data = {"content_class": "lesson", "key_terms": ["biology"]}
        mock_registry = AsyncMock()
        mock_registry.get.return_value = MagicMock(
            id="ko-1",
            title="Cell Biology",
            content_type="pdf",
            workspace_id="",
            metadata={"enrichment": json.dumps(enrichment_data)},
        )

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        results = await gateway.search(q="biology", workspace_id=None, limit=10)
        assert len(results) == 1
        assert results[0].enrichment == enrichment_data

    async def test_search_handles_malformed_enrichment_json(self):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway

        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(
            return_value={
                "documents": ["cell biology"],
                "metadatas": [{"knowledge_object_id": "ko-1", "chunk_index": 0}],
                "distances": [0.1],
                "ids": ["ko-1:chunk:0"],
            }
        )
        mock_registry = AsyncMock()
        mock_registry.get.return_value = MagicMock(
            id="ko-1",
            title="Cell Biology",
            content_type="pdf",
            workspace_id="",
            metadata={"enrichment": "not valid json"},
        )
        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        results = await gateway.search(q="biology", workspace_id=None, limit=10)
        assert len(results) == 1
        assert results[0].enrichment is None

    async def test_search_handles_none_metadata(self):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway

        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(
            return_value={
                "documents": ["cell biology"],
                "metadatas": [{"knowledge_object_id": "ko-1", "chunk_index": 0}],
                "distances": [0.1],
                "ids": ["ko-1:chunk:0"],
            }
        )
        mock_registry = AsyncMock()
        mock_registry.get.return_value = MagicMock(
            id="ko-1",
            title="Cell Biology",
            content_type="pdf",
            workspace_id="",
            metadata=None,
        )
        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        results = await gateway.search(q="biology", workspace_id=None, limit=10)
        assert len(results) == 1
        assert results[0].enrichment is None

    async def test_search_dedup_by_knowledge_object_id(self):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway

        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(
            return_value={
                "documents": ["cell biology intro", "cell biology advanced"],
                "metadatas": [
                    {"knowledge_object_id": "ko-1", "chunk_index": 0},
                    {"knowledge_object_id": "ko-1", "chunk_index": 1},
                ],
                "distances": [0.1, 0.3],
                "ids": ["ko-1:chunk:0", "ko-1:chunk:1"],
            }
        )
        mock_registry = AsyncMock()
        mock_registry.get.return_value = MagicMock(
            id="ko-1",
            title="Cell Biology",
            content_type="pdf",
            workspace_id="",
            metadata={},
        )
        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        results = await gateway.search(q="biology", workspace_id=None, limit=10)
        assert len(results) == 1
        assert len(results[0].matches) == 2

    async def test_search_uses_reranker_when_enabled(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway
        from src.core.retrieval.jina_reranker import JinaReranker

        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(
            return_value={
                "documents": ["cell biology", "dna structure"],
                "metadatas": [
                    {"knowledge_object_id": "ko-1", "chunk_index": 0},
                    {"knowledge_object_id": "ko-1", "chunk_index": 1},
                ],
                "distances": [0.1, 0.9],
                "ids": ["ko-1:chunk:0", "ko-1:chunk:1"],
            }
        )
        mock_registry = AsyncMock()
        mock_registry.get.return_value = MagicMock(
            id="ko-1",
            title="Cell Biology",
            content_type="pdf",
            workspace_id="",
            metadata={},
        )
        mock_reranker = AsyncMock(spec=JinaReranker)
        mock_reranker.rerank.return_value = [0.9, 0.1]

        monkeypatch.setattr("src.config.settings.enable_reranker", True)
        monkeypatch.setattr("src.config.settings.jina_api_key", "sk-test")

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
            reranker=mock_reranker,
        )
        results = await gateway.search(q="biology", workspace_id=None, limit=10)
        assert len(results) == 1
        mock_reranker.rerank.assert_awaited_once()
        reranked_score = results[0].matches[0].score
        assert reranked_score == pytest.approx(0.9)

    async def test_search_falls_back_when_reranker_raises(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway
        from src.core.retrieval.jina_reranker import JinaReranker, RerankerError

        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(
            return_value={
                "documents": ["cell biology", "dna structure"],
                "metadatas": [
                    {"knowledge_object_id": "ko-1", "chunk_index": 0},
                    {"knowledge_object_id": "ko-1", "chunk_index": 1},
                ],
                "distances": [0.1, 0.9],
                "ids": ["ko-1:chunk:0", "ko-1:chunk:1"],
            }
        )
        mock_registry = AsyncMock()
        mock_registry.get.return_value = MagicMock(
            id="ko-1",
            title="Cell Biology",
            content_type="pdf",
            workspace_id="",
            metadata={},
        )
        mock_reranker = AsyncMock(spec=JinaReranker)
        mock_reranker.rerank.side_effect = RerankerError("boom")

        monkeypatch.setattr("src.config.settings.enable_reranker", True)
        monkeypatch.setattr("src.config.settings.jina_api_key", "sk-test")

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
            reranker=mock_reranker,
        )
        results = await gateway.search(q="biology", workspace_id=None, limit=10)
        assert len(results) == 1
        assert results[0].matches[0].score == pytest.approx(1.0 - 0.1)

    async def test_search_no_reranker_when_disabled(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway

        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(
            return_value={
                "documents": ["cell biology"],
                "metadatas": [{"knowledge_object_id": "ko-1", "chunk_index": 0}],
                "distances": [0.1],
                "ids": ["ko-1:chunk:0"],
            }
        )
        mock_registry = AsyncMock()
        mock_registry.get.return_value = MagicMock(
            id="ko-1",
            title="Cell Biology",
            content_type="pdf",
            workspace_id="",
            metadata={},
        )

        monkeypatch.setattr("src.config.settings.enable_reranker", False)
        monkeypatch.setattr("src.config.settings.jina_api_key", "sk-test")

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        results = await gateway.search(q="biology", workspace_id=None, limit=10)
        assert len(results) == 1
        assert results[0].matches[0].score == pytest.approx(1.0 - 0.1)


def _vector_payload(
    document: str = "cell biology",
    ko_id: str = "ko-1",
    distance: float = 0.1,
) -> dict:
    return {
        "documents": [document],
        "metadatas": [{"knowledge_object_id": ko_id, "chunk_index": 0}],
        "distances": [distance],
        "ids": [f"{ko_id}:chunk:0"],
    }


def _knowledge_object(
    ko_id: str,
    title: str = "Cell Biology",
    workspace_id: str = "ws-1",
    metadata: dict | None = None,
    owner_id: str = "user-1",
):
    from unittest.mock import MagicMock

    return MagicMock(
        id=ko_id,
        title=title,
        content_type="pdf",
        workspace_id=workspace_id,
        owner_id=owner_id,
        metadata=metadata or {},
    )


def _workspace_where(workspace_id: str = "ws-1") -> dict:
    return {
        "$and": [
            {
                "$or": [
                    {"layer": {"$eq": "workspace"}},
                    {"layer": {"$eq": ""}},
                ]
            },
            {"workspace_id": {"$eq": workspace_id}},
        ]
    }


def _curriculum_where() -> dict:
    return {
        "$or": [
            {"layer": {"$eq": "curriculum"}},
            {
                "$and": [
                    {"layer": {"$eq": ""}},
                    {"workspace_id": {"$eq": ""}},
                ]
            },
        ]
    }


class TestRetrievalGatewayPlan:
    async def test_search_without_plan_keeps_single_query(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway

        monkeypatch.setattr("src.config.settings.enable_reranker", False)
        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(return_value=_vector_payload())
        mock_registry = AsyncMock()
        mock_registry.get.return_value = _knowledge_object("ko-1", workspace_id="")

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        results = await gateway.search(q="biology", workspace_id=None, limit=10)

        assert len(results) == 1
        mock_vs.query.assert_awaited_once()
        _, kwargs = mock_vs.query.call_args
        assert "where" not in kwargs
        assert kwargs["n_results"] == 30

    async def test_search_without_workspace_excludes_workspace_objects(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway

        monkeypatch.setattr("src.config.settings.enable_reranker", False)
        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(return_value=_vector_payload())
        mock_registry = AsyncMock()
        # Membership is unknown without a workspace_id, so another tenant's
        # workspace object must never be returned by the unfiltered path.
        mock_registry.get.return_value = _knowledge_object("ko-1", workspace_id="ws-2")

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        results = await gateway.search(q="biology", workspace_id=None, limit=10)

        assert results == []

    async def test_workspace_search_without_plan_pushes_scope_into_query(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway

        monkeypatch.setattr("src.config.settings.enable_reranker", False)
        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(return_value=_vector_payload())
        mock_registry = AsyncMock()
        mock_registry.get.return_value = _knowledge_object("ko-1", workspace_id="ws-1")

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        results = await gateway.search(q="biology", workspace_id="ws-1", limit=10)

        assert [r.ko_id for r in results] == ["ko-1"]
        _, kwargs = mock_vs.query.call_args
        # Ownership is pushed into SQL so other tenants' neighbors cannot
        # crowd the candidate window before post-hydration filtering.
        assert kwargs["where"] == {"workspace_id": {"$eq": "ws-1"}}

    async def test_plan_queries_layers_in_priority_order(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway
        from src.core.retrieval.models import RoutingPlan

        monkeypatch.setattr("src.config.settings.enable_reranker", False)
        calls: list[dict | None] = []

        async def query(embedding, n_results=5, where=None, query_model=None):
            calls.append(where)
            if len(calls) == 1:
                return _vector_payload("workspace cells", "ko-ws", 0.2)
            return _vector_payload("curriculum cells", "ko-cur", 0.4)

        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(side_effect=query)
        mock_registry = AsyncMock()
        mock_registry.get.side_effect = lambda ko_id: _knowledge_object(
            ko_id,
            title=ko_id,
            workspace_id="ws-1" if ko_id == "ko-ws" else "",
        )

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        plan = RoutingPlan(
            layers=["workspace", "curriculum"],
            primary_source="kml",
            strategy="vector_only",
            depth=2,
        )
        results = await gateway.search("cells", "ws-1", limit=5, plan=plan)

        # Workspace ownership is pushed into the vector query (EXISTS against
        # the Knowledge Object table) so other tenants cannot fill the window,
        # and the workspace layer excludes personal/memory objects. The
        # curriculum fallback uses a distinct layer filter (curriculum or
        # globally owned legacy chunks) and keeps global curriculum content.
        assert calls == [_workspace_where(), _curriculum_where()]
        assert [r.ko_id for r in results] == ["ko-ws", "ko-cur"]

    async def test_plan_stops_when_threshold_met(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway
        from src.core.retrieval.models import RoutingPlan

        monkeypatch.setattr("src.config.settings.enable_reranker", False)
        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(return_value=_vector_payload("workspace cells", "ko-ws", 0.1))
        mock_registry = AsyncMock()
        mock_registry.get.return_value = _knowledge_object("ko-ws")

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        plan = RoutingPlan(
            layers=["workspace", "curriculum"],
            primary_source="kml",
            strategy="vector_only",
            depth=2,
            threshold=0.8,
        )
        results = await gateway.search("cells", "ws-1", limit=5, plan=plan)

        assert len(results) == 1
        mock_vs.query.assert_awaited_once()

    async def test_plan_depth_limits_layers(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway
        from src.core.retrieval.models import RoutingPlan

        monkeypatch.setattr("src.config.settings.enable_reranker", False)
        calls: list[dict | None] = []

        async def query(embedding, n_results=5, where=None, query_model=None):
            calls.append(where)
            return _vector_payload()

        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(side_effect=query)
        mock_registry = AsyncMock()
        mock_registry.get.return_value = _knowledge_object("ko-1")

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        plan = RoutingPlan(
            layers=["workspace", "personal", "curriculum"],
            primary_source="kml",
            strategy="vector_only",
            depth=2,
        )
        await gateway.search("cells", "ws-1", limit=5, plan=plan, user_id="user-1")

        # depth=2 consults the first two layers only; both are ownership
        # scoped, and the personal layer also filters on layer metadata.
        assert calls == [
            _workspace_where(),
            {
                "$and": [
                    {"layer": {"$eq": "personal"}},
                    {"workspace_id": {"$eq": "ws-1"}},
                ]
            },
        ]

    async def test_plan_dedupes_across_layers_keeping_priority(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway
        from src.core.retrieval.models import RoutingPlan

        monkeypatch.setattr("src.config.settings.enable_reranker", False)
        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(return_value=_vector_payload("same cells", "ko-1", 0.2))
        mock_registry = AsyncMock()
        mock_registry.get.return_value = _knowledge_object("ko-1")

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        plan = RoutingPlan(
            layers=["personal", "memory"],
            primary_source="kml",
            strategy="vector_only",
            depth=2,
        )
        results = await gateway.search(
            "cells", "ws-1", limit=5, plan=plan, user_id="user-1"
        )

        # The same object surface from two layers is kept once, in the
        # higher-priority layer's position.
        assert [r.ko_id for r in results] == ["ko-1"]
        assert mock_vs.query.await_count == 2

    async def test_workspace_layer_skipped_without_workspace_id(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway
        from src.core.retrieval.models import RoutingPlan

        monkeypatch.setattr("src.config.settings.enable_reranker", False)
        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(return_value=_vector_payload())
        mock_registry = AsyncMock()
        mock_registry.get.return_value = _knowledge_object("ko-1")

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        plan = RoutingPlan(
            layers=["workspace", "curriculum"],
            primary_source="kml",
            strategy="vector_only",
            depth=2,
        )
        await gateway.search("cells", None, limit=5, plan=plan)

        # The workspace layer cannot be scoped without a workspace id, so it
        # is skipped rather than returning every workspace's chunks. The
        # curriculum fallback still runs with its own layer filter.
        mock_vs.query.assert_awaited_once()
        _, kwargs = mock_vs.query.call_args
        assert kwargs["where"] == _curriculum_where()

    async def test_non_global_layer_skipped_without_workspace_id(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway
        from src.core.retrieval.models import RoutingPlan

        monkeypatch.setattr("src.config.settings.enable_reranker", False)
        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(return_value=_vector_payload())
        mock_registry = AsyncMock()
        mock_registry.get.return_value = _knowledge_object("ko-1", workspace_id="ws-2")

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        plan = RoutingPlan(
            layers=["personal", "memory", "organization"],
            primary_source="kml",
            strategy="vector_only",
            depth=3,
        )
        results = await gateway.search("cells", None, limit=5, plan=plan)

        # Without a workspace/user scope these layers would match every
        # tenant's objects, so they are skipped entirely.
        assert results == []
        mock_vs.query.assert_not_awaited()

    async def test_workspace_layer_query_is_workspace_scoped(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway
        from src.core.retrieval.models import RoutingPlan

        monkeypatch.setattr("src.config.settings.enable_reranker", False)
        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(return_value=_vector_payload())
        mock_registry = AsyncMock()
        mock_registry.get.return_value = _knowledge_object("ko-1", workspace_id="ws-1")

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        plan = RoutingPlan(layers=["workspace"], primary_source="kml", depth=1)
        await gateway.search("cells", "ws-1", limit=5, plan=plan)

        _, kwargs = mock_vs.query.call_args
        assert kwargs["where"] == _workspace_where()

    @pytest.mark.parametrize("layer", ["platform", "external"])
    async def test_global_layer_filter_ignores_workspace_ownership(self, monkeypatch, layer):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway
        from src.core.retrieval.models import RoutingPlan

        monkeypatch.setattr("src.config.settings.enable_reranker", False)
        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(return_value=_vector_payload("platform doc", "ko-global", 0.1))
        mock_registry = AsyncMock()
        mock_registry.get.return_value = _knowledge_object("ko-global", workspace_id="")

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        plan = RoutingPlan(layers=[layer], primary_source="kml", depth=1)
        results = await gateway.search("cells", "ws-1", limit=5, plan=plan)

        # Global layers never push workspace ownership into the query: the
        # post-hydration global scope would discard those results anyway.
        _, kwargs = mock_vs.query.call_args
        assert kwargs["where"] == {"layer": {"$eq": layer}}
        assert [r.ko_id for r in results] == ["ko-global"]

    async def test_plan_merges_layers_by_relevance_not_layer_order(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway
        from src.core.retrieval.models import RoutingPlan

        monkeypatch.setattr("src.config.settings.enable_reranker", False)

        async def query(embedding, n_results=5, where=None, query_model=None):
            if where == _workspace_where():
                # Two weak workspace matches fill the limit.
                return {
                    "documents": ["weak one", "weak two"],
                    "metadatas": [
                        {"knowledge_object_id": "ko-ws-1", "chunk_index": 0},
                        {"knowledge_object_id": "ko-ws-2", "chunk_index": 0},
                    ],
                    "distances": [0.9, 0.9],
                    "ids": ["ko-ws-1:chunk:0", "ko-ws-2:chunk:0"],
                }
            return _vector_payload("strong curriculum", "ko-cur", 0.0)

        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(side_effect=query)
        mock_registry = AsyncMock()
        mock_registry.get.side_effect = lambda ko_id: _knowledge_object(
            ko_id, workspace_id="ws-1" if ko_id.startswith("ko-ws") else ""
        )

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        plan = RoutingPlan(
            layers=["workspace", "curriculum"],
            primary_source="kml",
            strategy="vector_only",
            depth=2,
        )
        results = await gateway.search("cells", "ws-1", limit=2, plan=plan)

        # The workspace layer filled the limit with weak matches, but the
        # stronger curriculum fallback must survive the final truncation.
        assert [r.ko_id for r in results] == ["ko-cur", "ko-ws-1"]

    async def test_missing_workspace_warning_omits_query_text(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway
        from src.core.retrieval.models import RoutingPlan

        monkeypatch.setattr("src.config.settings.enable_reranker", False)
        mock_logger = MagicMock()
        monkeypatch.setattr("src.core.retrieval.gateway.logger", mock_logger)
        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(return_value=_vector_payload())
        mock_registry = AsyncMock()

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        query = "student question about cells"
        plan = RoutingPlan(layers=["personal"], primary_source="kml", depth=1)
        await gateway.search(query, None, limit=5, plan=plan)

        _, kwargs = mock_logger.warning.call_args
        assert kwargs == {"layer": "personal", "query_length": len(query)}
        assert query not in str(kwargs)

    async def test_hybrid_strategy_favors_lexical_match(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway
        from src.core.retrieval.models import RoutingPlan

        monkeypatch.setattr("src.config.settings.enable_reranker", False)
        raw = {
            "documents": ["physics motion", "cell biology"],
            "metadatas": [
                {"knowledge_object_id": "ko-phys", "chunk_index": 0},
                {"knowledge_object_id": "ko-bio", "chunk_index": 0},
            ],
            "distances": [0.2, 0.2],
            "ids": ["ko-phys:chunk:0", "ko-bio:chunk:0"],
        }
        titles = {"ko-phys": "Physics", "ko-bio": "Cell Biology"}
        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(return_value=raw)
        mock_registry = AsyncMock()
        mock_registry.get.side_effect = lambda ko_id: _knowledge_object(
            ko_id, title=titles[ko_id], workspace_id=""
        )

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        plan = RoutingPlan(
            layers=["curriculum"],
            primary_source="kml",
            strategy="hybrid",
            depth=1,
        )
        results = await gateway.search("cell biology", "ws-1", limit=5, plan=plan)

        assert [r.ko_id for r in results] == ["ko-bio", "ko-phys"]

    async def test_hybrid_fusion_does_not_lower_perfect_dense_match(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway
        from src.core.retrieval.models import RoutingPlan

        monkeypatch.setattr("src.config.settings.enable_reranker", False)
        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        # Perfect dense match with zero lexical overlap (paraphrase/synonym).
        mock_vs.query = AsyncMock(return_value=_vector_payload("quantum fields", "ko-1", 0.0))
        mock_registry = AsyncMock()
        mock_registry.get.return_value = _knowledge_object("ko-1", workspace_id="ws-1")

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        plan = RoutingPlan(
            layers=["workspace", "curriculum"],
            primary_source="kml",
            strategy="hybrid",
            depth=2,
            threshold=0.75,
        )
        results = await gateway.search("cells", "ws-1", limit=5, plan=plan)

        assert results[0].score == pytest.approx(1.0)
        # The sufficiency threshold is still met, so the fallback is skipped.
        mock_vs.query.assert_awaited_once()

    async def test_duplicate_layers_query_once(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway
        from src.core.retrieval.models import RoutingPlan

        monkeypatch.setattr("src.config.settings.enable_reranker", False)
        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(return_value=_vector_payload())
        mock_registry = AsyncMock()
        mock_registry.get.return_value = _knowledge_object("ko-1", workspace_id="")

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        plan = RoutingPlan(
            layers=["curriculum", " Curriculum ", "curriculum"] * 50,
            primary_source="kml",
            depth=0,
        )
        await gateway.search("cells", "ws-1", limit=5, plan=plan)

        # Normalized duplicates collapse to a single layer/query.
        mock_vs.query.assert_awaited_once()

    def test_normalize_layers_preserves_order_and_caps(self):
        from src.core.retrieval.gateway import RetrievalGateway

        layers = [
            "Workspace",
            "curriculum",
            "workspace",
            "",
            " platform ",
            "external",
            "organization",
            "personal",
            "memory",
        ]
        assert RetrievalGateway._normalize_layers(layers) == [
            "workspace",
            "curriculum",
            "platform",
            "external",
            "organization",
            "personal",
            "memory",
        ]

    async def test_unknown_strategy_falls_back_to_vector_only(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway
        from src.core.retrieval.models import RoutingPlan

        monkeypatch.setattr("src.config.settings.enable_reranker", False)
        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(return_value=_vector_payload())
        mock_registry = AsyncMock()
        mock_registry.get.return_value = _knowledge_object("ko-1", workspace_id="")

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        plan = RoutingPlan(
            layers=["curriculum"],
            primary_source="kml",
            strategy="does_not_exist",
            depth=1,
        )
        results = await gateway.search("cells", "ws-1", limit=5, plan=plan)

        assert len(results) == 1
        _, kwargs = mock_vs.query.call_args
        assert kwargs["n_results"] == 15

    async def test_curriculum_fallback_excludes_workspace_owned_objects(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway
        from src.core.retrieval.models import RoutingPlan

        monkeypatch.setattr("src.config.settings.enable_reranker", False)
        raw = {
            "documents": ["workspace notes", "global curriculum"],
            "metadatas": [
                {"knowledge_object_id": "ko-ws", "chunk_index": 0},
                {"knowledge_object_id": "ko-global", "chunk_index": 0},
            ],
            "distances": [0.1, 0.2],
            "ids": ["ko-ws:chunk:0", "ko-global:chunk:0"],
        }
        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(return_value=raw)
        mock_registry = AsyncMock()
        mock_registry.get.side_effect = lambda ko_id: _knowledge_object(
            ko_id, workspace_id="ws-1" if ko_id == "ko-ws" else ""
        )

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        plan = RoutingPlan(
            layers=["curriculum"],
            primary_source="kml",
            strategy="vector_only",
            depth=1,
        )
        results = await gateway.search("cells", "ws-1", limit=5, plan=plan)

        # Curriculum content is global; workspace-owned chunks must not leak
        # into the fallback even when they come back from the shared store.
        assert [r.ko_id for r in results] == ["ko-global"]

    async def test_plan_embeds_query_once_for_all_layers(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway
        from src.core.retrieval.models import RoutingPlan

        monkeypatch.setattr("src.config.settings.enable_reranker", False)
        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(return_value=_vector_payload())
        mock_registry = AsyncMock()
        mock_registry.get.return_value = _knowledge_object("ko-1")

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        plan = RoutingPlan(
            layers=["workspace", "personal", "curriculum"],
            primary_source="kml",
            strategy="vector_only",
            depth=3,
        )
        await gateway.search("cells", "ws-1", limit=5, plan=plan, user_id="user-1")

        mock_embedder.embed_text.assert_awaited_once()
        assert mock_vs.query.await_count == 3

    async def test_unknown_layer_is_skipped(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway
        from src.core.retrieval.models import RoutingPlan

        monkeypatch.setattr("src.config.settings.enable_reranker", False)
        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(return_value=_vector_payload())
        mock_registry = AsyncMock()
        mock_registry.get.return_value = _knowledge_object("ko-1", workspace_id="")

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        plan = RoutingPlan(
            layers=["not_a_layer", "curriculum"],
            primary_source="kml",
            strategy="vector_only",
            depth=2,
        )
        await gateway.search("cells", "ws-1", limit=5, plan=plan)

        mock_vs.query.assert_awaited_once()
        _, kwargs = mock_vs.query.call_args
        assert kwargs["where"] == _curriculum_where()


class TestRetrievalGatewayScoping:
    async def test_legacy_curriculum_chunk_is_hydrated_without_registry(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway
        from src.core.retrieval.models import RoutingPlan

        monkeypatch.setattr("src.config.settings.enable_reranker", False)
        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(
            return_value={
                "documents": ["legacy curriculum text"],
                "metadatas": [{"chunk_index": 0, "layer": "", "title": "Legacy Cells"}],
                "distances": [0.2],
                "ids": ["legacy:chunk:0"],
            }
        )
        mock_registry = AsyncMock()
        mock_registry.get.side_effect = AssertionError("legacy chunks must not be hydrated")

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        plan = RoutingPlan(layers=["curriculum"], primary_source="kml", depth=1)
        results = await gateway.search("cells", "ws-1", limit=5, plan=plan)

        # Legacy curriculum chunks have no Knowledge Object; they are global
        # curriculum content and must still be returned by the fallback.
        assert [r.ko_id for r in results] == ["legacy:chunk:0"]
        assert results[0].title == "Legacy Cells"
        assert results[0].workspace_id is None
        assert results[0].matches[0].text == "legacy curriculum text"
        mock_vs.query.assert_awaited_once()
        mock_registry.get.assert_not_awaited()

    async def test_legacy_chunk_is_not_returned_for_workspace_layer(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway
        from src.core.retrieval.models import RoutingPlan

        monkeypatch.setattr("src.config.settings.enable_reranker", False)
        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(
            return_value={
                "documents": ["legacy curriculum text"],
                "metadatas": [{"chunk_index": 0, "layer": ""}],
                "distances": [0.2],
                "ids": ["legacy:chunk:0"],
            }
        )
        mock_registry = AsyncMock()

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        plan = RoutingPlan(layers=["workspace"], primary_source="kml", depth=1)
        results = await gateway.search("cells", "ws-1", limit=5, plan=plan)

        # Legacy chunks are global; a workspace-scoped query must not surface
        # them even if the chunk metadata has an empty layer.
        assert results == []

    async def test_personal_layer_requires_user_scope(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway
        from src.core.retrieval.models import RoutingPlan

        monkeypatch.setattr("src.config.settings.enable_reranker", False)
        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(return_value=_vector_payload())
        mock_registry = AsyncMock()

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        plan = RoutingPlan(layers=["personal"], primary_source="kml", depth=1)
        results = await gateway.search("cells", "ws-1", limit=5, plan=plan)

        assert results == []
        mock_vs.query.assert_not_awaited()

    async def test_personal_layer_scopes_by_owner(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway
        from src.core.retrieval.models import RoutingPlan

        monkeypatch.setattr("src.config.settings.enable_reranker", False)
        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(return_value=_vector_payload())
        mock_registry = AsyncMock()
        mock_registry.get.return_value = _knowledge_object(
            "ko-1",
            workspace_id="ws-1",
            metadata={"layer": "personal"},
            owner_id="user-2",
        )

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        plan = RoutingPlan(layers=["personal"], primary_source="kml", depth=1)
        results = await gateway.search("cells", "ws-1", limit=5, plan=plan, user_id="user-1")

        # A workspace member must not read another user's personal objects.
        assert results == []

    async def test_personal_layer_returns_owned_objects(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway
        from src.core.retrieval.models import RoutingPlan

        monkeypatch.setattr("src.config.settings.enable_reranker", False)
        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        mock_vs.query = AsyncMock(return_value=_vector_payload())
        mock_registry = AsyncMock()
        mock_registry.get.return_value = _knowledge_object(
            "ko-1",
            workspace_id="ws-1",
            metadata={"layer": "personal"},
            owner_id="user-1",
        )

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        plan = RoutingPlan(layers=["personal"], primary_source="kml", depth=1)
        results = await gateway.search("cells", "ws-1", limit=5, plan=plan, user_id="user-1")

        assert [r.ko_id for r in results] == ["ko-1"]

    async def test_workspace_layer_rejects_object_reclassified_after_ingestion(
        self, monkeypatch
    ):
        from unittest.mock import AsyncMock, MagicMock

        from src.core.retrieval.gateway import RetrievalGateway
        from src.core.retrieval.models import RoutingPlan

        monkeypatch.setattr("src.config.settings.enable_reranker", False)
        mock_embedder = AsyncMock()
        mock_embedder.embed_text.return_value = [0.1] * 384
        mock_vs = MagicMock()
        # The chunk still carries the stale "workspace" layer metadata.
        mock_vs.query = AsyncMock(
            return_value={
                "documents": ["private note"],
                "metadatas": [
                    {"knowledge_object_id": "ko-1", "chunk_index": 0, "layer": "workspace"}
                ],
                "distances": [0.1],
                "ids": ["ko-1:chunk:0"],
            }
        )
        mock_registry = AsyncMock()
        mock_registry.get.return_value = _knowledge_object(
            "ko-1",
            workspace_id="ws-1",
            metadata={"layer": "personal"},
            owner_id="user-1",
        )

        gateway = RetrievalGateway(
            embedder=mock_embedder,
            vector_store=mock_vs,
            registry=mock_registry,
        )
        plan = RoutingPlan(layers=["workspace"], primary_source="kml", depth=1)
        results = await gateway.search("cells", "ws-1", limit=5, plan=plan, user_id="user-1")

        # update_metadata changed the object to personal without reindexing;
        # the workspace query must honor the current layer, not the chunk tag.
        assert results == []


class TestPGVectorStoreWhereTranslation:
    async def test_layer_filter_becomes_metadata_predicate(self, monkeypatch):
        from src.rag import pgvector_store

        executed: list[tuple[str, dict]] = []

        class FakeResult:
            def fetchall(self):
                return []

        class FakeSession:
            async def execute(self, statement, params=None):
                executed.append((str(statement), params))
                return FakeResult()

        class FakeSessionContext:
            def __init__(self, session):
                self._session = session

            async def __aenter__(self):
                return self._session

            async def __aexit__(self, *exc_info):
                return False

        class FakeFactory:
            def __init__(self, session):
                self._session = session

            def __call__(self):
                return FakeSessionContext(self._session)

        session = FakeSession()
        monkeypatch.setattr(pgvector_store, "async_session_factory", lambda: FakeFactory(session))
        store = pgvector_store.PGVectorStore(collection_name="test")

        await store.query(
            [0.1, 0.2],
            n_results=5,
            where={"layer": {"$eq": "workspace"}},
        )

        sql, params = executed[-1]
        assert "metadata->>'layer'" in sql
        assert params["layer"] == "workspace"

    async def test_workspace_filter_becomes_ownership_subquery(self, monkeypatch):
        from src.rag import pgvector_store

        executed: list[tuple[str, dict]] = []

        class FakeResult:
            def fetchall(self):
                return []

        class FakeSession:
            async def execute(self, statement, params=None):
                executed.append((str(statement), params))
                return FakeResult()

        class FakeSessionContext:
            async def __aenter__(self):
                return FakeSession()

            async def __aexit__(self, *exc_info):
                return False

        monkeypatch.setattr(
            pgvector_store,
            "async_session_factory",
            lambda: lambda: FakeSessionContext(),
        )
        store = pgvector_store.PGVectorStore(collection_name="test")

        await store.query(
            [0.1, 0.2],
            n_results=5,
            where={"workspace_id": {"$eq": "11111111-1111-1111-1111-111111111111"}},
        )

        sql, params = executed[-1]
        assert "knowledge_objects" in sql
        assert "ko_scope.workspace_id = CAST(:workspace_id AS uuid)" in sql
        assert params["workspace_id"] == "11111111-1111-1111-1111-111111111111"

    async def test_invalid_workspace_filter_matches_nothing(self, monkeypatch):
        from src.rag import pgvector_store

        executed: list[tuple[str, dict]] = []

        class FakeResult:
            def fetchall(self):
                return []

        class FakeSession:
            async def execute(self, statement, params=None):
                executed.append((str(statement), params))
                return FakeResult()

        class FakeSessionContext:
            async def __aenter__(self):
                return FakeSession()

            async def __aexit__(self, *exc_info):
                return False

        monkeypatch.setattr(
            pgvector_store,
            "async_session_factory",
            lambda: lambda: FakeSessionContext(),
        )
        store = pgvector_store.PGVectorStore(collection_name="test")

        await store.query(
            [0.1, 0.2],
            n_results=5,
            where={"workspace_id": {"$eq": "ws-1"}},
        )

        sql, params = executed[-1]
        assert "FALSE" in sql
        assert "CAST(:workspace_id AS uuid)" not in sql
        assert "workspace_id" not in params

    async def test_curriculum_legacy_filter_excludes_owned_objects(self, monkeypatch):
        from src.rag import pgvector_store

        executed: list[tuple[str, dict]] = []

        class FakeResult:
            def fetchall(self):
                return []

        class FakeSession:
            async def execute(self, statement, params=None):
                executed.append((str(statement), params))
                return FakeResult()

        class FakeSessionContext:
            async def __aenter__(self):
                return FakeSession()

            async def __aexit__(self, *exc_info):
                return False

        monkeypatch.setattr(
            pgvector_store,
            "async_session_factory",
            lambda: lambda: FakeSessionContext(),
        )
        store = pgvector_store.PGVectorStore(collection_name="test")

        await store.query([0.1, 0.2], n_results=5, where=_curriculum_where())

        sql, params = executed[-1]
        # Legacy empty-layer chunks are only eligible when no workspace owns
        # them, so workspace chunks cannot crowd the curriculum window.
        assert "NOT EXISTS (SELECT 1 FROM knowledge_objects AS ko_scope" in sql
        assert "ko_scope.workspace_id IS NOT NULL" in sql
        assert "curriculum" in params.values()

    async def test_and_filter_translates_every_condition(self, monkeypatch):
        from src.rag import pgvector_store

        executed: list[tuple[str, dict]] = []

        class FakeResult:
            def fetchall(self):
                return []

        class FakeSession:
            async def execute(self, statement, params=None):
                executed.append((str(statement), params))
                return FakeResult()

        class FakeSessionContext:
            async def __aenter__(self):
                return FakeSession()

            async def __aexit__(self, *exc_info):
                return False

        monkeypatch.setattr(
            pgvector_store,
            "async_session_factory",
            lambda: lambda: FakeSessionContext(),
        )
        store = pgvector_store.PGVectorStore(collection_name="test")

        await store.query(
            [0.1, 0.2],
            n_results=5,
            where={
                "$and": [
                    {"layer": {"$eq": "workspace"}},
                    {"grade_level": {"$eq": 9}},
                ]
            },
        )

        sql, params = executed[-1]
        assert "metadata->>'layer'" in sql
        assert "metadata->>'grade_level'" in sql
        assert params["layer"] == "workspace"
        assert params["grade_level"] == "9"

    async def test_or_filter_translates_to_sql_or(self, monkeypatch):
        from src.rag import pgvector_store

        executed: list[tuple[str, dict]] = []

        class FakeResult:
            def fetchall(self):
                return []

        class FakeSession:
            async def execute(self, statement, params=None):
                executed.append((str(statement), params))
                return FakeResult()

        class FakeSessionContext:
            async def __aenter__(self):
                return FakeSession()

            async def __aexit__(self, *exc_info):
                return False

        monkeypatch.setattr(
            pgvector_store,
            "async_session_factory",
            lambda: lambda: FakeSessionContext(),
        )
        store = pgvector_store.PGVectorStore(collection_name="test")

        await store.query(
            [0.1, 0.2],
            n_results=5,
            where={
                "$or": [
                    {"layer": {"$eq": "curriculum"}},
                    {"layer": {"$eq": ""}},
                ]
            },
        )

        sql, params = executed[-1]
        assert " OR " in sql
        assert sql.count("metadata->>'layer'") == 2
        assert "curriculum" in params.values()
        assert "" in params.values()

    async def test_add_documents_persists_layer_metadata(self, monkeypatch):
        from src.rag import pgvector_store

        added = []

        class FakeSession:
            def add(self, obj):
                added.append(obj)

            async def execute(self, statement, params=None):
                class _Result:
                    def fetchall(self):
                        return []

                return _Result()

            async def commit(self):
                pass

        class FakeSessionContext:
            async def __aenter__(self):
                return FakeSession()

            async def __aexit__(self, *exc_info):
                return False

        monkeypatch.setattr(
            pgvector_store,
            "async_session_factory",
            lambda: lambda: FakeSessionContext(),
        )
        store = pgvector_store.PGVectorStore(collection_name="test")

        await store.add_documents(
            texts=["workspace note", "legacy note"],
            embeddings=[[0.1, 0.2], [0.3, 0.4]],
            metadatas=[
                {"knowledge_object_id": "", "chunk_index": 0, "layer": "workspace"},
                {"knowledge_object_id": "", "chunk_index": 1},
            ],
            ids=["1", "2"],
        )

        # "layer" survives the metadata whitelist so layer filters can match;
        # legacy chunks without it are stored as "".
        assert [entry.embedding_metadata["layer"] for entry in added] == ["workspace", ""]


class TestCitationFormatter:
    def test_format_badge_high(self):
        from src.core.retrieval.citation import CitationFormatter

        f = CitationFormatter()
        assert f.format_badge(0.95) == "high"
        assert f.format_badge(0.90) == "high"

    def test_format_badge_medium(self):
        from src.core.retrieval.citation import CitationFormatter

        f = CitationFormatter()
        assert f.format_badge(0.8) == "medium"
        assert f.format_badge(0.7) == "medium"

    def test_format_badge_low(self):
        from src.core.retrieval.citation import CitationFormatter

        f = CitationFormatter()
        assert f.format_badge(0.6) == "low"
        assert f.format_badge(0.0) == "low"

    def test_format_inline(self):
        from src.core.retrieval.citation import CitationFormatter
        from src.core.retrieval.models import EvidenceSource, SourceCitation

        f = CitationFormatter()
        cit = SourceCitation(
            ko_id="1",
            title="Cell Biology",
            chunk_excerpt="Cells are...",
            confidence_badge="high",
        )
        source = EvidenceSource(
            ko_id="1",
            title="Cell Biology",
            content="Cells are...",
            chunk_index=0,
            confidence=0.95,
            citation=cit,
        )
        result = f.format_inline(source)
        assert "Cell Biology" in result
        assert "[high confidence]" in result

    def test_format_footnote(self):
        from src.core.retrieval.citation import CitationFormatter
        from src.core.retrieval.models import EvidenceSource, SourceCitation

        f = CitationFormatter()
        cit = SourceCitation(
            ko_id="1",
            title="Cell Biology",
            chunk_excerpt="Cells are...",
            confidence_badge="high",
        )
        source = EvidenceSource(
            ko_id="1",
            title="Cell Biology",
            content="Cells are...",
            chunk_index=0,
            confidence=0.95,
            citation=cit,
        )
        result = f.format_footnote(source, 1)
        assert "[1]" in result
        assert "Cell Biology" in result

    def test_build_citation(self):
        from src.core.retrieval.citation import CitationFormatter

        f = CitationFormatter()
        cit = f.build_citation(
            ko_id="1",
            title="Cell Biology",
            content="Cells are the basic unit of life.",
            confidence=0.95,
        )
        assert cit.ko_id == "1"
        assert cit.confidence_badge == "high"
        assert "Cells are" in cit.chunk_excerpt


class TestEvidencePackageBuilder:
    def test_build_from_results(self):
        from src.core.retrieval.citation import CitationFormatter
        from src.core.retrieval.evidence_package import EvidencePackageBuilder
        from src.core.retrieval.models import RetrievalResult, TextMatch

        builder = EvidencePackageBuilder(CitationFormatter())
        results = [
            RetrievalResult(
                ko_id="1",
                title="Cell Biology",
                content_type="pdf",
                score=0.95,
                matches=[TextMatch(text="Cells are the basic unit", chunk_index=0, score=0.95)],
            ),
        ]
        pkg = builder.build("what is a cell", results)
        assert pkg.query == "what is a cell"
        assert len(pkg.sources) == 1
        assert pkg.sources[0].title == "Cell Biology"
        assert pkg.sources[0].confidence == 0.95
        assert pkg.sources[0].citation.confidence_badge == "high"

    def test_build_empty_results(self):
        from src.core.retrieval.citation import CitationFormatter
        from src.core.retrieval.evidence_package import EvidencePackageBuilder

        builder = EvidencePackageBuilder(CitationFormatter())
        pkg = builder.build("nothing", [])
        assert pkg.total_results == 0
        assert pkg.sources == []


class TestRetrievalAPI:
    USER_ID = UUID("00000000-0000-0000-0000-0000000000aa")

    def _user(self):
        from src.database.models import User, UserRole

        return User(id=self.USER_ID, role=UserRole.teacher, is_active=True)

    def _build_app(self):
        from fastapi import FastAPI
        from fastapi.responses import JSONResponse

        import src.api.retrieval as retrieval_module
        from src.core.errors import AppError

        app = FastAPI()
        app.include_router(retrieval_module.router)

        @app.exception_handler(AppError)
        async def _app_error_handler(request, exc: AppError):
            return JSONResponse(status_code=exc.status, content=exc.to_dict())

        return app, retrieval_module

    def _override(self, app, user=None):
        from src.api.auth import get_current_user
        from src.database.session import get_session

        if user is not None:
            app.dependency_overrides[get_current_user] = lambda: user
        app.dependency_overrides[get_session] = lambda: None

    def _mock_gateway_and_builder(self):
        from unittest.mock import AsyncMock, MagicMock

        mock_gateway = AsyncMock()
        mock_gateway.search.return_value = []
        mock_builder = MagicMock()
        mock_builder.build.return_value = {
            "query": "biology",
            "sources": [],
            "total_results": 0,
            "degraded": False,
        }
        return mock_gateway, mock_builder

    async def test_search_returns_evidence_package(self):
        from unittest.mock import patch

        from httpx import ASGITransport, AsyncClient

        app, retrieval_module = self._build_app()
        self._override(app, self._user())
        mock_gateway, mock_builder = self._mock_gateway_and_builder()

        with (
            patch.object(retrieval_module, "_get_gateway", return_value=mock_gateway),
            patch.object(retrieval_module, "_get_builder", return_value=mock_builder),
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                resp = await client.get("/api/v1/retrieval/search", params={"q": "biology"})
                assert resp.status_code == 200
                data = resp.json()
                assert data["query"] == "biology"

    async def test_search_requires_authentication(self):
        from httpx import ASGITransport, AsyncClient

        app, _ = self._build_app()
        self._override(app)  # no current-user override: no bearer token

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/api/v1/retrieval/search", params={"q": "biology"})
            assert resp.status_code == 401

    async def test_search_requires_query(self):
        from httpx import ASGITransport, AsyncClient

        app, _ = self._build_app()
        self._override(app, self._user())

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/api/v1/retrieval/search")
            assert resp.status_code == 422

    async def test_search_forwards_plan_and_user_to_gateway(self):
        from unittest.mock import patch

        from httpx import ASGITransport, AsyncClient

        app, retrieval_module = self._build_app()
        self._override(app, self._user())
        mock_gateway, mock_builder = self._mock_gateway_and_builder()

        with (
            patch.object(retrieval_module, "_get_gateway", return_value=mock_gateway),
            patch.object(retrieval_module, "_get_builder", return_value=mock_builder),
            patch.object(
                retrieval_module,
                "resolve_workspace_access",
                return_value="11111111-1111-1111-1111-111111111111",
            ),
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                resp = await client.get(
                    "/api/v1/retrieval/search",
                    params=[
                        ("q", "biology"),
                        ("workspace_id", "11111111-1111-1111-1111-111111111111"),
                        ("layer", "workspace"),
                        ("layer", "curriculum"),
                        ("strategy", "hybrid"),
                        ("depth", "2"),
                        ("threshold", "0.5"),
                    ],
                )
                assert resp.status_code == 200

        kwargs = mock_gateway.search.await_args.kwargs
        plan = kwargs["plan"]
        assert plan.layers == ["workspace", "curriculum"]
        assert plan.strategy == "hybrid"
        assert plan.depth == 2
        assert plan.threshold == pytest.approx(0.5)
        assert kwargs["workspace_id"] == "11111111-1111-1111-1111-111111111111"
        assert kwargs["user_id"] == str(self.USER_ID)

    async def test_search_rejects_non_member_workspace(self):
        from unittest.mock import patch

        from fastapi import HTTPException
        from httpx import ASGITransport, AsyncClient

        app, retrieval_module = self._build_app()
        self._override(app, self._user())

        with patch.object(
            retrieval_module,
            "resolve_workspace_access",
            side_effect=HTTPException(status_code=403, detail="Not a member of this workspace"),
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                resp = await client.get(
                    "/api/v1/retrieval/search",
                    params={
                        "q": "biology",
                        "workspace_id": "11111111-1111-1111-1111-111111111111",
                        "layer": "workspace",
                    },
                )
                assert resp.status_code == 403

    async def test_search_rejects_malformed_workspace_id(self):
        from httpx import ASGITransport, AsyncClient

        app, _ = self._build_app()
        self._override(app, self._user())

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get(
                "/api/v1/retrieval/search",
                params={"q": "biology", "workspace_id": "not-a-uuid", "layer": "workspace"},
            )
            assert resp.status_code == 422


class TestKnowledgeRouter:
    def test_route_with_workspace(self):
        from src.core.retrieval.router import KnowledgeRouter

        router = KnowledgeRouter()
        plan = router.route(query="biology", workspace_id="ws-1")
        assert plan.primary_source == "kml"
        assert plan.layers == ["workspace", "curriculum"]
        assert plan.strategy == "hybrid"
        assert plan.depth == 2
        assert plan.threshold == pytest.approx(0.75)

    def test_route_without_workspace(self):
        from src.core.retrieval.router import KnowledgeRouter

        router = KnowledgeRouter()
        plan = router.route(query="biology")
        assert plan.primary_source == "legacy"
        assert plan.layers == ["curriculum"]
        assert plan.strategy == "vector_only"
        assert plan.depth == 1

    def test_route_accepts_planner_override(self):
        from src.core.retrieval.models import RoutingPlan
        from src.core.retrieval.router import KnowledgeRouter

        router = KnowledgeRouter()
        override = RoutingPlan(
            layers=["personal", "workspace"],
            primary_source="kml",
            strategy="vector_only",
            depth=1,
            threshold=0.5,
        )
        plan = router.route(query="biology", workspace_id="ws-1", plan=override)
        assert plan is override

    async def test_route_and_search_forwards_plan_to_gateway(self):
        from unittest.mock import AsyncMock

        from src.core.retrieval.router import KnowledgeRouter

        mock_gateway = AsyncMock()
        mock_gateway.search.return_value = []
        router = KnowledgeRouter(gateway=mock_gateway)

        await router.route_and_search(query="biology", workspace_id="ws-1", limit=3)

        mock_gateway.search.assert_awaited_once()
        kwargs = mock_gateway.search.await_args.kwargs
        assert kwargs["limit"] == 3
        assert kwargs["plan"].layers == ["workspace", "curriculum"]
        assert kwargs["plan"].strategy == "hybrid"

    async def test_route_and_search_kml(self):
        from unittest.mock import AsyncMock

        from src.core.retrieval.models import RetrievalResult, TextMatch
        from src.core.retrieval.router import KnowledgeRouter

        mock_gateway = AsyncMock()
        mock_gateway.search.return_value = [
            RetrievalResult(
                ko_id="1",
                title="Cell Biology",
                content_type="pdf",
                score=0.95,
                matches=[TextMatch(text="cells", chunk_index=0, score=0.95)],
            ),
        ]
        router = KnowledgeRouter(gateway=mock_gateway)
        results = await router.route_and_search(query="biology", workspace_id="ws-1")
        assert len(results) == 1
        assert results[0].title == "Cell Biology"

    async def test_route_and_search_legacy(self):
        from src.core.retrieval.router import KnowledgeRouter

        router = KnowledgeRouter()
        results = await router.route_and_search(query="biology")
        assert results == []


class TestPlannerIntegration:
    async def test_get_evidence_returns_package(self):
        from unittest.mock import AsyncMock

        from src.core.retrieval.gateway import RetrievalGateway
        from src.core.retrieval.models import EvidencePackage, RetrievalResult, TextMatch
        from src.core.retrieval.planner_integration import PlannerIntegrationService

        mock_gateway = AsyncMock(spec=RetrievalGateway)
        mock_gateway.search.return_value = [
            RetrievalResult(
                ko_id="1",
                title="Cell Biology",
                content_type="pdf",
                score=0.95,
                matches=[TextMatch(text="cells", chunk_index=0, score=0.95)],
            ),
        ]
        service = PlannerIntegrationService(gateway=mock_gateway)
        pkg = await service.get_evidence(query="biology")
        assert isinstance(pkg, EvidencePackage)
        assert pkg.query == "biology"
        assert len(pkg.sources) == 1
        assert pkg.sources[0].title == "Cell Biology"

    async def test_get_evidence_no_gateway(self):
        from src.core.retrieval.planner_integration import PlannerIntegrationService

        service = PlannerIntegrationService(gateway=None)
        pkg = await service.get_evidence(query="biology")
        assert pkg.total_results == 0
        assert pkg.degraded is True

    async def test_get_evidence_empty_results(self):
        from unittest.mock import AsyncMock

        from src.core.retrieval.gateway import RetrievalGateway
        from src.core.retrieval.planner_integration import PlannerIntegrationService

        mock_gateway = AsyncMock(spec=RetrievalGateway)
        mock_gateway.search.return_value = []
        service = PlannerIntegrationService(gateway=mock_gateway)
        pkg = await service.get_evidence(query="biology")
        assert pkg.total_results == 0
        assert len(pkg.sources) == 0
