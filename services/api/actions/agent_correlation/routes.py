"""Agent correlation routes (tenant-scoped; observation only).

* ``POST /v1/observability/agent/correlation/tasks`` — register a task, get a token.
* ``POST /v1/observability/agent/correlation/tasks/hand-off`` — a signed token with
  which one other client registers the task that goes on from this one.
* ``POST /v1/observability/agent/correlation/observations/{provider}/{kind}`` —
  ingest one vendor record through its mapper; returns the link decisions.
* ``PUT  /v1/observability/agent/correlation/account-bindings/{family}`` —
  declare the tenant's account for a provider family.
* ``GET  /v1/observability/agent/correlation/tasks/{task_ref}/chain`` and
  ``.../observations/{observation_id}/chain`` — the evidence-graded chain.
* ``GET  /v1/observability/agent/correlation/timeline`` — the WO-13 timeline of
  what a person's agents (or one agent) did: proven links, candidates and gaps.
* ``POST /v1/observability/agent/correlation/findings`` (and ``GET`` list/one) —
  open a suspicious-activity finding for a person: evidence and competing
  hypotheses labelled unusual or unexplained, never a verdict.
* ``POST /v1/observability/agent/correlation/findings/{finding_id}/review`` —
  a named reviewer records a conclusion; observations never change.
* ``GET  /v1/observability/agent/correlation/catalog`` — mapped providers and roles.
* ``POST /v1/observability/agent/correlation/mcp`` — the MCP endpoint for agents.
"""

from __future__ import annotations

import json
from datetime import timedelta
from functools import lru_cache
from typing import Any, Literal, Optional

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from actions.agentic_observability.foundation import active_tenant_id, require_permission
from actions.agent_correlation.keys import CorrelationKeyError, configured_keyring
from actions.agent_correlation.mappers import MappingError, catalog
from actions.agent_correlation.mappers._common import NoAccountBinding, binding_remedy, unscoped_rows
from actions.agent_correlation.mcp_server import handle_jsonrpc
from actions.agent_correlation.service import (
    MAX_DELEGATION_ID_LENGTH, CorrelationService, CorrelationUnavailable,
)
from config.settings import settings

PREFIX = "/v1/observability/agent/correlation"
router = APIRouter()


@lru_cache(maxsize=1)
def get_service() -> CorrelationService:
    try:
        keyring = configured_keyring()
    except CorrelationKeyError:
        # Misconfigured keys must not take the routes down; issuance reports
        # unavailable and observations still map and join on non-token keys.
        keyring = None
    window = timedelta(seconds=max(1, min(settings.agent_correlation.time_window_seconds, 3600)))
    return CorrelationService(keyring=keyring, time_window=window)


class RegisterTaskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agent_platform: str = Field(pattern=r"^[a-z][a-z0-9_]{1,31}$")
    agent_ref: Optional[str] = Field(default=None, max_length=128)
    principal_ref: Optional[str] = Field(default=None, max_length=256)
    #: The grant this task runs under; checked against the record on every read.
    delegation_id: Optional[str] = Field(default=None, max_length=MAX_DELEGATION_ID_LENGTH)
    description: Optional[str] = Field(default=None, max_length=2000)
    #: What another client got from ``POST /tasks/hand-off`` and passed on with the work.
    handoff_token: Optional[str] = Field(default=None, max_length=1024)


class HandOffRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    correlation_token: str = Field(max_length=256)
    to_platform: str = Field(pattern=r"^[a-z][a-z0-9_]{1,31}$")
    to_agent_ref: Optional[str] = Field(default=None, min_length=1, max_length=128)
    kind: Literal["continue", "fork", "delegate"] = "continue"


class IngestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    record: dict[str, Any]
    account_bindings: Optional[dict[str, dict[str, str]]] = None


class AccountBindingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_account_key: str = Field(min_length=1, max_length=256)
    source_account_realm: str = Field(default="live", pattern=r"^(live|test)$")


@router.get(f"{PREFIX}/catalog")
async def correlation_catalog(request: Request) -> dict[str, Any]:
    require_permission(request, "read")
    active_tenant_id(request)
    from actions.agent_correlation.certification.runner import load_report

    report = load_report() or {}
    status = {(r["provider"], r["kind"]): r.get("status", "unknown") for r in report.get("kinds", [])}
    providers = [{**row, "certification": status.get((row["provider"], row["kind"]), "unknown")} for row in catalog()]
    return {"providers": providers, "token_issuance_available": get_service().keyring is not None}


@router.post(f"{PREFIX}/tasks", status_code=201)
async def register_task(req: RegisterTaskRequest, request: Request) -> dict[str, Any]:
    require_permission(request, "write")
    tenant_id = active_tenant_id(request)
    try:
        return await get_service().register_task(
            tenant_id,
            agent_platform=req.agent_platform,
            agent_ref=req.agent_ref,
            principal_ref=req.principal_ref,
            delegation_id=req.delegation_id,
            description=req.description,
            handoff_token=req.handoff_token,
        )
    except CorrelationUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post(f"{PREFIX}/tasks/hand-off", status_code=201)
async def hand_off_task(req: HandOffRequest, request: Request) -> dict[str, Any]:
    """Pass a registered task on to an agent in another client. The two tasks keep their own person and grant."""
    require_permission(request, "write")
    try:
        return await get_service().hand_off(active_tenant_id(request), **req.model_dump())
    except CorrelationUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post(f"{PREFIX}/observations/{{provider}}/{{kind}}", status_code=201)
async def ingest_observation(provider: str, kind: str, req: IngestRequest, request: Request) -> dict[str, Any]:
    require_permission(request, "write")
    tenant_id = active_tenant_id(request)
    if req.record.get("execution_by_aether") is True:
        raise HTTPException(status_code=422, detail="AETHER observes; it does not execute external actions.")
    unscoped: set[str] = set()
    try:
        results = await get_service().ingest_record(
            tenant_id, provider, kind, req.record, account_bindings=req.account_bindings, unscoped=unscoped
        )
    except NoAccountBinding as exc:
        raise HTTPException(status_code=422, detail={
            "code": "no_account_binding", "message": str(exc), "provider_family": exc.family,
            "remedy": binding_remedy(exc.family)}) from exc
    except MappingError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"observations": results, "unscoped": unscoped_rows(unscoped)}


@router.put(f"{PREFIX}/account-bindings/{{family}}")
async def put_account_binding(family: str, req: AccountBindingRequest, request: Request) -> dict[str, Any]:
    require_permission(request, "write")
    tenant_id = active_tenant_id(request)
    if not family.isidentifier() or not family.islower():
        raise HTTPException(status_code=422, detail="family must be a lowercase identifier")
    try:
        return await get_service().declare_binding(
            tenant_id, family, req.source_account_key, req.source_account_realm
        )
    except MappingError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get(f"{PREFIX}/account-bindings")
async def list_account_bindings(request: Request) -> dict[str, Any]:
    """Each family's effective binding and whether a verified connection backs it."""
    require_permission(request, "read")
    return {"bindings": await get_service().binding_status(active_tenant_id(request))}


@router.get(f"{PREFIX}/tasks/{{task_ref}}/chain")
async def task_chain(task_ref: str, request: Request) -> dict[str, Any]:
    require_permission(request, "read")
    chain = await get_service().chain_for_task(active_tenant_id(request), task_ref)
    if chain is None:
        raise HTTPException(status_code=404, detail="unknown task")
    return chain


@router.get(f"{PREFIX}/observations/{{observation_id:path}}/chain")
async def observation_chain(observation_id: str, request: Request) -> dict[str, Any]:
    require_permission(request, "read")
    chain = await get_service().chain_for_observation(active_tenant_id(request), observation_id)
    if chain is None:
        raise HTTPException(status_code=404, detail="unknown observation")
    return chain


@router.get(f"{PREFIX}/timeline")
async def agent_timeline(
    request: Request,
    principal_entity_id: Optional[str] = None,
    agent_entity_id: Optional[str] = None,
) -> dict[str, Any]:
    """Evidence-graded timeline for a person across their agents, or for one agent."""
    from actions.agent_attribution.reads import GovernedTimelineReads
    from actions.agent_attribution.timeline import build_agent_timeline

    require_permission(request, "read")
    principal = (principal_entity_id or "").strip() or None
    agent = (agent_entity_id or "").strip() or None
    if not (principal or agent):
        raise HTTPException(status_code=422, detail="principal_entity_id or agent_entity_id is required")
    timeline = await build_agent_timeline(
        active_tenant_id(request),
        GovernedTimelineReads(correlation=get_service()),
        principal_entity_id=principal,
        agent_entity_id=agent,
    )
    return timeline.to_dict()


class OpenFindingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    principal_entity_id: str = Field(min_length=1, max_length=256)


class ReviewFindingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conclusion: str = Field(pattern="^(malicious|benign|needs_more_evidence|dismissed)$")
    evidence_refs: list[str] = Field(default_factory=list, max_length=25)
    note: str = Field(default="", max_length=2000)


def _communication_allowed(request: Request) -> bool:
    """Whether the caller holds ``agent_behavior``, the permission the agent
    communication routes require for the same metadata a finding can carry."""
    from shared.agent_communication.contracts import METADATA_PERMISSION

    tenant = getattr(request.state, "tenant", None)
    check = getattr(tenant, "has_permission", None)
    try:
        return bool(check(METADATA_PERMISSION)) if callable(check) else False
    except Exception:  # noqa: BLE001 - an adapter that refuses is a denial
        return False


def _visible(finding: dict[str, Any], allowed: bool) -> dict[str, Any]:
    from actions.agent_attribution.finding import redact_communication

    return finding if allowed else redact_communication(finding)


@router.post(f"{PREFIX}/findings")
async def open_suspicious_activity_finding(body: OpenFindingRequest, request: Request) -> dict[str, Any]:
    """Compose a finding from lineage, the timeline and Risk360 signals. No verdict."""
    from actions.agent_attribution.finding import FindingError, open_finding
    from actions.agent_attribution.reads import GovernedTimelineReads

    require_permission(request, "write")
    tenant = request.state.tenant
    allowed = _communication_allowed(request)
    try:
        return _visible(await open_finding(
            active_tenant_id(request), body.principal_entity_id,
            opened_by=getattr(tenant, "user_id", None) or getattr(tenant, "api_key_id", None) or "api_key",
            timeline_reads=GovernedTimelineReads(correlation=get_service()),
            communication_allowed=allowed,
        ), allowed)
    except FindingError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get(f"{PREFIX}/findings")
async def list_suspicious_activity_findings(
    request: Request, principal_entity_id: Optional[str] = None,
) -> dict[str, Any]:
    from actions.agent_attribution.finding import list_findings

    require_permission(request, "read")
    principal = (principal_entity_id or "").strip() or None
    allowed = _communication_allowed(request)
    return {"items": [_visible(f, allowed) for f in
                      await list_findings(active_tenant_id(request), principal_entity_id=principal)]}


@router.get(f"{PREFIX}/findings/{{finding_id}}")
async def get_suspicious_activity_finding(finding_id: str, request: Request) -> dict[str, Any]:
    from actions.agent_attribution.finding import get_finding

    require_permission(request, "read")
    finding = await get_finding(active_tenant_id(request), finding_id)
    if finding is None:
        raise HTTPException(status_code=404, detail="unknown finding")
    return _visible(finding, _communication_allowed(request))


@router.post(f"{PREFIX}/findings/{{finding_id}}/review")
async def review_suspicious_activity_finding(
    finding_id: str, body: ReviewFindingRequest, request: Request,
) -> dict[str, Any]:
    """Record a reviewer's conclusion. Needs ``admin`` and a named person."""
    from actions.agent_attribution.finding import FindingError, review_finding

    require_permission(request, "admin")
    reviewer = getattr(request.state.tenant, "user_id", None)
    if not reviewer:
        # A conclusion must name who made it, so an API key cannot record one.
        raise HTTPException(status_code=403, detail="a review requires an authenticated user")
    try:
        return _visible(await review_finding(
            active_tenant_id(request), finding_id, conclusion=body.conclusion, reviewer=reviewer,
            evidence_refs=body.evidence_refs, note=body.note,
        ), _communication_allowed(request))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="unknown finding") from exc
    except FindingError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post(f"{PREFIX}/mcp")
async def mcp_endpoint(request: Request) -> Response:
    require_permission(request, "write")
    tenant_id = active_tenant_id(request)
    try:
        message = await request.json()
    except ValueError:
        return Response(
            content='{"jsonrpc":"2.0","id":null,"error":{"code":-32700,"message":"parse error"}}',
            media_type="application/json",
            status_code=400,
        )
    if isinstance(message, list):
        replies = [r for r in [await handle_jsonrpc(get_service(), tenant_id, m) for m in message[:50]] if r]
        if not replies:
            return Response(status_code=202)
        return Response(content=json.dumps(replies, default=str), media_type="application/json")
    reply = await handle_jsonrpc(get_service(), tenant_id, message)
    if reply is None:
        return Response(status_code=202)
    return Response(content=json.dumps(reply, default=str), media_type="application/json")
