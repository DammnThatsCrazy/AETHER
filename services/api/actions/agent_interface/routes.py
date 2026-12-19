"""Agent Interface routes (AX).

    GET /v1/agent-interface/activity   Agent clients, what they read, outcomes, evidence (keyset paged)

Reads the audit ledger's ``access.interaction`` rows for the caller's tenant.
``admin`` permission, the same as the audit trail reads.
"""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Query, Request

from shared.common.common import APIResponse

router = APIRouter(prefix="/v1/agent-interface", tags=["Agent Interface"])


@router.get("/activity")
async def get_agent_activity(
    request: Request,
    outcome: Optional[Literal["allowed", "blocked", "failed"]] = None,
    protocol: Optional[str] = Query(default=None, max_length=32),
    client: Optional[str] = Query(default=None, max_length=128),
    capability: Optional[str] = Query(default=None, max_length=128),
    since: Optional[str] = Query(default=None, max_length=40),
    limit: int = Query(default=100, ge=1, le=500),
    cursor: Optional[str] = Query(default=None, max_length=512),
):
    """Which agent tools called this workspace, what they read, and the evidence."""
    from actions.agent_interface import service

    tenant = request.state.tenant
    tenant.require_permission("admin")
    if cursor is not None:
        try:
            service.decode_cursor(cursor)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="invalid cursor") from exc
    data = await service.agent_activity(
        str(tenant.tenant_id),
        filters={"outcome": outcome, "protocol": protocol, "client_reported": client, "capability_id": capability},
        since=since, limit=limit, cursor=cursor,
    )
    return APIResponse(data=data).to_dict()
