"""Location-fact write authority: one governed path from observation to graph (C3).

Every producer (network egress, commerce address, context capsule, declared
address) calls :func:`record_location_fact`. In order:

1. **Gate.** The tenant must have enabled this source in its location policy,
   and the subject must hold a granted ``location`` consent. Otherwise nothing
   is written; the outcome names the reason.
2. **Coarsen.** The graph copy is always country / region / city. The stored
   copy keeps finer detail only when the tenant opted in to fine detail.
3. **Store.** The location store (a read model) is upserted in place by a
   deterministic ``location_id`` (tenant, subject, role, region), so a repeat
   observation refreshes one row instead of creating many.
4. **Supersede.** For a single-valued role (residence, egress, billing, ...), the
   subject's previous active fact for that role is closed, and its graph edge
   expired. Multi-valued roles (shipping addresses, venues, trips) accumulate.
5. **Graph.** A platform-owned ``Region`` vertex is created once per place
   (shared by all tenants, no personal data). The tenant-owned ``LOCATED_AT`` /
   ``UNDER_JURISDICTION`` edges are applied through ``GraphMutationGateway``, so
   the ledger, and therefore history, carries every location change.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from dataclasses import dataclass, field
from typing import Any, Optional

from graph.geo.location_edges import build_location_edge_intents
from graph.geo.location_facts import LocationFactRepository, location_fact_repo
from graph.geo.location_policy import (
    LOCATION_CONSENT_PURPOSE,
    LOCATION_SOURCES,
    TenantLocationPolicyRepository,
    coarsen,
)
from shared.geo.models import LocationFact, Region
from shared.temporal.instant import coerce_utc_lenient
from shared.logger.logger import get_logger

logger = get_logger("aether.geo.location_authority")

PLATFORM_OWNER = "platform"
LOCATION_ACTOR = "location_fact_authority"
RESOLVER_VERSION = "c3-1"

# What an observation of each role means about the subject (never upgraded:
# a network exit is not presence, a billing address is not residence).
OBSERVATION_SEMANTICS: dict[str, str] = {
    "network_egress": "network_exit",
    "agent_execution_region": "execution_region",
    "observed_presence": "presence",
    "shipping_address": "delivery_destination",
    "billing_address": "billing_registration",
    "declared_address": "self_declared",
    "likely_residence": "inferred_residence",
    "primary_residence": "declared_residence",
    "workplace": "declared_workplace",
    "commercial_destination": "commercial_visit",
    "venue_association": "venue_visit",
    "trip_destination": "trip_destination",
    "organization_registered": "registration",
}
CONFLICT_STATES = ("none", "superseded_disagreement")

# Default confidence by source when the producer gives none.
SOURCE_CONFIDENCE: dict[str, float] = {
    "network_egress": 0.5,
    "context_capsule": 0.6,
    "commerce_address": 0.8,
    "declared_address": 0.9,
    "agent_execution": 0.5,
}

# How long a fact of each role stays "fresh" after it was last seen (days).
FRESHNESS_DAYS: dict[str, int] = {"network_egress": 30, "observed_presence": 30,
                                  "agent_execution_region": 30}
DEFAULT_FRESHNESS_DAYS = 365

# Roles a subject has one current value for; a new value supersedes the old.
SINGLE_VALUED_ROLES = frozenset({
    "network_egress", "likely_residence", "primary_residence", "declared_address",
    "billing_address", "workplace", "organization_registered", "agent_execution_region",
    "observed_presence",
})


# ── Canonical place ids (platform-owned Region vertices) ─────────────────────

def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")


def country_region(country_code: str, name: Optional[str] = None) -> Region:
    code = country_code.strip().upper()
    return Region(region_id=f"geo:country:{code}", region_type="country",
                  name=name or code, country_code=code, geo_reference=code)


def admin_region(country_code: str, region_code: str, name: Optional[str] = None) -> Region:
    country = country_code.strip().upper()
    code = region_code.strip().upper()
    iso = code if code.startswith(f"{country}-") else f"{country}-{code}"
    return Region(region_id=f"geo:admin_region:{iso}", region_type="admin_region",
                  name=name or iso, country_code=country,
                  parent_region_id=f"geo:country:{country}", geo_reference=iso)


def city_region(country_code: str, city: str, region_code: Optional[str] = None) -> Region:
    country = country_code.strip().upper()
    parent = (admin_region(country, region_code).region_id if region_code
              else f"geo:country:{country}")
    scope = parent.split(":", 2)[2]
    return Region(region_id=f"geo:city:{scope}:{_slug(city)}", region_type="city",
                  name=city.strip(), country_code=country, parent_region_id=parent)


def finest_region(country: Optional[str], region: Optional[str] = None,
                  city: Optional[str] = None) -> Optional[Region]:
    """The finest of country / admin region / city the inputs support."""
    if not country:
        return None
    if city:
        return city_region(country, city, region)
    if region:
        return admin_region(country, region)
    return country_region(country)


def location_id_for(tenant_id: str, subject_id: str, role: str, region_id: str) -> str:
    digest = hashlib.sha256(f"{tenant_id}\0{subject_id}\0{role}\0{region_id}".encode()).hexdigest()
    return f"loc_{digest[:32]}"


# ── Outcome ──────────────────────────────────────────────────────────────────

def _observed_instant(row: dict) -> Optional[datetime]:
    """When a stored fact was observed, as an aware UTC instant (None when unknown)."""
    raw = row.get("observed_at") or row.get("valid_from")
    if not raw:
        return None
    try:
        return coerce_utc_lenient(raw)
    except (TypeError, ValueError):
        return None


@dataclass
class LocationRecordOutcome:
    recorded: bool
    reason: Optional[str] = None
    location_id: Optional[str] = None
    stored_precision: Optional[str] = None
    graph_precision: Optional[str] = None
    superseded: list[str] = field(default_factory=list)
    graph_edges: int = 0
    unchanged: bool = False
    #: True when this write made the fact active (it was absent, revoked or
    #: superseded before), so whoever wrote it may later retract it.
    created: bool = False
    #: Set when this observation is older than the subject's current value
    #: for a single-valued role: it is kept as history (superseded by that
    #: newer fact) instead of replacing it.
    superseded_by: Optional[str] = None


async def _consent_receipt(tenant_id: str, subject_id: str) -> Optional[str]:
    """The granted ``location`` consent receipt id for the subject, else None."""
    from governance.consent.authority import evaluate_consent_with_receipt

    result = await evaluate_consent_with_receipt(
        tenant_id, subject_id, None, LOCATION_CONSENT_PURPOSE)
    if not result.allowed:
        return None
    return result.receipt_id or "granted"


def freshness_state(row: dict, *, now: Any = None) -> str:
    """``fresh`` / ``stale`` from when a stored fact was last seen (read-time)."""
    from datetime import datetime, timedelta, timezone

    from shared.temporal.instant import assume_utc

    raw = row.get("last_recorded_at") or row.get("observed_at") or row.get("first_recorded_at")
    if not raw:
        return "unknown"
    try:
        seen = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return "unknown"
    if seen.tzinfo is None:
        seen = assume_utc(seen)
    now = now or datetime.now(timezone.utc)
    window = FRESHNESS_DAYS.get(str(row.get("role") or ""), DEFAULT_FRESHNESS_DAYS)
    return "fresh" if now - seen <= timedelta(days=window) else "stale"


async def _ensure_region_vertex(client: Any, gateway: Any, region: Region) -> None:
    from shared.graph.graph import Vertex, VertexType
    from shared.graph.mutation_intents import vertex_intent

    if await client.get_vertex(region.region_id) is not None:
        return
    props = {"tenant_id": PLATFORM_OWNER, "region_type": region.region_type, "name": region.name}
    for key in ("country_code", "parent_region_id", "geo_reference"):
        if getattr(region, key):
            props[key] = getattr(region, key)
    await gateway.apply(vertex_intent(
        Vertex(vertex_type=VertexType.REGION, vertex_id=region.region_id, properties=props),
        operation="node_created",
        tenant_id=PLATFORM_OWNER,
        actor_id=LOCATION_ACTOR,
        idempotency_key=f"geo_region:{region.region_id}",
    ))


def _edge_targets(row: dict) -> list[tuple[Any, str]]:
    """The (edge type, destination) pairs a location fact projects."""
    from shared.graph.graph import EdgeType

    targets = []
    if (row.get("region") or {}).get("region_id"):
        targets.append((EdgeType.LOCATED_AT, row["region"]["region_id"]))
    if (row.get("jurisdiction") or {}).get("jurisdiction_id"):
        targets.append((EdgeType.UNDER_JURISDICTION, row["jurisdiction"]["jurisdiction_id"]))
    return targets


async def _expire_edges(gateway: Any, tenant_id: str, subject_id: str, row: dict,
                        keep: frozenset = frozenset(), reason: str = "location_superseded") -> None:
    """Revoke the superseded fact's edges, except those another active fact still needs.

    A graph edge is keyed by subject, destination and type, not by role, so a
    shipping and a billing address in the same city share one ``LOCATED_AT``
    edge; moving only billing must leave it for shipping (``keep``).
    """
    from shared.graph.mutation_intents import revocation_intent

    for edge_type, to_id in _edge_targets(row):
        if (edge_type, to_id) in keep:
            continue
        await gateway.apply(revocation_intent(
            from_vertex_id=subject_id, to_vertex_id=to_id, edge_type=edge_type,
            reason=reason, tenant_id=tenant_id, operation="edge_expired",
        ))


async def record_location_fact(
    fact: LocationFact,
    *,
    source: str,
    store: Optional[LocationFactRepository] = None,
    graph_client: Any = None,
    gateway: Any = None,
    policies: Optional[TenantLocationPolicyRepository] = None,
    consent_subject_ids: Optional[list[str]] = None,
    agent_deployment_id: Optional[str] = None,
) -> LocationRecordOutcome:
    """Gate, coarsen, store, supersede and project one location observation.

    ``agent_deployment_id``: for an agent subject recorded by the
    ``agent_execution`` source, the validated deployment whose registration
    stands in for consent (an agent is not a data subject).

    ``consent_subject_ids`` are extra identifiers the subject's ``location``
    consent may be recorded under (an SDK user id that resolves to the
    canonical entity the fact is keyed by). Consent under any of them, or under
    the entity id itself, allows the write.
    """
    if source not in LOCATION_SOURCES:
        raise ValueError(f"unknown location source {source!r}")
    tenant_id, subject_id = fact.tenant_id, fact.subject_id
    if not subject_id:
        return LocationRecordOutcome(False, "no_subject")

    policy = await (policies or TenantLocationPolicyRepository()).for_tenant(tenant_id)
    if source not in policy.enabled_sources:
        return LocationRecordOutcome(False, "source_not_enabled")
    from graph.geo.location_policy import SOURCE_AGENT_EXECUTION

    if fact.subject_type == "agent" or source == SOURCE_AGENT_EXECUTION:
        # A registered agent's execution place is infrastructure, not a
        # person's location: no person's consent applies, and the right to
        # record it is the tenant's own deployment registration. This path
        # writes only agent subjects in the agent execution role.
        if (fact.subject_type != "agent" or source != SOURCE_AGENT_EXECUTION
                or fact.role != "agent_execution_region" or not agent_deployment_id):
            return LocationRecordOutcome(False, "agent_location_not_authorized")
        rights_ref = f"agent_deployment:{agent_deployment_id}"
    else:
        consent_ids = [subject_id, *[i for i in (consent_subject_ids or []) if i and i != subject_id]]
        rights_ref = None
        for cid in consent_ids:
            rights_ref = await _consent_receipt(tenant_id, cid)
            if rights_ref:
                break
        if not rights_ref:
            return LocationRecordOutcome(False, "location_consent_missing")
    fact = fact.model_copy(update={
        "confidence": fact.confidence if fact.confidence is not None else SOURCE_CONFIDENCE.get(source),
        "observation_semantics": fact.observation_semantics or OBSERVATION_SEMANTICS.get(fact.role),
        "resolver_version": RESOLVER_VERSION,
        # The authority's policy, consent and coarsening checks are the
        # validation every admitted fact passed; a source's own validator wins.
        "validation_version": fact.validation_version or f"{LOCATION_ACTOR}.{RESOLVER_VERSION}",
        "policy_version": policy.updated_at or "default",
        "rights_ref": rights_ref,
        "conflict_state": "none",
    })

    graph_fact = coarsen(fact)
    stored_fact = fact if policy.fine_detail_enabled else graph_fact
    if graph_fact.region is None and graph_fact.jurisdiction is None:
        return LocationRecordOutcome(False, "no_coarse_location")

    anchor = (graph_fact.region.region_id if graph_fact.region is not None
              else graph_fact.jurisdiction.jurisdiction_id)
    location_id = location_id_for(tenant_id, subject_id, fact.role, anchor)
    stored_fact = stored_fact.model_copy(update={"location_id": location_id})
    graph_fact = graph_fact.model_copy(update={"location_id": location_id})

    store = store or location_fact_repo
    existing = await store.find_by_id(location_id)
    was_active = bool(existing and existing.get("lifecycle_state") == "active")
    await store.record(stored_fact, actor_id=LOCATION_ACTOR)
    outcome = LocationRecordOutcome(
        True, location_id=location_id, stored_precision=stored_fact.precision_class,
        graph_precision=graph_fact.precision_class, unchanged=was_active, created=not was_active,
    )

    from shared.graph.graph import get_graph_client
    from shared.graph.mutation_gateway import GraphMutationGateway

    client = graph_client or get_graph_client()
    gateway = gateway or GraphMutationGateway(graph_client=client)

    if fact.role in SINGLE_VALUED_ROLES:
        active = await store.active_facts_for_subject(
            tenant_id, fact.subject_type or "entity", subject_id)
        same_role = [row for row in active
                     if row.get("role") == fact.role and row.get("location_id") != location_id]
        incoming_at = _observed_instant(stored_fact.model_dump(mode="json"))
        newer = [row for row in same_role
                 if incoming_at is not None
                 and (seen := _observed_instant(row)) is not None and seen > incoming_at]
        if newer:
            # A late-arriving observation older than the current value: keep
            # it as history, superseded by the newest, and leave the current
            # value (and its graph edges) alone.
            newest = max(newer, key=lambda r: _observed_instant(r))
            await store.supersede(location_id, superseded_by=newest["location_id"],
                                  tenant_id=tenant_id)
            await store.update(location_id, {"tenant_id": tenant_id,
                                             "conflict_state": "late_observation"})
            outcome.superseded_by = newest["location_id"]
            outcome.unchanged = False
            return outcome
        replaced = same_role
        replaced_ids = {row["location_id"] for row in replaced}
        # Edges still needed by every fact that stays active (other roles, and
        # the new fact itself), so a shared edge is not revoked from under them.
        keep = frozenset(
            target
            for row in [*(r for r in active if r.get("location_id") not in replaced_ids),
                        graph_fact.model_dump(mode="json")]
            for target in _edge_targets(row)
        )
        for row in replaced:
            await store.supersede(row["location_id"], superseded_by=location_id,
                                  tenant_id=tenant_id)
            await _expire_edges(gateway, tenant_id, subject_id, row, keep)
            outcome.superseded.append(row["location_id"])
        if outcome.superseded:
            # The previous value disagreed; the newer one won. Say so on the fact.
            await store.update(location_id, {"tenant_id": tenant_id,
                                             "conflict_state": "superseded_disagreement"})

    if was_active and existing.get("graph_projected_at"):
        # Same place seen again and its edges were already written: refreshed
        # in the store, no graph churn. Without the marker an earlier attempt
        # stopped before projecting, so the (idempotent) graph writes run again.
        return outcome
    outcome.unchanged = False

    if graph_fact.region is not None:
        await _ensure_region_vertex(client, gateway, graph_fact.region)
    intents = build_location_edge_intents(
        graph_fact, tenant_id=tenant_id, subject_id=subject_id,
        subject_kind=fact.subject_type or "entity",
        valid_from=fact.valid_from or fact.observed_at, valid_to=fact.valid_to,
    )
    for intent in intents:
        await gateway.apply(intent)
    outcome.graph_edges = len(intents)
    from datetime import datetime, timezone

    # Only now is the projection complete; a failure above leaves no marker.
    await store.update(location_id, {"tenant_id": tenant_id,
                                     "graph_projected_at": datetime.now(timezone.utc).isoformat()})
    return outcome


async def retract_location_fact(
    tenant_id: str,
    location_id: str,
    *,
    reason: str,
    actor_id: str = LOCATION_ACTOR,
    store: Optional[LocationFactRepository] = None,
    graph_client: Any = None,
    gateway: Any = None,
) -> bool:
    """Withdraw one fact its writer created (e.g. an import rollback).

    The row is soft-revoked (kept, never deleted) and its graph edges expire,
    except an edge another active fact of the same subject still needs. A fact
    that is no longer active, or belongs to another tenant, is left alone.
    Facts it superseded stay superseded; a new observation re-establishes them.
    """
    store = store or location_fact_repo
    row = await store.find_by_id(location_id)
    if not row or row.get("lifecycle_state") != "active" or row.get("tenant_id") != tenant_id:
        return False
    await store.revoke(location_id, actor_id=actor_id, reason=reason, tenant_id=tenant_id)
    subject_id = row.get("subject_id")
    remaining = await store.active_facts_for_subject(
        tenant_id, row.get("subject_type") or "entity", subject_id)
    keep = frozenset(t for r in remaining if r.get("location_id") != location_id
                     for t in _edge_targets(r))
    if gateway is None:
        from shared.graph.graph import get_graph_client
        from shared.graph.mutation_gateway import GraphMutationGateway

        gateway = GraphMutationGateway(graph_client=graph_client or get_graph_client())
    await _expire_edges(gateway, tenant_id, subject_id, row, keep, reason=reason)
    return True


__all__ = [
    "LocationRecordOutcome",
    "OBSERVATION_SEMANTICS",
    "SINGLE_VALUED_ROLES",
    "freshness_state",
    "admin_region",
    "city_region",
    "country_region",
    "finest_region",
    "location_id_for",
    "retract_location_fact",
    "record_location_fact",
]
