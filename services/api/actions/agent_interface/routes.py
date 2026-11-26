"""Agent Interface routes (AX).

    GET /v1/agent-interface/activity   Agent clients, what they read, outcomes, evidence

Reads the audit ledger's ``access.interaction`` rows for the caller's tenant.
``admin`` permission, the same as the audit trail reads.
"""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Query, Request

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
    limit: int = Query(default=50, ge=1, le=200),
):
    """Which agent tools called this workspace, what they read, and the evidence."""
    from actions.agent_interface.service import agent_activity

    tenant = request.state.tenant
    tenant.require_permission("admin")
    data = await agent_activity(
        str(tenant.tenant_id),
        filters={"outcome": outcome, "protocol": protocol, "client_reported": client, "capability_id": capability},
        since=since, limit=limit,
    )
    return APIResponse(data=data).to_dict()
