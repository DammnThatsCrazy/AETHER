"""
Profile Composer — Assembles holistic profile from existing subsystems.

This is the core "Profile 360" aggregator. It does NOT duplicate data or logic.
It calls existing repositories and services to compose a unified view.
"""

from __future__ import annotations

import asyncio
from typing import Any, Optional

from shared.common.common import utc_now
from shared.dimension_state import DimensionEnvelope, rollup_state
from shared.graph.graph import GraphClient
from shared.cache.cache import CacheClient
from shared.scoring.trust_score import TrustScoreComposite
from shared.logger.logger import get_logger, metrics
from repositories.repos import IdentityRepository, AnalyticsRepository, ConsentRepository
from repositories.lake import (
    gold_identity, gold_market, gold_onchain, gold_social,
    silver_identity, silver_onchain, silver_social,
)
from identity.profile.resolver import ProfileResolver
from identity.profile.economic import AgentProfile360EconomicComposer
from identity.profile.agent_lineage import LineageSummaryReader, compose_agent_activity

logger = get_logger("aether.profile.composer")


def _tenant_matches(properties: dict[str, Any], tenant_id: str) -> bool:
    """Return True only for current-tenant or legacy unscoped graph rows."""
    graph_tenant = properties.get("tenant_id")
    return graph_tenant in (None, "", tenant_id)


def _vertex_to_node(vertex: Any) -> dict:
    properties = dict(getattr(vertex, "properties", {}) or {})
    vertex_id = getattr(vertex, "vertex_id", properties.get("id", ""))
    vertex_type = getattr(vertex, "vertex_type", properties.get("type", "external"))
    display_label = (
        properties.get("display_name")
        or properties.get("name")
        or properties.get("label")
        or vertex_id
    )
    return {
        "id": vertex_id,
        "type": vertex_type,
        "label": display_label,
        "trustScore": properties.get("trust_score"),
        "riskScore": properties.get("risk_score"),
        "anomalyScore": properties.get("anomaly_score"),
        "metadata": properties,
        # Profile 360 preview fields — used by the frontend to open a preview
        # card or full profile view directly from a graph node selection.
        "profile_id": vertex_id,
        "entity_type": vertex_type,
        "display_label": display_label,
        "profile_links": {
            "summary": f"/v1/profile/{vertex_id}/summary",
            "full": f"/v1/profile360/{vertex_type}/{vertex_id}",
            "drill": None,
        },
    }


def _edge_weight(properties: dict[str, Any]) -> float:
    """Edge weight from the real edge confidence when present (else 1.0)."""
    raw = properties.get("confidence")
    if raw is None:
        return 1.0
    try:
        return float(raw)
    except (TypeError, ValueError):
        return 1.0


def _edge_label(edge_type: str) -> str:
    """Human-readable label derived from the real edge type."""
    return edge_type.replace("_", " ").strip().lower() or "related"


# Edge properties safe to surface in the graph view metadata (real provenance,
# never internal bookkeeping like idempotency_key / revoked flags).
_PUBLIC_EDGE_PROPS = (
    "confidence", "provenance", "causality_class", "valid_from",
    "valid_to", "source_event_id", "confidence_tier",
)


def _edge_public_metadata(properties: dict[str, Any], tenant_id: str) -> dict:
    meta: dict[str, Any] = {"tenant_id": tenant_id}
    for key in _PUBLIC_EDGE_PROPS:
        if properties.get(key) not in (None, ""):
            meta[key] = properties[key]
    return meta


def _dimension_envelope(dimension: str, value: Any) -> DimensionEnvelope:
    """Canonical envelope for a successfully-composed dimension.

    ``ready`` when the dimension carries data; ``empty`` (honest absence) when
    it is genuinely empty — never a blank that reads as "no activity".
    """
    if value is None:
        return DimensionEnvelope(dimension=dimension, state="empty", reason_code="no_data", count=0)
    if isinstance(value, (list, dict, str)):
        size = len(value)
        if size == 0:
            return DimensionEnvelope(dimension=dimension, state="empty", reason_code="no_data", count=0)
        return DimensionEnvelope(
            dimension=dimension,
            state="ready",
            reason_code="ok",
            count=size if isinstance(value, list) else None,
        )
    return DimensionEnvelope(dimension=dimension, state="ready", reason_code="ok")


# Lineage completeness -> canonical dimension state. ``unavailable`` is a
# degradation (the dependency did not answer); ``unknown`` is honest absence of
# a measurable answer, never "no agents".
_LINEAGE_COMPLETENESS_STATE: dict[str, str] = {
    "complete": "ready",
    "partial": "partial",
    "truncated": "partial",
    "stale": "stale",
    "recomputing": "pending",
    "unknown": "insufficient_data",
    "unavailable": "degraded",
}


def _lineage_envelope(value: dict[str, Any]) -> DimensionEnvelope:
    completeness = str(value.get("completeness") or "unavailable")
    state = _LINEAGE_COMPLETENESS_STATE.get(completeness, "degraded")
    return DimensionEnvelope(
        dimension="agent_lineage",
        state=state,  # type: ignore[arg-type]
        reason_code=(
            "ok" if state == "ready"
            else "dependency_failed" if state == "degraded"
            else "awaiting_reconciliation" if state == "pending"
            else "past_freshness_sla" if state == "stale"
            else "partial_inputs"
        ),
        message=value.get("reason") or completeness,
    )


# Envelope states that represent a genuine degradation (surfaced to operators),
# as opposed to honest absence (``empty`` / ``not_applicable``) or readiness.
_DEGRADED_STATES = frozenset({"degraded", "error", "stale", "suppressed", "insufficient_data"})


def _timeline_event(event: dict, fallback_id: str) -> dict:
    properties = event.get("properties") or event.get("metadata") or {}
    return {
        "id": str(event.get("id") or event.get("event_id") or fallback_id),
        "timestamp": str(event.get("timestamp") or event.get("created_at") or ""),
        "type": str(event.get("event_type") or event.get("type") or "event"),
        "title": str(event.get("title") or event.get("event_type") or event.get("type") or "Profile event"),
        "description": str(event.get("description") or event.get("summary") or "Profile360 timeline event"),
        "severity": str(event.get("severity") or "info"),
        "entityId": event.get("entity_id") or event.get("user_id"),
        "traceId": event.get("trace_id"),
        "causalityId": event.get("causality_id"),
        "parentEventId": event.get("parent_event_id"),
        "metadata": properties if isinstance(properties, dict) else {},
    }


class ProfileComposer:
    """Composes a full profile view from existing subsystems."""

    def __init__(
        self,
        identity_repo: IdentityRepository,
        analytics_repo: AnalyticsRepository,
        consent_repo: ConsentRepository,
        graph: GraphClient,
        cache: CacheClient,
        resolver: ProfileResolver,
        lineage_reader: Optional[LineageSummaryReader] = None,
    ) -> None:
        self._identity = identity_repo
        self._analytics = analytics_repo
        self._consent = consent_repo
        self._graph = graph
        self._cache = cache
        self._resolver = resolver
        self._scorer = TrustScoreComposite()
        self._agent_economic = AgentProfile360EconomicComposer()
        # Optional: with no reader the agent-activity section degrades to
        # ``unavailable`` (null counts), it never reports zero agents.
        self._lineage_reader = lineage_reader

    async def get_full_profile(
        self,
        user_id: str,
        tenant_id: str,
        include_timeline: bool = True,
        include_graph: bool = True,
        include_intelligence: bool = True,
        include_lake: bool = True,
        include_agent_economic: bool = False,
        include_agent_lineage: bool = False,
        timeline_limit: int = 50,
        graph_depth: int = 1,
    ) -> dict:
        """Assemble a complete profile view from all subsystems.

        Each dimension is composed under isolation: a single subsystem raising
        degrades only its own dimension (to a typed default) instead of 500-ing
        the whole profile, and the failure is surfaced in an additive
        ``readiness`` block rather than silently erased.
        """
        now = utc_now().isoformat()

        async def _core() -> dict:
            profile = await self._identity.get_profile(tenant_id, user_id)
            return profile or {"user_id": user_id, "tenant_id": tenant_id, "status": "unknown"}

        unknown_core = {"user_id": user_id, "tenant_id": tenant_id, "status": "unknown"}
        # (key, coroutine factory, default-on-error, enabled)
        specs: list[tuple[str, Any, Any, bool]] = [
            ("core", _core, unknown_core, True),
            ("identifiers",
             lambda: self._resolver.get_all_identifiers(user_id, tenant_id=tenant_id), [], True),
            ("consent", lambda: self._consent.get_consent(tenant_id, user_id), None, True),
            ("timeline",
             lambda: self._compose_timeline(tenant_id, user_id, limit=timeline_limit),
             [], include_timeline),
            ("graph",
             lambda: self._compose_graph(user_id, tenant_id=tenant_id, depth=graph_depth),
             {}, include_graph),
            ("intelligence",
             lambda: self._compose_intelligence(user_id, tenant_id), {}, include_intelligence),
            ("lake", lambda: self._compose_lake_data(user_id, tenant_id), {}, include_lake),
            # Agent economic Profile360 telemetry (opt-in/additive) — human/user
            # profile responses are unchanged unless an agent route enables it.
            ("agent_economic",
             lambda: self._agent_economic.compose(
                 agent_id=user_id, tenant_id=tenant_id, limit=timeline_limit),
             {}, include_agent_economic),
            # Agent activity / delegation SUMMARY (opt-in, additive). Cohorts
            # and rows come from the cursor-paginated lineage API, never here.
            ("agent_lineage",
             lambda: compose_agent_activity(self._lineage_reader, tenant_id, user_id),
             {}, include_agent_lineage),
        ]

        active = [(k, f, d) for (k, f, d, en) in specs if en]
        results = await asyncio.gather(
            *[factory() for (_k, factory, _d) in active], return_exceptions=True
        )

        values: dict[str, Any] = {}
        envelopes: list[DimensionEnvelope] = []
        for (key, _factory, default), res in zip(active, results):
            if isinstance(res, Exception):
                logger.warning(
                    "profile360_dimension_failed",
                    extra={"dimension": key, "error": str(res)},
                )
                metrics.increment("profile_360_dimension_failed", labels={"dimension": key})
                values[key] = default
                envelopes.append(DimensionEnvelope(
                    dimension=key,
                    state="degraded",
                    reason_code="dependency_failed",
                    message=type(res).__name__,
                ))
            else:
                values[key] = res
                envelopes.append(
                    _lineage_envelope(res) if key == "agent_lineage" and isinstance(res, dict)
                    else _dimension_envelope(key, res)
                )
        # Disabled dimensions carry their default (not queried, not degraded).
        for (key, _factory, default, enabled) in specs:
            values.setdefault(key, default)

        # Canonical readiness: per-dimension DimensionEnvelopes rolled up to the
        # single worst state (a surface never looks readier than its weakest
        # dimension). degraded_dimensions surfaces only genuine degradations.
        dimension_envelopes = [e.model_dump_safe() for e in envelopes]
        degraded_dimensions = [
            payload for payload, env in zip(dimension_envelopes, envelopes)
            if env.state in _DEGRADED_STATES
        ]

        metrics.increment("profile_360_composed")
        return {
            "profile_id": user_id,
            "tenant_id": tenant_id,
            "core": values["core"],
            "identifiers": values["identifiers"],
            "consent": values["consent"] or {"status": "no_record"},
            "timeline": values["timeline"],
            "graph": values["graph"],
            "intelligence": values["intelligence"],
            "lake": values["lake"],
            "agent_economic": values["agent_economic"],
            "agent_lineage": values["agent_lineage"],
            "computed_at": now,
            "readiness": {
                "state": rollup_state(envelopes),
                "dimensions": dimension_envelopes,
                "degraded_dimensions": degraded_dimensions,
            },
            "provenance": {
                "source": "profile_360_composer",
                "subsystems_queried": [
                    "identity", "graph", "analytics", "consent",
                    "lake_gold", "trust_scorer", "agent_economic",
                    *(["agent_lineage"] if include_agent_lineage else []),
                ],
            },
        }

    async def _compose_timeline(
        self, tenant_id: str, user_id: str, limit: int = 50
    ) -> list[dict]:
        """Assemble time-ordered events from analytics."""
        events = await self._analytics.query_events(
            tenant_id, {"canonical_entity_id": user_id}, limit=limit
        )
        return [
            {
                # Projector rows carry the SDK event id and its canonical
                # occurred_at; raw record_event rows only have id/created_at.
                "event_id": e.get("event_id") or e.get("id", ""),
                "event_type": e.get("event_type", ""),
                "timestamp": e.get("occurred_at") or e.get("created_at", ""),
                "properties": e.get("properties", {}),
                "source": "analytics",
                # Who acted (shared.activity.actor); None on rows recorded
                # before the block existed, never assumed human.
                "actor": e.get("actor"),
            }
            for e in events
        ]

    async def _compose_graph(self, user_id: str, tenant_id: str, depth: int = 1, limit: int = 50) -> dict:
        """Load tenant-scoped graph context around the user.

        Kyber is an internal operator surface and can inspect all Profile360
        dimensions, but every graph read remains constrained to the active
        client/tenant. Legacy vertices without tenant metadata are surfaced and
        flagged in the alignment audit so operators can backfill them.
        """
        root = await self._graph.get_vertex(user_id)
        root_properties = dict(getattr(root, "properties", {}) or {}) if root else {"tenant_id": tenant_id}
        if root and not _tenant_matches(root_properties, tenant_id):
            logger.warning(
                "profile360_graph_root_cross_tenant",
                extra={"user_id": user_id, "tenant_id": tenant_id, "vertex_tenant": root_properties.get("tenant_id")},
            )
            return {"neighbor_count": 0, "neighbors": [], "nodes": [], "edges": [], "alignment_audit": {"cross_tenant_neighbors_excluded": 0, "legacy_unscoped_neighbors": 0}}

        neighbors = await self._graph.get_neighbors(user_id, direction="both")
        scoped_neighbors = []
        cross_tenant = 0
        legacy_unscoped = 0
        for vertex in neighbors:
            props = dict(getattr(vertex, "properties", {}) or {})
            if not _tenant_matches(props, tenant_id):
                cross_tenant += 1
                continue
            if not props.get("tenant_id"):
                legacy_unscoped += 1
            scoped_neighbors.append(vertex)

        limited = scoped_neighbors[:limit]
        scoped_ids = {v.vertex_id for v in limited}
        root_node = _vertex_to_node(root) if root else {
            "id": user_id,
            "type": "human",
            "label": user_id,
            "metadata": {"tenant_id": tenant_id},
            "profile_id": user_id,
            "entity_type": "human",
            "display_label": user_id,
            "profile_links": {
                "summary": f"/v1/profile/{user_id}/summary",
                "full": f"/v1/profile360/human/{user_id}",
                "drill": None,
            },
        }
        nodes = [root_node, *[_vertex_to_node(v) for v in limited]]
        # Real relationships: use the actual graph edge type/direction/provenance
        # rather than synthesizing a generic RELATED_TO. Only edges to in-scope
        # (tenant-aligned) neighbors are surfaced.
        raw_edges = await self._graph.get_edges(
            user_id, direction="both", include_revoked=False
        )
        edges = []
        cross_tenant_edges = 0
        for index, e in enumerate(raw_edges):
            other = e.to_vertex_id if e.from_vertex_id == user_id else e.from_vertex_id
            if other not in scoped_ids:
                continue
            props = dict(getattr(e, "properties", {}) or {})
            # An edge between two in-tenant vertices can itself carry a different
            # tenant's tenant_id on its properties. Surfacing it would relabel
            # another tenant's relationship type/provenance as this tenant's, so
            # skip any edge whose own tenant_id does not match (legacy unscoped
            # edges are allowed, mirroring the neighbor-vertex handling above).
            if not _tenant_matches(props, tenant_id):
                cross_tenant_edges += 1
                continue
            edges.append({
                "id": props.get("edge_id") or f"{e.from_vertex_id}-{e.to_vertex_id}-{e.edge_type}-{index}",
                "source": e.from_vertex_id,
                "target": e.to_vertex_id,
                "type": e.edge_type,
                "weight": _edge_weight(props),
                "label": _edge_label(e.edge_type),
                "metadata": _edge_public_metadata(props, tenant_id),
            })
        return {
            "neighbor_count": len(scoped_neighbors),
            "neighbors": [
                {"id": v.vertex_id, "type": v.vertex_type, "properties": v.properties}
                for v in limited
            ],
            "nodes": nodes,
            "edges": edges,
            "alignment_audit": {
                "cross_tenant_neighbors_excluded": cross_tenant,
                "legacy_unscoped_neighbors": legacy_unscoped,
                "cross_tenant_edges_excluded": cross_tenant_edges,
                "tenant_id": tenant_id,
                "depth": depth,
            },
        }

    async def _compose_intelligence(self, user_id: str, tenant_id: str) -> dict:
        """Aggregate risk scores and model outputs."""
        # Trust score
        score = await self._scorer.compute(entity_id=user_id, entity_type="human")

        # Gold-tier identity features
        gold_features = await gold_identity.get_metrics(
            user_id, entity_type="wallet", tenant_id=tenant_id
        )
        features = gold_features[0].get("value", {}) if gold_features else {}

        return {
            "risk_score": score.to_dict(),
            "features": features,
        }

    async def _compose_lake_data(self, user_id: str, tenant_id: str) -> dict:
        """Gather Gold-tier data across all lake domains, scoped to the tenant."""
        result: dict[str, Any] = {}
        for domain_name, repo in [
            ("identity", gold_identity),
            ("market", gold_market),
            ("onchain", gold_onchain),
            ("social", gold_social),
        ]:
            records = await repo.get_metrics(user_id, tenant_id=tenant_id)
            if records:
                result[domain_name] = [r.get("value", {}) for r in records]
        return result

    async def get_profile360_surface(
        self,
        entity_type: str,
        entity_id: str,
        tenant_id: str,
        include: Optional[list[str]] = None,
        timeline_limit: int = 250,
        graph_limit: int = 750,
    ) -> dict:
        """Return the normalized internal Kyber Profile360 surface.

        The response is intentionally broader than any future end-user profile
        surface: Kyber receives all tenant-scoped identity, system, financial,
        graph, timeline, analytics, and debug data plus an alignment audit.
        """
        include_set = set(include or [
            "identity", "system", "financial", "graph", "timeline", "analytics", "debug",
        ])
        full = await self.get_full_profile(
            user_id=entity_id,
            tenant_id=tenant_id,
            include_timeline="timeline" in include_set,
            include_graph="graph" in include_set,
            include_intelligence="analytics" in include_set or "identity" in include_set,
            include_lake="financial" in include_set or "analytics" in include_set,
            include_agent_lineage="agent_lineage" in include_set,
            timeline_limit=timeline_limit,
        )
        graph = full.get("graph") if isinstance(full.get("graph"), dict) else {}
        if "graph" in include_set and graph_limit != 50:
            graph = await self._compose_graph(entity_id, tenant_id=tenant_id, limit=graph_limit)

        timeline = [_timeline_event(e, f"{entity_id}-evt-{idx}") for idx, e in enumerate(full.get("timeline") or [])]
        core = full.get("core") or {}
        intelligence = full.get("intelligence") or {}
        lake = full.get("lake") or {}
        entity = {
            "id": entity_id,
            "type": entity_type,
            "name": core.get("name") or core.get("display_name") or entity_id,
            "displayLabel": core.get("display_name") or core.get("name") or entity_id,
            # Absence is not zero: an unknown score/timestamp is null, not a
            # fabricated 0 or the compute time. The Kyber Entity type already
            # accepts number|null / boolean|null / string|undefined and renders
            # "—"/"Unavailable"; `readiness` carries the typed per-dimension
            # absence descriptor so a real measured 0 is distinguishable from
            # "not computed".
            "createdAt": core.get("created_at"),
            "updatedAt": core.get("updated_at"),
            "health": {"status": core.get("status", "unknown"), "lastChecked": full.get("computed_at")},
            "trustScore": core.get("trust_score"),
            "riskScore": core.get("risk_score"),
            "anomalyScore": core.get("anomaly_score"),
            "needsHelp": core.get("needs_help"),
            "tags": core.get("tags", []),
            "readiness": full.get("readiness"),
            "metadata": core,
        }
        sections = {
            "identity": [{"id": "identity", "title": "Identity and consent", "data": {"core": core, "identifiers": full.get("identifiers"), "consent": full.get("consent")}}],
            "system": [{"id": "system", "title": "System and automation context", "data": {"agents": full.get("agents", []), "behavior": full.get("behavior", {})}}],
            "financial": [{"id": "financial", "title": "Financial and lake context", "data": lake}],
            "analytics": [{"id": "analytics", "title": "Intelligence and behavioral analytics", "data": intelligence}],
            # Opt-in summary only (``include=["agent_lineage"]``); never rows.
            "agent_lineage": [{"id": "agent_lineage", "title": "Agent activity and delegation summary", "data": full.get("agent_lineage") or {}}],
            "debug": [{"id": "alignment", "title": "Tenant and graph alignment audit", "data": {"tenant_id": tenant_id, "surface": "kyber_internal", "graph": graph.get("alignment_audit", {})}}],
        }
        return {
            "entity": entity,
            "tenant_id": tenant_id,
            "surface": "kyber_internal",
            "visibility": "internal_full",
            "sections": {key: value for key, value in sections.items() if key in include_set},
            "timeline": timeline if "timeline" in include_set else [],
            "graph": {"nodes": graph.get("nodes", []), "edges": graph.get("edges", [])} if "graph" in include_set else {"nodes": [], "edges": []},
            "raw": full,
            "alignment_audit": {
                "tenant_id": tenant_id,
                "entity_type": entity_type,
                "entity_id": entity_id,
                "kyber_internal_full_surface": True,
                "end_user_surface_requires_redaction": True,
                "graph": graph.get("alignment_audit", {}),
                "sections_returned": sorted(include_set),
            },
        }


    async def get_timeline(
        self,
        user_id: str,
        tenant_id: str,
        limit: int = 100,
        offset: int = 0,
        event_type: Optional[str] = None,
        automation: Optional[str] = None,
    ) -> list[dict]:
        """Get paginated timeline for a user.

        ``automation`` keeps one automation class (``shared.activity.actor``),
        matched in the event query itself, so ``limit`` counts only matching
        events; ``"not_recorded"`` keeps rows written before the class was
        stored.
        """
        filters: dict = {"canonical_entity_id": user_id}
        if event_type:
            filters["event_type"] = event_type
        if automation is not None:
            filters["automation"] = None if automation == "not_recorded" else automation
        return await self._analytics.query_events(tenant_id, filters, limit=limit)

    async def get_provenance(
        self, user_id: str, field: str = "", *, tenant_id: Optional[str]
    ) -> dict:
        """Get provenance info for a profile field or entity, scoped to a tenant."""
        # Lake Silver records show source/source_tag for each data point
        identity_records = await silver_identity.get_entity(user_id, "wallet", tenant_id=tenant_id)
        onchain_records = await silver_onchain.get_entity(user_id, "wallet", tenant_id=tenant_id)
        social_records = await silver_social.get_entity(user_id, "wallet", tenant_id=tenant_id)

        return {
            "entity_id": user_id,
            "sources": {
                "identity": [
                    {"source": r.get("source", ""), "source_tag": r.get("source_tag", ""), "updated_at": r.get("updated_at", "")}
                    for r in identity_records
                ],
                "onchain": [
                    {"source": r.get("source", ""), "source_tag": r.get("source_tag", ""), "updated_at": r.get("updated_at", "")}
                    for r in onchain_records
                ],
                "social": [
                    {"source": r.get("source", ""), "source_tag": r.get("source_tag", ""), "updated_at": r.get("updated_at", "")}
                    for r in social_records
                ],
            },
        }
