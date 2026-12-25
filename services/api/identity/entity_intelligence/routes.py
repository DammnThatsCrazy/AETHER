"""Entity intelligence routes — profile dimensions, timeline, and relationship queries.

Extends the existing /v1/entities/* CRUD surface with intelligence query endpoints:
    POST /v1/entities/profile            Entity profile with requested dimensions
    POST /v1/entities/timeline/query     Cursor-based entity timeline
    POST /v1/entities/relationships/query Scored relationship edges

These routes compose graph traversal, lake data, and scoring to return typed
responses matching the packages/shared/operational-intelligence.ts contracts.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from dependencies.providers import get_graph
from shared.common.common import APIResponse, ForbiddenError, NotFoundError
from shared.graph.graph import GraphClient, Edge, Vertex, tenant_of
from shared.graph.traversal import GraphTraversalEngine
from shared.logger.logger import get_logger, metrics
from billing.metering_evidence.families import meter_family_usage
from graph.operational_intelligence.models import (
    EntityRef,
    GraphEdge,
    GraphNode,
    IntelligenceDimension,
    IntelligenceScore,
    OperationalEntityKind,
    PageInfo,
    PageRequest,
    TenantScopedRequest,
)

logger = get_logger("aether.service.entity_intelligence")

router = APIRouter(prefix="/v1/entities", tags=["Entity Intelligence"])


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _require_read(request: Request, tenant_id: str) -> None:
    tenant = request.state.tenant
    tenant.require_permission("read")
    if tenant_id != tenant.tenant_id:
        raise ForbiddenError("tenantId does not match authenticated tenant")


# ── Request / Response models ─────────────────────────────────────────────────

class EntityProfileRequest(TenantScopedRequest):
    entity: EntityRef
    dimensions: Optional[list[IntelligenceDimension]] = None
    consistency: Optional[str] = "cache"


class EntityProfileResponse(BaseModel):
    entity: EntityRef
    kind: OperationalEntityKind
    displayName: Optional[str] = None
    dimensions: dict[str, Any] = Field(default_factory=dict)
    scores: list[IntelligenceScore] = Field(default_factory=list)
    updatedAt: str


class TimelineQuery(TenantScopedRequest, PageRequest):
    entity: EntityRef
    fromTime: Optional[str] = None
    toTime: Optional[str] = None
    limit: int = Field(default=50, ge=1, le=500)


class TimelineItem(BaseModel):
    eventId: str
    eventType: str
    occurredAt: str
    relatedEntities: list[EntityRef] = Field(default_factory=list)
    properties: dict[str, Any] = Field(default_factory=dict)


class TimelineResponse(BaseModel):
    entity: EntityRef
    items: list[TimelineItem]
    page: PageInfo


class RelationshipsQuery(TenantScopedRequest, PageRequest):
    entity: EntityRef
    relationshipTypes: Optional[list[str]] = None
    minScore: Optional[float] = None
    depth: int = Field(default=1, ge=1, le=5)
    limit: int = Field(default=50, ge=1, le=200)


class ScoredRelationship(BaseModel):
    from_entity: EntityRef = Field(alias="from")
    to_entity: EntityRef = Field(alias="to")
    type: str
    score: Optional[float] = None
    properties: dict[str, Any] = Field(default_factory=dict)

    model_config = {"populate_by_name": True}


class RelationshipsResponse(BaseModel):
    entity: EntityRef
    relationships: list[ScoredRelationship]
    page: PageInfo


@router.get("/{entity_id}/neighborhood")
async def access_entity_neighborhood(
    entity_id: str,
    request: Request,
    limit: int = Query(default=25, ge=1, le=50),
    graph: GraphClient = Depends(get_graph),
):
    """Return a bounded one-hop graph view for a tenant-authorized entity.

    This is a projection of the existing graph traversal authority. The caller
    cannot select a tenant, filter on arbitrary properties, request evidence,
    or expand past one hop. Graph and edge metadata stay with their owners.
    """
    tenant = request.state.tenant
    tenant.require_permission("read")
    if not entity_id or len(entity_id) > 256:
        raise NotFoundError("Entity")

    anchor = await graph.get_vertex(entity_id)
    if not _tenant_visible(anchor, tenant.tenant_id):
        raise NotFoundError("Entity")

    result = await GraphTraversalEngine(graph).bfs(
        start_id=entity_id,
        depth=1,
        direction="both",
        limit=limit,
        tenant_id=tenant.tenant_id,
    )
    visible_ids = {entity_id, *(node.vertex_id for node in result.nodes)}
    nodes = [
        {
            "entity_id": node.vertex_id,
            "entity_type": str(getattr(node.vertex_type, "value", node.vertex_type)).lower(),
            "display_name": str(
                node.properties.get("display_name")
                or node.properties.get("label")
                or ""
            )[:256],
        }
        for node in [anchor, *result.nodes]
    ]
    visible_edges = [
        {
            "from_entity_id": edge.from_vertex_id,
            "to_entity_id": edge.to_vertex_id,
            "relationship_type": str(getattr(edge.edge_type, "value", edge.edge_type)),
        }
        for edge in result.edges
        if edge.from_vertex_id in visible_ids and edge.to_vertex_id in visible_ids
    ]
    edges = visible_edges[:100]
    await meter_family_usage(
        "graph", tenant.tenant_id, event_id=str(uuid.uuid4()),
        enforce=False, raise_on_metering_error=False,
    )
    metrics.increment("access_entity_neighborhood_read")
    return APIResponse(data={
        "anchor_entity_id": entity_id,
        "nodes": nodes,
        "edges": edges,
        "limit": limit,
        "limit_reached": len(result.nodes) >= limit,
        "edges_truncated": len(visible_edges) > len(edges),
    }).to_dict()


# ── Helpers ───────────────────────────────────────────────────────────────────

def _node_to_entity_ref(node_id: str, vertex_type: str, props: dict) -> EntityRef:
    return EntityRef(
        kind=vertex_type.lower(),  # type: ignore[arg-type]
        id=node_id,
        label=props.get("display_name") or props.get("label"),
    )


def _tenant_visible(vertex: Optional[Vertex], tenant_id: str) -> bool:
    """Return whether a graph vertex belongs to the authenticated tenant.

    Graph data has both historical ``tenant_id`` and canonical ``tenantId``
    spellings.  Missing tenant metadata is intentionally not a wildcard:
    profile and investigation reads fail closed when the anchor or a
    neighbour cannot be attributed to the requesting tenant.
    """
    return vertex is not None and tenant_of(vertex.properties) == str(tenant_id)


async def _authorized_edges(
    graph: GraphClient,
    entity_id: str,
    tenant_id: str,
    *,
    direction: str = "both",
) -> list[Edge]:
    """Return only edges whose opposite endpoint is tenant-authorized.

    Filtering is performed before callers count, sort, or cap edges.  An edge
    with an explicit tenant marker must agree with the endpoint as well; old
    edge rows without a marker remain usable because endpoint ownership is the
    canonical graph authorization seam.
    """
    edges = await graph.get_edges(entity_id, direction=direction)
    authorized: list[Edge] = []
    for edge in edges:
        neighbor_id = (
            edge.to_vertex_id
            if edge.from_vertex_id == entity_id
            else edge.from_vertex_id
        )
        neighbor = await graph.get_vertex(neighbor_id)
        edge_tenant = tenant_of(edge.properties)
        if not _tenant_visible(neighbor, tenant_id):
            continue
        if edge_tenant is not None and edge_tenant != str(tenant_id):
            continue
        authorized.append(edge)
    return authorized


# ── Routes ────────────────────────────────────────────────────────────────────

@router.post("/profile", response_model=EntityProfileResponse)
async def entity_profile(
    body: EntityProfileRequest,
    request: Request,
    graph: GraphClient = Depends(get_graph),
) -> EntityProfileResponse:
    """
    Retrieve an entity profile with requested intelligence dimensions.

    Returns graph-sourced dimension data (device, behavioral, relationship,
    wallet, geographic etc.) and composite scores. Dimensions not yet
    implemented return empty dicts; all requested dimension keys are present.
    """
    _require_read(request, body.tenantId)
    metrics.increment("entity_profile_read")

    vertex = await graph.get_vertex(body.entity.id)
    if not _tenant_visible(vertex, body.tenantId):
        raise NotFoundError(f"Entity {body.entity.id!r} not found")

    requested_dims = body.dimensions or []
    dimensions: dict[str, Any] = {}

    # Fetch edges once for all dimensions that need graph traversal
    _EDGE_DIMS = {"relationship", "wallet"}
    needs_edges = not requested_dims or bool(_EDGE_DIMS & set(requested_dims))
    all_edges: list[Edge] = (
        await _authorized_edges(graph, body.entity.id, body.tenantId)
        if needs_edges
        else []
    )

    # Relationship dimension
    if not requested_dims or "relationship" in requested_dims:
        in_count = sum(1 for e in all_edges if e.to_vertex_id == body.entity.id)
        out_count = sum(1 for e in all_edges if e.from_vertex_id == body.entity.id)
        edge_type_counts: dict[str, int] = {}
        for e in all_edges:
            edge_type_counts[e.edge_type] = edge_type_counts.get(e.edge_type, 0) + 1
        dimensions["relationship"] = {
            "inbound_count": in_count,
            "outbound_count": out_count,
            "total_edges": len(all_edges),
            "edge_type_distribution": edge_type_counts,
        }

    # Behavioral dimension
    if not requested_dims or "behavioral" in requested_dims:
        dimensions["behavioral"] = {
            k: v for k, v in vertex.properties.items()
            if k in ("session_count", "event_count", "last_active", "activity_score")
        }

    # Device dimension
    if not requested_dims or "device" in requested_dims:
        dimensions["device"] = {
            k: v for k, v in vertex.properties.items()
            if k in ("device_type", "user_agent", "os", "browser", "is_mobile", "device_id")
        }

    # Geographic dimension
    if not requested_dims or "geographic" in requested_dims:
        from graph.geo.location_basis import (
            SELECTION_AS_STORED,
            SOURCE_GRAPH_NODE_PROPERTY,
            location_basis,
        )

        dimensions["geographic"] = {
            k: v for k, v in vertex.properties.items()
            if k in ("country", "region", "city", "ip", "timezone", "latitude", "longitude")
        }
        # The vertex's own properties, not canonical location facts: no role,
        # so it may be a network place as easily as a residence.
        dimensions["geographic"]["location_basis"] = location_basis(
            SOURCE_GRAPH_NODE_PROPERTY, selection=SELECTION_AS_STORED,
        )

    # Wallet dimension — linked wallet vertices via ownership edges
    if not requested_dims or "wallet" in requested_dims:
        wallet_edge_types = {"OWNS_WALLET", "HAS_WALLET", "FLOW_WALLET_LINKED"}
        wallet_ids = [
            e.to_vertex_id for e in all_edges
            if e.from_vertex_id == body.entity.id and e.edge_type in wallet_edge_types
        ]
        dimensions["wallet"] = {"wallet_count": len(wallet_ids), "wallet_ids": wallet_ids}

    # Any remaining requested dimensions: extract vertex properties with a matching prefix
    for dim in requested_dims:
        if dim not in dimensions:
            prefix = f"{dim}_"
            dimensions[dim] = {
                k[len(prefix):]: v for k, v in vertex.properties.items()
                if k.startswith(prefix)
            }

    # Trust/risk composite from stored vertex properties
    scores: list[IntelligenceScore] = []
    for score_kind in ("trust", "risk", "anomaly", "confidence"):
        raw = vertex.properties.get(f"{score_kind}_score")
        if raw is not None:
            scores.append(IntelligenceScore(
                kind=score_kind,  # type: ignore[arg-type]
                value=float(raw),
                computedAt=vertex.created_at or _utc_now(),
            ))

    return EntityProfileResponse(
        entity=body.entity,
        kind=vertex.vertex_type.lower(),  # type: ignore[arg-type]
        displayName=vertex.properties.get("display_name") or vertex.properties.get("name"),
        dimensions=dimensions,
        scores=scores,
        updatedAt=vertex.created_at or _utc_now(),
    )


@router.post("/timeline/query", response_model=TimelineResponse)
async def entity_timeline(
    body: TimelineQuery,
    request: Request,
    graph: GraphClient = Depends(get_graph),
) -> TimelineResponse:
    """
    Cursor-based entity timeline — events linked to the entity via graph edges.

    Returns TRIGGERED_EVENT, HAS_SESSION, and ACTION_RECORD edges in reverse
    chronological order, optionally bounded by fromTime/toTime.
    """
    _require_read(request, body.tenantId)
    metrics.increment("entity_timeline_query")

    event_edge_types = {"TRIGGERED_EVENT", "HAS_SESSION", "PERFORMED_ACTION", "ACTION_RECORD"}
    anchor = await graph.get_vertex(body.entity.id)
    if not _tenant_visible(anchor, body.tenantId):
        raise NotFoundError(f"Entity {body.entity.id!r} not found")
    edges = await _authorized_edges(
        graph, body.entity.id, body.tenantId, direction="out"
    )
    edges = [e for e in edges if e.edge_type in event_edge_types]

    if body.fromTime:
        edges = [e for e in edges if not e.created_at or e.created_at >= body.fromTime]
    if body.toTime:
        edges = [e for e in edges if not e.created_at or e.created_at <= body.toTime]

    edges.sort(key=lambda e: e.created_at or "", reverse=True)
    page_edges = edges[:body.limit]

    items: list[TimelineItem] = []
    for edge in page_edges:
        target_vertex = await graph.get_vertex(edge.to_vertex_id)
        items.append(TimelineItem(
            eventId=edge.to_vertex_id,
            eventType=edge.edge_type,
            occurredAt=edge.created_at or _utc_now(),
            relatedEntities=[
                _node_to_entity_ref(
                    edge.to_vertex_id,
                    target_vertex.vertex_type if target_vertex else "event",
                    target_vertex.properties if target_vertex else {},
                )
            ],
            properties=edge.properties or {},
        ))

    has_more = len(edges) > body.limit
    return TimelineResponse(
        entity=body.entity,
        items=items,
        page=PageInfo(
            hasNextPage=has_more,
            hasPreviousPage=False,
            totalEstimate=len(edges),
        ),
    )


@router.post("/relationships/query", response_model=RelationshipsResponse)
async def entity_relationships(
    body: RelationshipsQuery,
    request: Request,
    graph: GraphClient = Depends(get_graph),
) -> RelationshipsResponse:
    """
    Query scored relationship edges for an entity.

    Returns both inbound and outbound edges up to the requested depth, optionally
    filtered by relationship type and minimum score. Scores are sourced from edge
    properties (relationship_score) when present; edges without scores are included
    unless minScore is specified.
    """
    _require_read(request, body.tenantId)
    metrics.increment("entity_relationships_query")

    engine = GraphTraversalEngine(graph)
    result = await engine.bfs(
        start_id=body.entity.id,
        depth=body.depth,
        direction="both",
        edge_types=body.relationshipTypes,
        limit=body.limit,
        tenant_id=body.tenantId,
    )

    relationships: list[ScoredRelationship] = []
    for edge in result.edges:
        score_raw = edge.properties.get("relationship_score") if edge.properties else None
        score = float(score_raw) if score_raw is not None else None

        if body.minScore is not None and (score is None or score < body.minScore):
            continue

        from_v = await graph.get_vertex(edge.from_vertex_id)
        to_v = await graph.get_vertex(edge.to_vertex_id)

        from_ref = _node_to_entity_ref(
            edge.from_vertex_id,
            from_v.vertex_type if from_v else "unknown",
            from_v.properties if from_v else {},
        )
        to_ref = _node_to_entity_ref(
            edge.to_vertex_id,
            to_v.vertex_type if to_v else "unknown",
            to_v.properties if to_v else {},
        )

        relationships.append(ScoredRelationship(
            **{"from": from_ref},
            to=to_ref,
            type=edge.edge_type,
            score=score,
            properties=edge.properties or {},
        ))

    return RelationshipsResponse(
        entity=body.entity,
        relationships=relationships,
        page=PageInfo(
            hasNextPage=False,
            hasPreviousPage=False,
            totalEstimate=len(relationships),
        ),
    )
