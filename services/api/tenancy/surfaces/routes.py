"""
Aether Service — Tenant surfaces (WO-15)

Read and manage a tenant's surfaces: where activity happens (a storefront, an
app, an MCP server, an import). Surfaces never decide who: linking identities
across two surfaces stays blocked until the tenant allows that pair, per
operation. Mounted only when ``FEATURE_TENANT_SURFACES`` is on.

Reads need ``read``; changes need ``admin``.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from shared.common.common import APIResponse, BadRequestError, NotFoundError
from shared.logger.logger import get_logger
from shared.tenant_surfaces.contracts import (
    ENVIRONMENTS,
    IDENTIFIER_TYPES,
    KINDS,
    POLICY_OPERATIONS,
    SurfaceIdentifier,
    TenantSurfaceError,
    assign_tenant_surface,
    cross_surface_allowed,
)
from tenancy.surfaces.assignment import invalidate_registry
from tenancy.surfaces.registry import SurfaceRegistry, TenantSurfaceStore

logger = get_logger("aether.service.tenant_surfaces")

router = APIRouter(prefix="/v1/tenant-surfaces", tags=["tenant-surfaces"])


class ProposeBody(BaseModel):
    identifier_type: str
    value: str = Field(min_length=1, max_length=512)
    kind: str
    environment: str = "live"
    display_name: Optional[str] = Field(default=None, max_length=128)


class ConfirmBody(BaseModel):
    display_name: Optional[str] = Field(default=None, max_length=128)


class RenameBody(BaseModel):
    display_name: str = Field(min_length=1, max_length=128)


class IdentifierBody(BaseModel):
    identifier_type: str
    value: str = Field(min_length=1, max_length=512)
    effective_from: Optional[datetime] = None
    effective_to: Optional[datetime] = None


class MergeBody(BaseModel):
    into: str


class PairBody(BaseModel):
    surfaces: list[str] = Field(min_length=2, max_length=2)
    operations: list[str] = Field(default_factory=list)


class AssignBody(BaseModel):
    identifiers: dict[str, str] = Field(default_factory=dict)
    environment: Optional[str] = None
    at: Optional[datetime] = None


def _store() -> TenantSurfaceStore:
    return TenantSurfaceStore()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(moment: Optional[datetime]) -> datetime:
    if moment is None:
        return _now()
    if moment.tzinfo is None:
        raise BadRequestError("timestamps must include a timezone")
    return moment


def _view(registry: SurfaceRegistry) -> dict:
    return {**registry.to_row(), "vocabulary": {
        "kinds": list(KINDS), "environments": list(ENVIRONMENTS),
        "identifier_types": list(IDENTIFIER_TYPES), "operations": list(POLICY_OPERATIONS),
    }}


async def _change(request: Request, mutate) -> APIResponse:
    tenant = request.state.tenant
    tenant.require_permission("admin")
    store = _store()
    before = await store.load(tenant.tenant_id)
    try:
        after = mutate(before)
        if isinstance(after, tuple):
            after = after[0]
        saved = await store.save(before, after)
        invalidate_registry(tenant.tenant_id)
    except LookupError as exc:
        raise NotFoundError(str(exc)) from exc
    except TenantSurfaceError as exc:
        raise BadRequestError(str(exc)) from exc
    logger.info("tenant surfaces updated tenant=%s revision=%s mapping=%s", tenant.tenant_id,
                saved.revision, saved.mapping_version)
    return APIResponse(data=_view(saved))


@router.get("")
async def list_surfaces(request: Request) -> APIResponse:
    tenant = request.state.tenant
    tenant.require_permission("read")
    return APIResponse(data=_view(await _store().load(tenant.tenant_id)))


@router.post("/proposals")
async def propose_surface(request: Request, body: ProposeBody) -> APIResponse:
    """Propose a surface from an observed identifier (returns the registry; an existing claimant wins)."""
    return await _change(request, lambda r: r.propose(
        body.identifier_type, body.value, kind=body.kind, environment=body.environment,
        observed_at=_now(), display_name=body.display_name))


@router.post("/{tenant_surface_id}/confirm")
async def confirm_surface(request: Request, tenant_surface_id: str, body: ConfirmBody) -> APIResponse:
    return await _change(request, lambda r: r.confirm(tenant_surface_id, display_name=body.display_name))


@router.post("/{tenant_surface_id}/rename")
async def rename_surface(request: Request, tenant_surface_id: str, body: RenameBody) -> APIResponse:
    return await _change(request, lambda r: r.rename(tenant_surface_id, body.display_name))


@router.post("/{tenant_surface_id}/identifiers")
async def add_identifier(request: Request, tenant_surface_id: str, body: IdentifierBody) -> APIResponse:
    def mutate(registry: SurfaceRegistry) -> SurfaceRegistry:
        identifier = SurfaceIdentifier(body.identifier_type, body.value, _aware(body.effective_from),
                                       _aware(body.effective_to) if body.effective_to else None)
        return registry.add_identifier(tenant_surface_id, identifier)

    return await _change(request, mutate)


@router.post("/{tenant_surface_id}/merge")
async def merge_surface(request: Request, tenant_surface_id: str, body: MergeBody) -> APIResponse:
    return await _change(request, lambda r: r.merge(tenant_surface_id, body.into))


@router.post("/{tenant_surface_id}/retire")
async def retire_surface(request: Request, tenant_surface_id: str) -> APIResponse:
    return await _change(request, lambda r: r.retire(tenant_surface_id))


@router.put("/policy/pairs")
async def allow_pair(request: Request, body: PairBody) -> APIResponse:
    """Set the operations allowed for one surface pair (an empty list removes the pair)."""
    s1, s2 = body.surfaces
    return await _change(request, lambda r: r.allow_pair(s1, s2, body.operations))


@router.get("/policy/check")
async def check_pair(request: Request, s1: str, s2: str, operation: str) -> APIResponse:
    tenant = request.state.tenant
    tenant.require_permission("read")
    registry = await _store().load(tenant.tenant_id)
    try:
        a, b = registry.require(s1), registry.require(s2)
        result = cross_surface_allowed(registry.policy, a, b, operation)
    except LookupError as exc:
        raise NotFoundError(str(exc)) from exc
    except TenantSurfaceError as exc:
        raise BadRequestError(str(exc)) from exc
    return APIResponse(data={"surfaces": [s1, s2], "operation": operation, "result": result,
                             "policy_version": registry.policy.policy_version})


@router.post("/assign")
async def preview_assignment(request: Request, body: AssignBody) -> APIResponse:
    """Which surface an observation with these identifiers would be assigned to (a dry run)."""
    tenant = request.state.tenant
    tenant.require_permission("read")
    registry = await _store().load(tenant.tenant_id)
    try:
        assignment = assign_tenant_surface(registry.surfaces, body.identifiers, at=_aware(body.at),
                                           mapping_version=registry.mapping_version,
                                           environment=body.environment)
    except TenantSurfaceError as exc:
        raise BadRequestError(str(exc)) from exc
    return APIResponse(data={"tenant_surface": assignment.as_context(),
                             "candidates": list(assignment.candidates)})


@router.post("/backfill")
async def start_backfill(request: Request) -> APIResponse:
    """Enqueue the backfill that re-assigns stored events under the current mapping version."""
    from tenancy.surfaces.backfill import enqueue_backfill

    tenant = request.state.tenant
    tenant.require_permission("admin")
    job = await enqueue_backfill(tenant.tenant_id, store_factory=_store)
    return APIResponse(data={"job_id": job.get("id"), "status": job.get("status"),
                             "replayed": bool(job.get("replayed")),
                             "mapping_version": (job.get("payload") or {}).get("mapping_version")})


@router.get("/backfill")
async def backfill_progress(request: Request) -> APIResponse:
    """The backfill checkpoint, and whether it is complete for the current mapping version."""
    from tenancy.surfaces.backfill import backfill_status

    tenant = request.state.tenant
    tenant.require_permission("read")
    return APIResponse(data=await backfill_status(tenant.tenant_id, store_factory=_store))


@router.get("/{tenant_surface_id}/events")
async def surface_events(request: Request, tenant_surface_id: str, start: Optional[str] = None,
                         end: Optional[str] = None, limit: int = 1000) -> APIResponse:
    """Population scope "events on S": events whose effective assignment is this surface.

    Merged surfaces count with their target. ``count`` is exact up to ``limit``
    (max 10000); beyond it ``truncated`` is true.
    """
    from dependencies.providers import get_cache
    from repositories.repos import AnalyticsRepository

    tenant = request.state.tenant
    tenant.require_permission("read")
    limit = max(1, min(int(limit), 10_000))
    registry = await _store().load(tenant.tenant_id)
    surface = registry.get(tenant_surface_id)
    if surface is None:
        raise NotFoundError(f"unknown tenant surface {tenant_surface_id}")
    from tenancy.surfaces.identity_gate import current_surface_id

    # Follow the whole merge chain (A -> B -> C counts A under C), as the gate does.
    ids = [s.tenant_surface_id for s in registry.surfaces
           if s.tenant_surface_id == tenant_surface_id
           or current_surface_id(registry, s.tenant_surface_id) == tenant_surface_id]
    repo = AnalyticsRepository(get_cache())
    rows: list[dict] = []
    truncated = False
    for sid in ids:
        query: dict = {"tenant_surface_id": sid}
        if start:
            query["start_date"] = start
        if end:
            query["end_date"] = end
        found = await repo.query_events(tenant.tenant_id, query, limit=limit + 1)
        rows.extend(r for r in found if r.get("tenant_surface_status") in ("resolved", "proposed"))
        truncated |= len(found) > limit
    truncated |= len(rows) > limit
    return APIResponse(data={"tenant_surface_id": tenant_surface_id, "includes_merged": [i for i in ids if i != tenant_surface_id],
                             "count": min(len(rows), limit), "truncated": truncated,
                             "window": {"start": start, "end": end},
                             "basis": "effective assignment (correction, else ingestion stamp)"})

