from __future__ import annotations

from pydantic import BaseModel, Field


class TextMatch(BaseModel):
    text: str
    chunk_index: int
    score: float


class SourceCitation(BaseModel):
    ko_id: str
    title: str
    chunk_excerpt: str
    confidence_badge: str


class EvidenceSource(BaseModel):
    ko_id: str
    title: str
    content: str
    chunk_index: int
    confidence: float
    citation: SourceCitation


class EvidencePackage(BaseModel):
    query: str
    sources: list[EvidenceSource]
    total_results: int
    degraded: bool = False


class RetrievalResult(BaseModel):
    ko_id: str
    title: str
    content_type: str
    score: float
    matches: list[TextMatch]
    workspace_id: str | None = None
    enrichment: dict | None = None


class RoutingPlan(BaseModel):
    """Retrieval plan produced by the Knowledge Router or a planner.

    Attributes:
        layers: Layer names in descending priority order.
        primary_source: ``"kml"`` when the plan targets the KML gateway,
            ``"legacy"`` when it targets the legacy pipeline.
        strategy: Retrieval strategy (``"vector_only"`` or ``"hybrid"``).
        depth: Maximum number of layers to consult, following ``layers``
            order. ``0`` or a negative value means every layer.
        threshold: Sufficiency threshold on the best result score. When a
            layer produces a result at or above it, lower-priority layers are
            skipped. ``0`` or a negative value disables early stopping.
    """

    layers: list[str] = Field(default_factory=list)
    primary_source: str = "legacy"
    strategy: str = "vector_only"
    depth: int = 0
    threshold: float = 0.0
