"""
Aether Service — Ingestion Workers

Kafka consumers that drive the Bronze → Silver → identity pipeline
for SDK events.  Workers are attached to the shared EventConsumer during
app startup via attach_ingestion_workers().

Worker topology:
  SDK_EVENTS_VALIDATED → sdk_bronze_writer → writes to bronze_sdk_events
                       → silver_normalizer  → writes to silver_sdk_events
                       → silver_fact_projector → SilverDispatcher fan-out →
                         silver fact tables (+ canonical activity, graph queue)
                       → analytics_event_recorder → events + sessions (the
                         tenant analytics store AnalyticsRepository reads)
                       → identity resolver → registers source identity and
                         publishes IDENTITY_RESOLVED after a real decision

Projection workers do not mutate graph/profile directly; the identity worker
owns source registration and invokes the canonical resolver.
"""

from __future__ import annotations

import ipaddress
import math
import os
import re
from typing import Any, Optional
from urllib.parse import urlsplit, urlunsplit

from shared.backend_interpretation.flags import (
    outcome_truth_store_enabled,
    silver_temporal_envelope_enabled,
)
from shared.events.events import Event, EventConsumer, EventProducer, Topic
from shared.logger.logger import get_logger, metrics
from repositories.lake import BronzeRepository, SilverRepository
from ingestion.ingestion.acquisition_privacy import sanitize_acquisition_payload
from ingestion.ingestion.ingestion_observability import record_stage
from ingestion.ingestion.spine import (
    ObservationView,
    is_provider_delivery,
    normalization_spine_enabled,
    to_observation_view,
)

logger = get_logger("aether.service.ingestion.workers")

_bronze = BronzeRepository("sdk_events")
_silver = SilverRepository("sdk_events")

SCHEMA_VERSION = "1.0.0"


def _defer_provider_canonical(event: Event, consumer: str) -> bool:
    """Keep AetherEvent transport out of SDK-only projections until mapped.

    Provider order/payment facts need their own source-authority adapter and
    route fence. The canonical payload remains in Bronze and event_outbox for
    a governed replay; a metric makes this intentional deferral observable.
    """
    if not is_provider_delivery(event.payload, event.source_service):
        return False
    metrics.increment(
        "ingestion_provider_projection_deferred_total",
        labels={"consumer": consumer},
    )
    return True


async def sdk_bronze_writer(event: Event) -> None:
    """
    Consume validated SDK events and write to Bronze tier.

    Idempotent — if the event was already written by the /v1/batch handler
    (durable pre-ACK write) the duplicate check in BronzeRepository.ingest()
    will skip it silently.  This covers the replay path where the
    Bronze write came first.

    Relay-originated events (V2 transactional path) are skipped entirely:
    their typed Bronze row was persisted in the SAME transaction that
    enqueued the outbox row (bronze_bulk.ingest_many), and the V2 row id
    derivation differs from BronzeRepository's idempotency key — writing
    here would create an untyped duplicate under a different row id.
    """
    from ingestion.ingestion.outbox_relay import RELAY_SOURCE_SERVICE

    if event.source_service == RELAY_SOURCE_SERVICE:
        metrics.increment("ingestion_bronze_relay_skip_total")
        return

    # Ingestion-level replay events (WS-B4) are skipped for the same reason:
    # the event's durable Bronze row already exists — it is exactly what the
    # replay re-delivered (original-time preservation, Invariant #15). Writing
    # here would mint a SECOND Bronze row for the same original event.
    from ingestion.ingestion.replay import REPLAY_SOURCE_SERVICE

    if event.source_service == REPLAY_SOURCE_SERVICE:
        metrics.increment("ingestion_bronze_replay_skip_total")
        return

    payload = event.payload
    tenant_id = event.tenant_id or payload.get("tenant_id", "")
    event_id = payload.get("event_id", event.event_id)

    try:
        await _bronze.ingest(
            source="sdk",
            source_tag=payload.get("batch_id", ""),
            provider_record_id=event_id,
            payload=sanitize_acquisition_payload(payload),
            schema_version=payload.get("schema_version", SCHEMA_VERSION),
            entity_id=(
                payload.get("user_id")
                or payload.get("anonymous_id", "")
            ),
            entity_type="user",
            tenant_id=tenant_id,
        )
        metrics.increment("ingestion_bronze_write_latency_ms")  # real latency via instrumentation
        metrics.increment("sdk_bronze_written_total", labels={"tenant_id": tenant_id})
    except Exception as exc:
        logger.error(
            "sdk_bronze_writer failed for event %s: %s", event_id, exc, exc_info=True
        )
        raise  # triggers DLQ in EventConsumer


async def silver_normalizer(event: Event) -> None:
    """
    Consume validated SDK events and normalize into Silver tier.

    Silver is the entity-normalized view: one record per (entity, source)
    pair, merged from all SDK events.  Only a safe subset of fields is
    included — raw PII is never written to Silver.

    WS-B5: when the normalization-spine flag is ON the entity identity and
    occurrence reads go through :func:`to_observation_view` (so an additive
    envelope or an AetherEvent ``subject_id`` is reachable); when OFF every
    read is the legacy flat-key read (byte/row parity).
    """
    if _defer_provider_canonical(event, "silver_normalizer"):
        return
    payload = event.payload
    tenant_id = event.tenant_id or payload.get("tenant_id", "")
    event_id = payload.get("event_id", event.event_id)
    event_type = payload.get("event_type", "")

    view = to_observation_view(payload) if normalization_spine_enabled() else None
    user_id = payload.get("user_id")
    anonymous_id = payload.get("anonymous_id")
    session_id = payload.get("session_id")
    last_event_at = payload.get("timestamp", "")
    if view is not None:
        if view.user_id is not None:
            user_id = view.user_id
        if view.anonymous_id is not None:
            anonymous_id = view.anonymous_id
        if view.session_id is not None:
            session_id = view.session_id
        if view.occurred_at is not None:
            last_event_at = view.occurred_at

    entity_id = user_id or anonymous_id or ""
    entity_type = "user"

    # Normalize to a stable Silver shape (no raw PII)
    normalized = {
        "last_event_type": event_type,
        "last_event_at": last_event_at,
        "last_session_id": session_id or "",
        "schema_version": payload.get("schema_version", SCHEMA_VERSION),
    }

    # Merge identity fields without exposing raw PII
    if user_id:
        normalized["user_id"] = user_id
    if anonymous_id:
        normalized["anonymous_id"] = anonymous_id

    try:
        await _silver.upsert_record(
            entity_id=entity_id,
            entity_type=entity_type,
            source="sdk",
            source_tag=payload.get("batch_id", ""),
            normalized=normalized,
            bronze_id=event_id,
            tenant_id=tenant_id,
        )
        metrics.increment("ingestion_silver_written_total", labels={"tenant_id": tenant_id})
        # WS-E funnel: NORMALIZED stage (flag-gated; no-op while observability OFF).
        record_stage(
            tenant_id=tenant_id,
            event_id=event_id,
            event_type=event_type,
            stage="normalized",
            status="accepted",
            path=event.source_service or "ingestion.workers",
        )
    except Exception as exc:
        logger.error(
            "silver_normalizer failed for event %s: %s", event_id, exc, exc_info=True
        )
        raise  # triggers DLQ in EventConsumer


# ── Analytics event store projection ─────────────────────────────────────
#
# ``analytics_event_recorder`` is the only writer of the ``events`` and
# ``sessions`` tables that ``AnalyticsRepository`` serves to
# /v1/analytics/events/query, /v1/analytics/dashboard/summary and the
# Profile 360 timeline. Like the Silver normalizer it persists a safe subset
# only: identifiers, event type/family, canonical timestamps and scalar
# properties that survive the PII filter below. ``context`` (IP, user agent,
# device, locale, fingerprint signals) is never copied.

ANALYTICS_MAX_PROPERTIES = 32
ANALYTICS_MAX_PROPERTY_CHARS = 256

# Property keys whose values identify a person or device. Matched against the
# key's snake_case tokens, plus a compact-substring pass for run-together keys
# (``userEmail``, ``billing_phone_number``, ``customerFirstName``).
_ANALYTICS_PII_KEY_TOKENS = frozenset({
    "email", "emails", "mail", "phone", "telephone", "tel", "mobile", "msisdn",
    "ip", "ipv4", "ipv6", "address", "street", "postcode", "postal", "zip",
    "zipcode", "dob", "birthday", "birthdate", "ssn", "passport", "fingerprint",
    "latitude", "longitude", "lat", "lng", "lon", "geo", "geolocation",
    "useragent", "ua",
})
_ANALYTICS_PII_KEY_SUBSTRINGS = (
    "email", "phone", "fingerprint", "ipaddress", "useragent", "birthdate",
    "dateofbirth", "firstname", "lastname", "fullname", "surname", "givenname",
    "familyname",
)
_EMAIL_VALUE_RE = re.compile(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}")
_IPV4_VALUE_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


def _is_pii_property_key(key: str) -> bool:
    snake = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(key)).lower()
    tokens = {token for token in re.split(r"[^a-z0-9]+", snake) if token}
    compact = re.sub(r"[^a-z0-9]", "", snake)
    return bool(tokens & _ANALYTICS_PII_KEY_TOKENS) or any(
        fragment in compact for fragment in _ANALYTICS_PII_KEY_SUBSTRINGS
    )


def _safe_property_string(value: str) -> str | None:
    """Return a persistence-safe string, or ``None`` to drop the property.

    Email- and IP-shaped values are dropped whatever their key; URLs lose
    their query string, fragment and credentials (where tokens and PII ride).
    """
    if value.lower().startswith(("http://", "https://")):
        try:
            parts = urlsplit(value)
            host = parts.hostname or ""
            netloc = f"{host}:{parts.port}" if parts.port else host
        except ValueError:
            return None
        value = urlunsplit((parts.scheme, netloc, parts.path, "", ""))
    if _EMAIL_VALUE_RE.search(value) or _IPV4_VALUE_RE.search(value):
        return None
    try:
        ipaddress.ip_address(value.strip())
        return None
    except ValueError:
        pass
    return value[:ANALYTICS_MAX_PROPERTY_CHARS]


def safe_analytics_properties(properties: object) -> dict:
    """Scalar, PII-filtered subset of SDK ``properties`` for the event store.

    Keys the ingestion scrubber flags as sensitive (credentials, payment data,
    free-text input), PII-named keys and fingerprint keys are dropped rather
    than redacted; nested objects and lists are dropped; strings are bounded.
    """
    if not isinstance(properties, dict):
        return {}
    from ingestion.ingestion.validation import scrub_sensitive_fields

    scrubbed, _ = scrub_sensitive_fields(properties)
    safe: dict = {}
    for key, value in scrubbed.items():
        if len(safe) >= ANALYTICS_MAX_PROPERTIES:
            break
        if not isinstance(key, str) or value == "[REDACTED]" or _is_pii_property_key(key):
            continue
        if value is None or isinstance(value, (bool, int)):
            safe[key] = value
        elif isinstance(value, float):
            if math.isfinite(value):
                safe[key] = value
        elif isinstance(value, str):
            cleaned = _safe_property_string(value)
            if cleaned is not None:
                safe[key] = cleaned
    return safe


def _device_timezone(payload: dict) -> Optional[str]:
    """The SDK-reported device zone (``context.timezone``) if it is a valid IANA id."""
    context = payload.get("context") if isinstance(payload, dict) else None
    zone = context.get("timezone") if isinstance(context, dict) else None
    if not isinstance(zone, str) or not zone.strip() or len(zone) > 64:
        return None
    from shared.temporal.zones import is_valid_iana_zone

    zone = zone.strip()
    return zone if is_valid_iana_zone(zone) else None


def build_analytics_event_record(payload: dict, *, tenant_id: str, event_id: str) -> dict:
    """Project a validated bus payload onto the analytics ``events`` row shape.

    Field names match what ``AnalyticsRepository.query_events`` filters on
    (``event_type``, ``user_id``, ``session_id``, ``anonymous_id``) and the
    canonical ``occurred_at`` its ``start_date`` / ``end_date`` bounds use.
    Follows the Silver normalizer's identity reads, including the
    normalization-spine view when that flag is on.
    """
    from repositories.repos import canonical_utc_timestamp

    view = to_observation_view(payload) if normalization_spine_enabled() else None
    event_type = payload.get("event_type") or ""
    user_id = payload.get("user_id")
    anonymous_id = payload.get("anonymous_id")
    session_id = payload.get("session_id")
    occurred = payload.get("timestamp")
    if view is not None:
        user_id = view.user_id if view.user_id is not None else user_id
        anonymous_id = view.anonymous_id if view.anonymous_id is not None else anonymous_id
        session_id = view.session_id if view.session_id is not None else session_id
        occurred = view.occurred_at if view.occurred_at is not None else occurred

    received_at = payload.get("received_at")
    occurred_at = None
    for candidate in (occurred, received_at):
        try:
            occurred_at = canonical_utc_timestamp(candidate)
        except (TypeError, ValueError):
            occurred_at = None
        if occurred_at:
            break

    record: dict = {
        "tenant_id": tenant_id,
        "event_id": str(event_id),
        "event_type": event_type,
        "event_family": payload.get("event_family") or "",
        "occurred_at": occurred_at,
        "schema_version": payload.get("schema_version", SCHEMA_VERSION),
        "source": payload.get("source") or "sdk",
        "properties": safe_analytics_properties(payload.get("properties")),
    }
    if received_at:
        try:
            record["received_at"] = canonical_utc_timestamp(received_at)
        except (TypeError, ValueError):
            pass
    for key, value in (
        ("session_id", session_id),
        ("anonymous_id", anonymous_id),
        ("user_id", user_id),
    ):
        if value:
            record[key] = str(value)
    # The device's own IANA zone at the time of the event, when the SDK sent a
    # valid one. It lets activity be read in the person's local time; an
    # absent or invalid zone is left out, never guessed.
    zone = _device_timezone(payload)
    if zone is not None:
        record["device_timezone"] = zone
    # WO-15: keep the ingestion surface stamp so projections need no Bronze read.
    from tenancy.surfaces.projection import analytics_surface_fields

    record.update(analytics_surface_fields(payload))
    # Who acted, for whom, and whether a person or automation did it, from
    # the server-validated deployment marker only (``shared.activity.actor``).
    from shared.activity.actor import actor_block

    record["actor"] = actor_block(payload, validated_marker=_validated_agent_deployment_marker(payload))
    # Top level too, so a read filters by it in the query, before its limit.
    record["automation"] = record["actor"]["automation"]
    return record


_analytics_repository = None


def _analytics_repo():
    global _analytics_repository
    if _analytics_repository is None:
        from dependencies.providers import get_cache
        from repositories.repos import AnalyticsRepository

        # Recording an event retires the tenant's cached query results, so the
        # recorder must write the generation token to the cache the analytics
        # routes read through (the process registry's), not a private client.
        _analytics_repository = AnalyticsRepository(get_cache())
    return _analytics_repository


async def analytics_event_recorder(event: Event) -> None:
    """Record a validated SDK event in the tenant analytics event store.

    Idempotent under SQS at-least-once delivery: the row id is derived from
    ``(tenant_id, event_id)`` and inserted only if absent, and the session
    rollup advances only when the event row is new (same transaction).
    Relay (V2) and ingestion-replay deliveries are recorded too; a replayed
    event that is already present is a no-op. Consent was enforced before
    the event reached SDK_EVENTS_VALIDATED; an event an erasure DSR already
    covers is skipped (``governance.consent.erasure_fence``). Failures raise so
    the consumer retries / dead-letters the message.
    """
    if _defer_provider_canonical(event, "analytics_event_recorder"):
        return
    payload = event.payload or {}
    tenant_id = event.tenant_id or payload.get("tenant_id", "")
    event_id = payload.get("event_id") or event.event_id
    if not tenant_id or not event_id:
        metrics.increment("analytics_events_skipped_total", labels={"reason": "unscoped"})
        return

    record = build_analytics_event_record(payload, tenant_id=tenant_id, event_id=event_id)
    # A queued or redelivered event must not write an erased subject back:
    # skip it when an erasure DSR submitted at/after its receipt covers it.
    # A lookup failure raises, so the message is retried rather than recorded.
    from governance.consent.erasure_fence import erasure_fences_event
    from shared.privacy.named_people import named_people

    if await erasure_fences_event(
        tenant_id,
        user_id=record.get("user_id"),
        anonymous_id=record.get("anonymous_id"),
        # A replayed event is judged by its original receipt time (PC-06).
        received_at=(payload.get("original_received_at")
                     or record.get("received_at") or record.get("occurred_at")),
        named=named_people(payload),
    ):
        metrics.increment("analytics_events_skipped_total", labels={"reason": "erased_subject"})
        return
    try:
        inserted = await _analytics_repo().record_processed_event(record)
    except Exception as exc:
        logger.error(
            "analytics_event_recorder failed for event %s: %s", event_id, exc, exc_info=True
        )
        raise  # triggers retry / DLQ in EventConsumer
    # WO-15: a surface backfill may have corrected this event before its row
    # existed; apply that correction now (a failure retries the message, and
    # the row write above is idempotent).
    from tenancy.surfaces.assignment import surfaces_enabled

    if surfaces_enabled():
        from tenancy.surfaces.backfill import apply_existing_correction

        await apply_existing_correction(tenant_id, str(event_id))
    metrics.increment(
        "analytics_events_recorded_total" if inserted else "analytics_events_duplicate_total",
        labels={"tenant_id": tenant_id},
    )


def _bus_payload_to_sdk_envelope(payload: dict) -> dict:
    """Translate the normalized bus payload back to the SDK envelope shape
    the Silver projectors consume (type/messageId/context/properties).

    WS-B5: when the normalization-spine flag is ON the envelope is projected
    off :func:`to_observation_view`, so an AetherEvent dump gains its subject/
    occurrence instead of silently dropping them; when OFF (default) this is the
    legacy flat mapping, field-for-field (byte/row parity — the branch the
    existing Silver write-path tests assert).
    """
    if normalization_spine_enabled():
        envelope = _project_sdk_envelope(to_observation_view(payload))
    else:
        envelope = _legacy_sdk_envelope(payload)

    # ``validated_agent_deployment`` is attached by ingestion validation from
    # the tenant-scoped deployment registry. It is intentionally separate
    # from the SDK's ``context.agentDeployment`` claim, and must survive the
    # bus-to-projector adaptation so agent Silver facts can use the registered
    # agent identity instead of an untrusted property value.
    validated_deployment = _validated_agent_deployment_marker(payload)
    if validated_deployment is not None:
        envelope["validated_agent_deployment"] = validated_deployment
    # Event-bound click seal attached at the ingestion boundary. It is only
    # trusted after the dispatcher re-checks its MAC against tenant + event id.
    if isinstance(payload.get("verified_click"), dict):
        envelope["verified_click"] = dict(payload["verified_click"])
    # Ingestion-produced verdicts (forwarded-request evidence, Web Bot Auth,
    # agent-protocol identity, device integrity) live only in server_context;
    # the raw evidence is removed at ingestion, so TouchpointProjector and
    # AgentExecutionProjector can read them nowhere else. Both envelope
    # builders drop it, so carry it across here (either spine setting).
    if isinstance(payload.get("server_context"), dict):
        envelope["server_context"] = dict(payload["server_context"])
    # Connector ingress (comms webhook, social records) resolves the recipient
    # binding and consent lineage server side and stamps them in the context.
    # Both envelope builders drop the payload's top-level marker, so without
    # this the comms projector could not tell those server-resolved fields from
    # an SDK client's own context and discarded them. Only the server-set
    # ``connector_ingress`` flag is honoured, never a client-supplied field.
    if payload.get("connector_ingress") is True:
        envelope["source"] = "connector"
    return envelope


async def _record_semantic_fact(envelope: dict, tenant_id: str) -> None:
    """Store the event's canonical semantic fact (C6). Never fails projection:
    the fact store is derived and rebuildable from Bronze."""
    try:
        from shared.semantic.store import record_sdk_envelope

        await record_sdk_envelope(envelope, tenant_id)
    except Exception as exc:  # noqa: BLE001 - derived store; Bronze replay recovers it
        metrics.increment("ingestion_semantic_fact_write_failed_total", labels={"error": type(exc).__name__})


async def _record_provider_semantic_fact(payload: dict) -> None:
    """Store a provider delivery's canonical semantic fact; never fails projection."""
    try:
        from shared.semantic.store import record_provider_event

        await record_provider_event(payload)
    except Exception as exc:  # noqa: BLE001 - derived store; Bronze replay recovers it
        metrics.increment("ingestion_semantic_fact_write_failed_total", labels={"error": type(exc).__name__})


def _validated_agent_deployment_marker(payload: dict) -> dict[str, Any] | None:
    """Return only a complete, bounded server-validated deployment identity."""
    marker = payload.get("validated_agent_deployment")
    if not isinstance(marker, dict):
        return None

    def identifier(*keys: str) -> str | None:
        for key in keys:
            value = marker.get(key)
            if not isinstance(value, str):
                continue
            normalized = value.strip()
            if (
                normalized
                and len(normalized) <= 256
                and not any(ord(char) < 32 or ord(char) == 127 for char in normalized)
            ):
                return normalized
        return None

    deployment_id = identifier("deployment_id", "deploymentId")
    agent_id = identifier("agent_id", "agentId")
    if deployment_id is None or agent_id is None:
        return None
    validated = {"deployment_id": deployment_id, "agent_id": agent_id}
    if marker.get("attested") is True:
        validated["attested"] = True
    namespace = identifier("agent_source_namespace")
    if namespace is not None:
        validated["agent_source_namespace"] = namespace.lower()
    territory = marker.get("authorized_execution_countries")
    if isinstance(territory, list):
        codes = [
            code for code in territory[:250]
            if isinstance(code, str) and len(code) == 2 and code.isascii() and code.isalpha() and code.isupper()
        ]
        if codes:
            validated["authorized_execution_countries"] = codes
    window = marker.get("authorized_operating_window")
    if isinstance(window, dict):
        from actions.agent.operating_window import normalize_operating_window

        try:
            normalized_window = normalize_operating_window(window)
        except ValueError:
            normalized_window = None
        if normalized_window:
            validated["authorized_operating_window"] = normalized_window
    return validated


def _legacy_sdk_envelope(payload: dict) -> dict:
    """The pre-spine flat mapping (kept verbatim so flag OFF is byte-identical)."""
    context = dict(payload.get("context") or {})
    # ``payload.tenant_id`` was bound from the authenticated ingestion context.
    # Never let an SDK-supplied context.tenantId override that authority when
    # rebuilding the projector envelope; doing so would permit cross-tenant
    # Silver facts and verified-referral lookups.
    context["tenantId"] = payload.get("tenant_id")
    return {
        "type": payload.get("event_type", ""),
        "messageId": payload.get("event_id"),
        "userId": payload.get("user_id"),
        "anonymousId": payload.get("anonymous_id"),
        "sessionId": payload.get("session_id"),
        "timestamp": payload.get("timestamp"),
        "receivedAt": payload.get("received_at"),
        "properties": payload.get("properties") or {},
        "context": context,
        "family": payload.get("event_family", ""),
    }


def _project_sdk_envelope(view: ObservationView) -> dict:
    """Project an observation view onto the Silver projector envelope.

    Mirrors ``_legacy_sdk_envelope`` field-for-field for the flat SDK/comms
    view so flag ON and OFF stay byte-parallel for legacy fixtures.
    """
    context = dict(view.context or {})
    # Tenant authority is preserved from the view's tenancy/tenant read (never
    # let a payload/context-supplied tenantId override it).
    context["tenantId"] = view.tenant_id
    return {
        "type": view.observation_type or "",
        "messageId": view.observation_id,
        "userId": view.user_id,
        "anonymousId": view.anonymous_id,
        "sessionId": view.session_id,
        "timestamp": view.occurred_at,
        "receivedAt": view.received_at,
        "properties": dict(view.payload_dict) if view.payload_dict else {},
        "context": context,
        "family": view.family or "",
    }


def _apply_silver_temporal(payload: dict, envelope: dict) -> dict:
    """WS-D item 5: carry the server-built temporal envelope to the Silver edge.

    Temporal enforcement (``enforce_temporal``) already rides the normalized
    Bronze payload as a ``temporal`` block when active; today the Silver
    projectors DROP it because they re-read the raw client ``timestamp``. When
    ``AETHER_SILVER_TEMPORAL_ENVELOPE_ENABLED`` is ON and the payload carries a
    server temporal block, its authoritative ``occurred_at`` replaces the raw
    client timestamp on the projector envelope so Silver facts are stamped with
    server time. OFF (default) is byte-for-byte unchanged.
    """
    if not silver_temporal_envelope_enabled():
        return envelope
    temporal = payload.get("temporal")
    if not isinstance(temporal, dict) or not temporal.get("occurred_at"):
        return envelope
    authoritative = dict(envelope)
    authoritative["temporal"] = temporal
    authoritative["timestamp"] = temporal["occurred_at"]
    return authoritative


async def _record_outcome_truth(
    tenant_id: str, payload: dict, results: list
) -> None:
    """WS-D item 3: mirror projected Silver outcome rows into the durable
    outcome-truth store with evidence lineage. Best-effort; failures log."""
    try:
        from journeys.measurement.outcome.truth_recorder import (
            PROFILE_OUTCOME_ADJUDICATION_POLICY_VERSION,
            record_from_silver_outcome,
        )
        from graph.operational_intelligence.models import EntityRef

        for result in results or ():
            table = getattr(result, "table", None)
            if table != "silver_outcome_facts":
                continue
            for row in getattr(result, "rows", None) or []:
                subject_id = row.get("user_id") or row.get("actor_id")
                subject = (
                    EntityRef(kind="user", id=str(subject_id)) if subject_id else None
                )
                event_id = str(
                    row.get("source_event_id") or payload.get("event_id") or ""
                )
                await record_from_silver_outcome(
                    tenant_id=tenant_id,
                    row=row,
                    event_id=event_id,
                    subject=subject,
                    policy_version=PROFILE_OUTCOME_ADJUDICATION_POLICY_VERSION,
                )
    except Exception as exc:  # noqa: BLE001 - recorder must never fail projection
        logger.warning("outcome-truth record skipped: %s", exc)


async def _project_provider_commerce_order(event: Event) -> bool:
    """Governed Silver path for provider ``commerce.order.*`` deliveries.

    Writes the authoritative order row to ``silver_revenue_facts`` with the
    provider's ``commerce_order_ref``; no canonical activity is emitted (the
    SDK order event owns it, ADR-C4). Returns False when the write raised so
    the outbox ledger keeps the delivery in flight.
    """
    from ingestion.silver.projectors.provider_commerce_order_projector import (
        ProviderCommerceOrderProjector,
    )
    from ingestion.silver.writer import SilverFactWriter

    try:
        result = ProviderCommerceOrderProjector().project(event.payload)
        if result is not None and result.rows:
            silver_writer = SilverFactWriter()
            written = await silver_writer.persist([result])
            metrics.increment(
                "silver_facts_written_total", written,
                labels={"tenant_id": event.tenant_id or "", "event_type": event.payload.get("event_type", "")},
            )
            if silver_writer.failed_tables:
                return False  # the writer logged why
    except Exception as exc:
        logger.error(
            "provider commerce order projection failed for event %s: %s",
            event.payload.get("event_id"), exc, exc_info=True,
        )
        return False
    # Billing / shipping place of the order's resolved customer (C3; coarse only,
    # tenant policy + consent gated). Best-effort: never fails the projection.
    try:
        from graph.geo.location_producers import record_commerce_order_addresses

        await record_commerce_order_addresses(event.payload, event.tenant_id or "")
    except Exception as exc:  # noqa: BLE001
        logger.warning("commerce order location failed: %s", type(exc).__name__)
    return True


async def silver_fact_projector(event: Event) -> None:
    """Run the Silver fact projection, then stamp the outbox ledger.

    The outbox row is stamped whenever Silver has handled the event (projected
    it, or found nothing to project). A projection that raised, any single
    projector that failed, or a fact that could not be stored leaves the row in flight so the tenant's Silver
    freshness is held back until a replay.
    """
    if await _silver_fact_projector(event) and event.outbox_id:
        from shared.freshness.pipeline_ledger import mark_silver_projected

        await mark_silver_projected(event.outbox_id)


async def _silver_fact_projector(event: Event) -> bool:
    """Fan the validated event out to Silver fact projectors and persist rows.

    This is the durable Bronze → Silver fact path: the SilverDispatcher runs
    the ordered projector list (comms lifecycle first — ADR-C3), the writer
    persists each table idempotently, and communication events additionally
    trigger an asynchronous communication-state rebuild.

    Projection failures never raise: Bronze is already durable, and replaying
    the Bronze range recovers any missed facts.
    """
    if is_provider_delivery(event.payload, event.source_service):
        # The canonical semantic fact is derived and rebuildable, so it is
        # recorded for every provider delivery even where Silver projections
        # stay deferred (WO-03). It never fails projection.
        await _record_provider_semantic_fact(event.payload)
        from ingestion.silver.projectors.provider_commerce_order_projector import (
            is_provider_commerce_order,
        )

        if is_provider_commerce_order(event.payload):
            return await _project_provider_commerce_order(event)
        from value.commerce.catalog_sources import (
            is_provider_product_event,
            record_provider_product_event,
        )

        if is_provider_product_event(event.payload):
            try:
                await record_provider_product_event(event.payload)
            except Exception as exc:
                logger.error(
                    "provider catalog product write failed for event %s: %s",
                    event.payload.get("event_id"), exc, exc_info=True,
                )
                return False
            return True
    if _defer_provider_canonical(event, "silver_fact_projector"):
        return True
    payload = event.payload
    tenant_id = event.tenant_id or payload.get("tenant_id", "")
    event_type = payload.get("event_type", "")

    from ingestion.silver.dispatcher import SilverDispatcher
    from journeys.comms.contracts import COMMUNICATION_EVENT_TYPES

    if event_type in COMMUNICATION_EVENT_TYPES and not _comms_ingestion_enabled():
        return True

    envelope = _bus_payload_to_sdk_envelope(payload)
    # WS-D item 5: when enabled, the server-built temporal envelope (if the
    # Bronze payload carries one) overrides the raw client timestamp so Silver
    # facts are stamped with server-authoritative time.
    envelope = _apply_silver_temporal(payload, envelope)
    # Every SDK event type has a curated or derived semantic binding (WO-03),
    # so the canonical fact is recorded even when no Silver projector handles
    # the event.
    await _record_semantic_fact(envelope, tenant_id)

    if event_type == "approval_resolved":
        # A source-reported approval decision for one exact execution
        # (observation only; Aether never approves). Never fails Silver.
        try:
            from actions.agent.observed_approvals import record_observed_approval

            await record_observed_approval(envelope, tenant_id=tenant_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning("observed approval write failed: %s", type(exc).__name__)

    dispatcher = SilverDispatcher()
    if not dispatcher.handles(event_type):
        return True
    try:
        outcome = await dispatcher.project_with_outcome(envelope)
        unstored: list[str] = []
        if event_type == "product_viewed":
            # SDK product views fill catalog gaps only; providers stay
            # authoritative (value/commerce/catalog_sources.py).
            from value.commerce.catalog_sources import fill_catalog_gap_from_sdk

            try:
                await fill_catalog_gap_from_sdk(envelope)
            except Exception as exc:  # noqa: BLE001 - catalog gap fill never fails projection
                logger.warning("sdk catalog gap fill failed: %s", type(exc).__name__)
        if outcome.results:
            from ingestion.silver.writer import SilverFactWriter
            silver_writer = SilverFactWriter()
            written = await silver_writer.persist(outcome.results)
            unstored = silver_writer.failed_tables
            metrics.increment(
                "silver_facts_written_total", written,
                labels={"tenant_id": tenant_id, "event_type": event_type},
            )
            # An agent's own execution facts refresh its Risk360 assessment
            # (gated by the behavior-jobs flag; never fails projection).
            try:
                from intelligence.risk360.assessment_producer import assess_agents_for_silver_results

                await assess_agents_for_silver_results(outcome.results)
            except Exception as exc:  # noqa: BLE001
                logger.warning("agent risk assessment hook failed: %s", type(exc).__name__)
            # A provider-reported hard bounce on a verified recipient binding
            # is observed communication risk on that person (never fails).
            try:
                from intelligence.risk360.assessment_producer import (
                    assess_recipients_for_persisted_comms_facts,
                )

                await assess_recipients_for_persisted_comms_facts(
                    silver_writer.persisted_comms_facts,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("recipient risk assessment hook failed: %s", type(exc).__name__)
        for failed in outcome.failed_projectors:
            metrics.increment(
                "silver_projection_dead_letters_total",
                labels={"tenant_id": tenant_id, "projector": failed},
            )
        # Sibling projectors' rows are kept, but a failed projector leaves the
        # outbox row in flight so the completeness ledger (and the freshness
        # it backs) stays held back until a replay projects it.
        # A fact the writer could not store counts the same.
        projection_complete = not outcome.failed_projectors and not unstored
        # WS-D item 3: when the durable outcome-truth store is enabled, mirror
        # every projected outcome Silver row into the lineaged outcome-truth
        # store (best-effort — Bronze is durable and replay recovers missed
        # rows; a recorder failure never fails the projection).
        if outcome_truth_store_enabled():
            await _record_outcome_truth(tenant_id, payload, outcome.results)

        # WS-E funnel: PROJECTIONS stage for events this dispatcher handled
        # (flag-gated; no-op while ingestion observability is OFF).
        if outcome.results:
            record_stage(
                tenant_id=tenant_id,
                event_id=payload.get("event_id"),
                event_type=event_type,
                stage="projections",
                status="accepted",
                path=event.source_service or "ingestion.workers",
            )
    except Exception as exc:
        logger.error(
            "silver_fact_projector failed for event %s: %s",
            payload.get("event_id"), exc, exc_info=True,
        )
        return False

    # Card-linked context on payment/commerce SDK events also lands in the
    # durable card_linked_flows store — the source of truth every card-linked
    # read surface queries. The Silver CardLinkedProjector above only writes
    # the analytical card_linked_flow_facts projection. Best-effort: Bronze is
    # durable and a replay recovers missed flows.
    await _ingest_card_linked_context(tenant_id, payload)

    # Communication events keep the per-entity state and journey fresh.
    # Rebuilds are coalesced: an event burst for one profile inside the
    # debounce window produces exactly one state recompute and one journey
    # recompile (Phase 15) instead of one per event.
    if event_type in COMMUNICATION_EVENT_TYPES:
        entity_id = payload.get("user_id") or payload.get("anonymous_id")
        props = payload.get("properties") or {}
        entity_id = props.get("recipient_entity_id") or props.get("profile_id") or entity_id
        if entity_id:
            try:
                from journeys.comms.rebuild_coalescer import get_rebuild_coalescer
                await get_rebuild_coalescer().request_rebuild(
                    tenant_id, str(entity_id),
                    channel=props.get("channel") or "email",
                    reason=event_type,
                )
            except Exception as exc:
                logger.warning("comms_rebuild_request_failed entity=%s: %s", entity_id, exc)
    return projection_complete


async def _ingest_card_linked_context(tenant_id: str, payload: dict) -> None:
    """Feed card-linked SDK context into the durable flow store (flag-gated)."""
    try:
        from config.settings import get_settings

        if not get_settings().card_linked_payment_rails.enabled:
            return
        from value.card_linked_payments.ingestion import (
            CARD_LINKED_SDK_EVENT_TYPES,
            get_ingestion_service,
        )

        event_type = payload.get("event_type", "")
        if event_type not in CARD_LINKED_SDK_EVENT_TYPES:
            return
        event = {
            "type": event_type,
            "event_id": payload.get("event_id"),
            "timestamp": payload.get("timestamp"),
            "user_id": payload.get("user_id"),
            "agent_id": payload.get("agent_id"),
            "canonical_entity_id": payload.get("canonical_entity_id"),
            "org_id": payload.get("org_id"),
            "properties": payload.get("properties") or {},
        }
        await get_ingestion_service().ingest_sdk_event(tenant_id, event)
    except Exception as exc:  # pragma: no cover — best-effort side channel
        logger.debug("card-linked SDK ingestion skipped: %s", exc)


def _comms_ingestion_enabled() -> bool:
    return os.getenv("AETHER_COMMS_INGESTION_ENABLED", "true").lower() != "false"


async def identity_signal_emitter(event: Event, producer: EventProducer) -> None:
    """Deprecated signal-only helper retained for compatibility tests.

    It is not registered by the production consumer topology. Production
    identity resolution is owned by ``identity.identity.ingestion_worker``.
    """
    if _defer_provider_canonical(event, "identity_signal_emitter"):
        return
    payload = event.payload
    if payload.get("event_type") != "identify":
        return
    view = to_observation_view(payload) if normalization_spine_enabled() else None
    user_id = payload.get("user_id")
    anonymous_id = payload.get("anonymous_id", "")
    session_id = payload.get("session_id", "")
    if view is not None:
        user_id = view.user_id or user_id
        anonymous_id = view.anonymous_id or anonymous_id
        session_id = view.session_id or session_id
    if not user_id:
        return
    await producer.publish(Event(
        topic=Topic.IDENTITY_RESOLVED,
        tenant_id=event.tenant_id or payload.get("tenant_id", ""),
        source_service="ingestion.workers.compatibility",
        payload={
            "tenant_id": event.tenant_id or payload.get("tenant_id", ""),
            "anonymous_id": anonymous_id,
            "session_id": session_id,
            "user_id": user_id,
            "source": "sdk",
            "confidence": 0.95,
        },
    ))


def attach_ingestion_workers(consumer: EventConsumer, producer: EventProducer) -> None:
    """
    Wire ingestion workers to the shared event consumer.
    Called from main.py lifespan during startup.
    """
    import functools

    # Bronze writer
    consumer.subscribe(Topic.SDK_EVENTS_VALIDATED, sdk_bronze_writer)
    logger.info("Ingestion worker attached: sdk_bronze_writer → SDK_EVENTS_VALIDATED")

    # Silver normalizer
    consumer.subscribe(Topic.SDK_EVENTS_VALIDATED, silver_normalizer)
    logger.info("Ingestion worker attached: silver_normalizer → SDK_EVENTS_VALIDATED")

    # Silver fact projector — multi-projector dispatch into silver fact tables
    consumer.subscribe(Topic.SDK_EVENTS_VALIDATED, silver_fact_projector)
    logger.info("Ingestion worker attached: silver_fact_projector → SDK_EVENTS_VALIDATED")

    # Analytics event store — events + sessions rows the analytics API reads
    consumer.subscribe(Topic.SDK_EVENTS_VALIDATED, analytics_event_recorder)
    logger.info("Ingestion worker attached: analytics_event_recorder → SDK_EVENTS_VALIDATED")

    # Network-egress location facts (tenant policy + subject consent gated, C3)
    from graph.geo.location_producers import location_fact_recorder

    consumer.subscribe(Topic.SDK_EVENTS_VALIDATED, location_fact_recorder)
    logger.info("Ingestion worker attached: location_fact_recorder → SDK_EVENTS_VALIDATED")

    # Legacy local wiring follows the same durable handler as the production
    # role registry. The old signal-only helper remains unregistered.
    from identity.identity.ingestion_worker import resolve_sdk_observation

    identity_handler = functools.partial(resolve_sdk_observation, producer=producer)
    consumer.subscribe(Topic.SDK_EVENTS_VALIDATED, identity_handler)
    logger.info("Ingestion worker attached: identity resolver → SDK_EVENTS_VALIDATED")
