"""
Aether Service — POST /v1/batch
Canonical SDK ingestion endpoint for Web, iOS, Android, and React Native.

Contract source: docs/reference/source-of-truth/INGESTION_CONTRACT.md

Auth: Bearer API key (Authorization: Bearer <api_key>)
     Must carry write permission.

Idempotency key: tenant_id:event_id:schema_version
  - Accepted events return status "accepted"
  - Duplicate events return status "duplicate" (no re-publish, no double-bill)
  - Invalid events return status "rejected" with reason

Durability: accepted events are written to durable Bronze tier BEFORE the
bus publish. If the bus publish fails the request returns 503 so the SDK can
retry.  The Bronze record is idempotent, so a retry is safe.
"""

from __future__ import annotations

import re
import time
import uuid
from datetime import datetime
from typing import Any, Literal, Optional, Sequence

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, field_validator

from config.settings import settings
from repositories.lake import BronzeRepository
from shared.auth.auth import Permissions
from shared.cache.cache import CacheClient, CacheKey, TTL
from shared.common.common import (
    APIResponse,
    BadRequestError,
    ServiceUnavailableError,
    utc_now,
)
from shared.events.events import Event, EventProducer, Topic
from shared.logger.logger import get_logger, metrics
from tenancy.surfaces.assignment import (
    propose_from_ingestion,
    registry_for_ingestion,
    stamp_tenant_surface,
)
from dependencies.providers import get_producer, get_registry

from ingestion.ingestion.generated_registry import (
    CANONICAL_EVENT_TYPES,
    EVENT_CONSENT_PURPOSE,
    EVENT_FAMILY,
)
from ingestion.ingestion.bronze_bulk import (
    BronzeSDKEvent,
    OutboxEvent,
    ingest_many,
)
from ingestion.ingestion.observation_envelope import sdk_source_provider
from ingestion.ingestion.ingestion_observability import (
    record_degraded,
    record_stage,
)
from ingestion.ingestion.sdk_version_tiers import (
    classify_sdk_version,
    sdk_version_advisory,
    sdk_version_ingress_blocked,
)
from ingestion.ingestion.sequence_integrity import analyze_batch_sequences
from ingestion.ingestion.validation import (
    EventValidationResult,
    RequestPrivacySignals,
    build_normalized_payload as _validated_normalized_payload,
    format_rejection,
    get_event_family as _validated_event_family,
    is_server_credential,
    validate_event,
)
# Capability-family metering seam (§7): durable evidence + meter for
# reconciliation at the canonical ingestion choke point.
from billing.metering_evidence.families import meter_family_usage  # noqa: E402
from governance.responsiveness.service import get_responsiveness_service

logger = get_logger("aether.service.ingestion.batch")
router = APIRouter(prefix="/v1", tags=["Ingestion"])

# CANONICAL_EVENT_TYPES, EVENT_CONSENT_PURPOSE, EVENT_FAMILY imported above
# from ingestion.ingestion.generated_registry — do not redefine here.

# Backend-side sensitive field patterns — scrub even if SDK missed them.
# Matched against all lower-cased dict keys, recursively.
_SENSITIVE_KEY_PATTERNS: list[re.Pattern] = [
    re.compile(p, re.IGNORECASE) for p in [
        r"private[_\s]?key", r"seed[_\s]?phrase", r"mnemonic",
        r"password", r"passwd", r"passphrase",
        r"secret[_\s]?key?", r"\bsecret\b",
        r"\bpin\b", r"card[_\s]?number", r"\bpan\b",
        r"\bcvv\b", r"\bcvc\b", r"cvv2",
        r"payment[_\s]?token", r"auth[_\s]?code",
        r"api[_\s]?key", r"access[_\s]?token", r"refresh[_\s]?token",
        r"bearer[_\s]?token", r"ssh[_\s]?key", r"id[_\s]?token",
        r"social[_\s]?security", r"\bssn\b", r"\bein\b", r"\btin\b",
        r"bank[_\s]?account", r"routing[_\s]?number", r"iban",
        r"totp[_\s]?secret", r"otp[_\s]?secret", r"recovery[_\s]?code",
        r"client[_\s]?secret", r"webhook[_\s]?secret",
        r"form[_\s]?value", r"field[_\s]?value", r"input[_\s]?value",
        r"entered[_\s]?text", r"clipboard", r"keystroke",
        r"raw[_\s]?message", r"message[_\s]?body", r"email[_\s]?body",
    ]
]

# Stable per-event rejection reason codes (used in EventResult.reason)
REJECT_UNKNOWN_TYPE = "unknown_event_type"
REJECT_CONSENT_DENIED = "consent_denied"
REJECT_CONSENT_REQUIRED = "consent_required"
REJECT_EXECUTION_CLAIM = "execution_by_aether_must_be_false"
REJECT_DEPLOYMENT_CONTEXT = "deployment_context_invalid"

# SDK-supplied canonical IDs are never trusted — identity resolution is
# backend-owned (see packages/shared/agent-deployment.ts). Keys matching
# these names (case/format-insensitive) are stripped from properties/context.
_CANONICAL_ENTITY_KEYS = frozenset({"canonical_entity_id", "canonicalentityid"})

SCHEMA_VERSION = "1.0.0"


def _attach_observation_envelope(
    normalized: dict[str, Any],
    *,
    batch_id: str,
    tenant_id: str,
    source_provider: Optional[str] = None,
    source_instance: Optional[str] = None,
) -> None:
    """Add the flag-gated Envelope-B projection consistently to V1 and V2 SDK intake.

    The flat normalized payload remains the compatibility surface. Envelope-B is
    additive and only built when the existing adoption flag is enabled. When the
    universal gateway is enabled, its validation and provenance stamping are
    applied before the envelope is persisted.
    """
    if not settings.observation_envelope.enabled:
        return

    try:
        from ingestion.ingestion.adapters.sdk import SdkIngressAdapter
        from ingestion.ingestion.gateway import validate_and_stamp

        adapter = SdkIngressAdapter()
        envelope = adapter.build_observation_envelope(
            normalized, source_provider=source_provider, source_instance=source_instance
        )
        if envelope is None:
            metrics.increment(
                "ingestion_observation_envelope_skipped_total",
                labels={"tenant_id": tenant_id},
            )
            return

        envelope_dict = envelope.to_bronze_additive()
        if settings.ingress_gateway.enabled:
            result = validate_and_stamp(
                envelope_dict,
                adapter=adapter,
                tenant_id=tenant_id,
            )
            if not result.accepted:
                logger.warning(
                    "observation_envelope gateway-rejected for batch %s event_id=%s reason=%s",
                    batch_id,
                    normalized.get("event_id"),
                    result.reasons,
                )
                metrics.increment(
                    "ingestion_observation_envelope_gateway_rejected_total",
                    labels={"tenant_id": tenant_id},
                )
                record_degraded(
                    tenant_id=tenant_id,
                    event_id=normalized.get("event_id"),
                )
                return
            normalized["observation_envelope"] = result.envelope
            return

        normalized["observation_envelope"] = envelope_dict
    except Exception as exc:
        logger.warning(
            "observation_envelope build failed for batch %s event_id=%s: %s",
            batch_id,
            normalized.get("event_id"),
            exc,
            exc_info=True,
        )
        metrics.increment(
            "ingestion_observation_envelope_build_failed_total",
            labels={"tenant_id": tenant_id},
        )

# ── Pydantic models ────────────────────────────────────────────────────────────

class EventContext(BaseModel):
    """Full SDK event context — mirrors EventContext in packages/shared/events.ts."""

    model_config = {"extra": "forbid"}

    # Core SDK fields
    library: Optional[dict[str, Any]] = None
    page: Optional[dict[str, Any]] = None
    device: Optional[dict[str, Any]] = None
    os: Optional[dict[str, Any]] = None
    network: Optional[dict[str, Any]] = None
    locale: Optional[str] = None
    timezone: Optional[str] = None
    # Temporal provenance (optional evidence; server computes the authoritative
    # envelope — see services/api/ingestion/ingestion/temporal_enforcement.py).
    utcOffsetMinutes: Optional[int] = None
    timeZoneSource: Optional[str] = None
    clockSource: Optional[str] = None
    userAgent: Optional[str] = None
    ip: Optional[str] = None
    consent: Optional[dict[str, Any]] = None

    # Attribution / campaign
    campaign: Optional[dict[str, Any]] = None

    # Cross-device fingerprinting (personalization-gated)
    fingerprint: Optional[dict[str, Any]] = None

    # Journey continuity
    journey: Optional[dict[str, Any]] = None

    # B2B / multi-tenant binding
    tenantId: Optional[str] = None
    orgId: Optional[str] = None

    # Multi-actor identity
    actorId: Optional[str] = None
    actorKind: Optional[str] = None
    beneficiaryActorId: Optional[str] = None

    # Delegation
    delegationId: Optional[str] = None
    delegationScope: Optional[list[str]] = None

    # Request evidence forwarded by a server SDK (captureRequestEvidence):
    # verified at ingestion, then removed before storage (raw IP / headers are
    # never persisted). See journeys/traffic/forwarded_evidence.py.
    requestEvidence: Optional[dict[str, Any]] = None
    # Agent protocol identity forwarded by a server SDK (MCP client / A2A
    # caller): graded at ingestion, replaced by the verdict before storage.
    # See journeys/traffic/protocol_identity.py.
    agentProtocol: Optional[dict[str, Any]] = None

    # Identity-stitching signals
    identityConfidence: Optional[float] = None
    identitySignals: Optional[list[str]] = None

    # Exposure-aware attribution
    impressions: Optional[list[dict[str, Any]]] = None

    # Reward enablement (A6)
    rewardCampaignId: Optional[str] = None
    rewardRuleId: Optional[str] = None
    rewardIdempotencyKey: Optional[str] = None
    rewardWalletAddress: Optional[str] = None

    # Attribution / fraud / consent linkage
    attributionResultId: Optional[str] = None
    fraudDecisionId: Optional[str] = None
    consentSnapshotId: Optional[str] = None

    # Provenance and data lineage
    provenance: Optional[dict[str, Any]] = None
    semantic: Optional[dict[str, Any]] = None
    trafficSource: Optional[dict[str, Any]] = None
    acquisitionEvidence: Optional[dict[str, Any]] = None
    privacy: Optional[dict[str, Any]] = None
    sampling: Optional[dict[str, Any]] = None
    sequence: Optional[dict[str, Any]] = None

    # Canonical envelope context v1 (packages/shared/events.ts). All optional +
    # additive at the MODEL layer; the SDKs stamp `surface` (and, progressively,
    # the rest) on every event. `extra="forbid"` above means these MUST be
    # declared or real SDK batches 422 at ingest. Backend persists them in the
    # opaque context JSONB; first-class promotion (e.g. surface attribution)
    # happens downstream. Requiredness is enforced separately and staged:
    # when settings.ingestion_v2.envelope_required_fields_enforced is on
    # (default in staging/production), release-critical events missing
    # sequence/schemaVersion/surface are rejected per-event with
    # `envelope_missing:<field>` (services/api/ingestion/ingestion/validation.py) rather
    # than failing the whole batch here.
    schemaVersion: Optional[str] = None
    surface: Optional[str] = None
    application: Optional[dict[str, Any]] = None
    operatingSystem: Optional[dict[str, Any]] = None
    semanticInput: Optional[dict[str, Any]] = None
    semanticHints: Optional[dict[str, Any]] = None
    dataQuality: Optional[dict[str, Any]] = None

    # Distributed tracing (flat legacy keys + nested canonical `correlation`)
    correlationId: Optional[str] = None
    causationId: Optional[str] = None
    traceId: Optional[str] = None
    correlation: Optional[dict[str, Any]] = None

    # External Agent Telemetry Plane V1 — AgentDeploymentContext
    # (packages/shared/agent-deployment.ts). Validated flag-gated in
    # _process_single_event; both key styles accepted from SDKs.
    agentDeployment: Optional[dict[str, Any]] = None
    agent_deployment: Optional[dict[str, Any]] = None

    # Agent lineage context blocks (packages/shared/observation-envelope.ts),
    # declared on agent events by the event registry and read by the agent
    # execution projector. They are source claims and references, never trusted
    # identity: verification comes only from the deployment registry.
    actor_context: Optional[dict[str, Any]] = None
    authority_context: Optional[dict[str, Any]] = None
    execution_context: Optional[dict[str, Any]] = None
    protocol_context: Optional[dict[str, Any]] = None


class BaseEvent(BaseModel):
    id: str = Field(..., min_length=1, max_length=128, description="Client-generated unique event ID")
    type: str = Field(..., description="Canonical event type from EventType registry")
    timestamp: str = Field(..., description="ISO8601 event timestamp")
    sessionId: str = Field(..., min_length=1, max_length=256)
    anonymousId: str = Field(..., min_length=1, max_length=256)
    userId: Optional[str] = Field(default=None, max_length=256)
    properties: Optional[dict[str, Any]] = Field(default_factory=dict)
    context: EventContext = Field(default_factory=EventContext)

    @field_validator("timestamp")
    @classmethod
    def validate_timestamp(cls, v: str) -> str:
        try:
            datetime.fromisoformat(v.replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            raise ValueError(f"Invalid ISO8601 timestamp: {v!r}")
        return v


class BatchRequest(BaseModel):
    batch: list[BaseEvent] = Field(..., min_length=1, max_length=500)
    sentAt: str = Field(..., description="ISO8601 batch send timestamp")
    consents: Optional[list[str]] = Field(
        default=None,
        description=(
            "When supplied, the batch must grant each required purpose in addition "
            "to event-level consent checks. An empty list grants no purposes."
        ),
    )
    context: Optional[dict[str, Any]] = None

    @property
    def granted_consents(self) -> Optional[frozenset[str]]:
        return None if self.consents is None else frozenset(self.consents)

    @field_validator("sentAt")
    @classmethod
    def validate_sent_at(cls, v: str) -> str:
        try:
            datetime.fromisoformat(v.replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            raise ValueError(f"Invalid ISO8601 sentAt: {v!r}")
        return v


class EventResult(BaseModel):
    id: str
    status: Literal["accepted", "duplicate", "rejected"]
    reason: Optional[str] = None


class BatchResponse(BaseModel):
    accepted: int
    duplicates: int
    rejected: int
    events: list[EventResult]
    batchId: str
    receivedAt: str
    requestId: Optional[str] = None
    usageEventId: Optional[str] = None
    usageEvidenceId: Optional[str] = None
    auditEventId: Optional[str] = None
    consentReceiptIds: list[str] = Field(default_factory=list)


def _consent_receipt_ids(payloads: Sequence[dict[str, Any]]) -> list[str]:
    """Return only authoritative receipt references on accepted observations."""
    receipt_ids: dict[str, None] = {}
    for payload in payloads:
        privacy = payload.get("privacy")
        receipt_id = privacy.get("consent_snapshot") if isinstance(privacy, dict) else None
        if isinstance(receipt_id, str) and receipt_id:
            receipt_ids.setdefault(receipt_id, None)
        # Only the validator writes this top-level map, never the SDK context.
        for ref in payload.get("consent_receipts", {}).values():
            if isinstance(ref, str) and ref:
                receipt_ids.setdefault(ref, None)
    return list(receipt_ids)


# ── Route ─────────────────────────────────────────────────────────────────────

@router.post("/batch", response_model=BatchResponse)
async def ingest_batch(
    request: Request,
    body: BatchRequest,
    producer: EventProducer = Depends(get_producer),
) -> dict:
    """
    Canonical SDK batch ingestion endpoint.

    Accepts 1–500 events per batch. Returns per-event status.
    Preserves client-generated event IDs for deduplication.

    Auth: Authorization: Bearer <api_key>  with write permission.
    """
    tenant = request.state.tenant
    tenant.require_permission(Permissions.WRITE)

    # ── V2 canary dispatch (PR 5 / FT-5-INGESTION-V2) ─────────────────────────
    # Flag-gated, default OFF. When enabled globally, or when this tenant is in
    # the canary list, route to the transactional typed-Bronze + outbox path.
    # The V1 path below is left entirely unchanged for every other tenant.
    request_privacy = RequestPrivacySignals.from_headers(getattr(request, "headers", {}))
    server_context = _build_server_context(request, tenant.tenant_id)
    # The site this request authenticated as. Already validated against the
    # credential's binding by the route policy; carried through so the install
    # projection can refuse a signal whose body names a different site.
    declared_site = getattr(request, "headers", {}).get("X-Aether-Site")
    response = await ingest_sdk_batch(
        body,
        tenant=tenant,
        request_privacy=request_privacy,
        server_context=server_context,
        producer=producer,
        declared_site=declared_site,
        request_id=getattr(request.state, "request_id", None),
    )
    return await _record_batch_audit(tenant, response)


def sdk_v2_selected(tenant_id: str) -> bool:
    """Whether this tenant's SDK intake uses the transactional typed-Bronze + outbox path."""
    iv2 = settings.ingestion_v2
    return bool(iv2.enabled or tenant_id in iv2.canary_tenants)


async def ingest_sdk_batch(
    body: "BatchRequest",
    *,
    tenant,
    request_privacy: RequestPrivacySignals,
    server_context: Optional[dict],
    producer: EventProducer,
    declared_site: Optional[str],
    request_id: Optional[str] = None,
) -> dict:
    """The one SDK intake dispatch, shared by /v1/batch and the deprecated aliases.

    Every caller reaches the same durable authority for its tenant: the
    transactional typed Bronze + outbox path when V2 is selected (the deploy
    default), else the legacy V1 spine. Returns the BatchResponse dict.
    """
    if sdk_v2_selected(tenant.tenant_id):
        return await _ingest_batch_v2(
            body=body,
            tenant=tenant,
            request_privacy=request_privacy,
            server_context=server_context,
            declared_site=declared_site,
            request_id=request_id,
        )
    response_model = await ingest_events(
        events=body.batch,
        tenant_id=tenant.tenant_id,
        request_privacy=request_privacy,
        server_context=server_context,
        granted_consents=body.granted_consents,
        sent_at=body.sentAt,
        producer=producer,
        declared_site=declared_site,
        request_id=request_id,
        credential_platform=getattr(tenant, "credential_platform", None),
        server_credential=is_server_credential(tenant),
    )
    return response_model.model_dump()


async def _record_batch_audit(tenant: Any, response: dict) -> dict:
    """Link a completed SDK batch to the existing tenant audit ledger.

    The route's WRITE gate is the authorization authority; this record is an
    audit of the permitted batch operation, not a newly minted authorization
    decision. Audit persistence is best-effort because observation and usage
    writes may already be durable by the time this function runs.
    """
    batch_id = response.get("batchId")
    tenant_id = getattr(tenant, "tenant_id", None)
    if not isinstance(batch_id, str) or not batch_id or not tenant_id:
        return response

    try:
        from governance.security.audit_ledger import audit_ledger

        user_id = getattr(tenant, "user_id", None)
        event = await audit_ledger.record(
            actor_id=str(user_id or "aether_ingestion"),
            actor_type="tenant_user" if user_id else "system",
            event_type="ingestion.batch",
            resource_type="observation_batch",
            resource_id=batch_id,
            action="ingest",
            outcome="allowed",
            tenant_id=tenant_id,
            metadata={
                "accepted_count": response.get("accepted", 0),
                "duplicate_count": response.get("duplicates", 0),
                "rejected_count": response.get("rejected", 0),
                "usage_event_id": response.get("usageEventId"),
                "usage_evidence_id": response.get("usageEvidenceId"),
                "consent_receipt_ids": response.get("consentReceiptIds", []),
            },
        )
        response["auditEventId"] = event.audit_event_id
    except Exception:
        # Intake has already written or acknowledged its governed result. Do not
        # turn an audit-store outage into a retry that can only appear duplicate;
        # the response omits auditEventId when no durable audit row was written.
        logger.warning(
            "ingestion batch audit write failed tenant=%s batch=%s",
            tenant_id,
            batch_id,
            exc_info=True,
        )
        metrics.increment("ingestion_batch_audit_write_failed_total")
    return response


# ── Canonical V1 ingestion spine ─────────────────────────────────────────────
# Shared by the /v1/batch V1 path and the deprecated /v1/ingest/events aliases
# (converged onto it via routes.py). Behavior is the pre-existing V1 body
# unchanged: per-event validate_event → _process_single_event →
# _apply_temporal_enforcement → observation-envelope flag block → durable
# Bronze write (sdk_events) BEFORE bus publish → identity fire-and-forget →
# Redis set_nx idempotency claim AFTER Bronze → release-on-publish-failure →
# producer.publish_batch → tally → sequence-integrity meters → family meter —
# with the same meters / logger messages in the same order.

async def ingest_events(
    events: Sequence[BaseEvent], *,
    tenant_id: str,
    request_privacy: RequestPrivacySignals,
    server_context: dict | None,
    granted_consents: Optional[frozenset[str]],
    sent_at: str | None,          # None → temporal enforcement uses received_at
    producer: EventProducer,
    declared_site: str | None = None,
    request_id: str | None = None,
    credential_platform: Optional[str] = None,
    server_credential: bool = False,
) -> BatchResponse:
    """Canonical V1 ingestion spine over a sequence of SDK events.

    Computes the batch envelope (batch_id / received_at / registry) internally,
    exactly as the /v1/batch handler did, and runs the full invariant ordering
    for every event. ``sent_at`` of None (the deprecated aliases carry no send
    time) makes temporal enforcement use ``received_at`` as its baseline.
    """
    received_dt = utc_now()
    received_at = received_dt.isoformat()
    # Deprecated aliases carry no send time — fall back to the server receive
    # time as the temporal-enforcement baseline (identical to the old /v1/batch
    # path whenever the caller did supply body.sentAt).
    sent_at_effective = sent_at if sent_at is not None else received_at
    batch_id = str(uuid.uuid4())
    registry = get_registry()
    # WO-15: one tenant surface registry read per batch (None when the flag is off).
    surface_registry = await registry_for_ingestion(tenant_id)

    results: list[EventResult] = []
    accepted_events: list[Event] = []
    accepted_raw: list[dict] = []

    metrics.increment("ingestion_batch_received_total", labels={"tenant_id": tenant_id})

    for sdk_event in events:
        # WS-E funnel telemetry: every observation that reaches the spine is
        # RECEIVED (flag-gated; no-op while observability is OFF).
        record_stage(
            tenant_id=tenant_id,
            event_id=sdk_event.id,
            event_type=sdk_event.type,
            stage="received",
            status="observed",
            path="sdk",
        )
        # WS-E Invariant #18: enforce-mode SDK version-tier blocking. Inert by
        # default (flag OFF / mode != enforce / blocked-after date not reached).
        if sdk_version_ingress_blocked(sdk_event.context.library):
            reason = _sdk_version_block_reason(sdk_event.context.library)
            results.append(EventResult(id=sdk_event.id, status="rejected", reason=reason))
            continue

        validation = await validate_event(
            sdk_event=sdk_event,
            tenant_id=tenant_id,
            batch_id=batch_id,
            received_at=received_at,
            granted_consents=granted_consents,
            request_privacy=request_privacy,
            server_credential=server_credential,
        )
        result = await _process_single_event(
            sdk_event=sdk_event,
            tenant_id=tenant_id,
            batch_id=batch_id,
            received_at=received_at,
            cache=registry.cache,
            granted_consents=granted_consents,
            request_privacy=request_privacy,
            validation=validation,
        )
        result = _apply_temporal_enforcement(
            sdk_event=sdk_event,
            result=result,
            normalized=validation.normalized_event,
            tenant_id=tenant_id,
            sent_at=sent_at_effective,
            received_at_dt=received_dt,
        )
        results.append(result)
        if result.status == "accepted":
            normalized = validation.normalized_event
            if normalized is None:  # pragma: no cover - typed invariant
                raise RuntimeError("accepted validation missing normalized event")
            # WS-E Invariant #18: advisory SDK version-tier label on the
            # normalized payload (additive; only when the compat flag is ON).
            _advisory = sdk_version_advisory(sdk_event.context.library)
            if _advisory is not None:
                normalized["sdk_tier"] = _advisory
            if server_context is not None:
                normalized["server_context"] = server_context
            _apply_forwarded_request_evidence(normalized)
            _apply_agent_protocol_identity(normalized)
            _apply_device_integrity(normalized, tenant_id)
            namespace = _stamp_identity_namespace(normalized, tenant_id, declared_site)
            stamp_tenant_surface(normalized, surface_registry, at=received_dt, declared_site=declared_site)
            _attach_observation_envelope(
                normalized, batch_id=batch_id, tenant_id=tenant_id,
                source_provider=sdk_source_provider(credential_platform),
                source_instance=namespace,
            )
            accepted_events.append(Event(
                topic=Topic.SDK_EVENTS_VALIDATED,
                tenant_id=tenant_id,
                source_service="ingestion.batch",
                correlation_id=batch_id,
                payload=normalized,
            ))
            accepted_raw.append(normalized)

    # ── Durable Bronze write BEFORE bus publish ────────────────────────────
    # If Bronze write fails, we must not acknowledge the events.
    if accepted_raw:
        try:
            bronze = BronzeRepository("sdk_events")
            for normalized in accepted_raw:
                await bronze.ingest(
                    source="sdk",
                    source_tag=f"batch:{batch_id}",
                    provider_record_id=normalized["event_id"],
                    payload=normalized,
                    schema_version=SCHEMA_VERSION,
                    entity_id=normalized.get("user_id") or normalized.get("anonymous_id", ""),
                    entity_type="user",
                    tenant_id=tenant_id,
                )
        except Exception as exc:
            logger.error(
                "Bronze write failed for batch %s: %s", batch_id, exc, exc_info=True
            )
            metrics.increment("ingestion_bronze_write_failed_total")
            raise ServiceUnavailableError(
                "Ingestion temporarily unavailable — please retry"
            )

    # ── Install-signal projection (fire-and-forget, non-blocking) ──────────
    # After Bronze durability for the same reason: the install verifier reads
    # back the loader's own sdk_loaded / sdk_initialized / sdk_init_failed
    # events, and it must not be able to report a site healthy on evidence that
    # ingestion itself has not durably accepted. A projection failure never
    # fails the request (see schedule_install_projection).
    if accepted_raw:
        from ingestion.sdk_distribution.install_verifier import schedule_install_projection

        schedule_install_projection(tenant_id, accepted_raw, declared_site)
        # WO-15: a bound site key no surface has held becomes a proposal.
        await propose_from_ingestion(tenant_id, surface_registry, declared_site=declared_site,
                                     credential_platform=credential_platform, at=received_dt)

    # ── Atomic idempotency claim AFTER Bronze write, BEFORE bus publish ───
    # Build a lookup from event_id → index in results so we can update in-place.
    event_id_to_result_idx: dict[str, int] = {}
    for idx, r in enumerate(results):
        event_id_to_result_idx[r.id] = idx

    claimed_keys: list[str] = []
    final_accepted_events: list[Event] = []
    final_accepted_raw: list[dict] = []

    for event, raw in zip(accepted_events, accepted_raw):
        idempotency_key = _make_idempotency_key(tenant_id, raw["event_id"], SCHEMA_VERSION)
        cache_key = f"aether:idempotency:{idempotency_key}"
        try:
            claimed = await registry.cache.set_nx(cache_key, "1", ttl=TTL.DAY)
        except Exception as exc:
            # Canonical identify resolution can mutate source-identity claims
            # and merge decisions. Do not bypass the only V1 event-ID dedupe
            # guard for those events when its cache is unavailable.
            if raw.get("event_type") == "identify":
                logger.error(
                    "Identify idempotency claim unavailable event_id=%s tenant=%s: %s",
                    raw.get("event_id", ""), tenant_id, exc,
                )
                # Nothing in this request has been published yet. Release
                # earlier claims so a retry can publish those events instead
                # of treating them as duplicates.
                for claimed_key in claimed_keys:
                    try:
                        await registry.cache.delete(claimed_key)
                    except Exception:
                        logger.warning(
                            "Could not release batch idempotency claim key=%s",
                            claimed_key,
                            exc_info=True,
                        )
                raise ServiceUnavailableError(
                    "Identity ingestion temporarily unavailable — please retry"
                ) from exc
            claimed = True  # preserve legacy fail-open behavior for other types
        if claimed:
            claimed_keys.append(cache_key)
            final_accepted_events.append(event)
            final_accepted_raw.append(raw)
        else:
            # Concurrent request already claimed this key — mark as duplicate
            result_idx = event_id_to_result_idx.get(raw["event_id"])
            if result_idx is not None:
                results[result_idx] = EventResult(id=raw["event_id"], status="duplicate")
            metrics.increment("ingestion_event_duplicate_total")

    accepted_events = final_accepted_events
    accepted_raw = final_accepted_raw

    # ── Event bus publish ─────────────────────────────────────────────────
    if accepted_events:
        try:
            await producer.publish_batch(accepted_events)
            metrics.increment(
                "ingestion_event_accepted_total",
                value=len(accepted_events),
                labels={"tenant_id": tenant_id},
            )
        except Exception as exc:
            logger.error(
                "Event bus publish failed for batch %s: %s", batch_id, exc, exc_info=True
            )
            metrics.increment("ingestion_publish_failed_total")
            # Release claimed idempotency keys so the SDK can retry cleanly
            for key in claimed_keys:
                try:
                    await registry.cache.delete(key)
                except Exception:
                    pass
            # Bronze is already written — events are recoverable.
            # Do NOT return accepted to the client; let the SDK retry.
            raise ServiceUnavailableError(
                "Ingestion temporarily unavailable — please retry"
            )

    # Identity resolution is consumed from SDK_EVENTS_VALIDATED by the
    # identity-worker role. V1 and V2 therefore share broker retry and replay
    # semantics; never launch request-local resolver work here.

    # ── Tally results ─────────────────────────────────────────────────────
    n_accepted = sum(1 for r in results if r.status == "accepted")
    n_duplicates = sum(1 for r in results if r.status == "duplicate")
    n_rejected = sum(1 for r in results if r.status == "rejected")

    metrics.increment("ingestion_event_duplicate_total", value=n_duplicates)
    metrics.increment("ingestion_event_rejected_total", value=n_rejected)
    _emit_sequence_integrity_meters(events, tenant_id)

    logger.info(
        "Batch %s processed: accepted=%d duplicates=%d rejected=%d tenant=%s",
        batch_id, n_accepted, n_duplicates, n_rejected, tenant_id,
    )

    # WS-E funnel: final per-event VALIDATED disposition + durable BRONZE for
    # accepted events (flag-gated; no-op while ingestion observability is OFF).
    for _res in results:
        record_stage(
            tenant_id=tenant_id, event_id=_res.id, stage="validated",
            status=_res.status, path="sdk",
        )
        if _res.status == "accepted":
            record_stage(
                tenant_id=tenant_id, event_id=_res.id, stage="bronze",
                status="accepted", path="sdk",
            )

    # Responsiveness spine: record the real first-event ACK (fast path).
    # Called after the WS-E funnel so the record reflects the real validated
    # disposition, and before the response is returned so the SDK sees the
    # heartbeat in the dashboard on its next poll. Best-effort: a failure here
    # never breaks ingestion (the spine is observability, not a data path).
    try:
        ack_dt = utc_now()
        ack_latency_ms = (ack_dt - received_dt).total_seconds() * 1000
        await get_responsiveness_service().record_first_event_ack(
            tenant_id=tenant_id,
            event_id=results[0].id if results else batch_id,
            batch_id=batch_id,
            received_at=received_at,
            ack_latency_ms=ack_latency_ms,
            environment=settings.env.value,
        )
    except Exception as exc:
        logger.warning("responsiveness first_event_ack failed: %s", exc)

    # Family seam: durable meter + evidence for accepted ingestion only
    # (advisory — no entitlement gate; metering never breaks the request).
    metering_outcome = None
    if n_accepted > 0:
        metering_outcome = await meter_family_usage(
            "ingestion", tenant_id, event_id=batch_id,
            quantity=n_accepted, enforce=False, raise_on_metering_error=False,
            metadata={"correlation_id": request_id} if request_id else None,
        )

    return BatchResponse(
        accepted=n_accepted,
        duplicates=n_duplicates,
        rejected=n_rejected,
        events=results,
        batchId=batch_id,
        receivedAt=received_at,
        requestId=request_id,
        usageEventId=getattr(metering_outcome, "metered_event_id", None),
        usageEvidenceId=getattr(metering_outcome, "evidence_id", None),
        consentReceiptIds=_consent_receipt_ids(accepted_raw),
    )


# ── V2 path (PR 5): transactional typed Bronze + outbox ───────────────────────

async def _ingest_batch_v2(
    body: BatchRequest,
    tenant,
    request_privacy: RequestPrivacySignals = RequestPrivacySignals(),
    server_context: Optional[dict] = None,
    declared_site: Optional[str] = None,
    request_id: str | None = None,
) -> dict:
    """Transactional /v1/batch path.

    Authenticate/validate/scrub/consent are handled exactly as V1 (reusing the
    same registry + scrub + consent helpers), then all accepted events are
    written — typed Bronze rows plus their transactional-outbox rows — in ONE
    transaction via ``ingest_many``. Database uniqueness is the idempotency
    source of truth (no Redis, no per-event create_task, no in-request publish;
    the outbox relay worker that drains ``event_outbox`` is PR 6). The response
    is the exact ``BatchResponse`` schema V1 returns, so V1/V2 are interchangeable.
    """
    received_dt = utc_now()
    received_at = received_dt.isoformat()
    batch_id = str(uuid.uuid4())

    metrics.increment("ingestion_batch_received_total", labels={"tenant_id": tenant.tenant_id})
    metrics.increment("ingestion_v2_batch_received_total", labels={"tenant_id": tenant.tenant_id})
    surface_registry = await registry_for_ingestion(str(tenant.tenant_id))

    granted_consents = body.granted_consents

    results: list[EventResult] = []
    candidates: list[BronzeSDKEvent] = []
    candidate_outbox: list[OutboxEvent] = []
    candidate_positions: list[int] = []  # results index for each candidate
    candidate_deployments: list[Optional[str]] = []

    for sdk_event in body.batch:
        # WS-E funnel telemetry: RECEIVED (flag-gated; no-op while OFF).
        record_stage(
            tenant_id=tenant.tenant_id,
            event_id=sdk_event.id,
            event_type=sdk_event.type,
            stage="received",
            status="observed",
            path="sdk",
        )
        # WS-E Invariant #18: enforce-mode SDK version-tier blocking (inert by
        # default — flag OFF / mode != enforce / blocked-after date not reached).
        if sdk_version_ingress_blocked(sdk_event.context.library):
            results.append(EventResult(
                id=sdk_event.id,
                status="rejected",
                reason=_sdk_version_block_reason(sdk_event.context.library),
            ))
            continue

        validation = await validate_event(
            sdk_event=sdk_event,
            tenant_id=tenant.tenant_id,
            batch_id=batch_id,
            received_at=received_at,
            granted_consents=granted_consents,
            request_privacy=request_privacy,
            server_credential=is_server_credential(tenant),
        )
        if not validation.allowed:
            results.append(EventResult(
                id=sdk_event.id,
                status="rejected",
                reason=format_rejection(validation, sdk_event),
            ))
            continue

        # Placeholder — final accepted/duplicate resolved by the bulk ingest.
        results.append(EventResult(id=sdk_event.id, status="accepted"))

        normalized = validation.normalized_event
        if normalized is None:  # pragma: no cover - typed invariant
            raise RuntimeError("accepted validation missing normalized event")

        temporal_result = _apply_temporal_enforcement(
            sdk_event=sdk_event,
            result=results[-1],
            normalized=normalized,
            tenant_id=tenant.tenant_id,
            sent_at=body.sentAt,
            received_at_dt=received_dt,
        )
        results[-1] = temporal_result
        if temporal_result.status != "accepted":
            continue
        # WS-E Invariant #18: advisory SDK version-tier label (additive; only
        # when the compat flag is ON).
        _advisory = sdk_version_advisory(sdk_event.context.library)
        if _advisory is not None:
            normalized["sdk_tier"] = _advisory
        if server_context is not None:
            normalized["server_context"] = server_context
        _apply_forwarded_request_evidence(normalized)
        _apply_agent_protocol_identity(normalized)
        _apply_device_integrity(normalized, str(tenant.tenant_id))
        namespace = _stamp_identity_namespace(normalized, tenant.tenant_id, declared_site)
        stamp_tenant_surface(normalized, surface_registry, at=received_dt, declared_site=declared_site)
        # Keep the transactional path on the same additive Envelope-B adoption
        # contract as V1; the default-off flag preserves existing payloads.
        _attach_observation_envelope(
            normalized, batch_id=batch_id, tenant_id=tenant.tenant_id,
            source_provider=sdk_source_provider(getattr(tenant, "credential_platform", None)),
            source_instance=namespace,
        )

        entity_id = normalized.get("user_id") or normalized.get("anonymous_id", "")
        candidates.append(BronzeSDKEvent(
            tenant_id=tenant.tenant_id,
            event_id=sdk_event.id,
            schema_version=SCHEMA_VERSION,
            batch_id=batch_id,
            event_type=sdk_event.type,
            event_family=_get_event_family(sdk_event.type),
            event_timestamp=sdk_event.timestamp,
            received_at=received_at,
            session_id=sdk_event.sessionId,
            anonymous_id=sdk_event.anonymousId,
            user_id=sdk_event.userId,
            entity_id=entity_id,
            payload=normalized,
            source="sdk",
            source_tag=f"batch:{batch_id}",
        ))
        candidate_outbox.append(OutboxEvent(
            tenant_id=tenant.tenant_id,
            event_id=sdk_event.id,
            topic=Topic.SDK_EVENTS_VALIDATED.value,
            partition_key=(entity_id or sdk_event.sessionId),
            payload=normalized,
        ))
        candidate_positions.append(len(results) - 1)
        candidate_deployments.append(validation.deployment_id)

    accepted_payloads: list[dict[str, Any]] = []
    if candidates:
        try:
            bulk = await ingest_many(candidates, candidate_outbox)
        except Exception as exc:
            logger.error(
                "V2 bulk ingest failed for batch %s: %s", batch_id, exc, exc_info=True
            )
            metrics.increment("ingestion_bronze_write_failed_total")
            raise ServiceUnavailableError(
                "Ingestion temporarily unavailable — please retry"
            )
        # bulk.statuses is aligned to candidate input order; map back to results.
        for pos, status, deployment_id in zip(
            candidate_positions, bulk.statuses, candidate_deployments
        ):
            normalized_status = "accepted" if status == "accepted" else "duplicate"
            results[pos] = EventResult(id=results[pos].id, status=normalized_status)
            if deployment_id and normalized_status == "accepted":
                from actions.agent.deployments import record_event_outcome
                await record_event_outcome(
                    tenant.tenant_id, deployment_id, "accepted"
                )

        # Install-signal projection, on the same terms as the V1 spine: after
        # durability, off the request path, never failing ingestion. Only rows
        # the bulk reported as accepted — a duplicate is a replay of a signal
        # already projected, and counting it again would inflate the record.
        accepted_payloads = [
            candidate.payload
            for candidate, status in zip(candidates, bulk.statuses)
            if status == "accepted"
        ]
        if accepted_payloads:
            # A failed, emulated or forged device attestation is risk evidence
            # on that exact event (never fails ingestion).
            try:
                from intelligence.risk360.assessment_producer import assess_event_device_integrity

                await assess_event_device_integrity(
                    tenant_id=str(tenant.tenant_id), payloads=accepted_payloads
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("event device integrity assessment failed: %s", type(exc).__name__)
        if accepted_payloads:
            from ingestion.sdk_distribution.install_verifier import (
                schedule_install_projection,
            )

            schedule_install_projection(
                tenant.tenant_id, accepted_payloads, declared_site
            )
            await propose_from_ingestion(
                str(tenant.tenant_id), surface_registry, declared_site=declared_site,
                credential_platform=getattr(tenant, "credential_platform", None), at=received_dt,
            )

    n_accepted = sum(1 for r in results if r.status == "accepted")
    n_duplicates = sum(1 for r in results if r.status == "duplicate")
    n_rejected = sum(1 for r in results if r.status == "rejected")

    metrics.increment(
        "ingestion_event_accepted_total",
        value=n_accepted,
        labels={"tenant_id": tenant.tenant_id},
    )
    metrics.increment("ingestion_event_duplicate_total", value=n_duplicates)
    metrics.increment("ingestion_event_rejected_total", value=n_rejected)
    _emit_sequence_integrity_meters(body.batch, tenant.tenant_id)

    logger.info(
        "Batch %s processed (v2): accepted=%d duplicates=%d rejected=%d tenant=%s",
        batch_id, n_accepted, n_duplicates, n_rejected, tenant.tenant_id,
    )

    # WS-E funnel: final per-event VALIDATED disposition + durable BRONZE for
    # accepted events (flag-gated; no-op while ingestion observability is OFF).
    for _res in results:
        record_stage(
            tenant_id=tenant.tenant_id, event_id=_res.id, stage="validated",
            status=_res.status, path="sdk",
        )
        if _res.status == "accepted":
            record_stage(
                tenant_id=tenant.tenant_id, event_id=_res.id, stage="bronze",
                status="accepted", path="sdk",
            )

    # Family seam: durable meter + evidence for accepted ingestion only
    # (advisory — no entitlement gate; metering never breaks the request).
    metering_outcome = None
    if n_accepted > 0:
        metering_outcome = await meter_family_usage(
            "ingestion", tenant.tenant_id, event_id=batch_id,
            quantity=n_accepted, enforce=False, raise_on_metering_error=False,
            metadata={"correlation_id": request_id} if request_id else None,
        )

    return BatchResponse(
        accepted=n_accepted,
        duplicates=n_duplicates,
        rejected=n_rejected,
        events=results,
        batchId=batch_id,
        receivedAt=received_at,
        requestId=request_id,
        usageEventId=getattr(metering_outcome, "metered_event_id", None),
        usageEvidenceId=getattr(metering_outcome, "evidence_id", None),
        consentReceiptIds=_consent_receipt_ids(accepted_payloads),
    ).model_dump()


# ── Per-event processing helpers ──────────────────────────────────────────────

async def _process_single_event(
    sdk_event: BaseEvent,
    tenant_id: str,
    batch_id: str,
    received_at: str,
    cache: CacheClient,
    granted_consents: Optional[frozenset[str]] = None,
    request_privacy: RequestPrivacySignals = RequestPrivacySignals(),
    validation: Optional[EventValidationResult] = None,
) -> EventResult:
    """Consume canonical validation, then apply V1 cache idempotency only."""

    decision = validation or await validate_event(
        sdk_event=sdk_event,
        tenant_id=tenant_id,
        batch_id=batch_id,
        received_at=received_at,
        granted_consents=granted_consents,
        request_privacy=request_privacy,
    )
    if not decision.allowed:
        return EventResult(
            id=sdk_event.id,
            status="rejected",
            reason=format_rejection(decision, sdk_event),
        )

    idempotency_key = _make_idempotency_key(
        tenant_id, sdk_event.id, SCHEMA_VERSION
    )
    cache_key = f"aether:idempotency:{idempotency_key}"
    if await _check_idempotency(cache, cache_key):
        metrics.increment("ingestion_event_duplicate_total")
        return EventResult(id=sdk_event.id, status="duplicate")

    if decision.deployment_id:
        from actions.agent.deployments import record_event_outcome
        await record_event_outcome(
            tenant_id, decision.deployment_id, "accepted"
        )

    return EventResult(id=sdk_event.id, status="accepted")


def _build_server_context(request: Request, tenant_id: str) -> Optional[dict]:
    """Server-observed request context: network enrichment + agent verification
    (declared user-agent vs. published IP ranges, and Web Bot Auth signatures).

    Agent verification runs whether or not network enrichment is enabled: it is a
    cheap header check, and only does an IP range lookup when the request's own
    ``User-Agent`` header declares a known AI agent or crawler.
    """
    context = _build_network_context(request, tenant_id)
    agent = _build_agent_verification(request)
    if agent is not None:
        context = dict(context or {})
        context["agent_verification"] = agent
    signed = _build_web_bot_auth(request)
    if signed is not None:
        context = dict(context or {})
        context["web_bot_auth"] = signed
    return context


def _apply_forwarded_request_evidence(normalized: dict) -> None:
    """Verify ``context.requestEvidence`` and replace it with verdicts only.

    Always removes the raw evidence (client IP, user-agent, signature headers)
    from the stored event, whether or not verification succeeds.
    """
    context = normalized.get("context")
    if not isinstance(context, dict) or "requestEvidence" not in context:
        return
    raw = context.pop("requestEvidence", None)
    try:
        from journeys.traffic.forwarded_evidence import verify_forwarded_request_evidence

        verdict = verify_forwarded_request_evidence(raw, time.time())
    except Exception as exc:  # verification must never break ingestion
        logger.warning("Forwarded request evidence failed (event continues): %s", exc)
        return
    if verdict is None:
        return
    server_ctx = dict(normalized.get("server_context") or {})
    server_ctx["forwarded_request"] = verdict
    normalized["server_context"] = server_ctx
    for kind in ("agent_verification", "web_bot_auth"):
        if kind in verdict:
            metrics.increment(
                "ingestion_forwarded_evidence_total",
                labels={"kind": kind, "verification": str(verdict[kind].get("verification"))},
            )


def _apply_agent_protocol_identity(normalized: dict) -> None:
    """Grade ``context.agentProtocol`` (MCP / A2A) and keep only the verdict."""
    context = normalized.get("context")
    if not isinstance(context, dict) or "agentProtocol" not in context:
        return
    raw = context.pop("agentProtocol", None)
    try:
        from journeys.traffic.protocol_identity import evaluate_agent_protocol

        verdict = evaluate_agent_protocol(raw)
    except Exception as exc:  # grading must never break ingestion
        logger.warning("Agent protocol identity failed (event continues): %s", exc)
        return
    if verdict is None:
        return
    server_ctx = dict(normalized.get("server_context") or {})
    server_ctx["agent_protocol"] = verdict
    normalized["server_context"] = server_ctx
    metrics.increment(
        "ingestion_agent_protocol_total",
        labels={"protocol": verdict["protocol"], "verification": verdict["verification"]},
    )


def _apply_device_integrity(normalized: dict, tenant_id: str) -> None:
    """Verify ``context.device.integrity.token`` and keep only the verdict.

    The token is issued by /sdk/device-integrity/verify after App Attest or Play
    Integrity, bound to the tenant and the install's anonymous id. It is always
    removed from the stored event, valid or not.
    """
    context = normalized.get("context")
    device = context.get("device") if isinstance(context, dict) else None
    if not isinstance(device, dict) or not isinstance(device.get("integrity"), dict):
        return
    integrity = device.pop("integrity")
    try:
        from config.settings import Environment
        from ingestion.device_integrity.tokens import token_key, verify_token

        key = token_key(
            settings.device_integrity.token_secret,
            allow_ephemeral=settings.env == Environment.LOCAL,
        )
        anonymous_id = normalized.get("anonymous_id") or normalized.get("anonymousId")
        verdict = (
            verify_token(key, integrity.get("token"), tenant_id=tenant_id, anonymous_id=anonymous_id)
            if key is not None else None
        )
    except Exception as exc:  # verification must never break ingestion
        logger.warning("Device integrity check failed (event continues): %s", exc)
        return
    server_ctx = dict(normalized.get("server_context") or {})
    server_ctx["device_integrity"] = verdict or {"verdict": "invalid_token"}
    normalized["server_context"] = server_ctx
    metrics.increment(
        "ingestion_device_integrity_total",
        labels={"verdict": (verdict or {}).get("verdict", "invalid_token")},
    )


def _build_web_bot_auth(request: Request) -> Optional[dict]:
    """Verify a Web Bot Auth (RFC 9421) signature on the request, if present."""
    try:
        from journeys.traffic.web_bot_auth import verify_starlette_request

        evidence = verify_starlette_request(request)
        if evidence is not None:
            metrics.increment(
                "ingestion_web_bot_auth_total",
                labels={"verification": evidence["verification"]},
            )
        return evidence
    except Exception as exc:  # verification must never break ingestion
        logger.warning("Web Bot Auth verification failed (event continues): %s", exc)
        return None


def _build_agent_verification(request: Request) -> Optional[dict]:
    try:
        from ingestion.ingestion.context_enricher import resolve_client_ip
        from journeys.traffic.agent_verification import server_agent_evidence

        headers = getattr(request, "headers", {}) or {}
        user_agent = headers.get("User-Agent") or headers.get("user-agent")
        if not user_agent:
            return None
        client = getattr(request, "client", None)
        client_ip, _source = resolve_client_ip(
            getattr(client, "host", None) if client else None,
            headers.get("X-Forwarded-For"),
            headers.get("CF-Connecting-IP"),
        )
        evidence = server_agent_evidence(user_agent, client_ip)
        if evidence is not None:
            metrics.increment(
                "ingestion_agent_verification_total",
                labels={"verification": evidence["verification"]},
            )
        return evidence
    except Exception as exc:  # verification must never break ingestion
        logger.warning("Agent verification failed (event continues): %s", exc)
        return None


def _build_network_context(request: Request, tenant_id: str) -> Optional[dict]:
    """Server-derived network context (flag-gated, default off — zero cost).

    Computed once per batch; the raw IP never leaves the enricher. Enrichment
    failures produce explicit states and never reject events.
    """
    if not settings.context_intelligence.enrichment_enabled:
        return None
    from ingestion.ingestion.context_enricher import enrich_request_context

    try:
        headers = getattr(request, "headers", {}) or {}
        client = getattr(request, "client", None)
        context = enrich_request_context(
            tenant_id=tenant_id,
            at=utc_now(),
            peer_ip=getattr(client, "host", None) if client else None,
            forwarded_for=headers.get("X-Forwarded-For"),
            cf_connecting_ip=headers.get("CF-Connecting-IP"),
        )
        metrics.increment(
            "ingestion_context_enrichment_total",
            labels={"tenant_id": tenant_id, "state": context.enrichment_state},
        )
        return context.as_payload()
    except Exception as exc:  # enrichment must never break ingestion
        logger.warning("Context enrichment failed (event continues): %s", exc)
        return None


def _apply_temporal_enforcement(
    sdk_event: BaseEvent,
    result: EventResult,
    normalized: Optional[dict],
    tenant_id: str,
    sent_at: Optional[str],
    received_at_dt: "datetime",
) -> EventResult:
    """Temporal mode ladder (off → shadow → warn → enforce) for one event.

    ``off`` returns immediately (zero cost). Active modes compute the
    server-authoritative temporal envelope identically — shadow only meters,
    warn also surfaces reasons, enforce applies reject/quarantine dispositions.
    The envelope rides the normalized payload (``temporal`` key) into Bronze.
    """
    mode = settings.temporal_integrity.mode_for_tenant(tenant_id)
    if mode == "off":
        return result

    from ingestion.ingestion.temporal_enforcement import enforce_temporal

    ctx = sdk_event.context
    decision = enforce_temporal(
        event_timestamp=sdk_event.timestamp,
        event_family=_get_event_family(sdk_event.type),
        context_timezone=ctx.timezone,
        context_offset_minutes=ctx.utcOffsetMinutes,
        context_tz_source=ctx.timeZoneSource,
        context_clock_source=ctx.clockSource,
        context_locale=ctx.locale,
        sent_at=sent_at,
        received_at=received_at_dt,
    )

    state = decision.envelope.temporal_state if decision.envelope else "invalid"
    metrics.increment(
        "ingestion_temporal_state_total",
        labels={"tenant_id": tenant_id, "state": state, "mode": mode},
    )
    for code in decision.reason_codes:
        metrics.increment(
            "ingestion_temporal_reason_total",
            labels={"tenant_id": tenant_id, "reason": code},
        )

    if decision.envelope is not None and normalized is not None:
        normalized["temporal"] = decision.envelope.model_dump_bronze()

    if result.status != "accepted":
        return result
    if mode == "enforce" and decision.blocked:
        metrics.increment(
            "ingestion_temporal_blocked_total",
            labels={"tenant_id": tenant_id, "disposition": decision.disposition},
        )
        return EventResult(
            id=sdk_event.id,
            status="rejected",
            reason=f"temporal_{decision.disposition}:" + ",".join(decision.reason_codes),
        )
    if mode == "warn" and decision.reason_codes:
        return EventResult(
            id=sdk_event.id,
            status="accepted",
            reason="temporal_warning:" + ",".join(decision.reason_codes),
        )
    return result


def _emit_sequence_integrity_meters(batch: list[BaseEvent], tenant_id: str) -> None:
    """Meter in-batch sequence gaps/duplicates (stateless, metrics only).

    Runs once per accepted batch over every event the client sent — rejected
    or duplicate events still carried ``context.sequence.event``, and the
    counter is a property of the client's stream, so excluding them would
    manufacture false gaps. Findings never change event dispositions.
    """
    findings = analyze_batch_sequences([
        {"sessionId": e.sessionId, "context": {"sequence": e.context.sequence}}
        for e in batch
    ])
    for finding in findings:
        if finding.kind == "gap":
            metrics.increment(
                "ingestion_sequence_gap_total",
                labels={"tenant_id": tenant_id},
            )
        else:
            metrics.increment(
                "ingestion_sequence_duplicate_total",
                labels={"tenant_id": tenant_id},
            )


def _make_idempotency_key(tenant_id: str, event_id: str, schema_version: str) -> str:
    """Tenant-scoped idempotency key: prevents cross-tenant collision."""
    import hashlib
    raw = f"{tenant_id}:{event_id}:{schema_version}"
    return hashlib.sha256(raw.encode()).hexdigest()[:40]


async def _check_idempotency(cache: CacheClient, cache_key: str) -> bool:
    """
    Returns True if duplicate (key already exists), False if new.
    Does NOT claim the key — atomic claim happens after Bronze write via set_nx.
    Falls back to False (allow) if cache unavailable (best-effort dedup).
    """
    try:
        existing = await cache.get(cache_key)
        return bool(existing)
    except Exception as exc:
        logger.warning("Idempotency check failed (allowing event): %s", exc)
        return False


def _build_normalized_payload(
    sdk_event: BaseEvent,
    tenant_id: str,
    batch_id: str,
    received_at: str,
) -> dict:
    """Compatibility wrapper over the canonical validation normalizer."""
    return _validated_normalized_payload(
        sdk_event=sdk_event,
        tenant_id=tenant_id,
        batch_id=batch_id,
        received_at=received_at,
    )


def _get_event_family(event_type: str) -> str:
    """Compatibility wrapper over the generated-registry family lookup."""
    return _validated_event_family(event_type)


def _sdk_version_block_reason(library: Optional[dict[str, Any]]) -> str:
    """Rejection reason for enforce-mode SDK version-tier blocking."""
    band = classify_sdk_version(
        (library or {}).get("version"), (library or {}).get("name")
    )
    label = (band.label or band.id).lower().replace(" ", "-")
    return f"sdk_version_blocked:{band.id}:{label}"


def _strip_canonical_entity_id(obj: Any) -> Any:
    """Recursively drop SDK-supplied canonical entity IDs from a payload.

    Identity resolution is backend-owned; a client-asserted canonical ID is
    never trusted (regardless of feature flags).
    """
    if isinstance(obj, dict):
        return {
            k: _strip_canonical_entity_id(v)
            for k, v in obj.items()
            if k.lower().replace("-", "_") not in _CANONICAL_ENTITY_KEYS
        }
    if isinstance(obj, list):
        return [_strip_canonical_entity_id(item) for item in obj]
    return obj


def _stamp_identity_namespace(
    normalized: dict[str, Any], tenant_id: str, declared_site: Optional[str]
) -> str:
    """Stamp the authenticated site as identity scope; discard caller scope."""
    context = dict(normalized.get("context") or {})
    # The route policy requires X-Aether-Site to match the publishable key's
    # site binding. Secret tenant-wide keys have no site binding, so they use a
    # tenant-local namespace. Never read identity scope from SDK context.
    context["identity_namespace"] = (
        f"site:{declared_site}" if declared_site else f"tenant:{tenant_id}"
    )
    normalized["context"] = context
    return context["identity_namespace"]


def _scrub_sensitive_fields(
    obj: Any,
) -> tuple[Any, bool]:
    """
    Recursively scrub dict keys matching sensitive patterns.
    Also walks into lists. Returns (scrubbed_value, had_sensitive_fields).
    """
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        had_sensitive = False
        for k, v in obj.items():
            k_lower = k.lower()
            is_sensitive = any(p.search(k_lower) for p in _SENSITIVE_KEY_PATTERNS)
            if is_sensitive:
                out[k] = "[REDACTED]"
                had_sensitive = True
            else:
                scrubbed_v, child_sensitive = _scrub_sensitive_fields(v)
                out[k] = scrubbed_v
                if child_sensitive:
                    had_sensitive = True
        return out, had_sensitive
    elif isinstance(obj, list):
        out_list: list[Any] = []
        had_sensitive = False
        for item in obj:
            scrubbed_item, child_sensitive = _scrub_sensitive_fields(item)
            out_list.append(scrubbed_item)
            if child_sensitive:
                had_sensitive = True
        return out_list, had_sensitive
    return obj, False
