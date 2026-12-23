from __future__ import annotations

from typing import TYPE_CHECKING

from src.core.retrieval.models import RoutingPlan

if TYPE_CHECKING:
    from src.core.retrieval.gateway import RetrievalGateway

# Best workspace-layer score at which the workspace is considered sufficient
# and the curriculum fallback can be skipped. Consumers of the router's results
# use the same value to decide whether a workspace match may shortcut the
# curriculum pipeline.
WORKSPACE_SUFFICIENCY_THRESHOLD = 0.75


def workspace_only_plan() -> RoutingPlan:
    """Plan limited to the workspace layer.

    Grounding callers that inject "workspace context" must not receive the
    global curriculum fallback: it would be mislabelled as workspace material
    and can crowd workspace results out of the top-k.
    """
    return RoutingPlan(
        layers=["workspace"],
        primary_source="kml",
        strategy="hybrid",
        depth=1,
    )


def create_knowledge_router() -> "KnowledgeRouter":
    """Build a workspace-capable router (KML gateway) for AI components."""
    from src.config import settings
    from src.core.knowledge_registry import KnowledgeRegistry
    from src.core.retrieval.gateway import RetrievalGateway
    from src.database.session import async_session_factory
    from src.rag.embedder import Embedder
    from src.rag.vector_store import VectorStore

    gateway = RetrievalGateway(
        embedder=Embedder(),
        vector_store=VectorStore(
            persist_directory=settings.vector_store_path,
            collection_name=settings.collection_name,
        ),
        registry=KnowledgeRegistry(async_session_factory()),
    )
    return KnowledgeRouter(gateway)


class KnowledgeRouter:
    """Thin routing facade that selects between KML pipeline and legacy path.

    - workspace_id present → KML path (gateway)
    - no workspace_id → legacy path (strangler fig — current default)
    """

    def __init__(self, gateway: RetrievalGateway | None = None):
        self._gateway = gateway

    def route(
        self,
        query: str,
        workspace_id: str | None = None,
        user_id: str | None = None,
        plan: RoutingPlan | None = None,
    ) -> RoutingPlan:
        """Build a routing plan, or return a planner-supplied override.

        Workspace-aware queries walk the workspace layer first and fall back
        to the curriculum layer when the workspace does not satisfy the
        sufficiency threshold. The legacy path (no workspace) stays a single
        vector-only curriculum query.
        """
        if plan is not None:
            return plan
        if workspace_id:
            layers = ["workspace", "curriculum"]
            return RoutingPlan(
                layers=layers,
                primary_source="kml",
                strategy="hybrid",
                depth=len(layers),
                threshold=WORKSPACE_SUFFICIENCY_THRESHOLD,
            )
        return RoutingPlan(
            layers=["curriculum"],
            primary_source="legacy",
            strategy="vector_only",
            depth=1,
        )

    async def route_and_search(
        self,
        query: str,
        workspace_id: str | None = None,
        user_id: str | None = None,
        limit: int = 10,
        plan: RoutingPlan | None = None,
    ) -> list:
        resolved = self.route(query, workspace_id, user_id, plan=plan)
        if resolved.primary_source == "kml" and self._gateway:
            results = await self._gateway.search(
                q=query,
                workspace_id=workspace_id,
                limit=limit,
                plan=resolved,
                user_id=user_id,
            )
            return results
        return []
