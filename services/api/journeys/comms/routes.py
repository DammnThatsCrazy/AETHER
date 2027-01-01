"""Comms API routes.

Tenant surface:
    POST /v1/comms/webhook              Generic signed communication webhook
    POST /v1/comms/replies              Inbound reply ingestion
    POST /v1/comms/click-tokens         Issue signed post-click tokens
    POST /v1/comms/click-tokens/verify  Verify token → correlation evidence
    POST /v1/comms/click-tokens/tag-links  Per-recipient copies of a message
                                        body with every link tagged
    GET  /v1/comms/health               Tenant comms pipeline health

Operator surface (Kyber):
    GET  /v1/comms/admin/health         Fleet projection/resolution health

The webhook is the fastest provider-neutral integration path: any system
that can POST JSON with an HMAC signature can feed communications into
Aether without a dedicated connector (docs/product/comms/COMMS_GENERIC_WEBHOOK.md).
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from shared.common.all_rows import ALL_ROWS
from shared.auth.auth import Permissions
from shared.common.common import APIResponse, BadRequestError, ServiceUnavailableError
from shared.logger.logger import get_logger, metrics
from journeys.comms.contracts import COMMUNICATION_EVENT_TYPES
from journeys.communication360.contracts import ParticipantRosterAssertion
from journeys.communication360.participant_writer import ParticipantBindingAuthoringContext
from journeys.comms.click_token import (
    correlation_evidence_from_token,
    issue_click_token,
    verify_click_token,
)

logger = get_logger("aether.comms.routes")

router = APIRouter(prefix="/v1/comms", tags=["Communications"])

_MAX_EVENTS_PER_REQUEST = 500


class CommsWebhookEvent(BaseModel):
    event_type: str
    occurred_at: Optional[str] = None
    external_id: Optional[str] = None
    properties: dict[str, Any] = Field(default_factory=dict)
    participant_roster: Optional[ParticipantRosterAssertion] = None


class CommsWebhookBody(BaseModel):
    events: list[CommsWebhookEvent] = Field(..., min_length=1, max_length=_MAX_EVENTS_PER_REQUEST)
    provider: str = "webhook"


@router.post("/webhook")
async def generic_comms_webhook(request: Request, body: CommsWebhookBody) -> dict:
    """Generic signed communication webhook (Phase 12).

    Auth: tenant API key with write permission (standard middleware). When
    the tenant has a webhook signing secret configured, the
    X-Aether-Signature / X-Aether-Timestamp headers are additionally
    verified against the raw request body — invalid signatures are rejected.
    """
    tenant = request.state.tenant
    tenant.require_permission(Permissions.WRITE)

    signature = request.headers.get("X-Aether-Signature")
    timestamp = request.headers.get("X-Aether-Timestamp")
    # The tenant's signing secret lives in the credential authority (active
    # plus in-overlap previous). An unreadable authority fails closed: the
    # delivery is never accepted unsigned because the secret could not be read.
    from journeys.comms.webhook_secret import WebhookSecretUnavailable, verification_secrets
    try:
        secrets = await verification_secrets(tenant.tenant_id)
    except WebhookSecretUnavailable as exc:
        raise ServiceUnavailableError("communications webhook secret is unavailable") from exc
    signature_verified = False
    if secrets:
        from governance.security.integration_security import verify_signature
        raw = await request.body()
        if not (signature and timestamp and any(
            verify_signature(secret, raw, timestamp, signature) for secret in secrets
        )):
            metrics.increment(
                "comms_webhook_signature_failures_total",
                labels={"tenant_id": tenant.tenant_id},
            )
            raise BadRequestError("invalid webhook signature")
        signature_verified = True

    typed_roster_events = [event for event in body.events if event.participant_roster is not None]
    if typed_roster_events and not signature_verified:
        raise BadRequestError(
            "participant roster assertions require a configured valid tenant webhook signature"
        )

    # Besides communication lifecycle events, the webhook accepts the same
    # provider-namespaced profile and catalog records connectors ingest
    # (``<provider>.profile`` is identity evidence only, ``<provider>.campaign``
    # / ``.flow`` catalog records). Without profile records a recipient could
    # never gain the verified provider identity binding that the consent gate
    # needs to admit their first communication.
    provider_records = {f"{body.provider}{suffix}" for suffix in (".profile", ".campaign", ".flow")}
    unknown = [e.event_type for e in body.events
               if e.event_type not in COMMUNICATION_EVENT_TYPES
               and e.event_type not in provider_records]
    if unknown:
        raise BadRequestError(
            f"unknown communication event type(s): {sorted(set(unknown))[:5]}"
        )

    for event in typed_roster_events:
        roster = event.participant_roster
        assert roster is not None
        provider = str(body.provider or "").strip()
        event_provider = str(event.properties.get("provider") or provider).strip()
        provider_account_id = str(event.properties.get("provider_account_id") or "").strip()
        if not event.external_id or not event.external_id.strip():
            raise BadRequestError("participant roster events require external_id")
        if not event.occurred_at or not event.occurred_at.strip():
            raise BadRequestError("participant roster events require occurred_at")
        if not provider or event_provider != provider:
            raise BadRequestError("participant roster provider namespace must match the webhook provider")
        if not provider_account_id or provider_account_id != roster.provider_account_id:
            raise BadRequestError(
                "participant roster provider account must match the communication event account"
            )

    normalized = []
    for e in body.events:
        item = {
            "event_type": e.event_type,
            "source": body.provider,
            "external_id": e.external_id,
            "occurred_at": e.occurred_at,
            "properties": {**e.properties, "provider": e.properties.get("provider") or body.provider},
        }
        if e.participant_roster is not None:
            item["participant_roster"] = e.participant_roster.model_dump(
                mode="json", exclude_none=True
            )
            # This authority context is constructed after the request HMAC is
            # verified. It is never copied from caller-supplied JSON.
            item["participant_roster_authoring"] = {
                "actor_id": (
                    tenant.user_id
                    if isinstance(getattr(tenant, "user_id", None), str)
                    and tenant.user_id.strip()
                    else f"service:comms-webhook:{tenant.tenant_id}"
                ),
                "credential_class": str(getattr(tenant, "credential_class", "legacy")),
                "signature_verified": True,
                "authentication_method": "tenant_webhook_hmac",
            }
        normalized.append(item)
    from journeys.comms.ingest import ingest_normalized_events
    counts = await ingest_normalized_events(tenant.tenant_id, normalized)
    return APIResponse(data={"accepted": True, **counts}).to_dict()


@router.post("/webhook-secret")
async def rotate_comms_webhook_secret(request: Request) -> dict:
    """Mint (or rotate) the tenant's communications webhook signing secret.

    Admin only. The secret is returned in this response once and never again;
    the previous secret keeps verifying for the credential authority's overlap
    window. Once a secret exists every ``POST /v1/comms/webhook`` delivery must
    be signed, and only signed deliveries may carry a participant roster.
    """
    tenant = request.state.tenant
    tenant.require_permission(Permissions.ADMIN)
    from journeys.comms.webhook_secret import rotate_secret

    actor = getattr(tenant, "user_id", None) or f"service:comms-webhook:{tenant.tenant_id}"
    secret = await rotate_secret(tenant.tenant_id, actor=str(actor))
    return APIResponse(data={
        "webhook_secret": secret,
        "signature_header": "X-Aether-Signature",
        "timestamp_header": "X-Aether-Timestamp",
        "scheme": "HMAC_SHA256(secret, '<timestamp>.' + raw_body), hex, ±300s",
        "shown_once": True,
    }).to_dict()


class InboundReplyBody(BaseModel):
    provider: str = "inbound_parse"
    replies: list[dict[str, Any]] = Field(..., min_length=1, max_length=100)


@router.post("/replies")
async def ingest_replies(request: Request, body: InboundReplyBody) -> dict:
    """Inbound reply ingestion (Phase 13).

    Accepts structural reply metadata only — from, message ids, thread ids,
    headers. Bodies are not accepted; evidence stays a reference. Automated
    responses (DSN, out-of-office, loops) are detected and excluded from
    engagement while remaining recorded as facts.
    """
    tenant = request.state.tenant
    tenant.require_permission(Permissions.WRITE)

    from journeys.comms.replies import normalize_inbound_reply
    from journeys.comms.ingest import ingest_normalized_events

    normalized = []
    skipped = 0
    for reply in body.replies:
        event = normalize_inbound_reply(tenant.tenant_id, reply, provider=body.provider)
        if event:
            normalized.append(event)
        else:
            skipped += 1
    counts = await ingest_normalized_events(tenant.tenant_id, normalized) if normalized else {}
    return APIResponse(data={"accepted": len(normalized), "skipped": skipped, **counts}).to_dict()


class ClickTokenRequest(BaseModel):
    campaign_id: Optional[str] = None
    external_message_id: Optional[str] = None
    recipient_alias_id: Optional[str] = None
    recipient_email: Optional[str] = None  # hashed immediately, never stored
    link_id: Optional[str] = None
    sequence_step: Optional[int] = None
    ttl_seconds: int = Field(default=30 * 24 * 3600, ge=60, le=90 * 24 * 3600)


class ClickTokenBatchBody(BaseModel):
    tokens: list[ClickTokenRequest] = Field(..., min_length=1, max_length=1000)


@router.post("/click-tokens")
async def issue_click_tokens(request: Request, body: ClickTokenBatchBody) -> dict:
    """Issue signed post-click correlation tokens (Phase 11).

    Tenants append the returned token to campaign links as ``?ae=<token>``.
    Raw recipient emails, when provided, are hashed to tenant-scoped aliases
    before entering the token; they are never stored or echoed back.
    """
    tenant = request.state.tenant
    tenant.require_permission(Permissions.WRITE)

    from journeys.comms.mailbox import build_email_alias

    issued = []
    for req in body.tokens:
        alias_id = req.recipient_alias_id
        if not alias_id and req.recipient_email:
            alias = build_email_alias(req.recipient_email, tenant.tenant_id)
            alias_id = alias.alias_hash if alias else None
        token = issue_click_token(
            tenant.tenant_id,
            campaign_id=req.campaign_id,
            external_message_id=req.external_message_id,
            recipient_alias_id=alias_id,
            link_id=req.link_id,
            sequence_step=req.sequence_step,
            ttl_seconds=req.ttl_seconds,
        )
        issued.append({"token": token, "link_id": req.link_id})
    metrics.increment(
        "comms_click_tokens_issued_total", len(issued),
        labels={"tenant_id": tenant.tenant_id},
    )
    return APIResponse(data={"tokens": issued}).to_dict()


_MAX_TAG_BODY_CHARS = 512 * 1024


class TagLinksRecipient(BaseModel):
    recipient_email: Optional[str] = None  # hashed immediately, never stored or echoed
    recipient_alias_id: Optional[str] = None
    external_message_id: Optional[str] = None


class TagLinksBody(BaseModel):
    campaign_id: Optional[str] = None
    external_message_id: Optional[str] = None
    sequence_step: Optional[int] = None
    ttl_seconds: int = Field(default=30 * 24 * 3600, ge=60, le=90 * 24 * 3600)
    allowed_hosts: list[str] = Field(..., min_length=1, max_length=50)
    html: Optional[str] = Field(default=None, max_length=_MAX_TAG_BODY_CHARS)
    text: Optional[str] = Field(default=None, max_length=_MAX_TAG_BODY_CHARS)
    recipients: list[TagLinksRecipient] = Field(..., min_length=1, max_length=500)
    # Suppressed recipients (unsubscribe, complaint, provider suppression) get
    # no copy. The ledger check fails closed.
    skip_suppressed: bool = True


@router.post("/click-tokens/tag-links")
async def tag_links_route(request: Request, body: TagLinksBody) -> dict:
    """Return one copy of the message body per recipient, every link tagged.

    This is the whole integration for a sending system: render the message
    once, call this endpoint with the recipient list, send each returned copy
    to its recipient. Only links to ``allowed_hosts`` (the tenant's own sites,
    where the SDK runs) are tagged. Suppressed recipients come back with
    ``status: "suppressed"`` and no copy, so the sender must skip them; the
    ledger check fails closed. Recipients come back in request order and carry
    no email address. Aether never sends the message itself (ADR-C1).
    """
    tenant = request.state.tenant
    tenant.require_permission(Permissions.WRITE)
    if body.html is None and body.text is None:
        raise BadRequestError("Provide html and/or text")

    from journeys.comms.link_tagging import normalize_hosts, tag_message_for_recipients

    allowed = normalize_hosts(body.allowed_hosts)
    if not allowed:
        raise BadRequestError("allowed_hosts must list the tenant's own domains")

    recipients = [r.model_dump() for r in body.recipients]
    suppressed: set[int] = set()
    if body.skip_suppressed:
        from journeys.comms.mailbox import build_email_alias
        from journeys.comms.suppression_authority import SuppressionAuthorityService

        ledger = SuppressionAuthorityService()
        for index, recipient in enumerate(recipients):
            alias_id = recipient.get("recipient_alias_id")
            if not alias_id and recipient.get("recipient_email"):
                alias = build_email_alias(recipient["recipient_email"], tenant.tenant_id)
                alias_id = alias.alias_hash if alias else None
            if alias_id and await ledger.is_suppressed(tenant.tenant_id, recipient_alias_id=alias_id):
                suppressed.add(index)
                # Never mint tokens for a recipient who must not be contacted.
                recipients[index] = {"external_message_id": recipient.get("external_message_id")}

    result = tag_message_for_recipients(
        tenant.tenant_id,
        html=body.html,
        text=body.text,
        allowed_hosts=allowed,
        recipients=recipients,
        campaign_id=body.campaign_id,
        external_message_id=body.external_message_id,
        sequence_step=body.sequence_step,
        ttl_seconds=body.ttl_seconds,
    )
    metrics.increment(
        "comms_click_links_tagged_total", len(result.copies) - result.untagged,
        labels={"tenant_id": tenant.tenant_id},
    )
    def _copy(c) -> dict:
        if c.index in suppressed:
            return {"index": c.index, "status": "suppressed", "tagged": False, "html": None, "text": None}
        return {
            "index": c.index, "status": "tagged" if c.tagged else "untagged",
            "tagged": c.tagged, "html": c.html, "text": c.text,
            # Tenant-scoped hash (never the address): lets the sender report
            # delivery back through the comms webhook without the raw email.
            "recipient_alias_id": c.recipient_alias_id,
            "external_message_id": c.external_message_id,
        }

    return APIResponse(data={
        "recipients": [_copy(c) for c in result.copies],
        "links": [{"link_id": k, "url": v} for k, v in sorted(result.links.items())],
        "untagged_recipients": result.untagged - len(suppressed),
        "suppressed_recipients": len(suppressed),
    }).to_dict()


class ClickTokenVerifyBody(BaseModel):
    token: str


@router.post("/click-tokens/verify")
async def verify_click_token_route(request: Request, body: ClickTokenVerifyBody) -> dict:
    """Verify a click token and return campaign/identity correlation evidence."""
    tenant = request.state.tenant
    tenant.require_permission("read")
    result = verify_click_token(body.token, tenant.tenant_id)
    if not result.valid:
        return APIResponse(data={"valid": False, "error": result.error}).to_dict()
    evidence = correlation_evidence_from_token(body.token, tenant.tenant_id)
    return APIResponse(data={"valid": True, "evidence": evidence}).to_dict()


@router.get("/health")
async def comms_health(request: Request) -> dict:
    """Tenant-visible comms pipeline health (Phase 26)."""
    tenant = request.state.tenant
    tenant.require_permission("read")
    data = await _health_snapshot(tenant.tenant_id)
    return APIResponse(data=data).to_dict()


@router.get("/coverage")
async def comms_coverage(request: Request, provider: Optional[str] = None) -> dict:
    """Per-provider observation coverage for this tenant (honest, evidence-grounded).

    Reports identity-bridge and suppression coverage per registered comms
    provider alongside each provider's declared capabilities. Zero observations
    is reported as zero; readiness lives in the certification matrix, not here.
    """
    tenant = request.state.tenant
    tenant.require_permission("read")
    from journeys.comms.coverage import comms_coverage_report

    report = await comms_coverage_report(tenant.tenant_id, provider=provider)
    return APIResponse(data={"providers": report, "count": len(report)}).to_dict()


# ── Commercial entitlements + quotas (§20) ───────────────────────────────────

@router.get("/entitlement")
async def comms_entitlement(request: Request) -> dict:
    """The tenant's comms plan entitlement + current usage + quota state.

    Consumed by the connection wizard to show availability, limits, and any
    ``upgrade_required`` / ``quota_reached`` state BEFORE a connection is made.
    """
    tenant = request.state.tenant
    tenant.require_permission("read")
    from shared.auth.auth import PlanTier
    from journeys.comms.entitlements import CommsEntitlementPolicy, is_comms_connector
    from connectors.integrations.connectors.service import connector_service

    plan = getattr(tenant, "plan_tier", PlanTier.ALPHA)
    policy = CommsEntitlementPolicy()
    connectors = await connector_service.list_for_tenant(tenant.tenant_id)
    comms_conns = [c for c in connectors if is_comms_connector(c.get("connector_type", ""))]
    decision = policy.evaluate_connection(plan, current_connections=len(comms_conns))
    return APIResponse(data={
        "summary": policy.summary(plan),
        "current_connections": len(comms_conns),
        "connection_state": decision.state,
        "connection_allowed": decision.allowed,
        "reason": decision.reason,
    }).to_dict()


# ── Canonical suppression authority (§16) ────────────────────────────────────

@router.get("/suppressions")
async def list_suppressions(request: Request, limit: int = 200) -> dict:
    """Tenant-visible canonical suppression ledger (provider-reported vs
    Aether-enforced state visible per row)."""
    tenant = request.state.tenant
    tenant.require_permission("read")
    from journeys.comms.suppression_authority import SuppressionAuthorityService
    items = await SuppressionAuthorityService().list_for_tenant(
        tenant.tenant_id, limit=max(1, min(limit, 1000))
    )
    return APIResponse(data={"items": items}).to_dict()


# ── Provider identity bridge — provisional/unresolved queue (§13) ────────────

class IdentityResolveBody(BaseModel):
    canonical_entity_id: str = Field(..., min_length=1, max_length=200)


@router.get("/identities/provisional")
async def list_provisional_identities(request: Request, limit: int = 100) -> dict:
    """Provider identities awaiting resolution — the mapping-review queue."""
    tenant = request.state.tenant
    tenant.require_permission("read")
    from journeys.comms.identity_bridge import ProviderIdentityRepository
    items = await ProviderIdentityRepository().list_provisional(
        tenant.tenant_id, limit=max(1, min(limit, 500))
    )
    return APIResponse(data={"items": items}).to_dict()


@router.post("/identities/{identity_id}/resolve")
async def resolve_provisional_identity(
    identity_id: str, request: Request, body: IdentityResolveBody
) -> dict:
    """Map a provisional provider identity to a canonical entity (mapping review)."""
    tenant = request.state.tenant
    tenant.require_permission("write")
    from journeys.comms.identity_bridge import ProviderIdentityBridge
    row = await ProviderIdentityBridge().mark_resolved(
        tenant.tenant_id, identity_id, body.canonical_entity_id,
    )
    if row is None:
        raise BadRequestError("unknown provider identity")
    return APIResponse(data=row).to_dict()


# ── Cross-channel initiatives (Phase 10, ADR-C9) ─────────────────────────────

class InitiativeCreateBody(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    description: Optional[str] = Field(default=None, max_length=2000)
    campaign_ids: list[str] = Field(default_factory=list, max_length=50)


@router.post("/initiatives")
async def create_initiative(request: Request, body: InitiativeCreateBody) -> dict:
    """Create a cross-channel initiative and optionally attach member campaigns.

    Members are canonical campaign UUIDs from the existing registry; each
    keeps its own funnel and reconciliation — the initiative is rollup only.
    """
    tenant = request.state.tenant
    tenant.require_permission(Permissions.WRITE)
    from journeys.comms.initiatives import InitiativeRepository

    repo = InitiativeRepository()
    initiative = await repo.create(
        tenant.tenant_id, body.name, description=body.description,
    )
    for campaign_id in body.campaign_ids:
        await repo.add_member(
            tenant.tenant_id, initiative["initiative_id"], campaign_id,
        )
    return APIResponse(data={
        "initiative": initiative, "members_added": len(body.campaign_ids),
    }).to_dict()


@router.get("/initiatives")
async def list_initiatives(request: Request, limit: int = 50) -> dict:
    tenant = request.state.tenant
    tenant.require_permission("read")
    from journeys.comms.initiatives import InitiativeRepository

    items = await InitiativeRepository().list_for_tenant(
        tenant.tenant_id, limit=min(max(limit, 1), 100),
    )
    return APIResponse(data={"items": [
        {k: (str(v) if hasattr(v, "isoformat") else v) for k, v in i.items()}
        for i in items
    ]}).to_dict()


class InitiativeMemberBody(BaseModel):
    campaign_id: str


@router.post("/initiatives/{initiative_id}/members")
async def add_initiative_member(
    initiative_id: str, request: Request, body: InitiativeMemberBody,
) -> dict:
    tenant = request.state.tenant
    tenant.require_permission(Permissions.WRITE)
    from journeys.comms.initiatives import InitiativeRepository

    repo = InitiativeRepository()
    if await repo.get(tenant.tenant_id, initiative_id) is None:
        raise BadRequestError(f"initiative {initiative_id} not found")
    added = await repo.add_member(tenant.tenant_id, initiative_id, body.campaign_id)
    return APIResponse(data={"added": added}).to_dict()


@router.get("/initiatives/{initiative_id}/rollup")
async def initiative_rollup(initiative_id: str, request: Request) -> dict:
    """Macro rollup across member campaigns: per-member comms funnels and
    summed totals. Cross-channel identity overlap is not deduplicated at
    the initiative level (stated in the response notes)."""
    tenant = request.state.tenant
    tenant.require_permission("read")
    from journeys.comms.initiatives import InitiativeRollupService

    rollup = await InitiativeRollupService().rollup(tenant.tenant_id, initiative_id)
    if rollup is None:
        raise BadRequestError(f"initiative {initiative_id} not found")
    return APIResponse(data=rollup).to_dict()


admin_router = APIRouter(prefix="/v1/comms/admin", tags=["Kyber Communications"])


@admin_router.get("/health")
async def comms_admin_health(request: Request, tenant_id: Optional[str] = None) -> dict:
    """Operator fleet view: projection, resolution, and classification health."""
    from governance.security.request_context import require_kyber_operator
    require_kyber_operator(request)
    data = await _health_snapshot(tenant_id) if tenant_id else await _fleet_snapshot()
    return APIResponse(data=data).to_dict()


@admin_router.get("/coverage")
async def comms_admin_coverage(request: Request, tenant_id: Optional[str] = None) -> dict:
    """Operator coverage view: per-provider coverage for one tenant or the fleet.

    With ``?tenant_id=`` returns that tenant's per-provider coverage; without it,
    aggregates coverage across all observed tenants (fleet). Aggregate zeros are
    honest — providers nobody has wired yet report zero observations.
    """
    from governance.security.request_context import require_kyber_operator
    require_kyber_operator(request)
    from journeys.comms.coverage import comms_coverage_report

    if tenant_id:
        report = await comms_coverage_report(tenant_id)
        return APIResponse(
            data={"tenant_id": tenant_id, "providers": report, "count": len(report)}
        ).to_dict()

    from repositories.repos import get_pool

    pool = await get_pool()
    if pool is None:
        from journeys.comms.repository import _local_facts
        tenants = sorted({r.get("tenant_id") for r in _local_facts.values()})
    else:
        async with pool.acquire() as conn:
            records = await conn.fetch(
                "SELECT DISTINCT tenant_id FROM silver_comms_facts LIMIT 100"
            )
        tenants = [r["tenant_id"] for r in records]

    totals: dict[str, dict[str, Any]] = {}
    for t in (tn for tn in tenants if tn):
        for entry in await comms_coverage_report(t):
            p = entry["provider"]
            acc = totals.setdefault(p, {
                "provider": p,
                "tenants_observed": 0,
                "identities_observed": 0,
                "identities_resolved": 0,
                "identities_provisional": 0,
                "active_suppressions": 0,
            })
            acc["tenants_observed"] += 1
            for key in ("identities_observed", "identities_resolved",
                        "identities_provisional", "active_suppressions"):
                acc[key] += int(entry.get(key, 0))
    return APIResponse(
        data={
            "providers": sorted(totals.values(), key=lambda r: r["provider"]),
            "count": len(totals),
        }
    ).to_dict()


# ── Operator actions (Phase 21F) — permission-gated and audited ─────────────

async def _audit_operator_action(
    request: Request, *, action: str, tenant_id: str,
    resource_id: Optional[str], outcome: str, metadata: dict[str, Any],
) -> None:
    try:
        from governance.security.audit_ledger import AuditLedger
        actor = getattr(getattr(request.state, "tenant", None), "tenant_id", "operator")
        await AuditLedger().record(
            actor_id=str(actor),
            actor_type="olympus_operator",
            event_type="comms_operator_action",
            resource_type="communications",
            action=action,
            outcome=outcome,  # type: ignore[arg-type]
            tenant_id=tenant_id,
            resource_id=resource_id,
            metadata=metadata,
        )
    except Exception as exc:  # pragma: no cover — audit must not block remediation
        logger.warning("comms_operator_audit_failed action=%s: %s", action, exc)


class OperatorStateRebuildBody(BaseModel):
    tenant_id: str
    entity_id: str
    channel: str = "email"


@admin_router.post("/state/rebuild")
async def operator_rebuild_state(request: Request, body: OperatorStateRebuildBody) -> dict:
    """Rebuild one entity's communication state and journey from facts."""
    from governance.security.request_context import require_kyber_operator
    require_kyber_operator(request)
    from journeys.comms.rebuild_coalescer import get_rebuild_coalescer

    coalescer = get_rebuild_coalescer()
    await coalescer.request_rebuild(
        body.tenant_id, body.entity_id, channel=body.channel, reason="operator",
    )
    outcome = await coalescer.flush_key((body.tenant_id, body.entity_id))
    await _audit_operator_action(
        request, action="rebuild_state", tenant_id=body.tenant_id,
        resource_id=body.entity_id, outcome="allowed",
        metadata=outcome or {},
    )
    return APIResponse(data=outcome or {}).to_dict()


class OperatorGraphReprojectBody(BaseModel):
    tenant_id: str
    campaign_id: Optional[str] = None
    limit: int = Field(default=500, ge=1, le=5000)


@admin_router.post("/graph/reproject")
async def operator_reproject_graph(request: Request, body: OperatorGraphReprojectBody) -> dict:
    """Re-fold communication facts into the aggregated relationship graph.

    Idempotent: aggregates upsert in place, edges emit only on first
    observation / promotion transitions (ADR-C6), so repeated reprojection
    never explodes graph cardinality.
    """
    from governance.security.request_context import require_kyber_operator
    require_kyber_operator(request)
    from journeys.comms.graph_projection import CommsGraphProjector
    from journeys.comms.repository import CommsFactsRepository

    if not body.campaign_id:
        raise BadRequestError("campaign_id is required for graph reprojection")
    facts_repo = CommsFactsRepository()
    rows, _ = await facts_repo.list_for_campaign(
        body.tenant_id, body.campaign_id, limit=body.limit,
    )

    projector = CommsGraphProjector()
    projected = 0
    for row in rows:
        if await projector.project_fact(row) is not None:
            projected += 1
    await _audit_operator_action(
        request, action="reproject_graph", tenant_id=body.tenant_id,
        resource_id=body.campaign_id, outcome="allowed",
        metadata={"facts_scanned": len(rows), "relationships_updated": projected},
    )
    return APIResponse(data={
        "facts_scanned": len(rows), "relationships_updated": projected,
    }).to_dict()


class OperatorDsrEraseBody(BaseModel):
    tenant_id: str
    entity_id: str
    confirm: bool = False


@admin_router.post("/dsr/erase")
async def operator_dsr_erase(request: Request, body: OperatorDsrEraseBody) -> dict:
    """DSR erasure for one entity's communications (ADR-C10).

    Deletes communication facts and derived state; active suppression
    records are retained so opt-outs stay honored. Requires ``confirm=true``.
    """
    from governance.security.request_context import require_kyber_operator
    require_kyber_operator(request)
    if not body.confirm:
        raise BadRequestError("set confirm=true to execute DSR erasure")
    from journeys.comms.repository import CommsFactsRepository

    removed = await CommsFactsRepository().tombstone_by_profile(
        body.tenant_id, body.entity_id,
    )
    await _audit_operator_action(
        request, action="dsr_erase", tenant_id=body.tenant_id,
        resource_id=body.entity_id, outcome="allowed",
        metadata={"facts_removed": removed},
    )
    return APIResponse(data={"facts_removed": removed}).to_dict()


@admin_router.get("/sync-runs")
async def operator_sync_runs(
    request: Request, tenant_id: str, limit: int = 100
) -> dict:
    """Durable sync-run history for a tenant (Kyber Communications Operations)."""
    from governance.security.request_context import require_kyber_operator
    require_kyber_operator(request)
    from journeys.comms.sync_runs import SyncRunService
    items = await SyncRunService().list_for_tenant(
        tenant_id, limit=max(1, min(limit, 500))
    )
    return APIResponse(data={"items": items}).to_dict()


class OperatorSuppressionReconcileBody(BaseModel):
    tenant_id: str
    provider: str
    provider_reported: list[dict[str, Any]] = Field(default_factory=list, max_length=5000)


@admin_router.post("/suppressions/reconcile")
async def operator_reconcile_suppressions(
    request: Request, body: OperatorSuppressionReconcileBody
) -> dict:
    """Reconcile provider-reported suppressions against Aether's canonical set.

    Observe-only: reports drift and stamps reconciliation; never writes back to
    the provider unless suppression write-back is separately authorized.
    """
    from governance.security.request_context import require_kyber_operator
    require_kyber_operator(request)
    from journeys.comms.suppression_authority import SuppressionAuthorityService
    result = await SuppressionAuthorityService().reconcile(
        body.tenant_id, provider=body.provider,
        provider_reported=body.provider_reported,
    )
    await _audit_operator_action(
        request, action="reconcile_suppressions", tenant_id=body.tenant_id,
        resource_id=body.provider, outcome="allowed",
        metadata={"in_sync": result.get("in_sync")},
    )
    return APIResponse(data=result).to_dict()


def _signal_unavailable(signals: dict[str, Any], name: str) -> None:
    logger.warning("comms health signal %s unreadable", name, exc_info=True)
    signals.setdefault("unavailable", []).append(name)


async def _activation_signals(tenant_id: str) -> dict[str, Any]:
    """Best-effort turnkey/activation signals for the comms health card.

    Bounded, never raises — additive to the base health snapshot so the golden
    scenario's core assertions (facts/resolution) stay stable.
    """
    signals: dict[str, Any] = {}
    try:
        from journeys.comms.identity_bridge import ProviderIdentityRepository
        signals["provisional_identities"] = len(
            await ProviderIdentityRepository().list_provisional(tenant_id, limit=ALL_ROWS)
        )
    except Exception:
        _signal_unavailable(signals, "provisional_identities")
    try:
        from journeys.comms.suppression_authority import SuppressionAuthorityService
        signals["active_suppressions"] = len(
            await SuppressionAuthorityService().list_for_tenant(tenant_id, limit=ALL_ROWS)
        )
    except Exception:
        _signal_unavailable(signals, "active_suppressions")
    try:
        from journeys.comms.sync_runs import SyncRunService
        runs = await SyncRunService().list_for_tenant(tenant_id, limit=1)
        if runs:
            r = runs[0]
            signals["last_sync_run"] = {
                "status": r.get("status"), "mode": r.get("mode"),
                "completed_at": r.get("completed_at"),
                "records_received": r.get("records_received"),
                "safe_error_code": r.get("safe_error_code"),
            }
    except Exception:
        _signal_unavailable(signals, "last_sync_run")
    return signals


async def _health_snapshot(tenant_id: str) -> dict[str, Any]:
    from repositories.repos import get_pool
    pool = await get_pool()
    if pool is None:
        from journeys.comms.repository import _local_facts
        rows = [r for r in _local_facts.values() if r.get("tenant_id") == tenant_id]
        resolved = sum(1 for r in rows if r.get("campaign_id"))
        machine = sum(1 for r in rows if r.get("suspected_machine_activity"))
        base = {
            "tenant_id": tenant_id,
            "communication_facts": len(rows),
            "campaign_resolution_rate": round(resolved / len(rows), 4) if rows else None,
            "machine_event_rate": round(machine / len(rows), 4) if rows else None,
            "last_event_at": max((str(r.get("occurred_at")) for r in rows), default=None),
        }
        base.update(await _activation_signals(tenant_id))
        return base
    async with pool.acquire() as conn:
        rec = await conn.fetchrow(
            """
            SELECT COUNT(*) AS communication_facts,
                   COUNT(*) FILTER (WHERE campaign_id IS NOT NULL) AS resolved,
                   COUNT(*) FILTER (WHERE COALESCE(suspected_machine_activity, false)) AS machine,
                   MAX(occurred_at) AS last_event_at
            FROM silver_comms_facts WHERE tenant_id = $1
            """,
            tenant_id,
        )
    total = rec["communication_facts"] or 0
    base = {
        "tenant_id": tenant_id,
        "communication_facts": total,
        "campaign_resolution_rate": round((rec["resolved"] or 0) / total, 4) if total else None,
        "machine_event_rate": round((rec["machine"] or 0) / total, 4) if total else None,
        "last_event_at": str(rec["last_event_at"]) if rec["last_event_at"] else None,
    }
    base.update(await _activation_signals(tenant_id))
    return base


async def _fleet_snapshot() -> dict[str, Any]:
    from repositories.repos import get_pool
    pool = await get_pool()
    if pool is None:
        from journeys.comms.repository import _local_facts
        tenants = sorted({r.get("tenant_id") for r in _local_facts.values()})
        return {"tenants": [await _health_snapshot(t) for t in tenants if t]}
    async with pool.acquire() as conn:
        records = await conn.fetch(
            """
            SELECT tenant_id,
                   COUNT(*) AS communication_facts,
                   COUNT(*) FILTER (WHERE campaign_id IS NOT NULL) AS resolved,
                   COUNT(*) FILTER (WHERE COALESCE(suspected_machine_activity, false)) AS machine,
                   MAX(occurred_at) AS last_event_at
            FROM silver_comms_facts
            GROUP BY tenant_id ORDER BY COUNT(*) DESC LIMIT 100
            """,
        )
    return {
        "tenants": [
            {
                "tenant_id": r["tenant_id"],
                "communication_facts": r["communication_facts"],
                "campaign_resolution_rate": (
                    round((r["resolved"] or 0) / r["communication_facts"], 4)
                    if r["communication_facts"] else None
                ),
                "machine_event_rate": (
                    round((r["machine"] or 0) / r["communication_facts"], 4)
                    if r["communication_facts"] else None
                ),
                "last_event_at": str(r["last_event_at"]) if r["last_event_at"] else None,
            }
            for r in records
        ]
    }
