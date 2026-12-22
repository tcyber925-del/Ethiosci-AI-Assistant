from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

import structlog

from src.config import settings
from src.core.retrieval.jina_reranker import JinaReranker
from src.core.retrieval.models import RetrievalResult, RoutingPlan, TextMatch
from src.core.retrieval.ranking import TrustRanker

if TYPE_CHECKING:
    from src.core.knowledge_registry.service import KnowledgeRegistry
    from src.rag.embedder import Embedder
    from src.rag.vector_store import VectorStore

logger = structlog.get_logger()

_DEFAULT_LAYER = "curriculum"
_TOKEN_RE = re.compile(r"[a-z0-9]+")

# How many candidates to pull per layer for each strategy. The legacy
# "vector_only" multiplier is unchanged at 3.
_STRATEGY_CANDIDATE_MULTIPLIER = {"vector_only": 3, "hybrid": 6}
_SUPPORTED_STRATEGIES = frozenset(_STRATEGY_CANDIDATE_MULTIPLIER)


class RetrievalGateway:
    def __init__(
        self,
        embedder: Embedder,
        vector_store: VectorStore,
        registry: KnowledgeRegistry,
        ranker: TrustRanker | None = None,
        reranker: JinaReranker | None = None,
    ):
        self._embedder = embedder
        self._vector_store = vector_store
        self._registry = registry
        self._ranker = ranker or TrustRanker()
        self._reranker = reranker
        if self._reranker is None and settings.enable_reranker and settings.jina_api_key:
            self._reranker = JinaReranker()

    async def search(
        self,
        q: str,
        workspace_id: str | None,
        limit: int = 10,
        plan: RoutingPlan | None = None,
    ) -> list[RetrievalResult]:
        """Search the KML store, optionally following a caller-supplied plan.

        With no plan this keeps the legacy single-query behavior. With a plan,
        layers are queried in priority order and the walk stops as soon as a
        layer satisfies ``plan.threshold``.
        """
        if plan is None:
            return await self._search_layer(q, workspace_id, limit)
        return await self._search_plan(q, workspace_id, limit, plan)

    async def _search_plan(
        self,
        q: str,
        workspace_id: str | None,
        limit: int,
        plan: RoutingPlan,
    ) -> list[RetrievalResult]:
        layers = plan.layers or (["workspace"] if workspace_id else [_DEFAULT_LAYER])
        strategy = plan.strategy or "vector_only"
        if strategy not in _SUPPORTED_STRATEGIES:
            logger.warning("unsupported_retrieval_strategy", strategy=strategy)
            strategy = "vector_only"

        max_layers = len(layers) if plan.depth <= 0 else min(plan.depth, len(layers))
        collected: list[RetrievalResult] = []
        seen: set[str] = set()

        for layer in layers[:max_layers]:
            if layer == "workspace" and not workspace_id:
                logger.warning("workspace_layer_requires_workspace_id", query=q[:50])
                continue
            layer_results = await self._search_layer(
                q,
                workspace_id,
                limit,
                where=self._layer_filter(layer),
                strategy=strategy,
            )
            for result in layer_results:
                if result.ko_id in seen:
                    continue
                seen.add(result.ko_id)
                collected.append(result)

            best_score = max((r.score for r in layer_results), default=0.0)
            if plan.threshold > 0 and best_score >= plan.threshold:
                logger.info(
                    "retrieval_sufficiency_met",
                    layer=layer,
                    score=best_score,
                    threshold=plan.threshold,
                )
                break

        return collected[:limit]

    @staticmethod
    def _layer_filter(layer: str) -> dict | None:
        """Return the vector-store filter for a layer, if one is needed.

        The curriculum backend is the broad default store and still holds the
        legacy corpus, which predates the layer metadata field, so it is
        queried unscoped. Workspace ownership lives on the Knowledge Object in
        the registry (``KnowledgeObject.workspace_id``), not in chunk metadata,
        so the workspace layer is also queried unscoped and scoped after
        hydration by ``workspace_id``. Remaining layers use the ``layer``
        metadata field from the KMAS layer model.
        """
        if layer in (_DEFAULT_LAYER, "workspace"):
            return None
        return {"layer": {"$eq": layer}}

    async def _search_layer(
        self,
        q: str,
        workspace_id: str | None,
        limit: int,
        where: dict | None = None,
        strategy: str = "vector_only",
    ) -> list[RetrievalResult]:
        query_embedding = await self._embedder.embed_text(q)
        multiplier = _STRATEGY_CANDIDATE_MULTIPLIER.get(strategy, 3)
        n_results = limit * multiplier
        if where is None:
            raw = await self._vector_store.query(query_embedding, n_results=n_results)
        else:
            raw = await self._vector_store.query(
                query_embedding,
                n_results=n_results,
                where=where,
            )
        if not raw["documents"]:
            return []

        rerank_scores = None
        if self._reranker is not None:
            try:
                rerank_scores = await self._reranker.rerank(q, raw["documents"])
            except Exception:
                logger.warning("reranker_failed_falling_back", query=q[:50])

        seen: dict[str, dict] = {}
        for i in range(len(raw["documents"])):
            ko_id = raw["metadatas"][i].get("knowledge_object_id", "")
            if rerank_scores is not None and i < len(rerank_scores):
                rs = rerank_scores[i]
                if rs > 0:
                    score = min(1.0, max(0.01, rs))
                else:
                    score = 0.4 * max(0.01, 1.0 - raw["distances"][i])
            else:
                score = 1.0 - raw["distances"][i]
            if ko_id not in seen:
                seen[ko_id] = {"score": score, "chunks": [], "ko_id": ko_id}
            else:
                seen[ko_id]["score"] = max(seen[ko_id]["score"], score)
            seen[ko_id]["chunks"].append(
                TextMatch(
                    text=raw["documents"][i],
                    chunk_index=raw["metadatas"][i].get("chunk_index", 0),
                    score=score,
                )
            )

        results: list[RetrievalResult] = []
        for entry in seen.values():
            ko = await self._registry.get(entry["ko_id"])
            if ko is None:
                continue
            if workspace_id and ko.workspace_id != workspace_id:
                continue
            enrichment_raw = ko.metadata.get("enrichment") if ko.metadata else None
            enrichment = None
            if enrichment_raw:
                try:
                    enrichment = json.loads(enrichment_raw)
                except (json.JSONDecodeError, TypeError):
                    pass
            results.append(
                RetrievalResult(
                    ko_id=entry["ko_id"],
                    title=ko.title,
                    content_type=ko.content_type,
                    score=entry["score"],
                    matches=entry["chunks"][:3],
                    workspace_id=ko.workspace_id,
                    enrichment=enrichment,
                )
            )

        results = self._ranker.rerank(results, workspace_id=workspace_id)
        if strategy == "hybrid":
            results = self._fuse_lexical(q, results)
        return results[:limit]

    @staticmethod
    def _fuse_lexical(query: str, results: list[RetrievalResult]) -> list[RetrievalResult]:
        """Blend dense scores with query-term overlap for the hybrid strategy."""
        query_terms = set(_TOKEN_RE.findall(query.lower()))
        if not query_terms:
            return results
        fused: list[RetrievalResult] = []
        for result in results:
            text = " ".join([result.title, *(match.text for match in result.matches)])
            text_terms = set(_TOKEN_RE.findall(text.lower()))
            overlap = len(query_terms & text_terms) / len(query_terms)
            score = round(0.7 * result.score + 0.3 * overlap, 6)
            fused.append(result.model_copy(update={"score": score}))
        return sorted(fused, key=lambda r: r.score, reverse=True)
