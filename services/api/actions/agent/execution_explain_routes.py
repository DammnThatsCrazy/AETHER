"""Runtime reads (Workstream E).

    GET /v1/executions/{action_id}/explain?run=        one action's graded runtime story
    GET /v1/devices?start=&end=&cursor=&limit=          the caller's own installations

Both are reads. They need the ``read`` permission; delegated MCP sessions
reach them through the read allowlist, and CLI and MCP calls are named query
capabilities, so the middleware audits them as reads. Nothing here writes.
"""

from __future__ import annotations

import logging
from shared.agents.pause import reads_running
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Path, Query, Request

from actions.agent.execution_explain import (
    ExecutionExplainReader,
    ExplainNotFound,
    ExplainUnavailable,
)
from actions.agentic_observability.foundation import active_tenant_id, require_permission
from ingestion.mobile.inventory import DEFAULT_LIMIT, MAX_LIMIT, DeviceInventoryReader
from shared.common.common import APIResponse

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Runtime"])


def get_explain_reader() -> ExecutionExplainReader:
    return ExecutionExplainReader()


def get_device_inventory() -> DeviceInventoryReader:
    return DeviceInventoryReader()


def _ok(data: Any) -> dict[str, Any]:
    return APIResponse(data=data).to_dict()


@router.get("/v1/executions/{action_id}/explain")
async def explain_execution(
    request: Request,
    action_id: str = Path(..., min_length=1, max_length=256),
    run: Optional[str] = Query(None, max_length=256),
) -> dict[str, Any]:
    require_permission(request, "read")
    reads_running()
    tenant_id = active_tenant_id(request)
    if not run:
        raise HTTPException(status_code=400, detail="run is required: name the workflow run this action belongs to.")
    try:
        data = await get_explain_reader().explain(tenant_id, action_id, workflow_run_id=run)
    except ExplainNotFound:
        raise HTTPException(status_code=404, detail="No action with this ID and run in this workspace.") from None
    except ExplainUnavailable:
        raise HTTPException(status_code=503, detail="The records for this action could not be read. Try again.") from None
    return _ok(data)


@router.get("/v1/devices")
async def list_devices(
    request: Request,
    start: Optional[str] = Query(None, max_length=64),
    end: Optional[str] = Query(None, max_length=64),
    cursor: Optional[str] = Query(None, max_length=64),
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
) -> dict[str, Any]:
    require_permission(request, "read")
    tenant_id = active_tenant_id(request)
    if not start or not end:
        raise HTTPException(status_code=400, detail="start and end are required.")
    tenant = request.state.tenant
    # Only the caller's own installations: the principal comes from the
    # session, never from the query.
    principal_id = getattr(tenant, "user_id", None) or tenant_id
    try:
        data = await get_device_inventory().list(
            tenant_id, principal_id, start=start, end=end, cursor=cursor, limit=limit
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return _ok(data)
