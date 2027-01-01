"""AI visibility routes (``FEATURE_AI_VISIBILITY``; ADR-013 measurement probes).

Always the caller's own tenant.

Read (``analytics``):
* ``GET  /v1/ai-visibility/overview`` — Visibility 360.
* ``GET  /v1/ai-visibility/vocabulary`` — engines, intents, kinds, crawlers, sources.
* ``GET  /v1/ai-visibility/question-sets`` and ``.../{set_id}``.
* ``GET  /v1/ai-visibility/runs``, ``.../{run_id}``, ``.../{run_id}/answers``.
* ``POST /v1/ai-visibility/runs/estimate`` — dry-run plan and price; sends nothing.
* ``GET  /v1/ai-visibility/site-checks``, ``/facts``, ``/sources``, ``/referrals``, ``/gaps``, ``/fixes``.

Write (``write``):
* ``POST /v1/ai-visibility/question-sets`` (create), ``PUT .../{set_id}`` (replace at a revision).
* ``POST .../{set_id}/generate`` — standard best-X / vs / alternatives / pricing
  questions and jargon <-> plain variants.
* ``POST .../{set_id}/mine`` — buyer questions from consented, redacted sources.
* ``PUT  /v1/ai-visibility/facts`` — the tenant's facts (prices, features, limits).
* ``POST /v1/ai-visibility/runs`` — start a probe run (``FEATURE_AI_VISIBILITY_PROBES``;
  entitled, capped, metered). Runs execute in the background.
* ``POST /v1/ai-visibility/site-checks`` — crawler access and site health of the tenant's site.
* ``POST /v1/ai-visibility/third-party/check`` and ``/claims/trace`` — outdated listings, claim sources.
* ``POST /v1/ai-visibility/sources/{source}/pull``.
* ``POST /v1/ai-visibility/fixes`` (draft for a gap), ``POST .../{fix_id}/transition``.
* ``POST /v1/ai-visibility/harness/runs`` (``FEATURE_AI_VISIBILITY_HARNESS``).

Admin (``admin``):
* ``POST /v1/ai-visibility/sources/{source}/connect``, ``DELETE /v1/ai-visibility/sources/{source}``.
* ``POST /v1/ai-visibility/schedule/run-due`` — admit every due set now; runs execute in the background.
* ``POST /v1/ai-visibility/question-sets/tenant-zero`` — install Aether's own set and facts.

Nothing here publishes, sends or edits anything outside Aether: fixes are drafts.
"""
from __future__ import annotations

import asyncio
from functools import lru_cache
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from actions.agentic_observability.foundation import active_tenant_id, require_permission
from config.settings import settings

from . import citations, seed, site_health
from .contracts import CONTRACT_VERSION, SOURCES, Brand, BrandFact, ContractError, normalize_domain, vocabulary
from .engines import EngineError
from .fixes import FixService, find_gaps
from .harness import DeterministicAgent, HarnessService, HarnessTask, docs_probe, record_transcript
from .overview import latest_run, visibility_360
from .probes import ProbeRefused, ProbeService, operator_calls
from .questions import MinedSource, QuestionSet, comparison_questions, mine, register_variants
from .referrals import ai_referrals
from .scoring import claim_summary
from .sources import SourceError, SourceService
from .store import (
    AnswerRepository,
    BrandFactRepository,
    FixRepository,
    HarnessRunRepository,
    ProbeRunRepository,
    QuestionSetRepository,
    LISTINGS_RECORD,
    SiteCheckRepository,
    latest_site_report,
    stored_listings,
    now_iso,
)
from shared.common.all_rows import ALL_ROWS

PREFIX = "/v1/ai-visibility"
router = APIRouter()
_background: set[asyncio.Task] = set()


@lru_cache(maxsize=1)
def probe_service() -> ProbeService:
    return ProbeService(concurrency=settings.ai_visibility.probe_concurrency)


@lru_cache(maxsize=1)
def source_service() -> SourceService:
    return SourceService()


def _actor(request: Request) -> str:
    tenant = getattr(request.state, "tenant", None)
    return str(getattr(tenant, "user_id", None) or getattr(tenant, "tenant_id", None) or "unknown")


def _bad(exc: Exception, status: int = 422) -> HTTPException:
    return HTTPException(status_code=status, detail=str(exc))


async def _set(tenant_id: str, set_id: str) -> QuestionSet:
    row = await QuestionSetRepository().get(tenant_id, set_id)
    if row is None:
        raise HTTPException(status_code=404, detail="question set not found")
    return QuestionSet.from_dict(row)


async def _facts(tenant_id: str) -> list[BrandFact]:
    return [BrandFact.from_dict(r) for r in await BrandFactRepository().list(tenant_id, limit=ALL_ROWS)]


async def _own(tenant_id: str) -> Optional[Brand]:
    for row in await QuestionSetRepository().list(tenant_id, limit=100):
        own = QuestionSet.from_dict(row).own()
        if own:
            return own
    return None


# ---------------------------------------------------------------- reads

@router.get(f"{PREFIX}/vocabulary")
async def get_vocabulary(request: Request) -> dict[str, Any]:
    require_permission(request, "analytics")
    return {"contract_version": CONTRACT_VERSION, **vocabulary()}


@router.get(f"{PREFIX}/overview")
async def overview(request: Request, set_id: Optional[str] = Query(default=None, max_length=128),
                   days: int = Query(default=28, ge=1, le=365)) -> dict[str, Any]:
    require_permission(request, "analytics")
    tenant_id = active_tenant_id(request)
    refs = await ai_referrals(tenant_id, days=days, sources=source_service())
    return await visibility_360(tenant_id, set_id=set_id, sources=source_service(), probes=probe_service(),
                                referrals=refs)


@router.get(f"{PREFIX}/question-sets")
async def list_sets(request: Request) -> dict[str, Any]:
    require_permission(request, "analytics")
    rows = await QuestionSetRepository().list(active_tenant_id(request), limit=200)
    return {"question_sets": [{k: r.get(k) for k in ("set_id", "name", "category", "cadence", "engines", "repeats",
                                                    "revision")} | {"questions": len(r.get("questions") or [])}
                              for r in rows]}


@router.get(f"{PREFIX}/question-sets/{{set_id}}")
async def get_set(request: Request, set_id: str) -> dict[str, Any]:
    require_permission(request, "analytics")
    return (await _set(active_tenant_id(request), set_id)).to_dict()


# ---------------------------------------------------------- question sets

class QuestionSetBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    category: str = Field(default="", max_length=200)
    brands: list[dict[str, Any]] = Field(min_length=1, max_length=50)
    questions: list[dict[str, Any]] = Field(default_factory=list, max_length=2000)
    engines: list[str] = Field(default_factory=lambda: ["openai", "anthropic", "gemini", "perplexity"],
                               max_length=10)
    repeats: int = Field(default=1, ge=1, le=5)
    cadence: str = Field(default="weekly", max_length=20)
    glossary: dict[str, str] = Field(default_factory=dict)
    expected_revision: Optional[int] = None


def _build_set(tenant_id: str, body: QuestionSetBody, set_id: Optional[str] = None) -> QuestionSet:
    data = body.model_dump(exclude={"expected_revision"})
    try:
        qs = QuestionSet.from_dict({**data, "tenant_id": tenant_id, "set_id": set_id or ""})
        if not qs.questions and qs.own() and qs.category:
            qs.questions = comparison_questions(qs.own(), qs.competitors(), qs.category, set_id=qs.set_id)
        qs.validate()
    except (ContractError, ValueError) as exc:
        raise _bad(exc) from exc
    return qs


@router.post(f"{PREFIX}/question-sets")
async def create_set(request: Request, body: QuestionSetBody) -> dict[str, Any]:
    require_permission(request, "write")
    tenant_id = active_tenant_id(request)
    qs = _build_set(tenant_id, body)
    if not await QuestionSetRepository().save(tenant_id, qs.to_dict(), expected_revision=None):
        raise HTTPException(status_code=409, detail="a question set with this name already exists")
    return (await _set(tenant_id, qs.set_id)).to_dict()


class TenantZeroBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    engines: Optional[list[str]] = Field(default=None, min_length=1, max_length=10)


@router.post(f"{PREFIX}/question-sets/tenant-zero")
async def install_tenant_zero(request: Request, body: TenantZeroBody) -> dict[str, Any]:
    """Install Aether's own question set and facts (tenant zero: Aether measuring itself).

    Existing facts with the same ids are kept; the set is refused if it already exists.
    """
    require_permission(request, "admin")
    tenant_id = active_tenant_id(request)
    data = seed.question_set(tenant_id)
    if body.engines:
        data["engines"] = list(body.engines)
    try:
        qs = QuestionSet.from_dict(data)
        qs.validate()
        facts = [BrandFact.from_dict({**f, "updated_at": now_iso()}) for f in seed.FACTS]
    except (ContractError, ValueError) as exc:
        raise _bad(exc) from exc
    if not await QuestionSetRepository().save(tenant_id, qs.to_dict(), expected_revision=None):
        raise HTTPException(status_code=409, detail="the tenant-zero question set is already installed")
    repo = BrandFactRepository()
    have = {r.get("fact_id") for r in await repo.list(tenant_id, limit=ALL_ROWS)}
    added = [f for f in facts if f.fact_id not in have]
    for f in added:
        await repo.put(tenant_id, f.fact_id, f.to_dict())
    return {"question_set": (await _set(tenant_id, qs.set_id)).to_dict(), "facts_added": [f.fact_id for f in added]}


@router.put(f"{PREFIX}/question-sets/{{set_id}}")
async def replace_set(request: Request, set_id: str, body: QuestionSetBody) -> dict[str, Any]:
    require_permission(request, "write")
    tenant_id = active_tenant_id(request)
    if body.expected_revision is None:
        raise HTTPException(status_code=422, detail="expected_revision is required")
    qs = _build_set(tenant_id, body, set_id)
    if not await QuestionSetRepository().save(tenant_id, qs.to_dict(), expected_revision=body.expected_revision):
        raise HTTPException(status_code=409, detail="the question set changed; reload and retry")
    return (await _set(tenant_id, set_id)).to_dict()


async def _append(tenant_id: str, qs: QuestionSet, new: list) -> dict[str, Any]:
    seen = {q.text.lower() for q in qs.questions}
    added = []
    for q in new:  # the new batch can repeat itself, too
        if q.text.lower() not in seen:
            seen.add(q.text.lower())
            added.append(q)
    qs.questions = [*qs.questions, *added]
    try:
        qs.validate()
    except ContractError as exc:
        raise _bad(exc) from exc
    if not await QuestionSetRepository().save(tenant_id, qs.to_dict(), expected_revision=qs.revision):
        raise HTTPException(status_code=409, detail="the question set changed; reload and retry")
    return {"added": len(added), "set": (await _set(tenant_id, qs.set_id)).to_dict()}


class GenerateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    comparisons: bool = True
    variants: bool = True
    countries: list[str] = Field(default_factory=lambda: ["US"], max_length=30)


@router.post(f"{PREFIX}/question-sets/{{set_id}}/generate")
async def generate(request: Request, set_id: str, body: GenerateBody) -> dict[str, Any]:
    require_permission(request, "write")
    tenant_id = active_tenant_id(request)
    qs = await _set(tenant_id, set_id)
    own = qs.own()
    new = []
    try:
        if body.comparisons and own and qs.category:
            new += comparison_questions(own, qs.competitors(), qs.category, set_id=set_id,
                                        countries=tuple(c.upper() for c in body.countries))
        if body.variants and qs.glossary:
            for q in [*qs.questions, *new]:
                new += register_variants(q, qs.glossary, set_id=set_id)
    except ContractError as exc:
        raise _bad(exc) from exc
    return await _append(tenant_id, qs, new)


class MineBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sources: list[dict[str, Any]] = Field(min_length=1, max_length=500)


@router.post(f"{PREFIX}/question-sets/{{set_id}}/mine")
async def mine_questions(request: Request, set_id: str, body: MineBody) -> dict[str, Any]:
    require_permission(request, "write")
    tenant_id = active_tenant_id(request)
    qs = await _set(tenant_id, set_id)
    try:
        sources = [MinedSource(origin=str(s.get("origin") or "manual"), text=str(s.get("text") or "")[:50_000],
                               source_ref=str(s.get("source_ref") or ""), country=s.get("country"),
                               persona=s.get("persona"), consented=bool(s.get("consented")),
                               contains_personal_data=s.get("contains_personal_data", True) is not False)
                   for s in body.sources]
        questions, stats = mine(sources, own=qs.own(), set_id=set_id)
    except ContractError as exc:
        raise _bad(exc) from exc
    result = await _append(tenant_id, qs, questions)
    return {**result, "stats": stats}


# ------------------------------------------------------------------ facts

class FactsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    facts: list[dict[str, Any]] = Field(max_length=500)


@router.get(f"{PREFIX}/facts")
async def get_facts(request: Request) -> dict[str, Any]:
    require_permission(request, "analytics")
    return {"facts": [f.to_dict() for f in await _facts(active_tenant_id(request))]}


@router.put(f"{PREFIX}/facts")
async def put_facts(request: Request, body: FactsBody) -> dict[str, Any]:
    require_permission(request, "write")
    tenant_id = active_tenant_id(request)
    try:
        facts = [BrandFact.from_dict({**f, "updated_at": f.get("updated_at") or now_iso()}) for f in body.facts]
    except ContractError as exc:
        raise _bad(exc) from exc
    repo = BrandFactRepository()
    keep = {f.fact_id for f in facts}
    stale = [r["id"] for r in await repo.list(tenant_id, limit=ALL_ROWS) if r.get("fact_id") not in keep]
    if stale:
        await repo.delete_for_tenant_where(tenant_id, "id", stale)
    for f in facts:
        await repo.put(tenant_id, f.fact_id, f.to_dict())
    return {"facts": [f.to_dict() for f in facts], "removed": len(stale)}


# ------------------------------------------------------------------- runs

class RunBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    set_id: str = Field(min_length=1, max_length=128)
    engines: Optional[list[str]] = Field(default=None, max_length=10)
    countries: Optional[list[str]] = Field(default=None, max_length=30)
    repeats: Optional[int] = Field(default=None, ge=1, le=5)
    question_ids: Optional[list[str]] = Field(default=None, max_length=2000)


def _refused(exc: ProbeRefused) -> HTTPException:
    status = {"not_entitled": 403, "question_set_not_found": 404}.get(exc.code, 409 if "cap" in exc.code else 422)
    return HTTPException(status_code=status, detail={"code": exc.code, **exc.detail})


@router.post(f"{PREFIX}/runs/estimate")
async def estimate_run(request: Request, body: RunBody) -> dict[str, Any]:
    require_permission(request, "analytics")
    tenant_id = active_tenant_id(request)
    try:
        return await probe_service().start(tenant_id, body.set_id, engines=body.engines, countries=body.countries,
                                           repeats=body.repeats, question_ids=body.question_ids, dry_run=True)
    except ProbeRefused as exc:
        raise _refused(exc) from exc


@router.post(f"{PREFIX}/runs")
async def start_run(request: Request, body: RunBody) -> dict[str, Any]:
    require_permission(request, "write")
    if not settings.ai_visibility.probes_enabled:
        raise HTTPException(status_code=403, detail="probe runs are disabled (FEATURE_AI_VISIBILITY_PROBES)")
    tenant_id = active_tenant_id(request)
    service = probe_service()
    try:
        run = await service.start(tenant_id, body.set_id, engines=body.engines, countries=body.countries,
                                  repeats=body.repeats, question_ids=body.question_ids)
    except ProbeRefused as exc:
        raise _refused(exc) from exc
    task = asyncio.create_task(_execute(service, tenant_id, run["run_id"]))
    _background.add(task)
    task.add_done_callback(_background.discard)
    return run


async def _execute(service: ProbeService, tenant_id: str, run_id: str) -> None:
    import logging

    try:
        run = await service.execute(tenant_id, run_id)  # verifies fixes on completion
        logging.getLogger("aether.ai_visibility").info("AI visibility run %s finished: %s", run_id, run.get("state"))
    except Exception:  # recorded on the run; the request already returned
        logging.getLogger("aether.ai_visibility").exception("AI visibility run %s failed", run_id)
        current = await ProbeRunRepository().get(tenant_id, run_id)
        if current and current.get("state") in ("queued", "running"):
            await ProbeRunRepository().put(tenant_id, run_id, {**current, "state": "failed",
                                                               "error": "execution_failed"})


@router.get(f"{PREFIX}/runs")
async def list_runs(request: Request, set_id: Optional[str] = Query(default=None, max_length=128),
                    limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
    require_permission(request, "analytics")
    filters = {"set_id": set_id} if set_id else {}
    rows = await ProbeRunRepository().list(active_tenant_id(request), limit=limit, **filters)
    return {"runs": [{k: v for k, v in r.items() if k not in ("scores", "changes")} for r in rows]}


@router.get(f"{PREFIX}/runs/{{run_id}}")
async def get_run(request: Request, run_id: str) -> dict[str, Any]:
    require_permission(request, "analytics")
    run = await ProbeRunRepository().get(active_tenant_id(request), run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    return run


@router.get(f"{PREFIX}/runs/{{run_id}}/answers")
async def run_answers(request: Request, run_id: str, engine: Optional[str] = Query(default=None, max_length=40),
                      limit: int = Query(default=200, ge=1, le=2000)) -> dict[str, Any]:
    require_permission(request, "analytics")
    rows = await AnswerRepository().for_run(active_tenant_id(request), run_id)
    if engine:
        rows = [r for r in rows if r.get("engine") == engine]
    return {"answers": rows[:limit], "total": len(rows)}


# ------------------------------------------------------------ site checks

class SiteCheckBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    site: str = Field(min_length=4, max_length=300)
    key_paths: list[str] = Field(default_factory=lambda: ["/"], max_length=20)
    pricing_path: Optional[str] = Field(default="/pricing", max_length=200)


@router.post(f"{PREFIX}/site-checks")
async def run_site_check(request: Request, body: SiteCheckBody) -> dict[str, Any]:
    require_permission(request, "write")
    tenant_id = active_tenant_id(request)
    own = await _own(tenant_id)
    host = normalize_domain(body.site)
    if own is None or not any(host == normalize_domain(d) or host.endswith("." + normalize_domain(d))
                              for d in own.domains):
        raise HTTPException(status_code=422, detail="only a domain of the tracked own brand can be checked")
    try:
        report = await site_health.check_site(body.site, key_paths=body.key_paths, pricing_path=body.pricing_path,
                                              facts=await _facts(tenant_id))
    except ValueError as exc:
        raise _bad(exc) from exc
    saved = await SiteCheckRepository().put(tenant_id, "site_" + host, {"site": host, "report": report,
                                                                          "checked_at": now_iso()})
    await FixService().verify_site(tenant_id, host, report)
    return saved


@router.get(f"{PREFIX}/site-checks")
async def list_site_checks(request: Request) -> dict[str, Any]:
    require_permission(request, "analytics")
    rows = await SiteCheckRepository().list(active_tenant_id(request), limit=50)
    return {"site_checks": [r for r in rows if r.get("report") is not None][:20]}


class UrlsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    urls: list[str] = Field(min_length=1, max_length=30)


@router.post(f"{PREFIX}/third-party/check")
async def third_party(request: Request, body: UrlsBody) -> dict[str, Any]:
    require_permission(request, "write")
    tenant_id = active_tenant_id(request)
    own = await _own(tenant_id)
    if own is None:
        raise HTTPException(status_code=422, detail="create a question set with the own brand first")
    listings = await citations.third_party_freshness(body.urls, await _facts(tenant_id), own)
    # Keep the latest check per URL so stale listings become gaps the fix workflow can draft.
    repo = SiteCheckRepository()
    existing = await repo.get(tenant_id, LISTINGS_RECORD) or {}
    kept = dict(existing.get("listings") or {})
    checked_at = now_iso()
    for listing in listings:
        if not listing.get("unreadable"):
            kept[listing["url"]] = {**listing, "checked_at": checked_at}
    await repo.put(tenant_id, LISTINGS_RECORD, {"kind": LISTINGS_RECORD, "listings": kept, "checked_at": checked_at})
    await FixService().verify_third_party(tenant_id, listings)
    return {"listings": listings}


@router.post(f"{PREFIX}/claims/trace")
async def trace_claims(request: Request, run_id: str = Query(max_length=128)) -> dict[str, Any]:
    require_permission(request, "write")
    tenant_id = active_tenant_id(request)
    own = await _own(tenant_id)
    if own is None:
        raise HTTPException(status_code=422, detail="create a question set with the own brand first")
    answers = AnswerRepository()
    rows = await answers.for_run(tenant_id, run_id)
    traced = await citations.trace_wrong_claims(rows, await _facts(tenant_id), own)
    await _store_traces(tenant_id, run_id, rows, traced, answers)
    return {"traced": traced}


async def _store_traces(tenant_id: str, run_id: str, rows: list[dict[str, Any]], traced: dict[str, list[str]],
                        answers: AnswerRepository) -> None:
    """Write traced pages into each answer's wrong claims and the run's claim summary.

    An answer gains only pages it cited itself, so the run's ``wrong_facts``
    (which the overview and ``/gaps`` read) name the pages that carry the claim.
    """
    if not traced:
        return
    for r in rows:
        cited = {c.get("url") for c in r.get("citations") or []}
        claims = (r.get("analysis") or {}).get("claims") or []
        changed = False
        for c in claims:
            urls = set(traced.get(c.get("fact_id")) or ()) & cited
            if urls and c.get("verdict") in ("wrong", "outdated") and not urls <= set(c.get("traced_to") or ()):
                c["traced_to"] = sorted(set(c.get("traced_to") or ()) | urls)
                changed = True
        if changed:
            await answers.put(tenant_id, r.get("record_id") or r["id"], r)
    runs = ProbeRunRepository()
    run = await runs.get(tenant_id, run_id)
    if run and run.get("scores"):
        ok = [r for r in rows if r.get("status") == "answered"
              and (run.get("allow_fixtures") or r.get("surface") != "fixture")]
        await runs.put(tenant_id, run_id, {**run, "scores": {**run["scores"], "claims": claim_summary(ok)}})


# ---------------------------------------------------------------- sources

class ConnectBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    secret: dict[str, str]
    config: dict[str, Any] = Field(default_factory=dict)


@router.get(f"{PREFIX}/sources")
async def list_sources(request: Request) -> dict[str, Any]:
    require_permission(request, "analytics")
    return {"sources": await source_service().status(active_tenant_id(request))}


@router.post(f"{PREFIX}/sources/{{source}}/connect")
async def connect_source(request: Request, source: str, body: ConnectBody) -> dict[str, Any]:
    require_permission(request, "admin")
    try:
        row = await source_service().connect(active_tenant_id(request), source, body.secret, body.config)
    except EngineError as exc:
        raise HTTPException(status_code=422, detail=exc.code) from exc
    return {k: v for k, v in row.items() if k != "snapshot"}


@router.delete(f"{PREFIX}/sources/{{source}}")
async def disconnect_source(request: Request, source: str) -> dict[str, Any]:
    require_permission(request, "admin")
    try:
        return {"disconnected": await source_service().disconnect(active_tenant_id(request), source)}
    except EngineError as exc:
        raise HTTPException(status_code=422, detail=exc.code) from exc


@router.post(f"{PREFIX}/sources/{{source}}/pull")
async def pull_source(request: Request, source: str, body: dict[str, Any]) -> dict[str, Any]:
    require_permission(request, "write")
    tenant_id = active_tenant_id(request)
    allowed = {"days", "inspect_urls", "domains", "questions", "country"}
    params = {k: (tuple(v) if isinstance(v, list) else v) for k, v in body.items() if k in allowed}
    reservation = None
    if (SOURCES.get(source) or {}).get("owner") == "aether":
        # Aether pays for these calls: govern them like a probe run.
        if not settings.ai_visibility.probes_enabled:
            raise HTTPException(status_code=403, detail="probe runs are disabled (FEATURE_AI_VISIBILITY_PROBES)")
        calls = operator_calls(source, params)
        if calls:
            try:
                reservation = await probe_service().reserve_operator_pull(tenant_id, source, calls)
            except ProbeRefused as exc:
                raise _refused(exc) from exc
    try:
        row = await source_service().pull(tenant_id, source, **params)
    except EngineError as exc:
        raise HTTPException(status_code=422 if not exc.retryable else 503, detail=exc.code) from exc
    if reservation:
        await probe_service().settle_operator_pull(tenant_id, reservation)
    return {"source": source, "pulled_at": row.get("pulled_at"), "snapshot": row.get("snapshot")}


@router.get(f"{PREFIX}/referrals")
async def referrals(request: Request, days: int = Query(default=28, ge=1, le=365)) -> dict[str, Any]:
    require_permission(request, "analytics")
    return await ai_referrals(active_tenant_id(request), days=days, sources=source_service())


# ------------------------------------------------------------ gaps & fixes

@router.get(f"{PREFIX}/gaps")
async def gaps(request: Request, set_id: str = Query(max_length=128)) -> dict[str, Any]:
    require_permission(request, "analytics")
    tenant_id = active_tenant_id(request)
    qs = await _set(tenant_id, set_id)
    own = qs.own()
    run = await latest_run(tenant_id, set_id)
    rows = await AnswerRepository().for_run(tenant_id, run["run_id"]) if run else []
    sites = await SiteCheckRepository().list(tenant_id, limit=50)
    listicles = citations.listicle_targets(rows, own) if own else []
    # Same evidence as the Visibility 360 overview, so every gap it shows can be drafted.
    harness = await HarnessService().latest(tenant_id)
    found = find_gaps(rows, own=own, scores=(run or {}).get("scores"), site=latest_site_report(sites),
                      third_party=stored_listings(sites), harness_runs=harness, listicles=listicles,
                      include_fixtures=bool((run or {}).get("allow_fixtures"))) if own else []
    return {"run_id": (run or {}).get("run_id"), "gaps": found}


class DraftBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    set_id: str = Field(max_length=128)
    gap_id: str = Field(max_length=128)


@router.post(f"{PREFIX}/fixes")
async def draft_fix(request: Request, body: DraftBody) -> dict[str, Any]:
    require_permission(request, "write")
    tenant_id = active_tenant_id(request)
    found = (await gaps(request, set_id=body.set_id))
    gap = next((g for g in found["gaps"] if g["gap_id"] == body.gap_id), None)
    if gap is None:
        raise HTTPException(status_code=404, detail="gap not found in the latest evidence")
    qs = await _set(tenant_id, body.set_id)
    facts = {f.subject: f.value for f in await _facts(tenant_id)}
    return await FixService().draft(tenant_id, gap, own=qs.own(), facts=facts, run_id=found["run_id"],
                                    actor=_actor(request))


class TransitionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    to_state: str = Field(max_length=20)
    note: Optional[str] = Field(default=None, max_length=2000)
    body: Optional[str] = Field(default=None, max_length=50_000)


@router.post(f"{PREFIX}/fixes/{{fix_id}}/transition")
async def transition_fix(request: Request, fix_id: str, body: TransitionBody) -> dict[str, Any]:
    require_permission(request, "write")
    if body.to_state in ("verified", "regressed"):
        raise HTTPException(status_code=422, detail="verification is recorded by the next run")
    try:
        return await FixService().transition(active_tenant_id(request), fix_id, body.to_state,
                                             actor=_actor(request), note=body.note, body=body.body)
    except ContractError as exc:
        raise HTTPException(status_code=409 if "concurrently" in str(exc) or "cannot" in str(exc) else 404,
                            detail=str(exc)) from exc


@router.get(f"{PREFIX}/fixes")
async def list_fixes(request: Request, state: Optional[str] = Query(default=None, max_length=20)) -> dict[str, Any]:
    require_permission(request, "analytics")
    filters = {"state": state} if state else {}
    return {"fixes": await FixRepository().list(active_tenant_id(request), limit=ALL_ROWS, **filters)}


# ---------------------------------------------------------------- harness

class HarnessBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agent: str = Field(max_length=40)
    task: dict[str, Any]
    steps: Optional[list[dict[str, Any]]] = Field(default=None, max_length=20)
    release: Optional[str] = Field(default=None, max_length=64)


@router.post(f"{PREFIX}/harness/runs")
async def harness_run(request: Request, body: HarnessBody) -> dict[str, Any]:
    require_permission(request, "write")
    if not settings.ai_visibility.harness_enabled:
        raise HTTPException(status_code=403, detail="harness certification is disabled (FEATURE_AI_VISIBILITY_HARNESS)")
    tenant_id = active_tenant_id(request)
    try:
        task = HarnessTask.from_dict(body.task)
        if body.steps is not None:
            steps, source = record_transcript(body.steps), "agent_transcript"
        else:
            page = await site_health.public_fetch(task.docs_url, {"User-Agent": site_health.BROWSER_UA})
            docs = site_health.visible_text(page.text) if "<html" in page.text[:2000].lower() else page.text
            if body.agent == "deterministic":
                steps = await DeterministicAgent({task.docs_url: docs}).run(task)
            else:
                steps = await docs_probe(task, docs)
            source = "docs_probe"
        run = await HarnessService().save(tenant_id, body.agent, task, steps, source=source, release=body.release)
    except ContractError as exc:
        raise _bad(exc) from exc
    await FixService().verify_harness(tenant_id, run)
    return run


@router.get(f"{PREFIX}/harness/runs")
async def harness_runs(request: Request) -> dict[str, Any]:
    require_permission(request, "analytics")
    return {"runs": await HarnessService().latest(active_tenant_id(request))}


@router.post(f"{PREFIX}/schedule/run-due")
async def run_due(request: Request) -> dict[str, Any]:
    require_permission(request, "admin")
    if not settings.ai_visibility.probes_enabled:
        raise HTTPException(status_code=403, detail="probe runs are disabled (FEATURE_AI_VISIBILITY_PROBES)")
    tenant_id = active_tenant_id(request)
    service = probe_service()
    # Runs admitted earlier but never claimed (e.g. the API restarted) go first;
    # execution claims atomically, so a run already executing is left alone.
    resumed = await service.queued_run_ids(tenant_id)
    admitted = await service.admit_due(tenant_id)
    for run_id in [*resumed, *(item["run_id"] for item in admitted if "state" in item)]:
        task = asyncio.create_task(_execute(service, tenant_id, run_id))
        _background.add(task)
        task.add_done_callback(_background.discard)
    return {"due": admitted, "resumed": resumed}


__all__ = ["PREFIX", "router"]
