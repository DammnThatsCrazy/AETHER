"""
Aether Service — Geo
Tenant place summary over governed location facts, and the tenant location policy.

The old "pipeline not yet provisioned" stub is retired. Summaries now come from
the location store that the location-fact authority writes (C3), with small
place buckets suppressed. The tenant location policy decides which sources may
write location facts at all, and whether finer-than-city detail may be stored.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from shared.common.common import APIResponse, BadRequestError, utc_now
from shared.logger.logger import get_logger

logger = get_logger("aether.service.geo")

router = APIRouter(prefix="/v1/geo", tags=["geo"])


class DeclaredAddressBody(BaseModel):
    entity_id: str = Field(min_length=1, max_length=256)
    country: str = Field(min_length=2, max_length=2)
    region: Optional[str] = Field(default=None, max_length=96)
    city: Optional[str] = Field(default=None, max_length=96)
    observed_at: Optional[str] = None


class LocationPolicyBody(BaseModel):
    enabled_sources: list[str] = Field(default_factory=list)
    fine_detail_enabled: bool = False
    suppression_k: dict[str, int] = Field(default_factory=dict)


@router.get("/summary")
async def get_geo_summary(
    request: Request,
    level: str = Query("global"),
    geo_id: Optional[str] = Query(None),
    window: Optional[str] = Query(None),
    role: Optional[str] = Query(None),
    basis: Optional[str] = Query(None, description="current (default) or observed_in_window"),
    perspective: Optional[str] = Query(
        None, description="Only one kind of where: residential, observed_presence, network, "
                          "commercial, organizational or agent_execution"),
) -> APIResponse:
    """Distinct subjects with a location association per place below ``level``.

    Small buckets are suppressed. ``basis=observed_in_window`` also counts
    associations a later record superseded, for where subjects were during the
    window rather than where they are associated now."""
    from graph.geo.location_summary import place_summary

    tenant = request.state.tenant
    tenant.require_permission("read")
    if level != "global" and not geo_id:
        raise BadRequestError("geo_id is required below the global level")
    try:
        data = await place_summary(tenant.tenant_id, level=level, geo_id=geo_id,
                                   role=role, window=window, basis=basis,
                                   perspective=perspective)
    except ValueError as exc:
        raise BadRequestError(str(exc)) from exc
    return APIResponse(data=data)


@router.get("/entities")
async def get_geo_entities(
    request: Request,
    level: str = Query(...),
    geo_id: str = Query(...),
    window: Optional[str] = Query(None),
    role: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    basis: Optional[str] = Query(None, description="current (default) or observed_in_window"),
) -> APIResponse:
    """Subjects with an association in one place; none are listed below k."""
    from graph.geo.location_summary import place_entities

    tenant = request.state.tenant
    tenant.require_permission("read")
    try:
        data = await place_entities(tenant.tenant_id, level=level, geo_id=geo_id, role=role,
                                    window=window, limit=limit, offset=offset, basis=basis)
    except ValueError as exc:
        raise BadRequestError(str(exc)) from exc
    return APIResponse(data=data)


@router.get("/policy")
async def get_location_policy(request: Request) -> APIResponse:
    """The tenant's location policy (default: no source enabled, no fine detail)."""
    from graph.geo.location_policy import (
        K_FLOOR_BY_ROLE,
        LOCATION_SOURCES,
        TenantLocationPolicyRepository,
    )

    tenant = request.state.tenant
    tenant.require_permission("read")
    policy = await TenantLocationPolicyRepository().for_tenant(tenant.tenant_id)
    return APIResponse(data={
        **policy.model_dump(),
        "available_sources": list(LOCATION_SOURCES),
        "suppression_floors": dict(K_FLOOR_BY_ROLE),
        "graph_precision": ["country", "region", "city"],
        "consent_purpose": "location",
    })


@router.put("/policy")
async def put_location_policy(request: Request, body: LocationPolicyBody) -> APIResponse:
    """Replace the tenant's location policy (requires ``consent:manage``)."""
    from graph.geo.location_policy import (
        TenantLocationPolicy,
        TenantLocationPolicyRepository,
        validate_policy,
    )

    tenant = request.state.tenant
    tenant.require_permission("consent:manage")
    policy = TenantLocationPolicy(
        tenant_id=tenant.tenant_id,
        enabled_sources=sorted(set(body.enabled_sources)),
        fine_detail_enabled=body.fine_detail_enabled,
        suppression_k=dict(body.suppression_k),
        updated_by=getattr(tenant, "user_id", None) or getattr(tenant, "api_key_id", None),
        updated_at=utc_now().isoformat(),
    )
    problems = validate_policy(policy)
    if problems:
        raise BadRequestError("; ".join(problems))
    saved = await TenantLocationPolicyRepository().save(policy)
    logger.info("location policy updated tenant=%s sources=%s fine=%s",
                tenant.tenant_id, saved.enabled_sources, saved.fine_detail_enabled)
    return APIResponse(data=saved.model_dump())


@router.post("/declared")
async def post_declared_address(request: Request, body: DeclaredAddressBody) -> APIResponse:
    """Record a declared address (country / region / city only) for an entity.

    Written only when the tenant enabled ``declared_address`` and the subject
    holds a granted ``location`` consent; the response says which.
    """
    from graph.geo.location_policy import SOURCE_DECLARED_ADDRESS
    from graph.geo.location_producers import record_address

    tenant = request.state.tenant
    tenant.require_permission("write")
    outcome = await record_address(
        tenant.tenant_id, entity_id=body.entity_id, role="declared_address",
        address={"country": body.country, "region": body.region, "city": body.city},
        source=SOURCE_DECLARED_ADDRESS, provider="tenant_declared",
        observed_at=body.observed_at or utc_now().isoformat(),
    )
    if outcome is None:
        raise BadRequestError("country must be an ISO 3166-1 alpha-2 code")
    return APIResponse(data={
        "recorded": outcome.recorded, "reason": outcome.reason,
        "location_id": outcome.location_id, "graph_precision": outcome.graph_precision,
        "superseded": outcome.superseded,
    })
