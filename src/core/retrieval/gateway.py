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
_WORKSPACE_LAYER = "workspace"
_TOKEN_RE = re.compile(r"[a-z0-9]+")

# The seven KMAS layers (Platform, Curriculum, Organization, Workspace,
# Personal, Memory, External) are a logical concept, not separate backends.
# Layer names are validated against this set so a typo cannot silently query
# an empty metadata key.
_SUPPORTED_LAYERS = frozenset(
    {"platform", "curriculum", "organization", "workspace", "personal", "memory", "external"}
)
# Layers whose content is global (not owned by a workspace). Legacy chunks
# predate the layer metadata field, so they are treated as curriculum.
_GLOBAL_LAYERS = frozenset({"platform", "curriculum", "external"})

# How candidates are scoped after hydration from the registry. The registry
# maps a NULL workspace to "", so global curriculum objects are distinguishable
# from workspace/personal ones.
_SCOPE_WORKSPACE = "workspace"
_SCOPE_GLOBAL = "global"
_SCOPE_ANY = "any"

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
            scope = _SCOPE_WORKSPACE if workspace_id else _SCOPE_ANY
            return await self._search_layer(q, workspace_id, limit, scope=scope)
        return await self._search_plan(q, workspace_id, limit, plan)

    async def _search_plan(
        self,
        q: str,
        workspace_id: str | None,
        limit: int,
        plan: RoutingPlan,
    ) -> list[RetrievalResult]:
        layers = plan.layers or ([_WORKSPACE_LAYER] if workspace_id else [_DEFAULT_LAYER])
        strategy = plan.strategy or "vector_only"
        if strategy not in _SUPPORTED_STRATEGIES:
            logger.warning("unsupported_retrieval_strategy", strategy=strategy)
            strategy = "vector_only"

        max_layers = len(layers) if plan.depth <= 0 else min(plan.depth, len(layers))
        collected: dict[str, RetrievalResult] = {}
        order: list[str] = []
        # Embed once: every layer queries the same vector space with the same
        # query vector, only the filter and post-hydration scope differ.
        query_embedding = await self._embedder.embed_text(q)

        for layer in layers[:max_layers]:
            layer = layer.strip().lower()
            if layer not in _SUPPORTED_LAYERS:
                logger.warning("unsupported_retrieval_layer", layer=layer)
                continue
            # Only global layers may be queried without an owner scope. A
            # personal/memory/organization request without a workspace would
            # otherwise match every tenant's objects for that layer.
            if layer not in _GLOBAL_LAYERS and not workspace_id:
                logger.warning(
                    "layer_requires_workspace_id",
                    layer=layer,
                    query_length=len(q),
                )
                continue
            if layer in _GLOBAL_LAYERS:
                scope = _SCOPE_GLOBAL
            else:
                scope = _SCOPE_WORKSPACE
            layer_results = await self._search_layer(
                q,
                workspace_id,
                limit,
                where=self._layer_filter(layer, workspace_id),
                strategy=strategy,
                scope=scope,
                query_embedding=query_embedding,
            )
            for result in layer_results:
                existing = collected.get(result.ko_id)
                if existing is None:
                    collected[result.ko_id] = result
                    order.append(result.ko_id)
                elif result.score > existing.score:
                    # Same object surfaced by a lower-priority layer with a
                    # better score: keep the stronger match.
                    collected[result.ko_id] = result

            best_score = max((r.score for r in layer_results), default=0.0)
            if plan.threshold > 0 and best_score >= plan.threshold:
                logger.info(
                    "retrieval_sufficiency_met",
                    layer=layer,
                    score=best_score,
                    threshold=plan.threshold,
                )
                break

        # Rank the merged layers by relevance instead of truncating in layer
        # order: a weak first layer must not crowd out a stronger fallback.
        # The sort is stable, so equal scores keep layer priority.
        merged = [collected[ko_id] for ko_id in order]
        return sorted(merged, key=lambda r: r.score, reverse=True)[:limit]

    @staticmethod
    def _layer_filter(layer: str, workspace_id: str | None) -> dict | None:
        """Return the vector-store filter for a layer, if one is needed.

        Workspace ownership lives on the Knowledge Object in the registry
        (``KnowledgeObject.workspace_id``), not in chunk metadata, so the
        workspace layer pushes ownership into the query through the
        ``workspace_id`` pseudo-key understood by ``PGVectorStore`` (an
        ``EXISTS`` against ``knowledge_objects``). That keeps other tenants'
        chunks from filling the top-k window before hydration. The workspace
        layer also restricts ``layer`` metadata to ``workspace`` plus legacy
        empty-layer chunks, so personal/memory/organization objects owned by
        the same workspace cannot leak into workspace evidence. The curriculum
        layer is the broad fallback store: it matches chunks tagged as
        curriculum plus legacy chunks that predate the ``layer`` metadata
        field (empty/missing), and legacy matches are restricted to globally
        owned objects in SQL so workspace chunks cannot crowd the candidate
        window before the post-hydration scope check. Platform/external layers
        are global and match only on ``layer``. Remaining layers match the
        ``layer`` metadata field persisted by the ingestion pipeline (see
        ``PGVectorStore.add_documents``) and are also restricted to the
        caller's workspace.

        Non-curriculum layers depend on ``layer`` being present in Knowledge
        Object metadata. ``KnowledgeRegistry.register`` seeds it
        (``workspace`` for workspace-owned objects, ``curriculum`` for global
        ones); data registered before that seed needs a backfill.
        """
        if layer == _WORKSPACE_LAYER:
            if not workspace_id:
                return None
            return {
                "$and": [
                    {
                        "$or": [
                            {"layer": {"$eq": _WORKSPACE_LAYER}},
                            {"layer": {"$eq": ""}},
                        ]
                    },
                    {"workspace_id": {"$eq": workspace_id}},
                ]
            }
        if layer == _DEFAULT_LAYER:
            return {
                "$or": [
                    {"layer": {"$eq": _DEFAULT_LAYER}},
                    {
                        "$and": [
                            {"layer": {"$eq": ""}},
                            {"workspace_id": {"$eq": ""}},
                        ]
                    },
                ]
            }
        if layer in _GLOBAL_LAYERS:
            # platform/external are global layers: pushing workspace ownership
            # into the query would contradict the global post-hydration scope,
            # which discards every workspace-owned object.
            return {"layer": {"$eq": layer}}
        layer_filter = {"layer": {"$eq": layer}}
        if workspace_id:
            return {"$and": [layer_filter, {"workspace_id": {"$eq": workspace_id}}]}
        return layer_filter

    async def _search_layer(
        self,
        q: str,
        workspace_id: str | None,
        limit: int,
        where: dict | None = None,
        strategy: str = "vector_only",
        scope: str = _SCOPE_WORKSPACE,
        query_embedding: list[float] | None = None,
    ) -> list[RetrievalResult]:
        if query_embedding is None:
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
            if not self._in_scope(ko.workspace_id, workspace_id, scope):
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
    def _in_scope(ko_workspace_id: str, workspace_id: str | None, scope: str) -> bool:
        """Whether a hydrated Knowledge Object belongs to the requested layer.

        The registry maps a NULL workspace to "", so ``_SCOPE_GLOBAL`` keeps
        only global content and never leaks another workspace's documents into
        the curriculum fallback.
        """
        if scope == _SCOPE_GLOBAL:
            return not ko_workspace_id
        if scope == _SCOPE_WORKSPACE and workspace_id:
            return ko_workspace_id == workspace_id
        return True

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
