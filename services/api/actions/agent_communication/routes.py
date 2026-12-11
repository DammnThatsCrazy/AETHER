"""Agent communication routes (``FEATURE_AGENT_COMMUNICATIONS``; observation only).

* ``POST /v1/agent-communications/observations`` — canonical reports (MCP,
  Access Kit, A2A gateway tap, shared-resource reads and writes). ``write``.
* ``POST /v1/agent-communications/otel`` — OpenTelemetry GenAI spans
  (OTLP/JSON ``resourceSpans`` or ``{"spans": [...]}``). ``write``.
* ``POST /v1/agent-communications/a2a`` — one A2A JSON-RPC message seen by a
  gateway between two named agents. ``write``.
* ``GET  /v1/agent-communications/observations`` and ``.../{observation_id}`` —
  metadata, fingerprint, crosswalk resolution and tenant surface; never the
  body. ``agent_behavior``.
* ``GET  /v1/agent-communications/observations/{observation_id}/payload`` — the
  captured body. ``agent_payload``; every attempt, allowed or not, is written
  to the security audit ledger before anything is returned.

Always the caller's own tenant.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from actions.agent_communication.capture import (
    MAX_REPORTS_PER_BATCH,
    CaptureError,
    from_a2a,
    from_otel_spans,
    from_reports,
)
from actions.agent_communication.service import AgentCommunicationService, PayloadUnavailable
from actions.agentic_observability.foundation import active_tenant_id, require_permission
from config.settings import settings
from shared.agent_communication.contracts import (
    CHANNELS,
    METADATA_PERMISSION,
    PAYLOAD_PERMISSION,
    TRANSPORTS,
)

PREFIX = "/v1/agent-communications"
router = APIRouter()


@lru_cache(maxsize=1)
def get_service() -> AgentCommunicationService:
    return AgentCommunicationService(
        max_payload_bytes=max(1, settings.tenant_surface_communication.agent_communications_max_payload_bytes))


class ReportsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reports: list[dict[str, Any]] = Field(min_length=1, max_length=MAX_REPORTS_PER_BATCH)


class A2ARequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    envelope: dict[str, Any]
    sender: str = Field(min_length=1, max_length=256)
    recipient: str = Field(min_length=1, max_length=256)
    occurred_at: str = Field(min_length=1, max_length=64)


def _actor(request: Request) -> str:
    tenant = getattr(request.state, "tenant", None)
    return str(getattr(tenant, "user_id", None) or getattr(tenant, "tenant_id", None) or "unknown")


@router.post(f"{PREFIX}/observations")
async def ingest_reports(request: Request, body: ReportsRequest) -> dict[str, Any]:
    require_permission(request, "write")
    tenant_id = active_tenant_id(request)
    captured, rejected = from_reports(tenant_id, body.reports)
    return await get_service().ingest(tenant_id, captured, rejected, source="report")


@router.post(f"{PREFIX}/otel")
async def ingest_otel(request: Request, body: dict[str, Any]) -> dict[str, Any]:
    require_permission(request, "write")
    tenant_id = active_tenant_id(request)
    try:
        captured, rejected = from_otel_spans(tenant_id, body)
    except CaptureError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return await get_service().ingest(tenant_id, captured, rejected, source="otel_genai")


@router.post(f"{PREFIX}/a2a")
async def ingest_a2a(request: Request, body: A2ARequest) -> dict[str, Any]:
    require_permission(request, "write")
    tenant_id = active_tenant_id(request)
    try:
        captured = from_a2a(tenant_id, body.envelope, sender=body.sender, recipient=body.recipient,
                            occurred_at=body.occurred_at)
    except CaptureError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return await get_service().ingest(tenant_id, [captured], source="a2a")


@router.get(f"{PREFIX}/observations")
async def list_observations(
    request: Request,
    run_id: Optional[str] = Query(default=None, max_length=256),
    sender: Optional[str] = Query(default=None, max_length=256),
    channel: Optional[str] = Query(default=None),
    transport: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0, le=100_000),
) -> dict[str, Any]:
    require_permission(request, METADATA_PERMISSION)
    tenant_id = active_tenant_id(request)
    if channel is not None and channel not in CHANNELS:
        raise HTTPException(status_code=422, detail=f"channel must be one of {list(CHANNELS)}")
    if transport is not None and transport not in TRANSPORTS:
        raise HTTPException(status_code=422, detail=f"transport must be one of {list(TRANSPORTS)}")
    rows = await get_service().list(
        tenant_id, filters={"run_id": run_id, "sender": sender, "channel": channel, "transport": transport},
        limit=limit, offset=offset)
    return {"observations": rows, "count": len(rows), "limit": limit, "offset": offset}


@router.get(PREFIX + "/observations/{observation_id}")
async def get_observation(request: Request, observation_id: str) -> dict[str, Any]:
    require_permission(request, METADATA_PERMISSION)
    tenant_id = active_tenant_id(request)
    row = await get_service().get(tenant_id, observation_id)
    if row is None:
        raise HTTPException(status_code=404, detail="observation not found")
    return row


@router.get(PREFIX + "/observations/{observation_id}/payload")
async def open_payload(request: Request, observation_id: str) -> dict[str, Any]:
    tenant_id = active_tenant_id(request)
    service = get_service()
    tenant = request.state.tenant
    allowed = tenant.has_permission(PAYLOAD_PERMISSION) if hasattr(tenant, "has_permission") else False
    if not allowed:
        await service.record_payload_access(tenant_id=tenant_id, actor_id=_actor(request),
                                            observation_id=observation_id, outcome="blocked",
                                            reason="missing_permission")
        raise HTTPException(status_code=403, detail=f"Permission denied: {PAYLOAD_PERMISSION}")
    try:
        return await service.open_payload(tenant_id, observation_id, actor_id=_actor(request))
    except PayloadUnavailable as exc:
        raise HTTPException(status_code=404, detail="payload not available") from exc
