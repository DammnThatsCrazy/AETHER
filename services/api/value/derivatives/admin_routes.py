"""Kyber operator surfaces for Derivatives Intelligence —
/v1/admin/kyber/derivatives. Operator-gated, audited, observation-only."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, SecretStr

from config.settings import settings
from repositories.derivatives_repos import (
    ConnectorCheckpointRepo,
    ReconciliationVarianceRepo,
    StreamGapRepo,
)
from shared.auth.auth import Permissions
from shared.common.common import ForbiddenError
from value.derivatives.adapters import all_adapters, get_adapter
from value.derivatives.adapters.conformance import run_conformance
from value.derivatives.foundation import require_flag
from value.derivatives.topic_contract import validate_all_topic_contracts

admin_router = APIRouter(prefix="/v1/admin/kyber/derivatives/runtime", tags=["kyber-derivatives"])


from governance.security.request_context import is_kyber_operator as _is_kyber_operator


def _gate(request: Request) -> None:
    require_flag(settings.derivatives.kyber_enabled, "Kyber Derivatives Ops")
    tenant = request.state.tenant
    # Canonical fail-closed operator check (replaces the never-set
    # is_platform_admin flag): only kyber:operator grant or the operator
    # tenant-id allowlist passes; Aether tenants (incl. Role.ADMIN) are denied.
    if not _is_kyber_operator(tenant, request=request):
        raise ForbiddenError("Kyber operator access required; Aether tenants may not access Kyber")
    tenant.require_permission(Permissions.DERIVATIVES_OPERATOR)


@admin_router.get("/fleet")
async def adapter_fleet(request: Request):
    """Adapter registry with honest implementation statuses (simulator + venues)."""
    _gate(request)
    adapters = all_adapters()
    return {
        "items": [adapter.descriptor() for adapter in adapters.values()],
        "count": len(adapters),
    }


@admin_router.get("/checkpoints")
async def list_checkpoints(request: Request, limit: int = Query(default=50, ge=1, le=200)):
    _gate(request)
    rows = await ConnectorCheckpointRepo().find_many(limit=limit)
    return {"items": rows, "count": len(rows)}


@admin_router.get("/stream-gaps")
async def list_stream_gaps(
    request: Request, status: Optional[str] = None,
    limit: int = Query(default=50, ge=1, le=200),
):
    _gate(request)
    filters = {"status": status} if status else None
    rows = await StreamGapRepo().find_many(filters, limit=limit)
    return {"items": rows, "count": len(rows)}


@admin_router.get("/variances")
async def list_variances(
    request: Request, status: Optional[str] = None,
    limit: int = Query(default=50, ge=1, le=200),
):
    _gate(request)
    filters = {"status": status} if status else None
    rows = await ReconciliationVarianceRepo().find_many(filters, limit=limit)
    return {"items": rows, "count": len(rows)}


@admin_router.get("/topic-contract")
async def topic_contract_report(request: Request):
    """Validation report for the declared derivatives stream-topic contract.

    Broker-free: checks naming, sizing, DLQ references and consumer ownership of
    the declarative registry, so a drifted contract is visible before deploy.
    """
    _gate(request)
    return validate_all_topic_contracts()


@admin_router.post("/conformance/{adapter_id}", status_code=201)
async def run_adapter_conformance(adapter_id: str, request: Request):
    """Run the conformance suite against a registered adapter (audited)."""
    _gate(request)
    adapter = get_adapter(adapter_id)
    if adapter is None:
        raise HTTPException(status_code=404, detail=f"unknown adapter: {adapter_id}")
    report = await run_conformance(adapter)
    return report


@admin_router.get("/market-sources")
async def list_market_sources(request: Request):
    """Olympus market-reference sources (reserved ``olympus`` scope) per venue."""
    _gate(request)
    from value.derivatives.market_reference import MARKET_FETCHERS, OlympusMarketSourceProvisioner

    provisioner = OlympusMarketSourceProvisioner()
    items = []
    for venue in sorted(MARKET_FETCHERS):
        connection = await provisioner.find(venue)
        items.append({"venue": venue, "source": _source_view(connection)})
    return {"items": items, "count": len(items)}


@admin_router.post("/market-sources/{venue}", status_code=201)
async def provision_market_source(venue: str, request: Request):
    """Provision the Olympus public-reference market source for one venue.

    Creates a connection under the reserved ``olympus`` scope and a
    ``public_reference`` grant of class ``olympus_provider``. The grant passes
    the same classification and Rights Authority checks as every other grant;
    it licenses nothing for any customer tenant.
    """
    _gate(request)
    from governance.security.request_context import require_kyber_operator
    from value.derivatives.market_reference import MarketReferenceError, OlympusMarketSourceProvisioner

    operator = require_kyber_operator(request)
    try:
        return await OlympusMarketSourceProvisioner().provision(venue=venue, actor=operator.actor_id)
    except MarketReferenceError as exc:
        raise HTTPException(status_code=400, detail={"code": exc.reason}) from exc


def _source_view(connection) -> Optional[dict]:
    if connection is None:
        return None
    from value.derivatives.market_reference import _source_record

    return _source_record(connection)


class _OAuthAppBody(BaseModel):
    client_id: str
    client_secret: SecretStr


@admin_router.get("/oauth-apps/{venue}")
async def venue_oauth_app_status(venue: str, request: Request):
    """Whether the Aether-hosted OAuth app for a venue is configured (no secret)."""
    _gate(request)
    from value.derivatives.venue_oauth import VenueOAuthError, VenueOAuthService

    try:
        return await VenueOAuthService().app_status(venue)
    except VenueOAuthError as exc:
        raise HTTPException(status_code=404, detail={"code": exc.reason}) from exc


@admin_router.put("/oauth-apps/{venue}")
async def configure_venue_oauth_app(venue: str, body: _OAuthAppBody, request: Request):
    """Store the Olympus OAuth app credential for a venue under the olympus scope."""
    _gate(request)
    from value.derivatives.venue_oauth import VenueOAuthError, VenueOAuthService

    try:
        return await VenueOAuthService().configure_app(
            venue=venue, client_id=body.client_id, client_secret=body.client_secret.get_secret_value(),
        )
    except VenueOAuthError as exc:
        raise HTTPException(status_code=404, detail={"code": exc.reason}) from exc
