"""Location producers: each source's input -> one governed LocationFact (C3).

Four sources, one authority (:func:`graph.geo.location_authority.record_location_fact`):

* **Network egress** — the coarse country / region / city the ingestion IP
  lookup already derived (``server_context``). Role ``network_egress``: where the
  network exit was, never where the person was.
* **Commerce address** — billing or shipping country / region / city from a
  provider order. Street and postcode are never read.
* **Declared address** — a country / region / city a tenant imported or a
  profile declared (``declared_address``).
* **Context capsule** — an SDK capsule observation, mapped by the existing
  ``context_capsule_semantics`` rule set (never finer than a coarse cell).

Every location fact is keyed by the canonical entity, so all sources describe
the same subject Profile 360 and Geographic 360 read.
"""

from __future__ import annotations

import time
from datetime import datetime
from collections import OrderedDict
from typing import Any, Optional

from governance.consent.erasure_fence import holds_back_erased
from graph.geo.location_authority import (
    LocationRecordOutcome,
    finest_region,
    record_location_fact,
)
from graph.geo.location_policy import (
    SOURCE_COMMERCE_ADDRESS,
    SOURCE_CONTEXT_CAPSULE,
    SOURCE_DECLARED_ADDRESS,
    SOURCE_NETWORK_EGRESS,
    TenantLocationPolicyRepository,
)
from shared.geo.coarse_address import coarse_address
from shared.geo.models import LocationFact
from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.geo.location_producers")

ADDRESS_ROLES = frozenset({"billing_address", "shipping_address", "declared_address"})


def _fact(tenant_id: str, subject_id: str, role: str, coarse: dict, *, provider: str,
          observed_at: Any = None, source_record_id: Optional[str] = None,
          evidence: Optional[list[str]] = None, subject_type: str = "entity") -> Optional[LocationFact]:
    region = finest_region(coarse.get("country"), coarse.get("region"), coarse.get("city"))
    if region is None:
        return None
    precision = {"country": "country", "admin_region": "region", "city": "city"}[region.region_type]
    return LocationFact(
        location_id="pending", tenant_id=tenant_id, subject_type=subject_type, subject_id=subject_id,
        role=role, precision_class=precision, region_type=region.region_type, region=region,
        observed_at=observed_at, valid_from=observed_at, provider=provider,
        source_observation_id=source_record_id, evidence_refs=list(evidence or []),
    )


# ── Network egress (stream consumer) ────────────────────────────────────────

#: The coarse-address + finest-region normalizer that turns the enricher's
#: lookup into a network-egress location fact.
NETWORK_EGRESS_NORMALIZATION_VERSION = "network_egress_location_fact.v1"

class _RecentSeen:
    """Bounded per-process memory of each subject's last stored place.

    A visitor's events mostly repeat one network place; the authority would
    refresh the same row each time. This skips an event only when its place
    is the subject's last stored place, seen within ``ttl`` seconds. A move
    to another place, and a move back (A, B, A), is always recorded.
    """

    def __init__(self, size: int = 50_000, ttl: float = 3600.0) -> None:
        self._data: OrderedDict[tuple, tuple[tuple, float, Optional[str]]] = OrderedDict()
        self._size, self._ttl = size, ttl

    def seen(self, key: tuple) -> bool:
        return self.seen_location(key) is not False

    def seen_location(self, key: tuple) -> "Optional[str] | bool":
        """``False`` when ``key`` is not the subject's fresh last place; else
        the stored fact's ``location_id`` (``None`` if it was not given)."""
        subject, place = key[:2], key[2:]
        entry = self._data.get(subject)
        if entry is not None and entry[0] == place and time.monotonic() - entry[1] < self._ttl:
            self._data.move_to_end(subject)
            return entry[2]
        return False

    def forget(self, key: tuple) -> None:
        """Drop the subject's remembered place (for example once consent is gone)."""
        self._data.pop(key[:2], None)

    def mark(self, key: tuple, location_id: Optional[str] = None) -> None:
        """Remember ``key`` only once its place is stored, so an event that
        arrived before its person resolved (or was refused) does not hide the
        same place on the person's next event."""
        subject, place = key[:2], key[2:]
        self._data[subject] = (place, time.monotonic(), location_id)
        self._data.move_to_end(subject)
        while len(self._data) > self._size:
            self._data.popitem(last=False)


_recent = _RecentSeen()


async def _link_suppressed_observation(tenant_id: str, location_id: Any, event_id: Any) -> None:
    """A suppressed repeat still happened at the stored place: link its event.

    One row update (``observation_ids``), with no re-projection, so lineage
    can find where this event happened. Best-effort: a failure loses only
    the link, never the event.
    """
    if not (isinstance(location_id, str) and location_id and isinstance(event_id, str) and event_id):
        return
    try:
        from graph.geo.location_facts import LocationFactRepository

        await LocationFactRepository().link_observation(location_id, event_id, tenant_id=tenant_id)
    except Exception:  # noqa: BLE001
        metrics.increment("location_observation_link_failed_total")


async def _person_location_consent(tenant_id: str, user_id: str) -> bool:
    """Whether the person's ``location`` consent stands now, by the authority.

    The same identifiers ``record_location_fact`` accepts: the SDK user id,
    then the canonical entity it resolves to. A cached place is no licence to
    link a new event to it: withdrawal advances the consent state but leaves
    the stored row active, so the link must re-ask. Fails closed.
    """
    try:
        from graph.geo.location_authority import _consent_receipt

        if await _consent_receipt(tenant_id, user_id):
            return True
        from identity.identity.profile_identity import canonical_entity_for_sdk_user

        entity_id = await canonical_entity_for_sdk_user(tenant_id, user_id)
        return bool(entity_id and entity_id != user_id and await _consent_receipt(tenant_id, entity_id))
    except Exception:  # noqa: BLE001 - fail closed
        return False


def _acting_agent(payload: dict) -> Optional[str]:
    """The agent that sent this event on the person's behalf, when it says so."""
    marker = payload.get("validated_agent_deployment")
    if isinstance(marker, dict):
        for key in ("agent_id", "agentId"):
            if isinstance(marker.get(key), str) and marker[key].strip():
                return marker[key].strip()
    agent = payload.get("agent_id")
    return agent.strip() if isinstance(agent, str) and agent.strip() else None


async def record_network_egress(payload: dict, tenant_id: str) -> Optional[LocationRecordOutcome]:
    """Network egress location for the event's identified user, when allowed."""
    context = payload.get("server_context")
    user_id = payload.get("user_id")
    if not isinstance(context, dict) or not isinstance(user_id, str) or not user_id.strip():
        return None
    coarse = coarse_address({"country": context.get("country_code"),
                             "region": context.get("region_code"), "city": context.get("city")})
    if coarse is None:
        return None
    policy = await TenantLocationPolicyRepository().for_tenant(tenant_id)
    if SOURCE_NETWORK_EGRESS not in policy.enabled_sources:
        return None  # cheap exit before identity and consent reads
    if _acting_agent(payload):
        # An agent acting for the person sent this event: the network place is
        # the agent's infrastructure (often a datacenter), not where the person
        # is, so it is neither the person's network place nor their risk.
        metrics.increment("location_network_egress_skipped_total", labels={"reason": "agent_actor"})
        return None
    key = (tenant_id, user_id, coarse["country"], coarse["region"], coarse["city"])
    if (stored := _recent.seen_location(key)) is not False:
        if await _person_location_consent(tenant_id, user_id):
            await _link_suppressed_observation(tenant_id, stored, payload.get("event_id"))
        else:
            # Consent is gone: link nothing, and forget the place so the next
            # event goes through the authority's full check.
            _recent.forget(key)
            metrics.increment("location_observation_link_skipped_total", labels={"reason": "consent"})
        return None
    from identity.identity.profile_identity import canonical_entity_for_sdk_user

    entity_id = await canonical_entity_for_sdk_user(tenant_id, user_id)
    if not entity_id:
        return None
    fact = _fact(tenant_id, entity_id, "network_egress", coarse,
                 provider=str(context.get("provider") or "network_geo"),
                 observed_at=payload.get("timestamp") or payload.get("received_at"),
                 source_record_id=payload.get("event_id"))
    if fact is None:
        return None
    event_id = payload.get("event_id")
    # Transformation lineage: which normalizer produced the fact, and the raw
    # SDK event record it was normalized from.
    fact = fact.model_copy(update={
        "normalization_version": NETWORK_EGRESS_NORMALIZATION_VERSION,
        "raw_record_ref": f"sdk_event:{event_id}" if isinstance(event_id, str) and event_id else None,
    })
    outcome = await record_location_fact(fact, source=SOURCE_NETWORK_EGRESS,
                                         consent_subject_ids=[user_id])
    if outcome is not None and outcome.recorded:
        if not getattr(outcome, "superseded_by", None):
            # A late observation is kept only as history: the current place is
            # unchanged, so it must not stand in the cache as the last place.
            _recent.mark(key, getattr(outcome, "location_id", None))
        # The same server lookup can carry a datacenter indicator: once the
        # place is recorded under the tenant's policy and the person's consent,
        # that indicator becomes the person's geographic risk, citing this event.
        from intelligence.risk360.assessment_producer import assess_network_egress_risk

        await assess_network_egress_risk(tenant_id=tenant_id, entity_id=entity_id, payload=payload)
        await record_egress_place_timezone(outcome.location_id, payload)
        await record_location_activity(tenant_id, entity_id, outcome.location_id, payload)
    return outcome


#: Prefix of the source provider for a place timezone the network geo lookup
#: asserted (``network_geo.<provider>``, e.g. ``network_geo.maxmind_geolite2``).
EGRESS_PLACE_TIMEZONE_PROVIDER_PREFIX = "network_geo"


async def record_egress_place_timezone(location_id: Optional[str], payload: dict) -> Optional[dict]:
    """The geo provider's timezone for the network-egress place it located.

    The server's IP lookup that produced the place can also name the place's
    IANA zone (``server_context.time_zone``, e.g. MaxMind
    ``location.time_zone``). That is the same source asserting a property of
    the same place, so it is recorded for the exact canonical location fact,
    effective from the event's time and citing the event; a repeat of a zone
    this source already asserts for the place is not recorded again. The device's own
    zone (``context.timezone``) is never asserted for the place: behind a VPN
    or proxy the device and the egress place are in different zones. Missing
    or invalid zones and authority errors record nothing; they never fail
    ingestion.
    """
    server = payload.get("server_context") if isinstance(payload, dict) else None
    event_id = payload.get("event_id") if isinstance(payload, dict) else None
    zone = server.get("time_zone") if isinstance(server, dict) else None
    provider = server.get("provider") if isinstance(server, dict) else None
    if (
        not location_id
        or not isinstance(zone, str)
        or not zone.strip()
        or not isinstance(provider, str)
        or not provider.strip()
        or not isinstance(event_id, str)
        or not event_id.strip()
    ):
        return None
    observed = _parse_instant(payload.get("timestamp") or payload.get("received_at"))
    if observed is None:
        return None
    try:
        from graph.geo.temporal_timezone import (
            TimezoneSourceAssertion,
            geo_temporal_timezone_authority,
        )

        source_provider = f"{EGRESS_PLACE_TIMEZONE_PROVIDER_PREFIX}.{provider.strip()}"
        # A repeat of a zone this source already asserts for the place adds no
        # fact; recording it again would only grow the location's assertions
        # until the bounded read gives up.
        covering = await geo_temporal_timezone_authority.open_assertion_covering(
            location_id=location_id, timezone_id=zone.strip(), source_provider=source_provider,
        )
        if covering is not None:
            return covering
        return await geo_temporal_timezone_authority.record_source_assertion(
            location_id=location_id,
            assertion=TimezoneSourceAssertion(
                timezone_id=zone.strip(),
                source_provider=source_provider,
                source_record_id=event_id.strip(),
                evidence_refs=(event_id.strip(),),
                observed_at=observed,
                effective_from=observed,
            ),
        )
    except Exception as exc:  # noqa: BLE001 - a timezone assertion never fails ingestion
        logger.warning("egress place timezone assertion failed: %s", type(exc).__name__)
        return None


#: Gold temporal heatmap metric for activity recorded at one canonical place.
LOCATION_ACTIVITY_METRIC_PREFIX = "location_activity"
LOCATION_ACTIVITY_SOURCE_TAG = "graph.geo.network_egress_activity"
#: The same observations binned in the place's own local time (its zone at
#: the event's instant, so daylight saving is applied per event). Readers of
#: the UTC bins must skip these rows (``is_place_local_activity_row``).
LOCATION_ACTIVITY_LOCAL_METRIC_PREFIX = "location_activity_local"
#: Source events remembered per bin so a redelivered event never counts twice.
LOCATION_ACTIVITY_EVENT_MEMORY = 200
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


async def record_location_activity(
    tenant_id: str, entity_id: str, location_id: Optional[str], payload: dict
) -> Optional[dict]:
    """Count the recorded place observation in its UTC weekday/hour bin.

    One Gold ``temporal_heatmap`` row per (entity, canonical location fact,
    UTC weekday, UTC hour). The row names the exact ``location_id`` it counts,
    and the event that was counted; a redelivered event is not counted again.
    The count is of recorded place observations (the producer records at most
    one per person, place and hour), not raw event volume. Errors record
    nothing and never fail ingestion.
    """
    event_id = payload.get("event_id") if isinstance(payload, dict) else None
    if (
        not tenant_id
        or not entity_id
        or not location_id
        or not isinstance(event_id, str)
        or not event_id.strip()
    ):
        return None
    observed = _parse_instant(payload.get("timestamp") or payload.get("received_at"))
    if observed is None:
        return None
    from datetime import timezone

    observed = observed.astimezone(timezone.utc)
    day = _WEEKDAYS[observed.weekday()]
    hour = observed.hour
    metric_name = f"{LOCATION_ACTIVITY_METRIC_PREFIX}:{location_id}:{day}:{hour:02d}"
    await _record_place_local_activity(tenant_id, entity_id, location_id, event_id.strip(), observed, payload)
    try:
        from repositories.lake import gold_temporal_heatmap

        # One atomic statement counts the event and remembers it, so
        # concurrent observations in the same bin never overwrite each other
        # and a redelivered event is not counted again.
        return await gold_temporal_heatmap.increment_counted_event(
            metric_name=metric_name,
            entity_id=entity_id,
            entity_type="entity",
            tenant_id=tenant_id,
            event_id=event_id.strip(),
            value={"location_id": location_id, "day_of_week": day, "hour_utc": hour},
            dimensions={"location_id": location_id, "day_of_week": day, "hour_utc": hour},
            source_tag=LOCATION_ACTIVITY_SOURCE_TAG,
            count_field="activity_count",
            event_memory=LOCATION_ACTIVITY_EVENT_MEMORY,
        )
    except Exception:  # noqa: BLE001 - activity density is best-effort
        logger.warning("location activity materialization failed", exc_info=True)
        return None


def is_place_local_activity_row(row: Any) -> bool:
    """Whether a Gold heatmap row is a place-local bin, not a UTC bin."""
    if not isinstance(row, dict):
        return False
    name = row.get("metric_name")
    value = row.get("value") if isinstance(row.get("value"), dict) else {}
    return (isinstance(name, str) and name.startswith(f"{LOCATION_ACTIVITY_LOCAL_METRIC_PREFIX}:")) or (
        "hour_local" in value and "hour_utc" not in value
    )


async def _record_place_local_activity(
    tenant_id: str, entity_id: str, location_id: str, event_id: str,
    observed: datetime, payload: dict,
) -> Optional[dict]:
    """Count the observation in the place's local weekday/hour.

    The zone is the one the same network lookup named for the place
    (``server_context.time_zone``), never the device's: behind a VPN the two
    differ. No valid zone records nothing; the UTC bin still counts.
    """
    server = payload.get("server_context") if isinstance(payload, dict) else None
    zone_name = server.get("time_zone") if isinstance(server, dict) else None
    if not isinstance(zone_name, str) or not zone_name.strip():
        return None
    try:
        from zoneinfo import ZoneInfo

        zone = ZoneInfo(zone_name.strip())
    except Exception:  # noqa: BLE001 - unknown or malformed zone: no local bin
        return None
    local = observed.astimezone(zone)
    day, hour = _WEEKDAYS[local.weekday()], local.hour
    zone_key = zone_name.strip()
    try:
        from repositories.lake import gold_temporal_heatmap

        return await gold_temporal_heatmap.increment_counted_event(
            metric_name=f"{LOCATION_ACTIVITY_LOCAL_METRIC_PREFIX}:{location_id}:{zone_key}:{day}:{hour:02d}",
            entity_id=entity_id,
            entity_type="entity",
            tenant_id=tenant_id,
            event_id=event_id,
            value={"location_id": location_id, "local_timezone": zone_key,
                   "day_of_week_local": day, "hour_local": hour},
            dimensions={"location_id": location_id, "local_timezone": zone_key,
                        "day_of_week_local": day, "hour_local": hour},
            source_tag=LOCATION_ACTIVITY_SOURCE_TAG,
            count_field="activity_count",
            event_memory=LOCATION_ACTIVITY_EVENT_MEMORY,
        )
    except Exception:  # noqa: BLE001 - activity density is best-effort
        logger.warning("place-local activity materialization failed", exc_info=True)
        return None


def _parse_instant(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


AGENT_EXECUTION_NORMALIZATION_VERSION = "agent_execution_region_fact.v1"


async def record_agent_execution_region(payload: dict, tenant_id: str) -> Optional[LocationRecordOutcome]:
    """A registered agent's network place, as its own ``agent_execution_region`` fact.

    Only the server-validated deployment marker counts, only a ready network
    lookup names the place, and the tenant must enable the
    ``agent_execution`` source. The fact is keyed by the agent, never the
    person it acted for.
    """
    from graph.geo.location_policy import SOURCE_AGENT_EXECUTION

    marker = payload.get("validated_agent_deployment")
    context = payload.get("server_context")
    if not isinstance(marker, dict) or not isinstance(context, dict):
        return None
    agent_id, deployment_id = marker.get("agent_id"), marker.get("deployment_id")
    if not (isinstance(agent_id, str) and agent_id and isinstance(deployment_id, str) and deployment_id):
        return None
    if context.get("enrichment_state") not in (None, "ready"):
        return None
    coarse = coarse_address({"country": context.get("country_code"),
                             "region": context.get("region_code"), "city": context.get("city")})
    if coarse is None:
        return None
    policy = await TenantLocationPolicyRepository().for_tenant(tenant_id)
    if SOURCE_AGENT_EXECUTION not in policy.enabled_sources:
        return None
    # The fact belongs to the canonical Agent the deployment is bound to in its
    # source namespace (the identity Geographic360, Agent360 and Risk360 read),
    # not to the external reference two namespaces may share. Unbound, the
    # reference is the only identity; bound two ways or unreadable, nothing is
    # recorded rather than guessed.
    from intelligence.risk360.assessment_producer import canonical_agent_subject

    agent_id = await canonical_agent_subject(tenant_id, marker)
    if agent_id is None:
        metrics.increment("location_agent_execution_skipped_total", labels={"reason": "agent_identity_unresolved"})
        return None
    # The subject is ``key[:2]``: each agent is its own subject (and never
    # collides with a person id), so agents interleaving in one tenant do not
    # reset one another's last place.
    key = (tenant_id, ("agent", agent_id), coarse["country"], coarse["region"], coarse["city"])
    if (stored := _recent.seen_location(key)) is not False:
        await _link_suppressed_observation(tenant_id, stored, payload.get("event_id"))
        return None
    event_id = payload.get("event_id")
    fact = _fact(tenant_id, agent_id, "agent_execution_region", coarse,
                 provider=str(context.get("provider") or "network_geo"),
                 observed_at=payload.get("timestamp") or payload.get("received_at"),
                 source_record_id=event_id, subject_type="agent",
                 evidence=[f"agent_deployment:{deployment_id}"])
    if fact is None:
        return None
    fact = fact.model_copy(update={
        "normalization_version": AGENT_EXECUTION_NORMALIZATION_VERSION,
        "raw_record_ref": f"sdk_event:{event_id}" if isinstance(event_id, str) and event_id else None,
    })
    outcome = await record_location_fact(fact, source=SOURCE_AGENT_EXECUTION,
                                         agent_deployment_id=deployment_id)
    if outcome is not None and outcome.recorded and not getattr(outcome, "superseded_by", None):
        _recent.mark(key, getattr(outcome, "location_id", None))
    return outcome


@holds_back_erased
async def location_fact_recorder(event: Any) -> None:
    """Stream consumer: SDK events -> network egress location facts (best-effort)."""
    payload = getattr(event, "payload", None) or {}
    tenant_id = getattr(event, "tenant_id", None) or payload.get("tenant_id")
    if not tenant_id:
        return
    try:
        await record_network_egress(payload, tenant_id)
    except Exception as exc:  # noqa: BLE001 - location never fails ingestion
        logger.warning("location fact recording failed: %s", type(exc).__name__)
    if isinstance(payload.get("validated_agent_deployment"), dict):
        # A registered agent's own network place is infrastructure, not a
        # person's location, so the person's location policy and consent do
        # not gate it: it is compared with the deployment's declared territory.
        from intelligence.risk360.assessment_producer import assess_agent_execution_territory

        await assess_agent_execution_territory(tenant_id=tenant_id, payload=payload)
        try:
            await record_agent_execution_region(payload, tenant_id)
        except Exception as exc:  # noqa: BLE001 - location never fails ingestion
            logger.warning("agent execution region recording failed: %s", type(exc).__name__)
        # And its execution time against the deployment's declared hours.
        from intelligence.risk360.assessment_producer import assess_agent_operating_window

        await assess_agent_operating_window(tenant_id=tenant_id, payload=payload)


# ── Commerce and declared addresses ─────────────────────────────────────────

async def record_address(
    tenant_id: str,
    *,
    entity_id: str,
    role: str,
    address: Any,
    source: str,
    provider: str,
    observed_at: Any = None,
    source_record_id: Optional[str] = None,
) -> Optional[LocationRecordOutcome]:
    """One address (coarsened to country / region / city) for a known entity."""
    if role not in ADDRESS_ROLES:
        raise ValueError(f"not an address role: {role!r}")
    if source not in (SOURCE_COMMERCE_ADDRESS, SOURCE_DECLARED_ADDRESS):
        raise ValueError(f"not an address source: {source!r}")
    coarse = coarse_address(address)
    if coarse is None or not entity_id:
        return None
    fact = _fact(tenant_id, entity_id, role, coarse, provider=provider,
                 observed_at=observed_at, source_record_id=source_record_id)
    return await record_location_fact(fact, source=source) if fact else None


async def record_commerce_order_addresses(payload: dict, tenant_id: str) -> list[LocationRecordOutcome]:
    """Billing / shipping location of a provider order, for the resolved customer."""
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    customer_id = data.get("customer_ref")
    locations = data.get("customer_locations") if isinstance(data.get("customer_locations"), dict) else {}
    if not customer_id or not locations:
        return []
    policy = await TenantLocationPolicyRepository().for_tenant(tenant_id)
    if SOURCE_COMMERCE_ADDRESS not in policy.enabled_sources:
        return []
    entity_id = await _entity_for_provider_customer(tenant_id, str(customer_id))
    if not entity_id:
        return []
    provider = str(payload.get("source") or payload.get("provider_identity") or "commerce")
    outcomes = []
    for role in ("billing_address", "shipping_address"):
        if locations.get(role):
            out = await record_address(
                tenant_id, entity_id=entity_id, role=role, address=locations[role],
                source=SOURCE_COMMERCE_ADDRESS, provider=provider,
                observed_at=payload.get("observed_at"),
                source_record_id=payload.get("source_record_id") or payload.get("event_id"))
            if out is not None:
                outcomes.append(out)
    return outcomes


async def _entity_for_provider_customer(tenant_id: str, customer_id: str) -> Optional[str]:
    """Exact provider customer -> canonical entity, through Identity 360 (else None)."""
    from identity.identity.repository import IdentityResolutionRepository
    from identity.identity.source_identity_registry import SourceIdentityRegistry
    from identity.identity.source_subject_scope import RepositorySourceSubjectScopeReader

    try:
        registry = SourceIdentityRegistry(IdentityResolutionRepository())
        source = await registry.find_existing_source_identity(
            tenant_id, external_id=customer_id)
    except Exception as exc:  # noqa: BLE001 - unresolved customer records nothing
        logger.warning("provider customer lookup failed: %s", type(exc).__name__)
        return None
    source_id = getattr(source, "id", None) if source else None
    if not source_id:
        return None
    scope = await RepositorySourceSubjectScopeReader().resolve(tenant_id, source_id)
    return scope.canonical_entity_id if scope.state == "available" else None


# ── Context capsule ─────────────────────────────────────────────────────────

async def record_capsule_observation(observation: Any, *, tenant_id: str, entity_id: str,
                                     consent_subject_ids: Optional[list[str]] = None,
                                     ) -> Optional[LocationRecordOutcome]:
    """A context-capsule location observation, via the capsule semantics rule set."""
    from graph.geographic360.capsule_semantics import capsule_location_fact

    if getattr(observation, "tenant_id", None) != tenant_id:
        return None
    try:
        fact = capsule_location_fact(observation, subject_type="entity", subject_id=entity_id)
    except ValueError:
        return None
    # Re-key the region to the canonical place ids every other source uses.
    region = finest_region(getattr(observation, "country_code", None),
                           getattr(observation, "region_code", None),
                           getattr(observation, "city", None))
    if region is not None:
        fact = fact.model_copy(update={"region": region, "region_type": region.region_type})
    return await record_location_fact(fact, source=SOURCE_CONTEXT_CAPSULE,
                                      consent_subject_ids=consent_subject_ids)


__all__ = [
    "coarse_address",
    "location_fact_recorder",
    "record_agent_execution_region",
    "record_address",
    "record_capsule_observation",
    "record_commerce_order_addresses",
    "record_network_egress",
    "is_place_local_activity_row",
    "LOCATION_ACTIVITY_LOCAL_METRIC_PREFIX",
]
