from __future__ import annotations

from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.auth import get_current_user
from src.core.knowledge_registry.service import KnowledgeRegistry
from src.core.retrieval.evidence_package import EvidencePackageBuilder
from src.core.retrieval.gateway import RetrievalGateway
from src.core.retrieval.models import EvidencePackage, RoutingPlan
from src.core.workspace.dependencies import resolve_workspace_access
from src.database.models import User
from src.database.session import get_session

logger = structlog.get_logger()
router = APIRouter(prefix="/api/v1/retrieval", tags=["retrieval"])

_registry: KnowledgeRegistry | None = None
_gateway: RetrievalGateway | None = None
_package_builder: EvidencePackageBuilder | None = None


def _get_registry() -> KnowledgeRegistry:
    global _registry
    if _registry is None:
        from src.database.session import async_session_factory

        _registry = KnowledgeRegistry(async_session_factory())
    return _registry


def _get_gateway() -> RetrievalGateway:
    global _gateway
    if _gateway is None:
        from src.config import settings
        from src.rag.embedder import Embedder
        from src.rag.vector_store import VectorStore

        _gateway = RetrievalGateway(
            embedder=Embedder(),
            vector_store=VectorStore(
                persist_directory=settings.vector_store_path,
                collection_name=settings.collection_name,
            ),
            registry=_get_registry(),
        )
    return _gateway


def _get_builder() -> EvidencePackageBuilder:
    global _package_builder
    if _package_builder is None:
        from src.core.retrieval.citation import CitationFormatter

        _package_builder = EvidencePackageBuilder(CitationFormatter())
    return _package_builder


@router.get("/search", response_model=EvidencePackage)
async def search(
    q: str = Query(..., min_length=1),
    workspace_id: UUID | None = Query(None),
    limit: int = Query(10, ge=1, le=50),
    layer: list[str] | None = Query(None, description="Layer priority order (highest first)"),
    strategy: str | None = Query(None, description="Retrieval strategy: vector_only or hybrid"),
    depth: int | None = Query(
        None,
        ge=0,
        description="Maximum number of layers to consult; 0 means all layers",
    ),
    threshold: float | None = Query(
        None, ge=0.0, le=1.0, description="Stop once a layer reaches this score"
    ),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    gateway = _get_gateway()
    workspace = await resolve_workspace_access(
        str(workspace_id) if workspace_id else None,
        current_user,
        session,
    )
    plan: RoutingPlan | None = None
    if any(value is not None for value in (layer, strategy, depth, threshold)):
        layers = layer or (["workspace", "curriculum"] if workspace else ["curriculum"])
        plan = RoutingPlan(
            layers=layers,
            primary_source="kml" if workspace else "legacy",
            strategy=strategy or "vector_only",
            depth=depth if depth is not None else len(layers),
            threshold=threshold or 0.0,
        )

    if plan is None:
        results = await gateway.search(
            q=q,
            workspace_id=workspace,
            limit=limit,
            user_id=str(current_user.id),
        )
    else:
        results = await gateway.search(
            q=q,
            workspace_id=workspace,
            limit=limit,
            plan=plan,
            user_id=str(current_user.id),
        )
    pkg = _get_builder().build(query=q, results=results)
    return pkg
