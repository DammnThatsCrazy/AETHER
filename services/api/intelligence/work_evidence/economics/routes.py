"""Agent economics routes (``FEATURE_WORK_EVIDENCE_ECONOMICS`` and a tenant allowlist). Always the caller's own tenant,
except ``GET /shares/{id}``: the other side of orders that both tenants agreed to look at together.

A tenant outside ``WORK_EVIDENCE_ECONOMICS_TENANTS`` gets the same 404 as a
route that does not exist. An empty list admits nobody.

Every read under ``/v1/work-evidence/economics`` needs ``analytics`` and takes
the same window: ``start``, ``periods``, ``days``, ``unit``, ``decimals``,
``known_at`` (read it as it was known then) and ``sample`` (read a synthetic
scenario instead of the tenant's records).

* ``GET  /reference`` — record kinds, gap codes, samples, the standards catalog.
* ``GET  /overview`` — every scope: jobs, actors, organizations and groups.
* ``GET  /lenses/{operator|seller|buyer|platform}?scope=`` — one scope for one reader.
* ``GET  /explain?operation=`` — the trail behind one amount.
* ``GET  /next-evidence?scope=`` — the missing records that would settle the most.
* ``POST /stress`` — what changes if a customer leaves or a cost rises. Writes nothing.
* ``GET  /compare?scope=&then=`` — what was known then against what is known now.
* ``GET  /orders``, ``/money``, ``/accounts``, ``/signals`` — the detail behind them.
* ``GET  /agents/{agent_ref}``, ``/tasks/{task_ref}``, ``/cases/{case_id}`` — the panels on other pages.
* ``GET  /records``, ``/export``, ``/export.csv``, ``/snapshots``, ``/snapshots/{id}`` — records and kept results.
* ``GET  /counts`` — jobs per payment, days to reconcile and the registry steps, each with its total.
* ``GET  /casebook`` and ``/casebook/{case}`` — two worked examples to replay.
* ``POST /sources/compare`` — LayerZero packets against Dune rows, sent here or already landed. Stores nothing.
* ``GET  /pilot`` and ``POST /pilot/{gates|scorecard}`` — study questions and release gates. Approves nothing.
* ``GET  /diagnostics`` — counts and codes only. This is what a Kyber operator sees.

``write``: ``POST /records`` (up to 500 reported records), ``POST /records/csv`` (the same from a file),
``POST /intake`` (bring in what Aether already holds; ``dry_run`` stores nothing), ``POST /records/withdraw``,
``POST /snapshots`` (keep a result; entitled, metered once).
``POST /shares/end`` (either side, at once).
``admin`` and a named user: ``POST /export/signed``, ``POST /shares`` (offer orders for a code),
``POST /shares/read``, ``POST /shares/answer`` and ``POST /shares/confirm``.

Nothing here pays, signs a transaction, blocks or revokes.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Any, Awaitable, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from actions.agentic_observability.foundation import active_tenant_id, require_permission
from config.settings import settings
from tenancy.rights_authority.projection_shadow import govern_export

from ..contracts import ContractError
from ..projection import agent_refs
from ..routes import _named_user
from ..service import Refused
from . import casebook, gates, standards, synthetic, transport
from .contracts import CONTRACT_VERSION, KINDS, Ref
from .engine import GAPS
from .service import LENSES, MAX_BATCH, AgentEconomicsService, Window

PREFIX = "/v1/work-evidence/economics"
router = APIRouter(prefix=PREFIX, tags=["agent-economics"])

_STATUS = {"record_not_found": 404, "snapshot_not_found": 404, "case_not_found": 404, "scope_not_found": 404,
           "operation_not_found": 404, "source_run_not_found": 404, "not_entitled": 403, "rights_ended": 403, "signing_unavailable": 503,
           "records_changed": 409, "out_of_date": 409, "signal_not_found": 404, "review_not_found": 404,
           "review_already_closed": 409, "share_not_found": 404, "code_not_usable": 404, "share_not_open": 409,
           "share_changed": 409, "case_contended": 409}

ScopeName = Annotated[str, Query(min_length=1, max_length=600)]


@lru_cache(maxsize=1)
def service() -> AgentEconomicsService:
    return AgentEconomicsService()


def _tenant(request: Request, permission: str) -> str:
    tenant_id = active_tenant_id(request)
    if not settings.work_evidence.economics_for(tenant_id):
        raise HTTPException(status_code=404, detail="Not Found")
    require_permission(request, permission)
    return tenant_id


def reader(request: Request) -> str:
    return _tenant(request, "analytics")


def writer(request: Request) -> str:
    return _tenant(request, "write")


def administrator(request: Request) -> str:
    return _tenant(request, "admin")


Reader = Annotated[str, Depends(reader)]
Writer = Annotated[str, Depends(writer)]
Administrator = Annotated[str, Depends(administrator)]


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WindowBody(_Body):
    start: Optional[str] = Field(default=None, max_length=64)
    periods: int = Field(default=3, ge=1, le=24)
    days: Optional[int] = Field(default=None, ge=1, le=366)
    unit: str = Field(default="USD", min_length=1, max_length=256)
    decimals: int = Field(default=2, ge=0, le=36)
    known_at: Optional[str] = Field(default=None, max_length=64)
    sample: Optional[str] = Field(default=None, max_length=32)

    def window(self) -> Window:
        return Window(**{name: getattr(self, name) for name in WindowBody.model_fields})


class _WindowQuery(WindowBody):
    """The same fields in a query string, where a route may have parameters of its own."""

    model_config = ConfigDict(extra="ignore")


def _window(query: Annotated[_WindowQuery, Query()]) -> Window:
    return query.window()


W = Annotated[Window, Depends(_window)]


class RecordsBody(_Body):
    records: list[dict[str, Any]] = Field(min_length=1, max_length=MAX_BATCH)
    correction_reason: Optional[str] = Field(default=None, min_length=1, max_length=500)


class WithdrawBody(_Body):
    kind: str = Field(min_length=1, max_length=32)
    record_id: str = Field(min_length=1, max_length=256)
    reason: str = Field(min_length=1, max_length=500)


class ReviewBody(_Body):
    signal_id: str = Field(pattern=r"^sig_[0-9a-f]{24}$")


class CloseReviewBody(ReviewBody):
    outcome: Literal["explained", "records_fixed", "loss_confirmed"]


SharedOrders = Annotated[dict[Ref, Ref], Field(min_length=1, max_length=100)]  # the shared reference → your own order


class OfferBody(_Body):
    own_name: str = Field(min_length=1, max_length=120)
    purpose: str = Field(min_length=1, max_length=500)
    until: str = Field(min_length=1, max_length=64)
    orders: SharedOrders


class CodeBody(_Body):
    code: str = Field(min_length=1, max_length=2000)


class AnswerBody(CodeBody):
    own_name: str = Field(min_length=1, max_length=120)
    orders: SharedOrders


class ShareBody(_Body):
    share_id: str = Field(pattern=r"^share_[0-9a-f]{32}$")


class StressBody(WindowBody):
    scope: str = Field(min_length=1, max_length=600)
    shocks: list[dict[str, Any]] = Field(min_length=1, max_length=10)


class SnapshotBody(WindowBody):
    scope: Optional[str] = Field(default=None, min_length=1, max_length=600)


class SignedBody(WindowBody):
    scope: str = Field(min_length=1, max_length=600)
    audience: str = Field(min_length=1, max_length=256)
    purpose: str = Field(min_length=1, max_length=500)


class SourcesBody(_Body):
    dune: Optional[dict[str, Any]] = None
    source_tag: Optional[str] = Field(default=None, min_length=1, max_length=256)
    packets: list[dict[str, Any]] = Field(max_length=5000)
    expected: Optional[dict[str, Any]] = None


class IntakeBody(_Body):
    organization: str = Field(min_length=1, max_length=256, pattern=r"^[^\s\x00-\x1f]+$")
    dry_run: bool = True


class CsvBody(_Body):
    kind: str = Field(min_length=1, max_length=32)
    text: str = Field(min_length=1, max_length=1_000_000)
    dry_run: bool = True
    correction_reason: Optional[str] = Field(default=None, min_length=1, max_length=500)


class GatesBody(_Body):
    evidence: dict[str, Any]


class ScorecardBody(_Body):
    cohorts: list[dict[str, Any]] = Field(max_length=200)


async def _answer(pending: Awaitable[Any]) -> Any:
    try:
        return await pending
    except Refused as exc:
        raise _error(exc.code, **exc.detail) from exc
    except KeyError as exc:
        raise _error(str(exc.args[0]) if exc.args and exc.args[0] in _STATUS else "invalid") from exc
    except (ContractError, ValueError) as exc:
        raise _error("invalid", error=str(exc)) from exc


def _error(code: str, **detail: Any) -> HTTPException:
    return HTTPException(status_code=_STATUS.get(code, 422), detail={"code": code, **detail})


# ------------------------------------------------------------------ reads

@router.get("/reference")
async def reference(tenant: Reader) -> dict[str, Any]:
    return {"contract_version": CONTRACT_VERSION, "kinds": list(KINDS), "gaps": GAPS, "lenses": list(LENSES),
            "samples": [{"id": case, "title": synthetic.TITLES[case]} for case in synthetic.CASES],
            "standards": standards.catalog()}


@router.get("/overview")
async def overview(tenant: Reader, window: W) -> dict[str, Any]:
    return await _answer(service().overview(tenant, window))


@router.get("/lenses/{lens}")
async def lens(tenant: Reader, window: W, lens: Literal["operator", "seller", "buyer", "platform"],
               scope: ScopeName) -> dict[str, Any]:
    return await _answer(service().lens(tenant, window, lens, scope))


@router.get("/explain")
async def explain(tenant: Reader, window: W,
                  operation: Annotated[str, Query(min_length=1, max_length=256)]) -> dict[str, Any]:
    return await _answer(service().explain(tenant, window, operation))


@router.get("/next-evidence")
async def next_evidence(tenant: Reader, window: W, scope: ScopeName,
                        limit: Annotated[int, Query(ge=1, le=50)] = 10) -> dict[str, Any]:
    return await _answer(service().next_evidence(tenant, window, scope, limit))


@router.post("/stress")
async def stress(tenant: Reader, body: StressBody) -> dict[str, Any]:
    return await _answer(service().stress(tenant, body.window(), body.scope, body.shocks))


@router.get("/compare")
async def compare(tenant: Reader, window: W, scope: ScopeName,
                  then: Annotated[str, Query(min_length=1, max_length=64)]) -> dict[str, Any]:
    return await _answer(service().compare(tenant, window, scope, then))


@router.get("/orders")
async def orders(tenant: Reader, window: W) -> dict[str, Any]:
    return await _answer(service().orders(tenant, window))


@router.get("/money")
async def money(tenant: Reader, window: W) -> dict[str, Any]:
    return await _answer(service().money(tenant, window))


@router.get("/accounts")
async def accounts(tenant: Reader, window: W) -> dict[str, Any]:
    return await _answer(service().accounts(tenant, window))


@router.get("/signals")
async def signals(tenant: Reader, window: W) -> dict[str, Any]:
    return await _answer(service().signals(tenant, window))


@router.get("/methods")
async def compare_methods(tenant: Reader, window: W, scope: ScopeName) -> dict[str, Any]:
    return await _answer(service().methods(tenant, window, scope))


@router.get("/minimum-data")
async def minimum_data(tenant: Reader, window: W) -> dict[str, Any]:
    return await _answer(service().minimum(tenant, window))


@router.get("/shares")
async def list_shares(tenant: Reader) -> dict[str, Any]:
    return await _answer(service().shares(tenant))


@router.get("/shares/{share_id}")
async def shared_orders(tenant: Reader, share_id: str) -> dict[str, Any]:
    return await _answer(service().shared_orders(tenant, share_id))


@router.get("/agents/{agent_ref:path}")
async def agent(tenant: Reader, window: W, agent_ref: str) -> dict[str, Any]:
    """The Agent 360 panel: the id as given and as ``agent:<id>``, matched exactly."""
    return await _answer(service().for_agent(tenant, agent_refs(agent_ref), window))


@router.get("/tasks/{task_ref:path}")
async def task(tenant: Reader, window: W, task_ref: str) -> dict[str, Any]:
    """The Execution 360 panel: lines that name this exact task."""
    return await _answer(service().for_task(tenant, [task_ref], window))


@router.get("/cases/{case_id}")
async def case(tenant: Reader, window: W, case_id: str) -> dict[str, Any]:
    return await _answer(service().for_case(tenant, case_id, window))


@router.get("/records")
async def list_records(tenant: Reader, kind: Annotated[Optional[str], Query(max_length=32)] = None,
                       record_id: Annotated[Optional[str], Query(max_length=256)] = None,
                       limit: Annotated[int, Query(ge=1, le=1000)] = 200) -> dict[str, Any]:
    return await _answer(service().list_records(tenant, kind=kind, record_id=record_id, limit=limit))


@router.get("/export")
async def export(request: Request, tenant: Reader, window: W) -> dict[str, Any]:
    """The whole result with the digests that let someone else check it."""
    await govern_export(request, "agent_economics", tenant_id=tenant)
    return await _answer(service().overview(tenant, window))


@router.get("/export.csv", response_class=PlainTextResponse)
async def export_csv(request: Request, tenant: Reader, window: W) -> PlainTextResponse:
    await govern_export(request, "agent_economics", tenant_id=tenant)
    body = await _answer(service().export_csv(tenant, window))
    return PlainTextResponse(body, media_type="text/csv",
                             headers={"Content-Disposition": 'attachment; filename="agent-economics.csv"'})


@router.get("/snapshots")
async def list_snapshots(tenant: Reader) -> dict[str, Any]:
    return {"snapshots": await service().list_snapshots(tenant)}


@router.get("/snapshots/{snapshot_id}")
async def snapshot(tenant: Reader, snapshot_id: str) -> dict[str, Any]:
    """A kept result, worked out again from the revisions it names and compared."""
    return await _answer(service().snapshot(tenant, snapshot_id))


@router.get("/casebook")
async def cases(tenant: Reader) -> dict[str, Any]:
    return casebook.cases()


@router.get("/casebook/shared-wallet")
async def shared_wallet(tenant: Reader,
                        have: Annotated[Optional[list[str]], Query(max_length=20)] = None) -> dict[str, Any]:
    """Who spent it, given only the pieces of evidence named in ``have``."""
    return await _answer(_pure(lambda: casebook.shared_wallet_case({name: True for name in have or []})))


@router.get("/casebook/cross-chain")
async def cross_chain(tenant: Reader, status: Annotated[str, Query(max_length=32)]) -> dict[str, Any]:
    return await _answer(_pure(lambda: casebook.cross_chain_case(status)))


@router.get("/counts")
async def counts(tenant: Reader, window: W) -> dict[str, Any]:
    return await _answer(service().counts(tenant, window))


@router.post("/sources/compare")
async def compare_sources(tenant: Reader, body: SourcesBody) -> dict[str, Any]:
    """Send a Dune result, or name the ``source_tag`` of a run that already landed for this tenant."""
    if (body.dune is None) == (body.source_tag is None):
        raise _error("invalid", error="send either a result or a source_tag")
    if body.source_tag is not None:
        return await _answer(service().compare_stored(tenant, body.source_tag, body.packets, body.expected))
    return await _answer(_pure(lambda: transport.compare_sources(body.dune, body.packets, expected=body.expected)))


@router.get("/pilot")
async def pilot(tenant: Reader) -> dict[str, Any]:
    return service().pilot()


@router.post("/pilot/gates")
async def pilot_gates(tenant: Reader, body: GatesBody) -> dict[str, Any]:
    return await _answer(_pure(lambda: gates.release_gates(body.evidence)))


@router.post("/pilot/scorecard")
async def pilot_scorecard(tenant: Reader, body: ScorecardBody) -> dict[str, Any]:
    return await _answer(_pure(lambda: gates.cohort_scorecard(body.cohorts)))


@router.get("/diagnostics")
async def diagnostics(tenant: Reader) -> dict[str, Any]:
    return await _answer(service().diagnostics(tenant))


async def _pure(call: Any) -> Any:
    return call()


# ------------------------------------------------------------------ writes (reported by the tenant's systems)

@router.post("/records")
async def record(tenant: Writer, body: RecordsBody) -> dict[str, Any]:
    return await _answer(service().store(tenant, body.records, body.correction_reason))


@router.post("/records/csv")
async def record_csv(tenant: Writer, body: CsvBody) -> dict[str, Any]:
    return await _answer(service().read_file(tenant, body.kind, body.text, dry_run=body.dry_run,
                                             correction_reason=body.correction_reason))


@router.post("/intake")
async def bring_in(tenant: Writer, body: IntakeBody) -> dict[str, Any]:
    return await _answer(service().bring_in(tenant, body.organization, dry_run=body.dry_run))


@router.post("/records/withdraw")
async def withdraw(tenant: Writer, body: WithdrawBody) -> dict[str, Any]:
    return await _answer(service().withdraw(tenant, body.kind, body.record_id, body.reason))


@router.post("/reviews")
async def open_review(request: Request, tenant: Writer, body: ReviewBody) -> dict[str, Any]:
    return await _answer(service().open_review(tenant, body.signal_id, by=f"user:{_named_user(request)}"))


@router.post("/reviews/close")
async def close_review(request: Request, tenant: Writer, body: CloseReviewBody) -> dict[str, Any]:
    return await _answer(service().close_review(tenant, body.signal_id, body.outcome, by=f"user:{_named_user(request)}"))


@router.post("/shares")
async def offer_share(request: Request, tenant: Administrator, body: OfferBody) -> dict[str, Any]:
    await govern_export(request, "agent_economics_share", tenant_id=tenant)
    return await _answer(service().offer_share(tenant, **body.model_dump(), by=f"user:{_named_user(request)}"))


@router.post("/shares/read")
async def read_offer(tenant: Administrator, body: CodeBody) -> dict[str, Any]:
    """What a code offers. It is a POST so that the code stays out of addresses and logs."""
    return await _answer(service().read_offer(tenant, body.code))


@router.post("/shares/answer")
async def answer_share(request: Request, tenant: Administrator, body: AnswerBody) -> dict[str, Any]:
    await govern_export(request, "agent_economics_share", tenant_id=tenant)
    return await _answer(service().answer_share(tenant, **body.model_dump(), by=f"user:{_named_user(request)}"))


@router.post("/shares/confirm")
async def confirm_share(request: Request, tenant: Administrator, body: ShareBody) -> dict[str, Any]:
    _named_user(request)
    return await _answer(service().confirm_share(tenant, body.share_id))


@router.post("/shares/end")
async def end_share(request: Request, tenant: Writer, body: ShareBody) -> dict[str, Any]:
    return await _answer(service().end_share(tenant, body.share_id, by=f"user:{_named_user(request)}"))


@router.post("/snapshots")
async def keep(tenant: Writer, body: SnapshotBody) -> dict[str, Any]:
    return await _answer(service().keep(tenant, body.window(), body.scope))


@router.post("/export/signed")
async def signed(request: Request, tenant: Administrator, body: SignedBody) -> dict[str, Any]:
    await govern_export(request, "agent_economics", tenant_id=tenant)
    return await _answer(service().signed_export(
        tenant, body.window(), scope=body.scope, audience=body.audience, purpose=body.purpose,
        authorized_by=f"user:{_named_user(request)}"))
