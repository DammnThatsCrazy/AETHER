"""Governed intelligence reads (WO-09): ``/v1/governed-reads``.

Each route needs ``read``, derives the tenant from the credential, applies the
WO-01 rights gate for its scope before reading (``enforce``) or beside it
(``shadow``), and returns the read's own state and limitations.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request

from shared.auth.auth import Permissions
from shared.common.common import APIResponse

router = APIRouter(prefix="/v1/governed-reads", tags=["Governed reads"])


def _tenant_id(request: Request) -> str:
    tenant = getattr(request.state, "tenant", None)
    if tenant is None:
        raise HTTPException(status_code=401, detail="authentication required")
    tenant.require_permission(Permissions.READ)
    return str(tenant.tenant_id)


async def _govern(request: Request, scope: str, kind: str, subject: str) -> None:
    from tenancy.rights_authority.projection_shadow import RightsRestricted, govern_read

    try:
        await govern_read(request, scope_id=f"governed:{scope}", subject_kind=kind, subject_id=subject)
    except RightsRestricted as exc:
        raise HTTPException(status_code=403, detail=exc.detail()) from exc


@router.get("/sources")
async def get_source_health(request: Request) -> dict:
    """Every SDK app and provider connection with its state and last evidence."""
    from intelligence.governed_reads.service import source_health

    tenant_id = _tenant_id(request)
    await _govern(request, "source_health", "tenant", tenant_id)
    return APIResponse(data=await source_health(tenant_id)).to_dict()


@router.get("/sources/{connection_id}")
async def get_connection_detail(connection_id: str, request: Request) -> dict:
    """One provider connection and its health; no credential refs or config values."""
    from intelligence.governed_reads.service import connection_detail

    tenant_id = _tenant_id(request)
    if not connection_id or len(connection_id) > 256:
        raise HTTPException(status_code=422, detail="connection id must be 1 to 256 characters")
    await _govern(request, "connection_detail", "source", connection_id)
    detail = await connection_detail(tenant_id, connection_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="connection not found")
    return APIResponse(data=detail).to_dict()


@router.get("/coverage")
async def get_coverage_gaps(request: Request) -> dict:
    """Missing required slots and unmeasured authorities per product 360 surface."""
    from intelligence.governed_reads.service import coverage_gaps

    tenant_id = _tenant_id(request)
    await _govern(request, "coverage_gaps", "tenant", tenant_id)
    return APIResponse(data=await coverage_gaps(tenant_id)).to_dict()


@router.get("/lineage/agents/{agent_id:path}")
async def get_lineage_traversal(agent_id: str, request: Request) -> dict:
    """An agent's ancestors and direct children from the lineage fold."""
    from intelligence.governed_reads.service import lineage_traversal

    tenant_id = _tenant_id(request)
    if not agent_id or len(agent_id) > 512:
        raise HTTPException(status_code=422, detail="agent id must be 1 to 512 characters")
    await _govern(request, "lineage_traversal", "agent", agent_id)
    return APIResponse(data=await lineage_traversal(tenant_id, agent_id)).to_dict()


@router.get("/graph/changes")
async def get_graph_changes(
    request: Request,
    subject_id: str = Query(..., min_length=1, max_length=512),
    since_offset: Optional[int] = Query(default=None, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict:
    """Ledger rows for one graph subject, structure only (no fact properties)."""
    from intelligence.governed_reads.service import graph_changes

    tenant_id = _tenant_id(request)
    await _govern(request, "graph_changes", "entity", subject_id)
    return APIResponse(data=await graph_changes(tenant_id, subject_id, since_offset=since_offset,
                                                limit=limit)).to_dict()


__all__ = ["router"]
