"""Work evidence routes (``FEATURE_WORK_EVIDENCE``; ADR-014). Always the caller's own tenant.

Read (``analytics``):
* ``GET  /v1/work-evidence/vocabulary`` — classes, reason codes, verdicts, sources.
* ``GET  /v1/work-evidence/cases`` and ``.../{case_id}`` — the case as recorded.
* ``GET  /v1/work-evidence/cases/{case_id}/evidence`` — Case Evidence: packet, per-attempt
  evaluation and scope, verdicts, handling time, costs. Computed now; writes nothing.
* ``GET  /v1/work-evidence/cases/{case_id}/export`` — canonical JSON with a SHA-256 digest.
* ``GET  /v1/work-evidence/report.csv`` — one row per case.
* ``GET  /v1/work-evidence/scorecard`` — pilot gates over a window, denominators shown.
* ``POST /v1/work-evidence/cases/{case_id}/evaluate/estimate`` — whether evaluating would meter.
* ``GET  /v1/work-evidence/agents/{agent_ref}/attempts`` and ``.../runs/{run_id}/attempts`` — the Agent 360
  and Execution 360 views: attempts joined by exact ``agent_ref`` (or ``task_ref`` / ``trace_id``) with
  the case tool's verdicts. Artifacts appear as digests.

Write (``write``) — each records what the tenant's own systems reported:
* ``POST /v1/work-evidence/cases`` — open a case, or a new revision of one.
* ``POST /v1/work-evidence/cases/{case_id}/events`` — case-tool timestamps.
* ``POST /v1/work-evidence/grants`` — a grant observed in the tenant's identity system.
* ``POST /v1/work-evidence/attempts`` — an agent attempt from a trusted executor or connector.
* ``POST /v1/work-evidence/verdicts`` — a verdict observed in the case tool.
* ``POST /v1/work-evidence/costs`` — a reported cost.
* ``POST /v1/work-evidence/cases/{case_id}/evaluate`` — assess and store; entitled, metered once per revision.

Marketplace (``FEATURE_WORK_EVIDENCE_MARKETPLACE``; read-only):
* ``GET  /v1/work-evidence/marketplace/tasks`` (``analytics``) — stored AgenC tasks, receipts graded.
* ``POST /v1/work-evidence/marketplace/agenc/sync`` (``write``) — read the tenant's own tasks from the
  recorded fixtures or, for demo tenants, the operator's AgenC indexer; Solana receipts are checked
  only with ``FEATURE_WORK_EVIDENCE_CHAIN_CHECKS``.

Interfaces (map only; nothing is stored):
* ``POST /v1/work-evidence/interfaces/{interface}/map`` (``analytics``) — map an OTel GenAI span batch,
  x402 V2 headers, an A2A Agent Card/task or an ERC-8004 registration into work-evidence shaped records
  graded by what they prove; the tenant decides what to post.

Annotation and disclosure (``admin`` and a named user):
* ``POST /v1/work-evidence/verdicts/annotate`` — the calling user's own verdict, kept as a
  tenant annotation Aether never acts on.
* ``POST /v1/work-evidence/cases/{case_id}/disclosures`` — authorize and sign a minimal summary.

Nothing here executes, approves or pays for work, or writes to a tenant's systems.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from actions.agentic_observability.foundation import active_tenant_id, require_permission
from config.settings import settings
from tenancy.rights_authority.projection_shadow import govern_export

from . import agenc, interfaces, projection
from .contracts import CONTRACT_VERSION, ContractError, vocabulary
from .service import Refused, WorkEvidenceService

PREFIX = "/v1/work-evidence"
router = APIRouter(tags=["work-evidence"])

_STATUS = {"case_not_found": 404, "attempt_not_found": 404, "grant_not_found": 404, "not_entitled": 403,
           "annotation_needs_named_user": 403, "signing_unavailable": 503, "monthly_case_allowance_exceeded": 409,
           "attempt_conflict": 409, "grant_conflict": 409, "cost_conflict": 409, "case_contended": 409, "attempt_contended": 409, "grant_contended": 409, "task_contended": 409,
           "artifact_digest_mismatch": 409, "unknown_case_revision": 422, "no_attempts": 422}


@lru_cache(maxsize=1)
def service() -> WorkEvidenceService:
    return WorkEvidenceService()


def _enabled() -> None:
    if not settings.work_evidence.enabled:
        raise HTTPException(status_code=404, detail="work evidence is not enabled (FEATURE_WORK_EVIDENCE)")


def _fail(exc: Exception) -> HTTPException:
    if isinstance(exc, Refused):
        return HTTPException(status_code=_STATUS.get(exc.code, 422), detail={"code": exc.code, **exc.detail})
    return HTTPException(status_code=422, detail={"code": "invalid", "error": str(exc)})


async def _call(coro):
    try:
        return await coro
    except (Refused, ContractError) as exc:
        raise _fail(exc) from exc


def _named_user(request: Request) -> str:
    user = getattr(getattr(request.state, "tenant", None), "user_id", None)
    if not user:
        raise HTTPException(status_code=403, detail={"code": "annotation_needs_named_user"})
    return str(user)


# ------------------------------------------------------------------ bodies

class _Body(BaseModel):
    model_config = ConfigDict(extra="allow")


class CaseBody(_Body):
    case_id: str = Field(min_length=1, max_length=256)
    exception_class: str = Field(min_length=1, max_length=64)
    commerce_order_ref: str = Field(min_length=1, max_length=256)
    opened_at: str = Field(min_length=1, max_length=64)


class EventsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    events: list[dict[str, Any]] = Field(min_length=1, max_length=200)


class AttemptBody(_Body):
    attempt_id: str = Field(min_length=1, max_length=256)
    case_id: str = Field(min_length=1, max_length=256)
    agent_ref: str = Field(min_length=1, max_length=256)


class VerdictBody(_Body):
    attempt_id: str = Field(min_length=1, max_length=256)
    verdict: str = Field(min_length=1, max_length=32)


class AgencSyncBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    wallets: list[str] = Field(min_length=1, max_length=20)
    source: str = Field(default="fixture", pattern="^(fixture|live)$")


class InterfaceMapBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    record: dict[str, Any]
    include_content: bool = False


class DisclosureBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    audience: str = Field(min_length=1, max_length=256)
    purpose: str = Field(min_length=1, max_length=500)


# ------------------------------------------------------------------ reads

@router.get(f"{PREFIX}/vocabulary")
async def get_vocabulary(request: Request) -> dict[str, Any]:
    _enabled()
    require_permission(request, "analytics")
    return {"contract_version": CONTRACT_VERSION, **vocabulary()}


@router.get(f"{PREFIX}/cases")
async def list_cases(request: Request, limit: int = Query(default=100, ge=1, le=500)) -> dict[str, Any]:
    _enabled()
    require_permission(request, "analytics")
    rows = await service().cases.list(active_tenant_id(request), limit=limit)
    rows.sort(key=lambda r: (r.get("opened_at") or "", r.get("case_id") or ""), reverse=True)
    return {"cases": [{k: v for k, v in r.items() if k not in ("tenant_id", "id")} for r in rows]}


@router.get(f"{PREFIX}/cases/{{case_id}}")
async def get_case(request: Request, case_id: str) -> dict[str, Any]:
    _enabled()
    require_permission(request, "analytics")
    row = await _call(service().case(active_tenant_id(request), case_id))
    return {k: v for k, v in row.items() if k not in ("tenant_id", "id")}


@router.get(f"{PREFIX}/cases/{{case_id}}/evidence")
async def case_evidence(request: Request, case_id: str) -> dict[str, Any]:
    _enabled()
    require_permission(request, "analytics")
    result = await _call(service().assess(active_tenant_id(request), case_id))
    result["case"] = {k: v for k, v in result["case"].items() if k not in ("tenant_id", "id")}
    return result


@router.get(f"{PREFIX}/cases/{{case_id}}/export")
async def export_case(request: Request, case_id: str) -> dict[str, Any]:
    _enabled()
    require_permission(request, "analytics")
    await govern_export(request, "work_evidence_case", tenant_id=active_tenant_id(request), artifact_id=f"case:{case_id}")
    return await _call(service().export_json(active_tenant_id(request), case_id))


@router.get(f"{PREFIX}/report.csv", response_class=PlainTextResponse)
async def report_csv(request: Request) -> PlainTextResponse:
    _enabled()
    require_permission(request, "analytics")
    await govern_export(request, "work_evidence_report", tenant_id=active_tenant_id(request))
    body = await service().export_csv(active_tenant_id(request))
    return PlainTextResponse(body, media_type="text/csv",
                             headers={"Content-Disposition": 'attachment; filename="work-evidence-cases.csv"'})


@router.get(f"{PREFIX}/scorecard")
async def get_scorecard(request: Request, since: Optional[str] = Query(default=None, max_length=64),
                        until: Optional[str] = Query(default=None, max_length=64),
                        as_of: Optional[str] = Query(default=None, max_length=64)) -> dict[str, Any]:
    _enabled()
    require_permission(request, "analytics")
    return await _call(service().scorecard(active_tenant_id(request), since=since, until=until, as_of=as_of))


@router.get(f"{PREFIX}/outcomes")
async def get_outcomes(request: Request, by: str = Query(default="harness", max_length=16),
                       campaign_id: Optional[str] = Query(default=None, max_length=128),
                       since: Optional[str] = Query(default=None, max_length=64),
                       until: Optional[str] = Query(default=None, max_length=64),
                       as_of: Optional[str] = Query(default=None, max_length=64)) -> dict[str, Any]:
    """Accepted and failed cases, their cost and their orders by ``harness``, ``model``, ``agent`` or ``campaign``."""
    _enabled()
    require_permission(request, "analytics")
    return await _call(service().outcomes(active_tenant_id(request), by=by, campaign_id=campaign_id, since=since, until=until, as_of=as_of))


@router.get(f"{PREFIX}/agents/{{agent_ref:path}}/attempts")
async def agent_attempts(request: Request, agent_ref: str) -> dict[str, Any]:
    """The Agent 360 work-evidence view for one agent: the id as given and as ``agent:<id>``, matched exactly."""
    _enabled()
    require_permission(request, "analytics")
    return await projection.agent_view(active_tenant_id(request), projection.agent_refs(agent_ref))


@router.get(f"{PREFIX}/runs/{{run_id}}/attempts")
async def run_attempts(request: Request, run_id: str) -> dict[str, Any]:
    """The Execution 360 work-evidence view for one run (``task_ref`` or ``trace_id``)."""
    _enabled()
    require_permission(request, "analytics")
    return await projection.run_view(active_tenant_id(request), run_id)


@router.post(f"{PREFIX}/interfaces/{{interface}}/map")
async def map_interface(request: Request, interface: str, body: InterfaceMapBody) -> dict[str, Any]:
    """Map one external record into work-evidence shape. Reads and writes nothing."""
    _enabled()
    require_permission(request, "analytics")
    try:
        return interfaces.map_record(interface, body.record, include_content=body.include_content)
    except interfaces.InterfaceError as exc:
        code = "unknown_interface" if interface not in interfaces.MAPPERS else "unreadable_record"
        raise HTTPException(status_code=404 if code == "unknown_interface" else 422,
                            detail={"code": code, "error": str(exc)}) from exc


@router.post(f"{PREFIX}/cases/{{case_id}}/evaluate/estimate")
async def estimate_evaluation(request: Request, case_id: str) -> dict[str, Any]:
    _enabled()
    require_permission(request, "analytics")
    return await _call(service().evaluate_case(active_tenant_id(request), case_id, dry_run=True))


# ------------------------------------------------------------------ writes (observed)

@router.post(f"{PREFIX}/cases")
async def record_case(request: Request, body: CaseBody) -> dict[str, Any]:
    _enabled()
    require_permission(request, "write")
    row = await _call(service().record_case(active_tenant_id(request), body.model_dump()))
    return {k: v for k, v in row.items() if k not in ("tenant_id", "id")}


@router.post(f"{PREFIX}/cases/{{case_id}}/events")
async def record_events(request: Request, case_id: str, body: EventsBody) -> dict[str, int]:
    _enabled()
    require_permission(request, "write")
    return await _call(service().record_events(active_tenant_id(request), case_id, body.events))


@router.post(f"{PREFIX}/grants")
async def record_grant(request: Request, body: _Body) -> dict[str, Any]:
    _enabled()
    require_permission(request, "write")
    row = await _call(service().record_grant(active_tenant_id(request), body.model_dump()))
    return {k: v for k, v in row.items() if k not in ("tenant_id", "id")}


@router.post(f"{PREFIX}/attempts")
async def record_attempt(request: Request, body: AttemptBody) -> dict[str, Any]:
    _enabled()
    require_permission(request, "write")
    row = await _call(service().record_attempt(active_tenant_id(request), body.model_dump()))
    return {k: v for k, v in row.items() if k not in ("tenant_id", "id")}


@router.post(f"{PREFIX}/verdicts")
async def record_verdict(request: Request, body: VerdictBody) -> dict[str, Any]:
    _enabled()
    require_permission(request, "write")
    payload = {**body.model_dump(), "source": "case_tool"}
    row = await _call(service().record_verdict(active_tenant_id(request), payload))
    return {k: v for k, v in row.items() if k not in ("tenant_id", "id")}


@router.post(f"{PREFIX}/costs")
async def record_cost(request: Request, body: _Body) -> dict[str, Any]:
    _enabled()
    require_permission(request, "write")
    row = await _call(service().record_cost(active_tenant_id(request), body.model_dump()))
    return {k: v for k, v in row.items() if k not in ("tenant_id", "id")}


@router.post(f"{PREFIX}/cases/{{case_id}}/evaluate")
async def evaluate_case(request: Request, case_id: str) -> dict[str, Any]:
    _enabled()
    require_permission(request, "write")
    result = await _call(service().evaluate_case(active_tenant_id(request), case_id))
    result["case"] = {k: v for k, v in result["case"].items() if k not in ("tenant_id", "id")}
    return result


# ------------------------------------------------------------------ marketplace (read-only)

def _marketplace_enabled() -> None:
    _enabled()
    if not settings.work_evidence.marketplace_enabled:
        raise HTTPException(status_code=404, detail="marketplace reads are not enabled (FEATURE_WORK_EVIDENCE_MARKETPLACE)")


@router.get(f"{PREFIX}/marketplace/tasks")
async def marketplace_tasks(request: Request, limit: int = Query(default=200, ge=1, le=500)) -> dict[str, Any]:
    _marketplace_enabled()
    require_permission(request, "analytics")
    return {"tasks": await service().marketplace_tasks(active_tenant_id(request), limit=limit)}


@router.post(f"{PREFIX}/marketplace/agenc/sync")
async def sync_agenc(request: Request, body: AgencSyncBody) -> dict[str, Any]:
    """Read the tenant's own AgenC tasks (created by ``wallets``). Live reads are for demo tenants only."""
    _marketplace_enabled()
    require_permission(request, "write")
    tenant_id = active_tenant_id(request)
    try:
        if body.source == "live":
            if tenant_id not in agenc.demo_tenants():
                raise HTTPException(status_code=403, detail={"code": "live_reads_demo_only"})
            batch = await agenc.live_source()
        else:
            batch = agenc.fixture_source()
    except agenc.AgencError as exc:
        raise HTTPException(status_code=503, detail={"code": str(exc).split(":")[0], "error": str(exc)}) from exc
    return await _call(service().sync_agenc(tenant_id, batch, wallets=body.wallets,
                                            chain_checks=settings.work_evidence.chain_checks_enabled))


# ------------------------------------------------------------------ annotation and disclosure

@router.post(f"{PREFIX}/verdicts/annotate")
async def annotate_verdict(request: Request, body: VerdictBody) -> dict[str, Any]:
    _enabled()
    require_permission(request, "admin")
    user = _named_user(request)
    payload = {k: v for k, v in body.model_dump().items() if k not in ("reviewer_ref", "source")}
    row = await _call(service().record_verdict(active_tenant_id(request), payload, annotating_user=user))
    return {k: v for k, v in row.items() if k not in ("tenant_id", "id")}


@router.post(f"{PREFIX}/cases/{{case_id}}/disclosures")
async def disclose(request: Request, case_id: str, body: DisclosureBody) -> dict[str, Any]:
    _enabled()
    require_permission(request, "admin")
    user = _named_user(request)
    await govern_export(request, "work_evidence_disclosure", tenant_id=active_tenant_id(request),
                        artifact_id=f"case:{case_id}")
    return await _call(service().authorize_disclosure(active_tenant_id(request), case_id,
                                                      authorized_by=f"user:{user}", audience=body.audience,
                                                      purpose=body.purpose))


__all__ = ["PREFIX", "router", "service"]
