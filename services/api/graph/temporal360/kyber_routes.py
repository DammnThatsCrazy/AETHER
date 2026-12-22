"""Kyber operator routes for graph history health (C2 / WO-10).

    GET  /v1/kyber/graph-history                       fleet: every tenant with a parity run or promotion
    GET  /v1/kyber/graph-history/tenants/{tenant_id}   one tenant: gateway, last parity, promotion, checkpoints
    POST /v1/kyber/graph-history/tenants/{tenant_id}/parity   queue a parity run for that tenant

Cross-tenant, so every route requires a Kyber operator (``require_kyber_operator``);
a tenant admin never passes. Responses carry digests, counts and states, never
graph payloads.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from governance.security.request_context import require_kyber_operator
from shared.common.common import APIResponse, BadRequestError

router = APIRouter(prefix="/v1/kyber/graph-history", tags=["Graph History (Kyber)"])


def _tenant(tenant_id: str) -> str:
    value = (tenant_id or "").strip()
    if not value or len(value) > 256:
        raise BadRequestError("tenant id must be 1 to 256 characters")
    return value


@router.get("")
async def graph_history_fleet(request: Request, actor=Depends(require_kyber_operator),
                              limit: int = Query(500, ge=1, le=2000)):
    from graph.temporal360.history_health import fleet_history_health

    return APIResponse(data=await fleet_history_health(limit=limit)).to_dict()


@router.get("/tenants/{tenant_id}")
async def graph_history_tenant(tenant_id: str, request: Request, actor=Depends(require_kyber_operator)):
    from graph.temporal360.history_health import tenant_history_health

    return APIResponse(data=await tenant_history_health(_tenant(tenant_id))).to_dict()


@router.post("/tenants/{tenant_id}/parity", status_code=202)
async def graph_history_run_parity(tenant_id: str, request: Request, actor=Depends(require_kyber_operator)):
    """Queue ``graph.history_parity`` for one tenant (internal-only job)."""
    from graph.temporal360.parity import HISTORY_PARITY_JOB_TYPE
    from workers.jobs.service import get_jobs_service

    tenant = _tenant(tenant_id)
    job = await get_jobs_service().enqueue(
        tenant, HISTORY_PARITY_JOB_TYPE, {},
        correlation_id=getattr(request.state, "request_id", None),
        requested_by=getattr(actor, "operator_id", None) or "kyber_operator",
    )
    return APIResponse(data={"job_id": job["id"], "status": job.get("status", "queued"),
                             "tenant_id": tenant}).to_dict()
