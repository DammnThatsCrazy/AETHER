"""Trading observability routes (WO-18, ADR-015).

INVARIANT: these routes observe reports. They never trade, place, modify or
protect an order, sign a transaction or move funds.
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from actions.agentic_observability.foundation import active_tenant_id, require_permission
from config.settings import settings
from graph.web3.trading_platforms import LabelError, registry_stats

router = APIRouter(tags=["Trading Observability"])
admin_router = APIRouter(prefix="/v1/admin/trading-platforms", tags=["Admin — Trading Platforms"])

_STATUS = {"accepted": 201, "duplicate": 200, "conflict": 409, "consent_denied": 403, "invalid": 422}


def _actor(request: Request) -> str:
    tenant = getattr(request.state, "tenant", None)
    return getattr(tenant, "user_id", None) or getattr(tenant, "tenant_id", None) or "system"


def _intake_enabled() -> None:
    agentic = settings.agentic_observability
    if not (agentic.enabled and agentic.external_accounts_enabled):
        raise HTTPException(status_code=404, detail={"code": "external_accounts_disabled"})


def _labels_enabled() -> None:
    if not settings.trading_observability.platform_labels_enabled:
        raise HTTPException(status_code=404, detail={"code": "platform_labels_disabled",
                                                     "flag": "FEATURE_TRADING_PLATFORM_LABELS"})


def _label_error(exc: LabelError) -> HTTPException:
    return HTTPException(status_code=422, detail={"code": str(exc)})


def _operator(request: Request):
    from governance.security.request_context import require_kyber_operator
    return require_kyber_operator(request)


# ── Intake ─────────────────────────────────────────────────────────────────

class BatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    observations: list[dict[str, Any]] = Field(min_length=1, max_length=100)


@router.post("/v1/observability/external-accounts/trading-observations")
async def report_trading_observation(body: dict[str, Any], request: Request):
    from fastapi.responses import JSONResponse

    from connectors.external_account_observability.trading_service import ingest_one

    _intake_enabled()
    require_permission(request, "write")
    result = await ingest_one(active_tenant_id(request), body)
    return JSONResponse(status_code=_STATUS[result.status], content=result.to_dict())


@router.post("/v1/observability/external-accounts/trading-observations/batch")
async def report_trading_observations(body: BatchBody, request: Request) -> dict[str, Any]:
    from connectors.external_account_observability.trading_service import ingest_batch

    _intake_enabled()
    require_permission(request, "write")
    return await ingest_batch(active_tenant_id(request), body.observations)


@router.get("/v1/observability/external-accounts/trading-observations/coverage")
async def trading_coverage(request: Request, days: int = Query(default=30, ge=1, le=90)) -> dict[str, Any]:
    from connectors.external_account_observability.trading_coverage import coverage

    require_permission(request, "read")
    return await coverage(active_tenant_id(request), days=days)


# ── Platform labels: search, classify, tenant registry ─────────────────────

@router.get("/v1/web3/trading-platforms")
async def search_trading_platforms(request: Request, q: str = Query(default="", max_length=128),
                                   limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
    from connectors.dune_feeder.platform_labels import catalog_for

    require_permission(request, "read")
    catalog, states = await catalog_for(active_tenant_id(request))
    return {
        "items": catalog.search(q, limit=limit),
        "sources": states,
        "registry": registry_stats(),
        "note": "A label identifies a platform. It creates no trade, integration or ownership claim.",
    }


class ClassifyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    step: Optional[dict[str, Any]] = None
    route: Optional[list[dict[str, Any]]] = None


@router.post("/v1/web3/classify/trading-platform")
async def classify_trading_platform(body: ClassifyBody, request: Request) -> dict[str, Any]:
    from connectors.dune_feeder.platform_labels import catalog_for

    require_permission(request, "read")
    if (body.step is None) == (body.route is None):
        raise HTTPException(status_code=422, detail={"code": "send_step_or_route"})
    catalog, _ = await catalog_for(active_tenant_id(request))
    try:
        if body.step is not None:
            return {"match": catalog.classify(body.step).to_dict()}
        return {"route": catalog.classify_route(body.route or [])}
    except LabelError as exc:
        raise _label_error(exc) from exc


class RegistryBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rows: list[dict[str, Any]] = Field(min_length=1, max_length=1000)


@router.put("/v1/web3/trading-platforms/registry")
async def upsert_tenant_registry(body: RegistryBody, request: Request) -> dict[str, Any]:
    from connectors.dune_feeder.platform_labels import upsert_registry_rows

    require_permission(request, "write")
    try:
        return await upsert_registry_rows(active_tenant_id(request), body.rows, _actor(request))
    except LabelError as exc:
        raise _label_error(exc) from exc


# ── Tenant Dune label feed ─────────────────────────────────────────────────

class FeedBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query_ids: list[str] = Field(min_length=1, max_length=10)
    authorize_private_labels: bool = False
    hourly: bool = True


@router.get("/v1/integrations/connectors/dune/platform-feed")
async def get_platform_feed(request: Request) -> dict[str, Any]:
    from connectors.dune_feeder import platform_labels as pl

    _labels_enabled()
    require_permission(request, "read")
    tenant_id = active_tenant_id(request)
    _, states = await pl.visible_label_sources(tenant_id)
    return {"feed": await pl.get_feed("tenant_dune", tenant_id),
            "grant": await pl.get_grant(tenant_id, "tenant_dune"), "sources": states}


@router.put("/v1/integrations/connectors/dune/platform-feed")
async def configure_platform_feed(body: FeedBody, request: Request) -> dict[str, Any]:
    from connectors.dune_feeder import platform_labels as pl
    from connectors.integrations.connectors.service import connector_service

    _labels_enabled()
    require_permission(request, "write")
    tenant_id = active_tenant_id(request)
    connector = await connector_service.get(tenant_id, "dune") or {}
    ordinary = [q for q in (connector.get("config") or {}).get("query_ids", []) if str(q) not in body.query_ids]
    try:
        return await pl.configure_tenant_feed(
            tenant_id, body.query_ids, authorize_private_labels=body.authorize_private_labels,
            hourly=body.hourly, other_query_count=len(ordinary), actor_id=_actor(request))
    except LabelError as exc:
        raise _label_error(exc) from exc


@router.post("/v1/integrations/connectors/dune/platform-feed/refresh")
async def refresh_platform_feed(request: Request) -> dict[str, Any]:
    from connectors.dune_feeder import platform_labels as pl

    _labels_enabled()
    require_permission(request, "write")
    return await pl.refresh("tenant_dune", active_tenant_id(request))


class ScheduleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    active: bool


@router.post("/v1/integrations/connectors/dune/platform-feed/schedule")
async def schedule_platform_feed(body: ScheduleBody, request: Request) -> dict[str, Any]:
    from connectors.dune_feeder import platform_labels as pl

    _labels_enabled()
    require_permission(request, "write")
    try:
        return {"feed": await pl.set_schedule("tenant_dune", active_tenant_id(request), active=body.active)}
    except LabelError as exc:
        raise _label_error(exc) from exc


class RollbackBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query_id: str


@router.post("/v1/integrations/connectors/dune/platform-feed/rollback")
async def rollback_platform_feed(body: RollbackBody, request: Request) -> dict[str, Any]:
    from connectors.dune_feeder import platform_labels as pl

    _labels_enabled()
    require_permission(request, "write")
    try:
        return await pl.rollback("tenant_dune", active_tenant_id(request), pl.parse_query_ref(body.query_id))
    except LabelError as exc:
        raise _label_error(exc) from exc


@router.post("/v1/integrations/connectors/dune/platform-feed/revoke")
async def revoke_platform_feed(request: Request) -> dict[str, Any]:
    """Revoke the workspace's private label grant. Future label reads stop at once."""
    from connectors.dune_feeder import platform_labels as pl

    _labels_enabled()
    require_permission(request, "write")
    tenant_id = active_tenant_id(request)
    grant = await pl.get_grant(tenant_id, "tenant_dune")
    if grant is None:
        raise HTTPException(status_code=404, detail={"code": "no_grant"})
    revoked = await pl.set_grant(tenant_id, "tenant_dune", state="revoked",
                                 rights=grant.get("rights") or [], actor_id=_actor(request))
    # Stop the hourly pulls too; a later Save and sync does not re-approve.
    if await pl.get_feed("tenant_dune", tenant_id) is not None:
        await pl.set_schedule("tenant_dune", tenant_id, active=False)
    return {"grant": revoked}


# ── Profiles ───────────────────────────────────────────────────────────────
# These read a person's on-chain trading data outside the fenced trading-profile
# section, so they follow the same ``onchain`` fence and viewer rule.

async def _onchain_withheld(request: Request) -> Optional[dict[str, Any]]:
    from governance.policy.viewer_rules import withheld

    return await withheld(active_tenant_id(request), "onchain", getattr(getattr(request, "state", None), "tenant", None))


@router.get("/v1/profile/{entity_id}/trading-activity")
async def profile_trading_activity(entity_id: str, request: Request) -> dict[str, Any]:
    from identity.profile.trading import recent_activity

    require_permission(request, "read")
    if (denied := await _onchain_withheld(request)) is not None:
        return {"data": {"state": "withheld", "items": [], **denied}}
    return {"data": await recent_activity(active_tenant_id(request), entity_id)}


@router.get("/v1/profile/{entity_id}/agent/trading")
async def agent_trading_profile(entity_id: str, request: Request) -> dict[str, Any]:
    from identity.profile.trading import agent_trading

    require_permission(request, "read")
    if (denied := await _onchain_withheld(request)) is not None:
        return {"data": {"state": "withheld", **denied}}
    return {"data": await agent_trading(active_tenant_id(request), entity_id)}


@router.get("/v1/profile/{entity_id}/trading-reconciliation")
async def profile_trading_reconciliation(
    entity_id: str, request: Request,
    portfolio_id: Optional[str] = Query(default=None, max_length=256),
    from_: Optional[str] = Query(default=None, alias="from", max_length=40),
    to: Optional[str] = Query(default=None, max_length=40),
) -> dict[str, Any]:
    """Reported orders reconciled with their fills, fees and protective stops over
    a window (strictly after ``from``, strictly before ``to``; both optional)."""
    from connectors.external_account_observability.trading import observed_instant
    from identity.profile.trading import reconcile_orders

    require_permission(request, "read")
    after = observed_instant(from_) if from_ else None
    before = observed_instant(to) if to else None
    if (from_ and after is None) or (to and before is None):
        raise HTTPException(status_code=422, detail={"code": "time_range_invalid",
                                                     "hint": "from and to are ISO-8601 instants with a timezone"})
    if after and before and after >= before:
        raise HTTPException(status_code=422, detail={"code": "time_range_empty"})
    if (denied := await _onchain_withheld(request)) is not None:
        return {"data": {"state": "withheld", **denied}}
    return {"data": await reconcile_orders(active_tenant_id(request), entity_id, portfolio_id=portfolio_id,
                                           after=after, before=before)}


# ── Olympus Labs operator feed ─────────────────────────────────────────────

class OlympusFeedBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query_ids: list[str] = Field(min_length=1, max_length=50)
    hourly: bool = True


@admin_router.put("/olympus-feed")
async def configure_olympus_feed(body: OlympusFeedBody, request: Request, actor=Depends(_operator)) -> dict[str, Any]:
    from connectors.dune_feeder import platform_labels as pl

    _labels_enabled()
    try:
        return await pl.configure_olympus_feed(body.query_ids, hourly=body.hourly,
                                               actor_id=getattr(actor, "actor_id", "operator"))
    except LabelError as exc:
        raise _label_error(exc) from exc


@admin_router.post("/olympus-feed/refresh")
async def refresh_olympus_feed(request: Request, actor=Depends(_operator)) -> dict[str, Any]:
    from connectors.dune_feeder import platform_labels as pl

    _labels_enabled()
    return await pl.refresh("olympus_dune", pl.OLYMPUS_SCOPE)


class OlympusGrantBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    state: str = "active"
    expires_at: Optional[str] = None


@admin_router.put("/olympus-feed/grants/{tenant_id}")
async def grant_olympus_labels(tenant_id: str, body: OlympusGrantBody, request: Request,
                               actor=Depends(_operator)) -> dict[str, Any]:
    """Make a workspace eligible for the shared Olympus labels (a separate grant)."""
    from connectors.dune_feeder import platform_labels as pl

    _labels_enabled()
    try:
        return {"grant": await pl.set_grant(tenant_id, "olympus_dune", state=body.state,
                                            rights=sorted(pl.OLYMPUS_RIGHTS),
                                            actor_id=getattr(actor, "actor_id", "operator"),
                                            expires_at=body.expires_at)}
    except LabelError as exc:
        raise _label_error(exc) from exc
