"""Cluster360 API — full cluster intelligence surface.

Routes:
    GET /v1/clusters                         List clusters for a tenant
    GET /v1/clusters/{cluster_id}            Full cluster record (Cluster360 overview)
    GET /v1/clusters/{cluster_id}/members    Paginated member entities
    GET /v1/clusters/{cluster_id}/timeline   Merge/split/growth events
    GET /v1/clusters/{cluster_id}/graph      Cluster subgraph (BFS from cluster vertex)
    GET /v1/clusters/{cluster_id}/economic   Economic summary for cluster members
    GET /v1/clusters/{cluster_id}/campaigns  Campaign attribution summary
    GET /v1/clusters/{cluster_id}/risk       Risk summary and evidence
    GET /v1/clusters/{cluster_id}/geography  Geographic distribution of members
"""
from __future__ import annotations

import base64
import json
import uuid
from collections import Counter
from datetime import datetime, timezone
from typing import Annotated, Any, Optional

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from shared.common.common import APIResponse, BadRequestError, ForbiddenError, NotFoundError
from graph.cluster.membership import confidence_of, describe_link, members_of, moment, position, read_position
from shared.graph.graph import GraphClient, Vertex, VertexType
from shared.graph.traversal import GraphTraversalEngine
from shared.logger.logger import get_logger
from dependencies.providers import get_graph

logger = get_logger("aether.service.cluster")
router = APIRouter(prefix="/v1/clusters", tags=["Cluster360"])

# ── Supported cluster vertex types ────────────────────────────────────────────

CLUSTER_VERTEX_TYPES = frozenset({
    VertexType.IDENTITY_CLUSTER,
    VertexType.HOUSEHOLD_CLUSTER,
    VertexType.ORG_CLUSTER,
    VertexType.DEVICE_CLUSTER,
    VertexType.WALLET_CLUSTER,
    VertexType.BEHAVIORAL_CLUSTER,
    VertexType.GEOGRAPHIC_CLUSTER,
    VertexType.ECONOMIC_SEGMENT,
    VertexType.ECONOMIC_CLUSTER,
    VertexType.CAMPAIGN_COHORT,
    VertexType.JOURNEY_CLUSTER,
    VertexType.FRAUD_NETWORK_CLUSTER,
    VertexType.RISK_CLUSTER,
    VertexType.DORMANT_COHORT,
    VertexType.REACTIVATED_COHORT,
    VertexType.UNRESOLVED_CLUSTER,
})

# Clusters of one type read at once; at this many, a list says it is partial.
CLUSTER_READ_LIMIT = 5000


# ── Models ────────────────────────────────────────────────────────────────────

class ClusterMember(BaseModel):
    entity_id: str
    entity_type: str
    label: str
    # None when no link says it.
    membership_confidence: Optional[float] = None
    joined_at: Optional[str] = None
    # Every link that makes the entity a member, each with its source.
    links: list[dict[str, Any]] = Field(default_factory=list)
    properties: dict[str, Any] = Field(default_factory=dict)


class ClusterTimelineEvent(BaseModel):
    event_id: str
    event_type: str
    timestamp: str
    description: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class ClusterRecord(BaseModel):
    cluster_id: str
    cluster_type: str
    label: str
    tenant_id: str
    member_count: int
    formation_reason: Optional[str] = None
    confidence: float = 1.0
    lifecycle_state: str = "active"
    created_at: str
    updated_at: Optional[str] = None
    risk_score: Optional[float] = None
    properties: dict[str, Any] = Field(default_factory=dict)


class ClusterEconomicSummary(BaseModel):
    cluster_id: str
    # Scalar money fields are a BEST-EFFORT rollup within the dominant currency
    # only — never a mixed-currency scalar sum. When the cluster spans multiple
    # currencies (or none can be resolved) they reflect the dominant currency's
    # slice; consult `by_currency` for the loss-free per-currency breakdown.
    total_revenue: float = 0.0
    total_spend: float = 0.0
    ltv_estimate: float = 0.0
    transaction_count: int = 0
    # currency is the SINGLE resolved currency, or None when the cluster is
    # mixed-currency / genuinely unknown (never fabricated as "USD").
    currency: Optional[str] = None
    dominant_currency: Optional[str] = None
    is_mixed_currency: bool = False
    # Per-currency breakdown so no money is summed across currencies. Amounts are
    # Decimal strings (None when a currency reported no revenue/spend — unknown
    # is never coerced to 0).
    by_currency: dict[str, dict[str, Any]] = Field(default_factory=dict)
    value_tier: str = "unknown"
    member_economic_summaries: list[dict[str, Any]] = Field(default_factory=list)


class ClusterCampaignSummary(BaseModel):
    cluster_id: str
    attributed_campaigns: list[dict[str, Any]] = Field(default_factory=list)
    total_attributed_revenue: float = 0.0
    top_acquisition_channel: Optional[str] = None
    conversion_rate: Optional[float] = None


class ClusterRiskSummary(BaseModel):
    cluster_id: str
    aggregate_risk_score: float = 0.0
    risk_tier: str = "low"
    fraud_network_id: Optional[str] = None
    fraud_network_type: Optional[str] = None
    alert_count: int = 0
    evidence_refs: list[str] = Field(default_factory=list)
    high_risk_members: list[str] = Field(default_factory=list)


class ClusterGeographySummary(BaseModel):
    cluster_id: str
    country_distribution: dict[str, int] = Field(default_factory=dict)
    region_distribution: dict[str, int] = Field(default_factory=dict)
    primary_country: Optional[str] = None
    geo_concentration_score: float = 0.0
    # C3: counts are distinct members with a governed location fact; buckets
    # below the minimum group size ``k`` are hidden and only counted here.
    located_members: int = 0
    suppressed_buckets: int = 0
    k: Optional[int] = None
    source: str = "location_facts"
    # Which facts were counted and how one place per member was chosen.
    location_basis: dict[str, Any] = Field(default_factory=dict)


class ClusterPageMeta(BaseModel):
    total: int
    limit: int
    cursor: Optional[str] = None


class ClusterMembersMeta(ClusterPageMeta):
    # The moment the whole list is for; the next pages keep it.
    as_of: str
    # True when a link led to a vertex that may not be shown or no longer exists.
    partial: bool = False


class ClusterListMeta(ClusterPageMeta):
    # True when a cluster type has more clusters than one read returns.
    partial: bool = False


# ── Helpers ───────────────────────────────────────────────────────────────────

def _cursor_encode(offset: int) -> str:
    return base64.b64encode(json.dumps({"offset": offset}).encode()).decode()


def _cursor_decode(cursor: str) -> int:
    try:
        return json.loads(base64.b64decode(cursor.encode()).decode()).get("offset", 0)
    except Exception:
        return 0


def _require(request: Request, tenant_id: str) -> None:
    tenant = request.state.tenant
    tenant.require_permission("read")
    if tenant_id != tenant.tenant_id:
        raise ForbiddenError("tenantId does not match authenticated tenant")


def _vertex_to_record(v: Vertex, tenant_id: str, member_count: int = 0) -> ClusterRecord:
    props = v.properties
    raw_risk = props.get("risk_score")
    return ClusterRecord(
        cluster_id=v.vertex_id,
        cluster_type=v.vertex_type,
        label=props.get("label", f"{v.vertex_type} {v.vertex_id[:6]}"),
        tenant_id=tenant_id,
        member_count=member_count or int(props.get("member_count", 0)),
        formation_reason=props.get("formation_reason"),
        confidence=float(props.get("confidence", 1.0)),
        lifecycle_state=props.get("lifecycle_state", "active"),
        created_at=v.created_at,
        updated_at=props.get("updated_at"),
        risk_score=float(raw_risk) if raw_risk is not None else None,
        properties=props,
    )


async def _get_tenant_cluster_vertices(
    tenant_id: str, graph: GraphClient, cluster_type: Optional[str] = None
) -> list[Vertex]:
    """The tenant's cluster vertices, read by type so other vertices cannot crowd them out."""
    types = CLUSTER_VERTEX_TYPES if cluster_type is None else CLUSTER_VERTEX_TYPES & {cluster_type}
    return [v for t in sorted(types) for v in await graph.get_vertices_for_tenant(
        tenant_id, limit=CLUSTER_READ_LIMIT, vertex_type=t)]


async def _get_cluster_vertex(
    cluster_id: str, tenant_id: str, graph: GraphClient
) -> Vertex:
    """Fetch a single cluster vertex; raises appropriate errors."""
    v = await graph.get_vertex(cluster_id)
    if v is None or v.vertex_type not in CLUSTER_VERTEX_TYPES:
        raise NotFoundError(f"Cluster {cluster_id!r} not found")
    if v.properties.get("tenantId") != tenant_id:
        raise ForbiddenError("tenantId does not match authenticated tenant")
    return v


async def _get_cluster_member_vertices(
    cluster_id: str, tenant_id: str, graph: GraphClient
) -> list[Vertex]:
    """Return entity vertices that are members of the cluster now."""
    return (await members_of(graph, tenant_id, cluster_id, CLUSTER_VERTEX_TYPES)).vertices


# ── Routes ────────────────────────────────────────────────────────────────────

@router.get("")
async def list_clusters(
    request: Request,
    tenant_id: str = Query(...),
    cluster_type: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    cursor: Optional[str] = Query(default=None),
    graph: GraphClient = Depends(get_graph),
) -> APIResponse:
    _require(request, tenant_id)

    clusters = await _get_tenant_cluster_vertices(tenant_id, graph, cluster_type or None)
    partial = max(Counter(v.vertex_type for v in clusters).values(), default=0) >= CLUSTER_READ_LIMIT

    total = len(clusters)
    offset = _cursor_decode(cursor) if cursor else 0
    page = clusters[offset: offset + limit]
    next_cursor = _cursor_encode(offset + limit) if offset + limit < total else None

    records = [_vertex_to_record(v, tenant_id).model_dump() for v in page]
    return APIResponse(data={
        "clusters": records,
        "meta": ClusterListMeta(total=total, limit=limit, cursor=next_cursor, partial=partial).model_dump(),
    }).to_dict()


@router.get("/{cluster_id}")
async def get_cluster(
    cluster_id: str,
    request: Request,
    tenant_id: str = Query(...),
    as_of: Annotated[Optional[str], Query(description="Count the members at this moment, now if left out")] = None,
    graph: GraphClient = Depends(get_graph),
) -> APIResponse:
    _require(request, tenant_id)
    v = await _get_cluster_vertex(cluster_id, tenant_id, graph)
    members = (await members_of(graph, tenant_id, cluster_id, CLUSTER_VERTEX_TYPES, moment(as_of))).members
    record = _vertex_to_record(v, tenant_id)
    record.member_count = len(members)
    return APIResponse(data=record.model_dump()).to_dict()


@router.get("/{cluster_id}/members")
async def get_cluster_members(
    cluster_id: str,
    request: Request,
    tenant_id: str = Query(...),
    limit: int = Query(default=50, ge=1, le=500),
    cursor: Optional[str] = Query(default=None),
    as_of: Annotated[Optional[str], Query(description="List the members at this moment, now if left out")] = None,
    graph: GraphClient = Depends(get_graph),
) -> APIResponse:
    _require(request, tenant_id)
    await _get_cluster_vertex(cluster_id, tenant_id, graph)

    after, at = read_position(cluster_id, cursor) if cursor else (None, moment(as_of))
    found = await members_of(graph, tenant_id, cluster_id, CLUSTER_VERTEX_TYPES, at)
    rest = [m for m in found.members if after is None or m.vertex.vertex_id > after]
    page = rest[:limit]

    members = []
    for member in page:
        v, links = member.vertex, [describe_link(edge) for edge in member.links]
        said = [c for edge in member.links if (c := confidence_of(edge)) is not None]
        members.append(ClusterMember(
            entity_id=v.vertex_id,
            entity_type=v.vertex_type,
            label=v.properties.get("label", v.properties.get("name", v.vertex_id)),
            membership_confidence=max(said) if said else v.properties.get("membership_confidence"),
            joined_at=v.properties.get("joined_at") or min(link["valid_from"] or link["recorded_at"] for link in links),
            links=links,
            properties=v.properties,
        ).model_dump())
    return APIResponse(data={
        "members": members,
        "meta": ClusterMembersMeta(
            total=len(found.members), limit=limit, as_of=found.as_of.isoformat(), partial=found.unresolved > 0,
            cursor=position(cluster_id, page[-1].vertex.vertex_id, found.as_of) if len(rest) > limit else None,
        ).model_dump(),
    }).to_dict()


@router.get("/{cluster_id}/timeline")
async def get_cluster_timeline(
    cluster_id: str,
    request: Request,
    tenant_id: str = Query(...),
    graph: GraphClient = Depends(get_graph),
) -> APIResponse:
    _require(request, tenant_id)
    v = await _get_cluster_vertex(cluster_id, tenant_id, graph)

    events: list[dict[str, Any]] = []
    raw_events = v.properties.get("timeline_events")
    if isinstance(raw_events, list):
        for ev in raw_events:
            if isinstance(ev, dict):
                events.append(ClusterTimelineEvent(
                    event_id=ev.get("event_id", str(uuid.uuid4())),
                    event_type=ev.get("event_type", "unknown"),
                    timestamp=ev.get("timestamp", v.created_at),
                    description=ev.get("description", ""),
                    metadata=ev.get("metadata", {}),
                ).model_dump())

    if not events:
        events.append(ClusterTimelineEvent(
            event_id=str(uuid.uuid4()),
            event_type="created",
            timestamp=v.created_at,
            description=f"Cluster {v.vertex_type} formed",
            metadata={"formation_reason": v.properties.get("formation_reason", "unknown")},
        ).model_dump())

    return APIResponse(data={"cluster_id": cluster_id, "events": events}).to_dict()


@router.get("/{cluster_id}/graph")
async def get_cluster_graph(
    cluster_id: str,
    request: Request,
    tenant_id: str = Query(...),
    depth: int = Query(default=1, ge=1, le=3),
    graph: GraphClient = Depends(get_graph),
) -> APIResponse:
    _require(request, tenant_id)
    await _get_cluster_vertex(cluster_id, tenant_id, graph)

    engine = GraphTraversalEngine(graph)
    result = await engine.bfs(
        start_id=cluster_id,
        depth=depth,
        tenant_id=tenant_id,
        limit=200,
    )

    cluster_v = await graph.get_vertex(cluster_id)
    root_node = {
        "id": cluster_v.vertex_id,
        "kind": cluster_v.vertex_type.lower(),
        "label": cluster_v.properties.get("label", cluster_v.vertex_id),
        "properties": cluster_v.properties,
    }
    traversed_ids = {v.vertex_id for v in result.nodes}
    nodes = [root_node] + [
        {
            "id": v.vertex_id,
            "kind": v.vertex_type.lower(),
            "label": v.properties.get("label", v.vertex_id),
            "properties": v.properties,
        }
        for v in result.nodes
        if v.vertex_id != cluster_id
    ]
    edges = [
        {
            "id": f"{e.from_vertex_id}-{e.edge_type}-{e.to_vertex_id}",
            "source": e.from_vertex_id,
            "target": e.to_vertex_id,
            "type": e.edge_type,
            "properties": e.properties,
        }
        for e in result.edges
    ]
    return APIResponse(data={
        "nodes": nodes,
        "edges": edges,
        "node_count": len(nodes),
        "edge_count": len(edges),
    }).to_dict()


@router.get("/{cluster_id}/economic")
async def get_cluster_economic(
    cluster_id: str,
    request: Request,
    tenant_id: str = Query(...),
    graph: GraphClient = Depends(get_graph),
) -> APIResponse:
    _require(request, tenant_id)
    v = await _get_cluster_vertex(cluster_id, tenant_id, graph)
    members = await _get_cluster_member_vertices(cluster_id, tenant_id, graph)

    # Sum with Decimal for accuracy and treat ABSENT member economics as unknown
    # (skipped), not 0 — coercing missing revenue/spend to 0 understates the
    # rollup. Graph properties are JSON numbers, so parse leniently via str().
    #
    # CRITICAL: money is NEVER summed across currencies into one scalar. Each
    # member's revenue/spend is bucketed by that member's own currency (falling
    # back to the cluster's declared currency, then an explicit "unknown"), and
    # amounts are only combined within a single currency — mirroring the
    # canonical per-currency Decimal rollup in services/api/identity/profile/economic.py and
    # services/api/value/value/rollups.py (a mixed-currency raw sum is never produced).
    from decimal import Decimal, InvalidOperation

    def _dec(value: object):
        if value is None or isinstance(value, bool):
            return None
        try:
            d = Decimal(str(value))
        except (InvalidOperation, ValueError, TypeError):
            return None
        return d if d.is_finite() else None

    _UNKNOWN = "unknown"

    def _is_real(cur: object) -> bool:
        return bool(cur) and cur != _UNKNOWN

    # Cluster-declared currency is real data used only as a per-member fallback —
    # it is NOT a hardcoded "USD" default.
    cluster_currency = v.properties.get("currency")

    buckets: dict[str, dict[str, Any]] = {}
    member_summaries = []
    for m in members:
        member_currency = m.properties.get("currency") or cluster_currency or _UNKNOWN
        rev = _dec(m.properties.get("revenue"))
        spd = _dec(m.properties.get("spend"))

        b = buckets.setdefault(
            member_currency, {"revenue": None, "spend": None, "member_count": 0}
        )
        b["member_count"] += 1
        if rev is not None:
            b["revenue"] = (b["revenue"] or Decimal("0")) + rev
        if spd is not None:
            b["spend"] = (b["spend"] or Decimal("0")) + spd

        member_summaries.append({
            "entity_id": m.vertex_id,
            "revenue": float(rev) if rev is not None else None,
            "spend": float(spd) if spd is not None else None,
            "currency": member_currency if _is_real(member_currency) else None,
        })

    real_currencies = [c for c in buckets if _is_real(c)]

    def _sort_key(cur: str):
        b = buckets[cur]
        return (b["member_count"], b["revenue"] or Decimal("0"))

    # Pick the bucket that drives the best-effort scalar fields. A single bucket
    # (even "unknown") is an unambiguous single currency; with multiple buckets
    # we take the dominant REAL currency (most members, then most revenue) rather
    # than summing across them.
    if len(buckets) == 1:
        scalar_bucket_key = next(iter(buckets))
    elif real_currencies:
        scalar_bucket_key = max(real_currencies, key=_sort_key)
    else:
        scalar_bucket_key = None

    is_mixed_currency = len(real_currencies) > 1
    # A single resolved currency only when exactly one real currency is present;
    # mixed or unknown is exposed honestly as None (never fabricated "USD").
    if len(buckets) == 1 and _is_real(scalar_bucket_key):
        resolved_currency = scalar_bucket_key
    else:
        resolved_currency = None
    dominant_currency = scalar_bucket_key if _is_real(scalar_bucket_key) else None

    if scalar_bucket_key is not None:
        db = buckets[scalar_bucket_key]
        rev_d = db["revenue"]
        spd_d = db["spend"]
    else:
        rev_d = None
        spd_d = None

    total_revenue = float(rev_d) if rev_d is not None else 0.0
    total_spend = float(spd_d) if spd_d is not None else 0.0

    _ltv_d = _dec(v.properties.get("ltv_estimate"))
    if _ltv_d is not None:
        ltv = float(_ltv_d)
    else:
        # LTV as revenue - spend within the dominant currency only.
        ltv = float((rev_d or Decimal("0")) - (spd_d or Decimal("0")))
    transaction_count = int(v.properties.get("transaction_count", 0))
    if ltv >= 10000:
        value_tier = "high"
    elif ltv >= 1000:
        value_tier = "medium"
    else:
        value_tier = "low"

    by_currency = {
        cur: {
            "revenue": format(b["revenue"], "f") if b["revenue"] is not None else None,
            "spend": format(b["spend"], "f") if b["spend"] is not None else None,
            "member_count": b["member_count"],
        }
        for cur, b in buckets.items()
    }

    summary = ClusterEconomicSummary(
        cluster_id=cluster_id,
        total_revenue=total_revenue,
        total_spend=total_spend,
        ltv_estimate=ltv,
        transaction_count=transaction_count,
        currency=resolved_currency,
        dominant_currency=dominant_currency,
        is_mixed_currency=is_mixed_currency,
        by_currency=by_currency,
        value_tier=value_tier,
        member_economic_summaries=member_summaries,
    )
    return APIResponse(data=summary.model_dump()).to_dict()


@router.get("/{cluster_id}/campaigns")
async def get_cluster_campaigns(
    cluster_id: str,
    request: Request,
    tenant_id: str = Query(...),
    graph: GraphClient = Depends(get_graph),
) -> APIResponse:
    _require(request, tenant_id)
    v = await _get_cluster_vertex(cluster_id, tenant_id, graph)
    members = await _get_cluster_member_vertices(cluster_id, tenant_id, graph)

    campaign_revenue: dict[str, float] = {}
    channels: list[str] = []
    for m in members:
        props = m.properties
        cam_id = props.get("attributed_campaign_id")
        if cam_id:
            campaign_revenue[cam_id] = (
                campaign_revenue.get(cam_id, 0.0) + float(props.get("revenue", 0) or 0)
            )
        channel = props.get("acquisition_channel")
        if channel:
            channels.append(channel)

    attributed = [
        {"campaign_id": cid, "attributed_revenue": rev}
        for cid, rev in campaign_revenue.items()
    ]
    top_channel = max(set(channels), key=channels.count) if channels else None
    total_attributed = sum(a["attributed_revenue"] for a in attributed)
    raw_rate = v.properties.get("conversion_rate")

    summary = ClusterCampaignSummary(
        cluster_id=cluster_id,
        attributed_campaigns=attributed,
        total_attributed_revenue=total_attributed,
        top_acquisition_channel=top_channel,
        conversion_rate=float(raw_rate) if raw_rate is not None else None,
    )
    return APIResponse(data=summary.model_dump()).to_dict()


@router.get("/{cluster_id}/risk")
async def get_cluster_risk(
    cluster_id: str,
    request: Request,
    tenant_id: str = Query(...),
    graph: GraphClient = Depends(get_graph),
) -> APIResponse:
    _require(request, tenant_id)
    v = await _get_cluster_vertex(cluster_id, tenant_id, graph)
    members = await _get_cluster_member_vertices(cluster_id, tenant_id, graph)

    member_risks = [float(m.properties.get("risk_score", 0) or 0) for m in members]
    cluster_risk = float(v.properties.get("risk_score", 0) or 0)
    agg_risk = max(member_risks + [cluster_risk]) if member_risks else cluster_risk
    high_risk = [m.vertex_id for m in members if float(m.properties.get("risk_score", 0) or 0) >= 0.7]

    if agg_risk >= 0.7:
        risk_tier = "high"
    elif agg_risk >= 0.4:
        risk_tier = "medium"
    else:
        risk_tier = "low"

    evidence_refs = v.properties.get("evidence_refs", [])
    if not isinstance(evidence_refs, list):
        evidence_refs = []

    summary = ClusterRiskSummary(
        cluster_id=cluster_id,
        aggregate_risk_score=agg_risk,
        risk_tier=risk_tier,
        fraud_network_id=v.properties.get("fraud_network_id"),
        fraud_network_type=v.properties.get("fraud_network_type"),
        alert_count=int(v.properties.get("alert_count", 0)),
        evidence_refs=evidence_refs,
        high_risk_members=high_risk,
    )
    return APIResponse(data=summary.model_dump()).to_dict()


@router.get("/{cluster_id}/geography")
async def get_cluster_geography(
    cluster_id: str,
    request: Request,
    tenant_id: str = Query(...),
    role: Optional[str] = Query(None, description="Count only facts of this location role"),
    perspective: Optional[str] = Query(None, description="Count only one kind of where (e.g. residential)"),
    graph: GraphClient = Depends(get_graph),
) -> APIResponse:
    """Where a cluster's members are: one place per member.

    Without ``role`` each member counts once, at the place Geographic360 would
    show as its primary (role priority, then most recent), so a shipping
    address and a network place never put one member in two countries. With
    ``role`` only that role's facts count (the member's most recent one);
    with ``perspective`` only that kind of where (its primary among them).
    """
    _require(request, tenant_id)
    from graph.geo.location_basis import (
        SELECTION_PRIMARY,
        SELECTION_ROLE_FILTER,
        SOURCE_LOCATION_FACTS,
        location_basis,
        perspective_roles,
        primary_fact,
    )
    from shared.geo.generated_taxonomy import LOCATION_ROLES

    if role is not None and role not in LOCATION_ROLES:
        raise BadRequestError(f"unknown location role {role!r}")
    try:
        allowed = perspective_roles(perspective) if perspective else None
    except ValueError as exc:
        raise BadRequestError(str(exc)) from exc
    await _get_cluster_vertex(cluster_id, tenant_id, graph)
    members = await _get_cluster_member_vertices(cluster_id, tenant_id, graph)

    from graph.geo.location_facts import location_fact_repo
    from graph.geo.location_policy import TenantLocationPolicyRepository, suppression_threshold

    countries: dict[str, set[str]] = {}
    regions: dict[str, set[str]] = {}
    roles: set[str] = set()
    located: set[str] = set()
    for m in members:
        facts = [
            row for row in await location_fact_repo.active_facts_for_subject(tenant_id, "entity", m.vertex_id)
            if (row.get("region") or {}).get("country_code")
            and (role is None or row.get("role") == role)
            and (allowed is None or row.get("role") in allowed)
        ]
        chosen = primary_fact(facts)
        for row in [chosen] if chosen is not None else []:
            region = row.get("region") or {}
            country = region.get("country_code")
            located.add(m.vertex_id)
            roles.add(str(row.get("role") or ""))
            countries.setdefault(country, set()).add(m.vertex_id)
            admin = (region.get("region_id") if region.get("region_type") == "admin_region"
                     else region.get("parent_region_id"))
            if admin and str(admin).startswith("geo:admin_region:"):
                regions.setdefault(str(admin).rsplit(":", 1)[-1], set()).add(m.vertex_id)

    policy = await TenantLocationPolicyRepository().for_tenant(tenant_id)
    k = max((suppression_threshold(r, len(members), policy) for r in roles or {""}), default=None)
    country_dist = {c: len(ids) for c, ids in countries.items() if len(ids) >= (k or 0)}
    region_dist = {r: len(ids) for r, ids in regions.items() if len(ids) >= (k or 0)}
    hidden = (len(countries) - len(country_dist)) + (len(regions) - len(region_dist))

    primary_country = max(country_dist, key=lambda c: country_dist[c]) if country_dist else None
    concentration = (country_dist[primary_country] / len(located)) if primary_country and located else 0.0

    summary = ClusterGeographySummary(
        cluster_id=cluster_id,
        country_distribution=country_dist,
        region_distribution=region_dist,
        primary_country=primary_country,
        geo_concentration_score=concentration,
        located_members=len(located),
        suppressed_buckets=hidden,
        k=k if located else None,
        location_basis=location_basis(
            SOURCE_LOCATION_FACTS,
            selection=SELECTION_ROLE_FILTER if role else SELECTION_PRIMARY,
            roles=roles,
        ),
    )
    return APIResponse(data=summary.model_dump()).to_dict()
