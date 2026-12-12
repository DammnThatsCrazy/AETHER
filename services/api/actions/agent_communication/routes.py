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
  captured body. ``agent_payload``.
* ``GET  .../{observation_id}/render`` — source evidence, decoded content and
  interpretation as three separate layers. ``agent_payload``.
* ``POST .../{observation_id}/translate`` — a literal translation through the
  model runtime, cached per digest and language. ``agent_payload``.
* ``POST /v1/agent-communications/analysis`` — run structural analysis over the
  newest stored observations (metadata and ingest-time signals only; no body
  is opened). ``GET`` returns the latest snapshot. ``agent_behavior``.
* ``GET  /v1/agent-communications/interpretations`` and
  ``POST .../interpretations/{interpretation_id}/review`` — labelled
  interpretations and the review verdicts (``correct``, ``wrong``,
  ``partly``) that calibrate the next run. ``agent_behavior``.
* ``POST /v1/agent-communications/retention/apply`` — delete bodies and cached
  translations older than the deployment's retention preset. ``admin``.

Every body access, allowed or not, is written to the security audit ledger
before anything is returned.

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
from actions.agent_communication.translation import TranslationUnavailable, Translator
from actions.agentic_observability.foundation import active_tenant_id, require_permission
from config.settings import settings
from actions.agent_communication.store import ReviewError
from shared.agent_communication.contracts import (
    CHANNELS,
    INTERPRETATION_METHODS,
    METADATA_PERMISSION,
    PAYLOAD_PERMISSION,
    REVIEW_VERDICTS,
    TRANSPORTS,
)

PREFIX = "/v1/agent-communications"
router = APIRouter()


@lru_cache(maxsize=1)
def get_service() -> AgentCommunicationService:
    config = settings.tenant_surface_communication
    return AgentCommunicationService(
        max_payload_bytes=max(1, config.agent_communications_max_payload_bytes),
        translator=Translator(model_id=config.agent_communications_translation_model),
        retention_preset=config.agent_communications_retention_preset)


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


@router.get(PREFIX + "/observations/{observation_id}/detail")
async def observation_detail(request: Request, observation_id: str) -> dict[str, Any]:
    """The Communication 360 message view: metadata, layers and interpretations, never the body."""
    from actions.agent_communication.projection import message_view

    require_permission(request, METADATA_PERMISSION)
    view = await message_view(active_tenant_id(request), observation_id)
    if view.get("state") == "missing":
        raise HTTPException(status_code=404, detail="observation not found")
    return view


@router.get(PREFIX + "/agents/{agent_entity_id}/contacts")
async def agent_contacts(request: Request, agent_entity_id: str,
                         limit: int = Query(default=200, ge=1, le=500)) -> dict[str, Any]:
    """The Agent 360 view: peers, channels, decode states and swarms for one canonical Agent."""
    from actions.agent_communication.projection import agent_view

    require_permission(request, METADATA_PERMISSION)
    return await agent_view(active_tenant_id(request), agent_entity_id, limit=limit)


@router.get(PREFIX + "/runs/{run_id}")
async def run_sequence(request: Request, run_id: str,
                       limit: int = Query(default=200, ge=1, le=500)) -> dict[str, Any]:
    """The Execution 360 view: the run's messages and tool calls in event-time order."""
    from actions.agent_communication.projection import run_view

    require_permission(request, METADATA_PERMISSION)
    return await run_view(active_tenant_id(request), run_id, limit=limit)


async def _payload_gate(request: Request, observation_id: str, action: str) -> tuple[str, str]:
    """``(tenant_id, actor_id)`` when the caller holds ``agent_payload``; a refusal is audited, then 403."""
    tenant_id = active_tenant_id(request)
    tenant = request.state.tenant
    actor = _actor(request)
    allowed = tenant.has_permission(PAYLOAD_PERMISSION) if hasattr(tenant, "has_permission") else False
    if not allowed:
        await get_service().record_payload_access(tenant_id=tenant_id, actor_id=actor,
                                                  observation_id=observation_id, outcome="blocked",
                                                  reason="missing_permission", action=action)
        raise HTTPException(status_code=403, detail=f"Permission denied: {PAYLOAD_PERMISSION}")
    return tenant_id, actor


_LANGUAGE = r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$"


class TranslateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_language: str = Field(pattern=_LANGUAGE, max_length=35)


@router.get(PREFIX + "/observations/{observation_id}/payload")
async def open_payload(request: Request, observation_id: str) -> dict[str, Any]:
    tenant_id, actor = await _payload_gate(request, observation_id, "open")
    try:
        return await get_service().open_payload(tenant_id, observation_id, actor_id=actor)
    except PayloadUnavailable as exc:
        raise HTTPException(status_code=404, detail="payload not available") from exc


@router.get(PREFIX + "/observations/{observation_id}/render")
async def render_observation(
    request: Request, observation_id: str,
    target_language: Optional[str] = Query(default=None, pattern=_LANGUAGE, max_length=35),
) -> dict[str, Any]:
    tenant_id, actor = await _payload_gate(request, observation_id, "render")
    try:
        return await get_service().render(tenant_id, observation_id, actor_id=actor,
                                          target_language=target_language)
    except PayloadUnavailable as exc:
        raise HTTPException(status_code=404, detail="payload not available") from exc


@router.post(PREFIX + "/observations/{observation_id}/translate")
async def translate_observation(request: Request, observation_id: str, body: TranslateRequest) -> dict[str, Any]:
    tenant_id, actor = await _payload_gate(request, observation_id, "translate")
    try:
        return await get_service().translate(tenant_id, observation_id, actor_id=actor,
                                             target_language=body.target_language)
    except PayloadUnavailable as exc:
        raise HTTPException(status_code=404, detail="payload not available") from exc
    except TranslationUnavailable as exc:
        status = 429 if exc.code == "model_token_budget_exceeded" else (
            403 if exc.code == "model_not_entitled" else 409 if exc.code == "nothing_decoded" else 503)
        raise HTTPException(status_code=status, detail={"code": exc.code}) from exc


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    verdict: str = Field(pattern="^(" + "|".join(REVIEW_VERDICTS) + ")$")
    note: Optional[str] = Field(default=None, max_length=2_000)


@router.post(f"{PREFIX}/analysis")
async def run_analysis(request: Request) -> dict[str, Any]:
    require_permission(request, METADATA_PERMISSION)
    return await get_service().analyse(active_tenant_id(request))


@router.get(f"{PREFIX}/analysis")
async def latest_analysis(request: Request) -> dict[str, Any]:
    require_permission(request, METADATA_PERMISSION)
    row = await get_service().latest_analysis(active_tenant_id(request))
    if row is None:
        raise HTTPException(status_code=404, detail="no analysis yet")
    return row


@router.get(f"{PREFIX}/interpretations")
async def list_interpretations(
    request: Request,
    method: Optional[str] = Query(default=None),
    review_state: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    require_permission(request, METADATA_PERMISSION)
    if method is not None and method not in INTERPRETATION_METHODS:
        raise HTTPException(status_code=422, detail=f"method must be one of {list(INTERPRETATION_METHODS)}")
    if review_state is not None and review_state not in (*REVIEW_VERDICTS, "unreviewed"):
        raise HTTPException(status_code=422, detail="unknown review_state")
    rows = await get_service().list_interpretations(active_tenant_id(request), method=method,
                                                    review_state=review_state, limit=limit)
    return {"interpretations": rows, "count": len(rows)}


@router.post(PREFIX + "/interpretations/{interpretation_id}/review")
async def review_interpretation(request: Request, interpretation_id: str, body: ReviewRequest) -> dict[str, Any]:
    require_permission(request, METADATA_PERMISSION)
    try:
        return await get_service().review_interpretation(
            active_tenant_id(request), interpretation_id, verdict=body.verdict, reviewer=_actor(request),
            note=body.note)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="interpretation not found") from exc
    except ReviewError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post(f"{PREFIX}/retention/apply")
async def apply_retention(request: Request, cursor: int = Query(0, ge=0),
                          translation_cursor: int = Query(0, ge=0)) -> dict[str, Any]:
    require_permission(request, "admin")
    return await get_service().apply_retention(active_tenant_id(request), cursor=cursor,
                                               translation_cursor=translation_cursor)
