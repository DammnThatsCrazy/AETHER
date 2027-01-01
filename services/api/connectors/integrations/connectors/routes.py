"""Connector ingestion routes.

* ``router`` (``/v1/integrations/connectors``) — tenant-scoped connector
  management + manual sync/test + authenticated webhook ingest + comms webhook
  endpoint registry management.
* ``admin_router`` (``/v1/admin/kyber/connectors``) — operator-gated,
  aggregate-only connector health.

Production external webhook delivery (unauthenticated, signature-verified)
targets a public ``/v1/integrations/webhooks/{connector}`` endpoint. Provider
adapters use their native scheme when declared; generic webhooks use Aether's
timestamped HMAC scheme. Comms providers use server-controlled durable endpoint
ids (``/v1/integrations/webhooks/comms/{connector}/{endpoint_id}``) resolved
server-side — never an ``X-Aether-Tenant-ID`` header.
"""
from __future__ import annotations

from typing import Any, Literal, Optional

from fastapi import APIRouter, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from governance.security.request_context import require_kyber_operator
from shared.common.all_rows import ALL_ROWS
from shared.common.common import (
    APIResponse,
    BadRequestError,
    ForbiddenError,
    NotFoundError,
    ServiceUnavailableError,
)
from shared.logger.logger import get_logger

from connectors.integrations.connectors.registry import descriptor_for, get_connector
from connectors.integrations.connectors.service import connector_service

logger = get_logger("aether.service.connectors.routes")

router = APIRouter(prefix="/v1/integrations/connectors", tags=["Integrations — Connectors"])
admin_router = APIRouter(prefix="/v1/admin/kyber/connectors", tags=["Admin — Kyber Connectors"])
# Sources and source authority cover every intake path, so they are mounted without the connectors flag.
sources_admin_router = APIRouter(prefix=admin_router.prefix, tags=["Admin — Kyber Sources"])
# Public webhook router — no API key auth, signature-verified in the handler.
# Mounted under PUBLIC_PATH_PREFIXES in feature_gate.py.
webhook_public_router = APIRouter(prefix="/v1/integrations/webhooks", tags=["Integrations — Webhooks"])


def _tenant_id(request: Request, permission: str = "read") -> str:
    request.state.tenant.require_permission(permission)
    tid = getattr(request.state.tenant, "tenant_id", None)
    if not tid:
        raise ForbiddenError("Tenant context is required")
    return tid


def _actor(request: Request) -> str:
    t = getattr(request.state, "tenant", None)
    return getattr(t, "user_id", None) or getattr(t, "tenant_id", None) or "system"


def _require_operator(request: Request):
    from governance.security.request_context import require_kyber_operator
    return require_kyber_operator(request)


class ConnectorConfigure(BaseModel):
    name: Optional[str] = None
    config: Optional[dict[str, Any]] = None
    enabled: Optional[bool] = None
    secret_configured: Optional[bool] = None
    credential: Optional[str] = None  # raw credential stored inline to vault; sets secret_ref


class IntegrationManifestApproval(BaseModel):
    approved_purposes: list[str]
    processing_basis: str
    allowed_fields: list[str]
    provider_admin_installed: bool = False


@router.get("")
async def list_connectors(request: Request):
    tenant_id = _tenant_id(request)
    return APIResponse(data={"items": await connector_service.list_for_tenant(tenant_id)}).to_dict()


# Staging can expose metadata without mounting sync, credentials or webhooks.
discovery_router = APIRouter(prefix=router.prefix, tags=router.tags)


@router.post("/discovery/scan")
@discovery_router.post("/discovery/scan")
async def scan_configured_integrations(request: Request):
    tenant_id = _tenant_id(request, "write")
    from connectors.integrations.discovery import discover_for_tenant

    items = await discover_for_tenant(tenant_id)
    return APIResponse(data={"items": items, "count": len(items)}).to_dict()


@router.get("/discovery/detections")
@discovery_router.get("/discovery/detections")
async def get_detected_integrations(request: Request):
    tenant_id = _tenant_id(request)
    from connectors.integrations.discovery import list_detections

    items = await list_detections(tenant_id)
    return APIResponse(data={"items": items, "count": len(items)}).to_dict()


@router.get("/manifests")
@discovery_router.get("/manifests")
async def get_integration_manifests(request: Request):
    tenant_id = _tenant_id(request)
    from connectors.integrations.discovery import list_manifests

    items = await list_manifests(tenant_id)
    return APIResponse(data={"items": items, "count": len(items)}).to_dict()


@router.post("/manifests/{connector_type}/draft")
async def draft_integration_manifest(
    connector_type: str,
    request: Request,
):
    tenant_id = _tenant_id(request, "admin")
    if get_connector(connector_type) is None:
        raise NotFoundError("connector")
    from connectors.integrations.discovery import create_draft_manifest

    stored = await create_draft_manifest(
        tenant_id,
        connector_type,
        actor_id=_actor(request),
    )
    return APIResponse(data=stored).to_dict()


@router.put("/manifests/{connector_type}")
async def approve_integration_manifest(
    connector_type: str,
    body: IntegrationManifestApproval,
    request: Request,
):
    tenant_id = _tenant_id(request, "admin")
    if get_connector(connector_type) is None:
        raise NotFoundError("connector")
    from connectors.integrations.discovery import approve_manifest

    stored = await approve_manifest(
        tenant_id,
        connector_type,
        approved_purposes=body.approved_purposes,
        processing_basis=body.processing_basis,
        allowed_fields=body.allowed_fields,
        provider_admin_installed=body.provider_admin_installed,
        actor_id=_actor(request),
    )
    return APIResponse(data=stored).to_dict()


@router.get("/{connector_type}")
async def get_connector_config(connector_type: str, request: Request):
    tenant_id = _tenant_id(request)
    if get_connector(connector_type) is None:
        raise NotFoundError("connector")
    cfg = await connector_service.get(tenant_id, connector_type)
    descriptor = descriptor_for(connector_type)
    return APIResponse(data={"descriptor": descriptor, "config": cfg}).to_dict()


@router.put("/{connector_type}")
async def configure_connector(connector_type: str, body: ConnectorConfigure, request: Request):
    tenant_id = _tenant_id(request, "write")
    if get_connector(connector_type) is None:
        raise NotFoundError("connector")
    # Comms connectors are plan-gated (§20): enforce entitlement on enable, with
    # an explicit upgrade_required / quota_reached reason (never a silent drop).
    if body.enabled:
        from journeys.comms.entitlements import CommsEntitlementPolicy, is_comms_connector
        if is_comms_connector(connector_type):
            from shared.auth.auth import PlanTier
            from shared.common.common import ForbiddenError
            plan = getattr(getattr(request.state, "tenant", None), "plan_tier",
                           PlanTier.ALPHA)
            existing = await connector_service.list_for_tenant(tenant_id)
            current = sum(
                1 for c in existing
                if c.get("enabled") and c.get("connector_type") != connector_type
                and is_comms_connector(c.get("connector_type", ""))
            )
            decision = CommsEntitlementPolicy().evaluate_connection(
                plan, current_connections=current,
            )
            if not decision.allowed:
                raise ForbiddenError(
                    f"comms entitlement {decision.state}: {decision.reason}"
                )
    stored = await connector_service.configure(
        tenant_id, connector_type, name=body.name or "", config=body.config,
        enabled=body.enabled, secret_configured=body.secret_configured,
        credential=body.credential, actor_id=_actor(request),
    )
    return APIResponse(data=stored).to_dict()


@router.post("/{connector_type}/test")
async def test_connector(connector_type: str, request: Request):
    tenant_id = _tenant_id(request, "write")
    if get_connector(connector_type) is None:
        raise NotFoundError("connector")
    _ = tenant_id
    return APIResponse(data=(await connector_service.test(tenant_id, connector_type)).model_dump()).to_dict()


@router.post("/{connector_type}/sync")
async def sync_connector(connector_type: str, request: Request, since: Optional[str] = None):
    """Trigger a sync. ``since`` (ISO-8601) selects a historical backfill window;
    omit it for an incremental sync from the connector's last cursor."""
    tenant_id = _tenant_id(request, "write")
    if get_connector(connector_type) is None:
        raise NotFoundError("connector")
    result = await connector_service.sync(
        tenant_id, connector_type, actor_id=_actor(request), since=since,
    )
    return APIResponse(data=result.model_dump()).to_dict()


@router.get("/{connector_type}/sync-runs")
async def list_connector_sync_runs(connector_type: str, request: Request, limit: int = 50):
    """Durable sync-run history — the customer-visible sync progress surface."""
    tenant_id = _tenant_id(request, "read")
    if get_connector(connector_type) is None:
        raise NotFoundError("connector")
    runs = await connector_service.list_sync_runs(
        tenant_id, connector_type, limit=max(1, min(limit, 200))
    )
    return APIResponse(data={"items": runs}).to_dict()


@router.post("/{connector_type}/webhook")
async def ingest_connector_webhook(connector_type: str, request: Request):
    """Authenticated, tenant-scoped webhook ingest (for testing/manual delivery).
    Production external delivery uses the public endpoint described in the module
    docstring."""
    tenant_id = _tenant_id(request, "write")
    if get_connector(connector_type) is None:
        raise NotFoundError("connector")
    raw = await request.body()
    sig = request.headers.get("X-Aether-Signature")
    ts = request.headers.get("X-Aether-Timestamp")
    # Secret resolved from the vault when enabled; None means unavailable.
    result = await connector_service.ingest_webhook(
        connector_type, tenant_id, raw_body=raw, signature=sig, timestamp=ts,
        secret=None, headers=dict(request.headers),
    )
    return APIResponse(data=result).to_dict()


# ── Public provider webhook ingestion ─────────────────────────────────────────
# This route is UNAUTHENTICATED by API key.  It is listed in PUBLIC_PATH_PREFIXES
# so the middleware skips token auth.  Security is enforced inside the handler via
# provider-native or Aether HMAC signature verification.
#
# Tenant routing: Shopify deliveries resolve the tenant from the shop domain in
# X-Shopify-Shop-Domain (else the body ``domain``; the two must agree when both
# are present), which must match exactly one enabled stored Shopify binding.
# The domain is only a routing candidate: that tenant's own secret must then
# verify the HMAC over the raw body.
# Other non-comms connectors still scope the secret lookup by the
# X-Aether-Tenant-ID header; the tenant's own stored secret must then verify.
# Every denial past connector lookup returns the same generic 400 so the
# response never reveals whether a tenant, connector or secret exists.
#
# Generic Aether HMAC delivery also enforces a five-minute replay window.

_WEBHOOK_REJECTED = "webhook rejected"


async def _shopify_tenant_for(raw_body: bytes, headers: dict[str, str]) -> Optional[str]:
    """Tenant whose single enabled Shopify binding owns the delivery's shop domain."""
    import json as _json

    from connectors.providers.shopify.auth import _stored_shop_domain
    from connectors.providers.shopify.webhook import ShopifyWebhookAdapter

    try:
        payload = _json.loads(raw_body or b"{}")
        domain = ShopifyWebhookAdapter.shop_domain_from_payload(payload, headers=headers)
    except (TypeError, ValueError, AttributeError):
        return None
    rows = await connector_service.repo.find_many(
        filters={"connector_type": "shopify"}, limit=ALL_ROWS,
    )
    tenants = {
        row["tenant_id"] for row in rows
        if row.get("enabled")
        and _stored_shop_domain((row.get("config") or {}).get("shop_domain")) == domain
    }
    return tenants.pop() if len(tenants) == 1 else None


@webhook_public_router.post("/{connector_type}")
async def public_webhook_ingest(connector_type: str, request: Request):
    """
    Public provider webhook ingestion (non-comms connectors).

    - No API key required.
    - Provider-native or Aether HMAC signature verification.
    - Shopify: tenant from X-Shopify-Shop-Domain or the body domain (unique
      stored binding), then that tenant's HMAC must verify.
    - Other connectors: tenant from X-Aether-Tenant-ID, authenticated by that
      tenant's stored secret.
    - Generic HMAC replay prevention: 5-minute timestamp window.
    - Idempotent: duplicate webhook event IDs are detected and skipped.
    - Comms connectors are permanently denied here — they use the server-controlled
      /comms/{connector}/{endpoint_id} route (never a tenant header, ADR-C11).

    Headers:
      X-Aether-Tenant-ID: <tenant_id>       (non-Shopify connectors only)
      X-Aether-Signature: <hmac_sha256_hex>  (generic webhook only)
      X-Aether-Timestamp: <unix_epoch_int>   (generic webhook only)
      Provider-native signature headers     (declared adapter schemes)
    """
    from shared.common.common import BadRequestError
    from shared.logger.logger import metrics as _metrics

    connector = get_connector(connector_type)
    if connector is None:
        raise NotFoundError("connector")

    # Comms webhooks resolve tenant ownership through durable server-controlled
    # endpoint ids — never this header. A comms connector on the header route is
    # a permanent denial (ADR-C11); tenants use /comms/{connector}/{endpoint_id}.
    from journeys.comms.entitlements import is_comms_connector
    if is_comms_connector(connector_type):
        _metrics.increment("connector_webhook_rejected_total", labels={
            "connector": connector_type, "reason": "tenant_header_disallowed",
        })
        raise BadRequestError(
            "comms webhooks must use a durable endpoint id "
            "(POST /v1/integrations/webhooks/comms/{connector}/{endpoint_id}), "
            "not the X-Aether-Tenant-ID header"
        )

    def _reject(reason: str) -> BadRequestError:
        _metrics.increment("connector_webhook_rejected_total", labels={
            "connector": connector_type, "reason": reason,
        })
        return BadRequestError(_WEBHOOK_REJECTED)

    raw_body = await request.body()
    headers = dict(request.headers)
    if connector_type == "shopify":
        tenant_id = await _shopify_tenant_for(raw_body, headers) or ""
    else:
        tenant_id = request.headers.get("X-Aether-Tenant-ID", "").strip()
    if not tenant_id:
        raise _reject("tenant_unresolved")

    signature = request.headers.get("X-Aether-Signature", "").strip()
    timestamp = request.headers.get("X-Aether-Timestamp", "").strip()
    uses_native_signature = callable(
        getattr(connector, "verify_webhook_signature", None)
    )
    if not uses_native_signature and (not signature or not timestamp):
        raise _reject("missing_signature")

    # Resolve tenant's connector secret from vault
    cfg_record = await connector_service.get(tenant_id, connector_type)
    if not cfg_record or not cfg_record.get("enabled"):
        raise _reject("connector_disabled")

    from connectors.integrations.connectors.base import ConnectorConfig
    config = ConnectorConfig(**cfg_record)
    secret: Optional[str] = None
    if config.secret_configured:
        secret = await connector_service._resolve_secret(config)
    if not secret:
        raise _reject("secret_missing")

    from connectors.integrations.webhook_policy import (
        verify_provider_webhook_signature,
    )

    if not verify_provider_webhook_signature(
        connector,
        raw_body=raw_body,
        headers=headers,
        secret=secret,
        signature=signature,
        timestamp=timestamp,
    ):
        raise _reject("invalid_signature")

    # Signature verified — ingest the webhook
    result = await connector_service.ingest_webhook(
        connector_type, tenant_id,
        raw_body=raw_body, signature=signature, timestamp=timestamp,
        secret=secret, headers=headers,
    )
    _metrics.increment("connector_webhook_received_total", labels={"connector": connector_type})

    return APIResponse(data=result).to_dict()


# ── Comms provider webhooks — server-controlled durable endpoint ids ──────────
# Comms connectors never resolve tenant ownership from a request header. Each
# tenant mints a high-entropy endpoint id (below) whose public URL is
# /v1/integrations/webhooks/comms/{connector}/{endpoint_id}; the id resolves
# server-side to exactly one (tenant, connector, environment). The id alone is
# not authentication — the provider signature is still verified.

@webhook_public_router.post("/comms/{connector_type}/{endpoint_id}")
async def comms_webhook_by_endpoint(connector_type: str, endpoint_id: str, request: Request):
    """Server-controlled comms webhook receiver (ADR-C11).

    Tenant ownership is resolved server-side from the durable ``whe_`` endpoint
    registry — never an ``X-Aether-Tenant-ID`` header. Unknown, revoked, or
    mismatched endpoints return a uniform 404 that does not reveal whether the
    id, tenant, or connector exists. Signature verification, metadata-only
    quarantine, and audit are owned by ``connector_service.ingest_webhook`` so a
    denial stays closed even if verification is skipped by a future caller.
    """
    from shared.logger.logger import metrics as _metrics
    from journeys.comms.entitlements import is_comms_connector
    from connectors.integrations.providers.payment_rails.webhook_endpoints import (
        DOMAIN_COMMS,
        webhook_endpoint_registry,
    )

    connector = get_connector(connector_type)
    if connector is None or not is_comms_connector(connector_type):
        raise NotFoundError("connector")

    endpoint = await webhook_endpoint_registry.resolve(
        endpoint_id, connector_type, domain=DOMAIN_COMMS
    )
    if endpoint is None:
        raise NotFoundError("webhook endpoint")
    tenant_id = endpoint["tenant_id"]

    raw_body = await request.body()
    signature = request.headers.get("X-Aether-Signature", "").strip()
    timestamp = request.headers.get("X-Aether-Timestamp", "").strip()

    cfg_record = await connector_service.get(tenant_id, connector_type)
    if not cfg_record or not cfg_record.get("enabled"):
        _metrics.increment("connector_webhook_rejected_total", labels={
            "connector": connector_type, "reason": "connector_disabled",
        })
        raise ForbiddenError("Connector not enabled for this tenant")

    from connectors.integrations.connectors.base import ConnectorConfig
    from connectors.integrations.providers.payment_rails.signature_verify import (
        ENDPOINT_SECRET,
    )
    config = ConnectorConfig(**cfg_record) if cfg_record else None
    # endpoint_secret providers (Mailchimp, Postmark) send no cryptographic
    # signature — the server-resolved durable endpoint id above *is* the
    # authentication — so there is no secret to resolve or compare. Signing
    # providers still require a configured secret (public key for SendGrid,
    # HMAC secret for Customer.io, generic Aether HMAC for Klaviyo).
    scheme = getattr(connector, "signature_scheme", None)
    secret: Optional[str] = None
    if scheme != ENDPOINT_SECRET:
        if config and config.secret_configured:
            secret = await connector_service._resolve_secret(config)
        if not secret:
            _metrics.increment("connector_webhook_rejected_total", labels={
                "connector": connector_type, "reason": "secret_missing",
            })
            raise ForbiddenError("Connector webhook secret not configured")

    # Providers may sign webhooks via URL query params (e.g. Iterable carries
    # its ``signature``/``ts`` HMAC in the webhook URL) rather than a header;
    # merge the request's query params into the headers mapping a native
    # verifier reads so those schemes resolve without provider-name branching
    # (ADR-C11). HTTP headers win on any collision.
    signed_headers = {**dict(request.query_params), **dict(request.headers)}
    result = await connector_service.ingest_webhook(
        connector_type, tenant_id,
        raw_body=raw_body, signature=signature, timestamp=timestamp,
        secret=secret, headers=signed_headers,
    )
    if not result.get("accepted"):
        reason = str(result.get("reason", "rejected"))
        _metrics.increment("connector_webhook_rejected_total", labels={
            "connector": connector_type, "reason": reason,
        })
        # Verified failures are permanent 4xx so the provider does not retry;
        # durable acceptance would return 2xx.
        raise BadRequestError(f"webhook rejected: {reason}")
    _metrics.increment("connector_webhook_received_total", labels={"connector": connector_type})
    return APIResponse(data=result).to_dict()


@webhook_public_router.get("/comms/{connector_type}/{endpoint_id}")
async def comms_webhook_validation(connector_type: str, endpoint_id: str, request: Request):
    """Setup validation probe for GET-probing comms providers (Mailchimp).

    Mailchimp GET-probes a webhook URL when it is configured and expects 200.
    Resolution is server-side (uniform 404 for unknown/revoked ids — the same
    closed denial as POST). Only providers that declare ``supports_get_validation``
    accept the probe; everything else keeps the 404 so a GET never leaks whether
    an endpoint exists. No signature is involved — the probe carries nothing to
    verify, and the durable endpoint id is the credential (ADR-C11).
    """
    from journeys.comms.entitlements import is_comms_connector
    from connectors.integrations.providers.payment_rails.webhook_endpoints import (
        DOMAIN_COMMS,
        webhook_endpoint_registry,
    )

    connector = get_connector(connector_type)
    if connector is None or not is_comms_connector(connector_type):
        raise NotFoundError("connector")
    if not getattr(connector, "supports_get_validation", False):
        raise NotFoundError("webhook endpoint")
    endpoint = await webhook_endpoint_registry.resolve(
        endpoint_id, connector_type, domain=DOMAIN_COMMS
    )
    if endpoint is None:
        raise NotFoundError("webhook endpoint")
    return APIResponse(data={"validated": True, "endpoint_id": endpoint_id}).to_dict()


# ── Comms webhook endpoint management (tenant-admin) ───────────────────────────

class WebhookEndpointCreate(BaseModel):
    environment: str = "sandbox"


def _comms_connector_or_404(connector_type: str):
    connector = get_connector(connector_type)
    if connector is None:
        raise NotFoundError("connector")
    from journeys.comms.entitlements import is_comms_connector
    if not is_comms_connector(connector_type):
        raise NotFoundError("connector")
    return connector


@router.post("/{connector_type}/webhook-endpoints")
async def create_comms_webhook_endpoint(connector_type: str, body: WebhookEndpointCreate, request: Request):
    """Mint a durable, high-entropy public webhook endpoint id for this comms connector."""
    _comms_connector_or_404(connector_type)
    tenant_id = _tenant_id(request, "admin")
    from connectors.integrations.providers.payment_rails.webhook_endpoints import (
        DOMAIN_COMMS,
        webhook_endpoint_registry,
    )
    ep = await webhook_endpoint_registry.create(
        tenant_id, connector_type, body.environment,
        created_by=_actor(request), domain=DOMAIN_COMMS,
    )
    return APIResponse(data=ep).to_dict()


@router.get("/{connector_type}/webhook-endpoints")
async def list_comms_webhook_endpoints(connector_type: str, request: Request):
    """List this tenant's durable webhook endpoints for a comms connector."""
    _comms_connector_or_404(connector_type)
    tenant_id = _tenant_id(request, "admin")
    from connectors.integrations.providers.payment_rails.webhook_endpoints import (
        DOMAIN_COMMS,
        webhook_endpoint_registry,
    )
    return APIResponse(
        data=await webhook_endpoint_registry.list_for(
            tenant_id, connector_type, domain=DOMAIN_COMMS
        )
    ).to_dict()


@router.post("/{connector_type}/webhook-endpoints/rotate")
async def rotate_comms_webhook_endpoint(connector_type: str, body: WebhookEndpointCreate, request: Request):
    """Revoke this tenant's active endpoints for the slot and mint a fresh one."""
    _comms_connector_or_404(connector_type)
    tenant_id = _tenant_id(request, "admin")
    from connectors.integrations.providers.payment_rails.webhook_endpoints import (
        DOMAIN_COMMS,
        webhook_endpoint_registry,
    )
    ep = await webhook_endpoint_registry.rotate(
        tenant_id, connector_type, body.environment,
        actor=_actor(request), domain=DOMAIN_COMMS,
    )
    return APIResponse(data=ep).to_dict()


@router.post("/{connector_type}/webhook-endpoints/{endpoint_id}/revoke")
async def revoke_comms_webhook_endpoint(connector_type: str, endpoint_id: str, request: Request):
    """Revoke a durable webhook endpoint (unknown or cross-tenant ids are 404)."""
    _comms_connector_or_404(connector_type)
    tenant_id = _tenant_id(request, "admin")
    from connectors.integrations.providers.payment_rails.webhook_endpoints import (
        webhook_endpoint_registry,
    )
    ok = await webhook_endpoint_registry.revoke(tenant_id, endpoint_id, actor=_actor(request))
    if not ok:
        raise NotFoundError("webhook endpoint")
    return APIResponse(data={"endpoint_id": endpoint_id, "state": "revoked"}).to_dict()


# ── Kyber operator (aggregate-only) ────────────────────────────────────────────

@admin_router.get("/overview")
async def connectors_overview(request: Request):
    _require_operator(request)
    return APIResponse(data=await connector_service.overview()).to_dict()


@admin_router.get("/health")
async def connectors_health(request: Request):
    _require_operator(request)
    return APIResponse(data=await connector_service.overview()).to_dict()


@admin_router.get("/feeders")
async def feeders_health(request: Request, tenant_id: Optional[str] = None, limit: int = 100):
    """Kyber feeder health — recent Dune feeder run records across all tenants
    (or scoped to a single tenant via ?tenant_id=).

    Returns rows_ingested, rows_promoted, rows_rejected, promotion_rate, and
    status per run so operators can diagnose freshness/quality gate failures.
    """
    _require_operator(request)
    from connectors.integrations.dune_feeder.service import get_feeder_health
    items = await get_feeder_health(tenant_id=tenant_id, limit=max(1, min(limit, 500)))
    return APIResponse(data={"items": items, "count": len(items)}).to_dict()


@sources_admin_router.get("/sources")
async def connector_sources(
    request: Request, tenant_id: Optional[str] = None, as_of: Optional[AwareDatetime] = None,
):
    """Sources of one tenant, or Aether's own (the ``olympus`` scope) without ``tenant_id``.

    With ``as_of``, the last daily snapshot kept at or before that moment;
    ``taken_at`` says when it was made. Labels are not kept in snapshots.
    """
    require_kyber_operator(request)
    from connectors.integrations.source_inventory import source_inventory
    from connectors.integrations.source_operations import inventory_as_of
    from shared.integration_contracts.source_relationship import OLYMPUS_SOURCE_TENANT_ID

    scope = tenant_id or OLYMPUS_SOURCE_TENANT_ID
    if as_of is None:
        return APIResponse(data=await source_inventory(scope)).to_dict()
    kept = await inventory_as_of(scope, as_of)
    if kept is None:
        raise NotFoundError("source snapshot at or before this time")
    return APIResponse(data=kept).to_dict()


@sources_admin_router.get("/sources/snapshots")
async def source_snapshots(request: Request, tenant_id: Optional[str] = None):
    """When the source inventory of this scope was kept, newest first."""
    require_kyber_operator(request)
    from config.settings import settings
    from connectors.integrations.source_operations import snapshot_days
    from shared.integration_contracts.source_relationship import OLYMPUS_SOURCE_TENANT_ID

    days = await snapshot_days(tenant_id or OLYMPUS_SOURCE_TENANT_ID)
    return APIResponse(data={"items": days, "count": len(days),
                             "schedule_enabled": settings.provider_runtime.source_snapshots_enabled}).to_dict()


@sources_admin_router.get("/sources/operations")
async def source_operations_view(request: Request, tenant_id: Optional[str] = None):
    """Recovery work, corrections, rights clean-up and the reach of each source. Changes nothing."""
    require_kyber_operator(request)
    from connectors.integrations.source_operations import source_operations
    from shared.integration_contracts.source_relationship import OLYMPUS_SOURCE_TENANT_ID

    return APIResponse(data=await source_operations(tenant_id or OLYMPUS_SOURCE_TENANT_ID)).to_dict()


@sources_admin_router.get("/sources/reconciliation")
async def source_reconciliation(request: Request, tenant_id: str, hours: int = 24):
    """Compare what one tenant's sources delivered with the semantic facts made from it. Changes nothing.

    ``facts_missing`` should be 0. ``refused`` events stay without a fact on
    purpose: their person was erased, or consent or source rights were withdrawn.
    ``more`` is 1 when the window holds more rows than one answer reads.
    """
    require_kyber_operator(request)
    from datetime import datetime, timedelta, timezone

    from ingestion.ingestion.readmission import ReadmissionUnavailable
    from shared.semantic.backfill import reconcile_tenant_facts

    if not 1 <= hours <= 24 * 31:
        raise BadRequestError("hours must be between 1 and 744")
    until = datetime.now(timezone.utc)
    since = until - timedelta(hours=hours)
    try:
        counts = await reconcile_tenant_facts(tenant_id, since=since, until=until, repair=False, max_rows=5000)
    except ReadmissionUnavailable:
        raise ServiceUnavailableError("consent or source-rights authority") from None
    return APIResponse(data={"tenant_id": tenant_id, "since": since.isoformat(), "until": until.isoformat(),
                             **counts}).to_dict()


class SourceAuthorityRuleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    domain: str = Field(min_length=1, max_length=64)
    property_path: Literal["value"] = "value"
    source_precedence: list[str] = Field(default_factory=list, max_length=50)
    conflict_strategy: Literal["precedence", "latest", "hold"] = "precedence"
    valid_from: Optional[AwareDatetime] = None
    valid_to: Optional[AwareDatetime] = None
    tenant_id: Optional[str] = Field(None, min_length=1, max_length=256)
    environment_id: Optional[str] = Field(None, min_length=1, max_length=64)
    policy_ref: Optional[str] = Field(None, max_length=256)


class EquivalenceKeyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    domain: str = Field(min_length=1, max_length=64)
    key_components: list[str] = Field(default_factory=lambda: ["object_id", "action"], min_length=1, max_length=10)
    candidate_types: list[str] = Field(default_factory=list, max_length=50)
    equivalence_window: Optional[str] = Field(None, max_length=64)
    normalization_rules: list[str] = Field(default_factory=list, max_length=10)
    semantic_dedupe_policy: Literal["collapse", "keep"] = "collapse"
    valid_from: Optional[AwareDatetime] = None
    valid_to: Optional[AwareDatetime] = None
    tenant_id: Optional[str] = Field(None, min_length=1, max_length=256)
    environment_id: Optional[str] = Field(None, min_length=1, max_length=64)


async def _audit_rule(actor: Any, tenant_id: Optional[str], rule_id: str, change: str, *,
                      what: str = "rule") -> None:
    from governance.security.audit_ledger import audit_ledger
    from shared.integration_contracts.source_relationship import OLYMPUS_SOURCE_TENANT_ID

    await audit_ledger.record(
        actor_id=str(actor.actor_id), actor_type="olympus_operator", event_type=f"source_authority.{what}_{change}",
        resource_type=f"source_authority_{what}", resource_id=rule_id, action="configure", outcome="allowed",
        tenant_id=tenant_id or OLYMPUS_SOURCE_TENANT_ID, metadata={"change": change})


@sources_admin_router.get("/source-authority/rules")
async def list_source_authority_rules(
    request: Request, tenant_id: Optional[str] = None, domain: Optional[str] = None,
):
    """A tenant's rules together with the global ones that also apply to it."""
    require_kyber_operator(request)
    from shared.semantic.authority_store import SourceAuthorityStore, rule_view

    rules = await SourceAuthorityStore().rules(tenant_id, domain)
    return APIResponse(data={"items": [rule_view(rule) for rule in rules], "count": len(rules)}).to_dict()


@sources_admin_router.post("/source-authority/rules")
async def add_source_authority_rule(body: SourceAuthorityRuleBody, request: Request):
    """Add a rule for one tenant, or a global one without ``tenant_id``. Rules are closed, never edited."""
    actor = require_kyber_operator(request)
    from shared.semantic.authority_store import SourceAuthorityStore, rule_view

    try:
        rule = await SourceAuthorityStore().add_rule(**body.model_dump())
    except ValueError as error:
        raise BadRequestError(str(error)) from None
    await _audit_rule(actor, body.tenant_id, rule.rule_id, "added")
    return APIResponse(data=rule_view(rule)).to_dict()


@sources_admin_router.post("/source-authority/rules/{rule_id}/close")
async def close_source_authority_rule(rule_id: str, request: Request, tenant_id: Optional[str] = None):
    """End a rule now. Answers for earlier times keep using it."""
    actor = require_kyber_operator(request)
    from shared.semantic.authority_store import SourceAuthorityStore

    if not await SourceAuthorityStore().close_rule(rule_id, tenant_id=tenant_id):
        raise NotFoundError("open source-authority rule")
    await _audit_rule(actor, tenant_id, rule_id, "closed")
    return APIResponse(data={"rule_id": rule_id, "closed": True}).to_dict()


@sources_admin_router.get("/source-authority/equivalence-keys")
async def list_equivalence_keys(request: Request, tenant_id: Optional[str] = None, domain: Optional[str] = None):
    """A tenant's keys together with the global ones. A key says which statements are about one occurrence."""
    require_kyber_operator(request)
    from shared.semantic.authority_store import SourceAuthorityStore, key_view

    keys = await SourceAuthorityStore().keys(tenant_id, domain)
    return APIResponse(data={"items": [key_view(key) for key in keys], "count": len(keys)}).to_dict()


@sources_admin_router.post("/source-authority/equivalence-keys")
async def add_equivalence_key(body: EquivalenceKeyBody, request: Request):
    """Add a key for one tenant, or a global one without ``tenant_id``. Keys are closed, never edited."""
    actor = require_kyber_operator(request)
    from shared.semantic.authority_store import SourceAuthorityStore, key_view

    try:
        key = await SourceAuthorityStore().add_key(**body.model_dump())
    except ValueError as error:
        raise BadRequestError(str(error)) from None
    await _audit_rule(actor, body.tenant_id, key.key_id, "added", what="equivalence_key")
    return APIResponse(data=key_view(key)).to_dict()


@sources_admin_router.post("/source-authority/equivalence-keys/{key_id}/close")
async def close_equivalence_key(key_id: str, request: Request, tenant_id: Optional[str] = None):
    """End a key now. Answers for earlier times keep using it."""
    actor = require_kyber_operator(request)
    from shared.semantic.authority_store import SourceAuthorityStore

    if not await SourceAuthorityStore().close_key(key_id, tenant_id=tenant_id):
        raise NotFoundError("open equivalence key")
    await _audit_rule(actor, tenant_id, key_id, "closed", what="equivalence_key")
    return APIResponse(data={"key_id": key_id, "closed": True}).to_dict()


@admin_router.get("/tenants/{tenant_id}")
async def connectors_health_for_tenant(tenant_id: str, request: Request):
    """Per-connector health drill-down for a single tenant (Kyber operator view).

    Returns sync status, last sync time, error count, and last error message for
    every connector type — including unconfigured ones so the operator sees the
    full connector surface for that tenant.
    """
    _require_operator(request)
    items = await connector_service.health_for_tenant(tenant_id)
    return APIResponse(data={"tenant_id": tenant_id, "items": items}).to_dict()


# ── Slack outbound channel configuration ──────────────────────────────────────

slack_notify_router = APIRouter(
    prefix="/v1/integrations/slack-notify", tags=["Integrations — Slack Outbound"]
)


class SlackChannelConfigBody(BaseModel):
    default_channel: str
    channel_map: Optional[dict[str, str]] = None
    templates: Optional[dict[str, str]] = None
    enabled: Optional[bool] = True


@slack_notify_router.put("")
async def configure_slack_notify(body: SlackChannelConfigBody, request: Request):
    """Configure per-tenant Slack outbound channel mapping and templates.

    The bot token is the one saved through the tenant's notification config.
    """
    tenant_id = _tenant_id(request, "write")
    from repositories.repos import BaseRepository
    repo = BaseRepository("slack_channel_configs")
    record: dict[str, Any] = {
        "tenant_id": tenant_id,
        "default_channel": body.default_channel,
        "channel_map": body.channel_map or {},
        "templates": body.templates or {},
        "enabled": body.enabled if body.enabled is not None else True,
    }
    stored = await repo.insert(tenant_id, record)
    return APIResponse(data=_strip_secrets_shallow(stored)).to_dict()


@slack_notify_router.get("")
async def get_slack_notify_config(request: Request):
    """Get the tenant's current Slack outbound configuration (no tokens)."""
    tenant_id = _tenant_id(request)
    from repositories.repos import BaseRepository
    repo = BaseRepository("slack_channel_configs")
    record = await repo.find_by_id(tenant_id)
    if not record:
        return APIResponse(data={"configured": False}).to_dict()
    return APIResponse(data={**_strip_secrets_shallow(record), "configured": True}).to_dict()


@slack_notify_router.post("/test")
async def test_slack_notify(request: Request):
    """Send a test Slack message using the tenant's configured channel."""
    tenant_id = _tenant_id(request, "write")
    from connectors.integrations.slack_notify import slack_notify
    ok = await slack_notify.send(
        tenant_id, "default",
        {"event_type": "test", "tenant_id": tenant_id, "message": "Aether Slack test notification"},
    )
    return APIResponse(data={"delivered": ok, "note": "local mode skips delivery" if not ok else "sent"}).to_dict()


def _strip_secrets_shallow(record: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in record.items() if "token" not in k.lower() and "secret" not in k.lower()}
