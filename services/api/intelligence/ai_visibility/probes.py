"""Probe runs: ask engines the tenant's questions, governed and metered (ADR-013).

A probe run is the one place AI visibility *sends* anything outward: a
question to an answer engine through Aether's operator credentials. It is a
measurement probe, not an action on the tenant's behalf, and so it is:

* entitled — the tenant must hold ``ai_visibility.enabled``;
* estimated first — every run is planned and priced before any call, and a
  ``dry_run`` stops there;
* capped — monthly answer and spend caps per tenant, checked before the run
  and again before each answer;
* metered — each live answer records ``ai_visibility_probe_answer`` (licensed
  SERP lookups ``ai_visibility_serp_lookup``), idempotent on the answer id;
* stored — every answer with its citations and analysis, then scored against
  the previous run of the same question set.

Fixture answers (``deterministic``) are allowed only when the caller asks for
them; they cost nothing, are never metered and never reach a live score.
"""
from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Iterable, Optional
from uuid import uuid4

from .contracts import ENGINES, ENTITLEMENT, LIVE_ENGINES, BrandFact, ContractError, Question, digest, normalize_domain
from .engines import EngineError, build, configured, cost_for
from .extraction import analyse
from .questions import CADENCES, QuestionSet
from .scoring import compare, score_run
from .store import (AnswerRepository, BrandFactRepository, BudgetCapExceeded, BudgetLedgerRepository,
                    ProbeRunRepository, QuestionSetRepository, now_iso)
from shared.common.all_rows import ALL_ROWS

MAX_ANSWERS_PER_RUN = 5000
SERP_ENGINES = frozenset({"google_ai_overview"})


def _env_int(name: str, default: int) -> int:
    try:
        return max(0, int(os.getenv(name, str(default))))
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return max(0.0, float(os.getenv(name, str(default))))
    except ValueError:
        return default


@dataclass(frozen=True)
class Caps:
    monthly_answers: int
    monthly_spend_usd: float
    per_run_answers: int

    @staticmethod
    def from_env() -> "Caps":
        return Caps(monthly_answers=_env_int("AI_VISIBILITY_MONTHLY_ANSWER_CAP", 5000),
                    monthly_spend_usd=_env_float("AI_VISIBILITY_MONTHLY_SPEND_CAP_USD", 250.0),
                    per_run_answers=min(MAX_ANSWERS_PER_RUN, _env_int("AI_VISIBILITY_RUN_ANSWER_CAP", 2000)))


class ProbeRefused(RuntimeError):
    """The run may not start. ``code`` is stable and safe to show."""

    def __init__(self, code: str, detail: Optional[dict[str, Any]] = None) -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail or {}


Cell = tuple[Question, str, str, int]  # question, engine, country, repeat


class PlanTooLarge(ValueError):
    """A plan would hold more cells than the limit; raised before any cell is built."""

    def __init__(self, answers: int, limit: int) -> None:
        super().__init__(f"the plan has {answers} answers; the limit is {limit}")
        self.answers, self.limit = answers, limit


def plan_size(qs: QuestionSet, *, engines: Optional[Iterable[str]] = None,
              countries: Optional[Iterable[str]] = None, repeats: Optional[int] = None,
              question_ids: Optional[Iterable[str]] = None) -> int:
    """How many cells ``plan_cells`` would build, counted without building them."""
    engines = tuple(dict.fromkeys(engines or qs.engines))
    repeats = int(repeats or qs.repeats)
    wanted = set(question_ids or ())
    override = len(dict.fromkeys(c.upper() for c in countries)) if countries else 0
    per_question = sum(override or len(dict.fromkeys(q.countries))
                       for q in qs.questions if not wanted or q.question_id in wanted)
    return per_question * len(engines) * max(repeats, 0)


def plan_cells(qs: QuestionSet, *, engines: Optional[Iterable[str]] = None,
               countries: Optional[Iterable[str]] = None, repeats: Optional[int] = None,
               question_ids: Optional[Iterable[str]] = None, limit: int = MAX_ANSWERS_PER_RUN) -> list[Cell]:
    # Each engine and country is one dimension; a duplicate would plan the same
    # cell twice, pay twice and store one answer. Repeated samples use ``repeats``.
    # The size is checked first, so an oversized plan is refused before it is built.
    engines = tuple(dict.fromkeys(engines or qs.engines))
    countries = tuple(countries) if countries else None
    size = plan_size(qs, engines=engines, countries=countries, repeats=repeats, question_ids=question_ids)
    if size > limit:
        raise PlanTooLarge(size, limit)
    repeats = int(repeats or qs.repeats)
    wanted = set(question_ids or ())
    override = tuple(dict.fromkeys(c.upper() for c in countries)) if countries else None
    cells: list[Cell] = []
    for q in qs.questions:
        if wanted and q.question_id not in wanted:
            continue
        for engine in engines:
            for country in override or tuple(dict.fromkeys(q.countries)):
                for r in range(repeats):
                    cells.append((q, engine, country, r))
    return cells


def estimate(cells: list[Cell]) -> dict[str, Any]:
    per_engine: dict[str, dict[str, Any]] = {}
    for _q, engine, _c, _r in cells:
        e = per_engine.setdefault(engine, {"answers": 0, "cost_usd": 0.0, "configured": configured(engine)})
        e["answers"] += 1
        e["cost_usd"] = round(e["cost_usd"] + cost_for(engine), 4)
    return {"answers": len(cells), "cost_usd": round(sum(e["cost_usd"] for e in per_engine.values()), 4),
            "per_engine": per_engine,
            "unconfigured_engines": sorted(e for e, v in per_engine.items() if not v["configured"])}


async def is_entitled(tenant_id: str) -> bool:
    from billing.billing.revops import TenantEntitlementRepository

    rows = await TenantEntitlementRepository().list_for_tenant(tenant_id)
    return any(str(r.get("feature_key")) == ENTITLEMENT and r.get("enabled") is True for r in rows)


async def record_usage(tenant_id: str, event_type: str, source_id: str, metadata: dict[str, Any], *,
                       source_type: str = "ai_visibility_probe") -> None:
    from billing.billing.revops import MeteringService, UsageMeteringEvent

    await MeteringService().record_event(UsageMeteringEvent(
        tenant_id=tenant_id, event_type=event_type, quantity=1, source_type=source_type,
        source_id=source_id, metadata=metadata))


# Aether-funded licensed sources a tenant can pull. Each call is charged to the
# tenant's monthly budget (one call counts as one answer) and metered.
OPERATOR_SOURCE_EVENT = "ai_visibility_source_lookup"
DEFAULT_SOURCE_COST_USD = {"serpapi": 0.015, "dataforseo": 0.02}
OPERATOR_PULL_LIMIT = 50  # the clients never make more calls than this per pull


def source_cost_for(source: str) -> float:
    raw = os.getenv(f"AI_VISIBILITY_COST_{source.upper()}_USD", "")
    try:
        return float(raw) if raw else DEFAULT_SOURCE_COST_USD[source]
    except ValueError:
        return DEFAULT_SOURCE_COST_USD[source]


def operator_calls(source: str, params: dict[str, Any]) -> int:
    """How many paid calls a pull of an Aether-funded source makes."""
    key = {"serpapi": "questions", "dataforseo": "domains"}[source]
    return min(len(tuple(params.get(key) or ())), OPERATOR_PULL_LIMIT)


EntitlementCheck = Callable[[str], Awaitable[bool]]
UsageRecorder = Callable[[str, str, str, dict[str, Any]], Awaitable[None]]
FixVerifier = Callable[[str, list[dict[str, Any]]], Awaitable[Any]]


async def verify_fixes(tenant_id: str, rows: list[dict[str, Any]]) -> Any:
    from .fixes import FixService

    return await FixService().verify(tenant_id, rows)


def _month(ts: Optional[str] = None) -> str:
    return (ts or now_iso())[:7]


class ProbeService:
    def __init__(self, *, engine_factory: Callable[[str], Any] = build,
                 entitled: EntitlementCheck = is_entitled, meter: UsageRecorder = record_usage,
                 caps: Optional[Caps] = None, concurrency: int = 4,
                 sets: Optional[QuestionSetRepository] = None, facts: Optional[BrandFactRepository] = None,
                 runs: Optional[ProbeRunRepository] = None, answers: Optional[AnswerRepository] = None,
                 ledger: Optional[BudgetLedgerRepository] = None,
                 verifier: FixVerifier = verify_fixes) -> None:
        self.engine_factory = engine_factory
        self.entitled = entitled
        self.meter = meter
        self.caps = caps or Caps.from_env()
        self.concurrency = max(1, min(16, concurrency))
        self.sets = sets or QuestionSetRepository()
        self.facts = facts or BrandFactRepository()
        self.runs = runs or ProbeRunRepository()
        self.answers = answers or AnswerRepository()
        self.ledger = ledger or BudgetLedgerRepository()
        self.verifier = verifier

    async def load_set(self, tenant_id: str, set_id: str) -> QuestionSet:
        row = await self.sets.get(tenant_id, set_id)
        if row is None:
            raise ProbeRefused("question_set_not_found")
        return QuestionSet.from_dict(row)

    async def _facts(self, tenant_id: str) -> list[BrandFact]:
        return [BrandFact.from_dict(r) for r in await self.facts.list(tenant_id, limit=ALL_ROWS)]

    async def budget(self, tenant_id: str) -> dict[str, Any]:
        # Reserved by queued or running runs plus used by finished ones.
        used_answers, used_spend = await self.ledger.usage(tenant_id, _month())
        return {"month": _month(), "answers_used": used_answers, "spend_used_usd": used_spend,
                "answer_cap": self.caps.monthly_answers, "spend_cap_usd": self.caps.monthly_spend_usd,
                "answers_left": max(0, self.caps.monthly_answers - used_answers),
                "spend_left_usd": round(max(0.0, self.caps.monthly_spend_usd - used_spend), 4)}

    async def start(self, tenant_id: str, set_id: str, *, engines: Optional[list[str]] = None,
                    countries: Optional[list[str]] = None, repeats: Optional[int] = None,
                    question_ids: Optional[list[str]] = None, dry_run: bool = False,
                    allow_fixtures: bool = False, trigger: str = "manual",
                    run_id: Optional[str] = None) -> dict[str, Any]:
        """Plan, price and (unless ``dry_run``) admit a run. Raises ``ProbeRefused``.

        A ``run_id`` given by the caller (scheduled runs) is admitted only if no
        run holds it yet, so concurrent schedulers admit a period's run once.
        """
        qs = await self.load_set(tenant_id, set_id)
        chosen = list(dict.fromkeys(engines or qs.engines))
        unknown = [e for e in chosen if e not in ENGINES]
        if unknown:
            raise ProbeRefused("unknown_engine", {"engines": unknown})
        if not allow_fixtures and any(e not in LIVE_ENGINES for e in chosen):
            raise ProbeRefused("fixture_engine_not_allowed")
        try:
            cells = plan_cells(qs, engines=chosen, countries=countries, repeats=repeats, question_ids=question_ids,
                               limit=self.caps.per_run_answers)
        except PlanTooLarge as exc:
            raise ProbeRefused("run_answer_cap_exceeded", {"answers": exc.answers, "cap": exc.limit}) from exc
        except (ContractError, ValueError) as exc:
            raise ProbeRefused("invalid_plan", {"error": str(exc)}) from exc
        if not cells:
            raise ProbeRefused("empty_plan")
        est = estimate(cells)
        budget = await self.budget(tenant_id)
        run_id = run_id or "pr_" + uuid4().hex
        doc: dict[str, Any] = {
            "id": run_id, "run_id": run_id, "set_id": set_id, "set_revision": qs.revision, "trigger": trigger,
            "engines": chosen, "countries": sorted({c for _q, _e, c, _r in cells}),
            # Only an explicit override re-plans every question into these countries.
            "countries_override": sorted({c.upper() for c in countries}) if countries else [],
            "repeats": int(repeats or qs.repeats), "question_ids": sorted(set(question_ids or ())),
            "estimate": est, "budget_at_start": budget, "answers_used": 0, "spend_usd": 0.0,
            "allow_fixtures": allow_fixtures, "requested_at": now_iso(),
        }
        if dry_run:
            return {**doc, "state": "estimated", "dry_run": True}
        refusal = None
        if not await self.entitled(tenant_id):
            refusal = "not_entitled"
        elif est["unconfigured_engines"]:
            refusal = "engine_not_configured"
        elif est["answers"] > self.caps.per_run_answers:
            refusal = "run_answer_cap_exceeded"
        elif est["answers"] > budget["answers_left"]:
            refusal = "monthly_answer_cap_exceeded"
        elif est["cost_usd"] > budget["spend_left_usd"]:
            refusal = "monthly_spend_cap_exceeded"
        reservation = None
        if refusal is None:
            # Reserve the whole estimate atomically in the tenant's monthly
            # ledger, so runs admitted together cannot both spend what is left.
            month = _month()
            try:
                await self.ledger.adjust(tenant_id, month, est["answers"], est["cost_usd"],
                                         answer_cap=self.caps.monthly_answers,
                                         spend_cap_usd=self.caps.monthly_spend_usd)
                reservation = {"month": month, "answers": est["answers"], "spend_usd": est["cost_usd"]}
            except BudgetCapExceeded as exc:
                refusal = exc.code
        row = ({**doc, "state": "refused", "refusal": refusal} if refusal
               else {**doc, "state": "queued", "reservation": reservation})
        if trigger == "schedule":
            if not await self.runs.insert_if_absent(run_id, {**row, "tenant_id": tenant_id}, tenant_id):
                # The period already has a row. A refused one (no entitlement,
                # engine not configured, cap reached) is retried once the cause
                # is fixed: swap it for this admission atomically, so only one
                # scheduler wins. An admitted run is never admitted twice.
                existing = await self.runs.get(tenant_id, run_id) or {}
                retried = (refusal is None and existing.get("state") == "refused"
                           and await self.runs.replace_if_matches(
                               run_id, {**row, "tenant_id": tenant_id, "retried_refusal": existing.get("refusal")},
                               tenant_id, {"state": "refused"}))
                if not retried:
                    await self._release(tenant_id, reservation)
                    if refusal and existing.get("state") == "refused":
                        raise ProbeRefused(refusal, {"run_id": run_id, "estimate": est, "budget": budget})
                    raise ProbeRefused("already_admitted", {"run_id": run_id})
            stored = await self.runs.get(tenant_id, run_id) or row
        else:
            stored = await self.runs.put(tenant_id, run_id, row)
        if refusal:
            raise ProbeRefused(refusal, {"run_id": run_id, "estimate": est, "budget": budget})
        return stored

    async def reserve_operator_pull(self, tenant_id: str, source: str, calls: int) -> dict[str, Any]:
        """Admit a pull of an Aether-funded source like a run: entitled, capped and
        reserved in the monthly ledger before any paid call. Raises ``ProbeRefused``."""
        if not await self.entitled(tenant_id):
            raise ProbeRefused("not_entitled")
        if calls > self.caps.per_run_answers:
            raise ProbeRefused("run_answer_cap_exceeded")
        cost = round(calls * source_cost_for(source), 4)
        month = _month()
        try:
            await self.ledger.adjust(tenant_id, month, calls, cost, answer_cap=self.caps.monthly_answers,
                                     spend_cap_usd=self.caps.monthly_spend_usd)
        except BudgetCapExceeded as exc:
            raise ProbeRefused(exc.code, {"source": source, "calls": calls, "cost_usd": cost}) from exc
        return {"month": month, "answers": calls, "spend_usd": cost, "source": source, "pull_id": "sp_" + uuid4().hex}

    async def settle_operator_pull(self, tenant_id: str, reservation: dict[str, Any]) -> None:
        """Meter each call of a finished pull. A failed pull keeps its reservation."""
        per_call = round(float(reservation["spend_usd"]) / max(1, int(reservation["answers"])), 6)
        for i in range(int(reservation["answers"])):
            await self.meter(tenant_id, OPERATOR_SOURCE_EVENT, f"{reservation['pull_id']}:{i}",
                             {"source": reservation["source"], "pull_id": reservation["pull_id"],
                              "cost_usd": per_call})

    async def _release(self, tenant_id: str, reservation: Optional[dict[str, Any]],
                       used_answers: int = 0, used_spend: float = 0.0) -> None:
        """Return the unused part of a run's reservation to its month."""
        if not reservation:
            return
        answers = int(reservation.get("answers") or 0) - int(used_answers)
        spend = round(float(reservation.get("spend_usd") or 0.0) - float(used_spend), 6)
        if answers or spend:
            await self.ledger.adjust(tenant_id, str(reservation["month"]), -answers, -spend)

    async def _previous_run(self, tenant_id: str, set_id: str, run_id: str) -> Optional[dict[str, Any]]:
        rows = await self.runs.list(tenant_id, set_id=set_id, limit=200)
        done = [r for r in rows if r.get("run_id") != run_id and r.get("state") in ("completed", "partial")]
        return max(done, key=lambda r: str(r.get("finished_at") or ""), default=None)

    async def execute(self, tenant_id: str, run_id: str) -> dict[str, Any]:
        run = await self.runs.get(tenant_id, run_id)
        if run is None:
            raise ProbeRefused("run_not_found")
        if run.get("state") != "queued":
            return run
        qs = await self.load_set(tenant_id, run["set_id"])
        if run.get("set_revision") is not None and qs.revision != run["set_revision"]:
            # The set changed after admission: the estimate, caps and recorded
            # revision no longer describe what would run. Refuse instead of
            # silently running a different plan, and return the reservation.
            refused = {**run, "state": "refused", "refusal": "question_set_changed", "finished_at": now_iso(),
                       "tenant_id": tenant_id}
            if await self.runs.replace_if_matches(run_id, refused, tenant_id, {"state": "queued"}):
                await self._release(tenant_id, run.get("reservation"))
                return refused
            return await self.runs.get(tenant_id, run_id) or run
        facts = await self._facts(tenant_id)
        cells = plan_cells(qs, engines=run["engines"], countries=run.get("countries_override") or None,
                           repeats=run.get("repeats"), question_ids=run.get("question_ids") or None)
        claimed = {**run, "state": "running", "started_at": now_iso(), "tenant_id": tenant_id}
        # Claim atomically: two workers picking the same queued run cannot both spend.
        if not await self.runs.replace_if_matches(run_id, claimed, tenant_id, {"state": "queued"}):
            return await self.runs.get(tenant_id, run_id) or run
        run = claimed
        engines = {e: self.engine_factory(e) for e in run["engines"]}
        own = qs.own()
        brands = qs.brands
        sem = asyncio.Semaphore(self.concurrency)
        lock = asyncio.Lock()
        tally = {"answered": 0, "errors": 0, "spend": 0.0, "stopped": None}
        # A run spends only what it reserved at admission; a run admitted
        # before reservations existed falls back to its start snapshot.
        reserved = run.get("reservation")
        budget = ({"answers_left": int(reserved["answers"]), "spend_left_usd": float(reserved["spend_usd"])}
                  if reserved else run.get("budget_at_start") or await self.budget(tenant_id))

        async def one(cell: Cell) -> None:
            q, engine, country, rep = cell
            answer_id = self.answers.answer_id(run_id, q.question_id, engine, country, rep)
            live = engine in LIVE_ENGINES
            cost = cost_for(engine) if live else 0.0
            async with lock:
                if tally["stopped"]:
                    return
                if live and (tally["answered"] + 1 > budget["answers_left"]
                             or tally["spend"] + cost > budget["spend_left_usd"] + 1e-9):
                    tally["stopped"] = "monthly_cap_reached"
                    return
                # Reserve before the call so concurrent cells cannot overshoot the cap.
                # Fixture answers cost nothing and never count against the budget.
                if live:
                    tally["answered"] += 1
                    tally["spend"] += cost
            row: dict[str, Any] = {"id": answer_id, "run_id": run_id, "set_id": qs.set_id, "engine": engine,
                                   "surface": ENGINES[engine]["surface"], "country": country, "repeat": rep,
                                   "question": q.to_dict(), "asked_at": now_iso()}
            async with sem:
                try:
                    ans = await engines[engine].answer(q.text, country=country, language=q.language)
                    # Read right after the call returns: no other task runs in between.
                    paa = list(getattr(engines[engine], "last_people_also_ask", []) or [])
                except Exception as exc:  # noqa: BLE001 — one cell's failure must not end the run
                    # Engine adapters raise EngineError; a timeout or dropped
                    # connection raises the transport's own error. Either way
                    # this cell failed and the rest of the run carries on.
                    code, retryable = ((exc.code, exc.retryable) if isinstance(exc, EngineError)
                                       else ("engine_transport_error", True))
                    async with lock:
                        tally["errors"] += 1
                        if live:
                            tally["answered"] -= 1
                            tally["spend"] -= cost
                    await self.answers.put(tenant_id, answer_id, {**row, "status": "error", "error": code,
                                                                   "retryable": retryable})
                    await self._unless_erased(tenant_id, qs.set_id, q, answer_id)
                    return
            analysis = analyse(ans, brands, facts)
            await self.answers.put(tenant_id, answer_id, {
                **row, "status": "answered", "model": ans.model, "text": ans.text,
                "citations": [c.to_dict() for c in ans.citations], "analysis": analysis.to_dict(),
                "latency_ms": round(ans.latency_ms, 1), "cost_usd": cost, "people_also_ask": paa})
            await self._unless_erased(tenant_id, qs.set_id, q, answer_id)
            if live:
                event = "ai_visibility_serp_lookup" if engine in SERP_ENGINES else "ai_visibility_probe_answer"
                await self.meter(tenant_id, event, answer_id,
                                 {"run_id": run_id, "engine": engine, "country": country, "cost_usd": cost})

        await asyncio.gather(*(one(c) for c in cells))
        rows = await self.answers.for_run(tenant_id, run_id)
        own_domains = {normalize_domain(d) for d in (own.domains if own else ())}
        competitor_domains = {normalize_domain(d) for b in qs.competitors() for d in b.domains}
        fixtures = bool(run.get("allow_fixtures"))
        scores = score_run(rows, own_domains=own_domains, competitor_domains=competitor_domains,
                           include_fixtures=fixtures)
        previous = await self._previous_run(tenant_id, qs.set_id, run_id)
        changes = None
        if previous is not None:
            changes = compare(await self.answers.for_run(tenant_id, previous["run_id"]), rows,
                              include_fixtures=fixtures)
        answered = sum(1 for r in rows if r.get("status") == "answered")
        await self._release(tenant_id, reserved, tally["answered"], tally["spend"])
        state = ("failed" if answered == 0 else
                 "partial" if tally["errors"] or tally["stopped"] or answered < len(cells) else "completed")
        finished = await self.runs.put(tenant_id, run_id, {
            **run, "state": state, "finished_at": now_iso(),
            "answers_used": tally["answered"], "spend_usd": round(tally["spend"], 4),
            "errors": tally["errors"], "stopped": tally["stopped"], "planned": len(cells),
            "scores": scores, "changes": changes, "previous_run_id": previous["run_id"] if previous else None})
        # Every finished run, scheduled or requested, re-checks shipped and
        # verified fixes against its answers.
        if answered:
            await self.verifier(tenant_id, rows)
        # A mined question erased while this run was in flight: its answers,
        # this run's summary and any fix drafted from it are scrubbed again,
        # since they were written after the erasure's own pass.
        erased = await self._erased_refs(tenant_id, qs)
        if erased:
            from .store import erase_source_refs

            await erase_source_refs(tenant_id, sorted(erased))
            finished = await self.runs.get(tenant_id, run_id) or finished
        return finished

    async def _erased_refs(self, tenant_id: str, qs: QuestionSet) -> set[str]:
        """Source refs of this set's mined questions that are no longer in the stored set."""
        mined = {q.source_ref for q in qs.questions if getattr(q, "source_ref", None)}
        if not mined:
            return set()
        current = await self.sets.get(tenant_id, qs.set_id)
        if current is None:
            return set()  # the set itself is gone; nothing to reconcile against
        kept = {q.get("source_ref") for q in current.get("questions") or []}
        return mined - kept

    async def _unless_erased(self, tenant_id: str, set_id: str, q: Question, answer_id: str) -> None:
        """Check after write: drop an answer whose mined question was erased meanwhile.

        Erasure removes the question from its set, then deletes its answers. A
        probe writes the answer, then re-reads the set. Whatever the
        interleaving, one of the two sees the other and the answer is removed.
        """
        ref = getattr(q, "source_ref", None)
        if not ref:
            return
        current = await self.sets.get(tenant_id, set_id) or {}
        if not any(x.get("source_ref") == ref and x.get("question_id") == q.question_id
                   for x in current.get("questions") or []):
            await self.answers.delete_for_tenant_where(tenant_id, "id", [answer_id])

    async def due_sets(self, tenant_id: str, now: Optional[datetime] = None) -> list[str]:
        return [set_id for set_id, _days in await self._due(tenant_id, now)]

    async def _due(self, tenant_id: str, now: Optional[datetime] = None) -> list[tuple[str, int]]:
        now = now or datetime.now(timezone.utc)
        due = []
        for row in await self.sets.list(tenant_id, limit=ALL_ROWS):
            days = CADENCES.get(str(row.get("cadence") or "manual"), 0)
            if not days:
                continue
            runs = await self.runs.list(tenant_id, set_id=row["set_id"], limit=200)
            last = max((str(r.get("requested_at") or r.get("created_at") or "") for r in runs if r.get("state") != "refused"), default="")
            if not last or datetime.fromisoformat(last) <= now - timedelta(days=days):
                due.append((row["set_id"], days))
        return due

    async def admit_due(self, tenant_id: str, now: Optional[datetime] = None) -> list[dict[str, Any]]:
        """Admit one scheduled run per due set and cadence period, without executing it.

        The run id is derived from the set and the period, and admission is an
        atomic insert, so several schedulers (one per API replica) admit it once.
        """
        now = now or datetime.now(timezone.utc)
        out: list[dict[str, Any]] = []
        for set_id, days in await self._due(tenant_id, now):
            period = int(now.timestamp() // (days * 86400))
            run_id = "pr_sched_" + digest(tenant_id, set_id, days, period)
            try:
                run = await self.start(tenant_id, set_id, trigger="schedule", run_id=run_id)
            except ProbeRefused as exc:
                if exc.code != "already_admitted":
                    out.append({"set_id": set_id, "run_id": run_id, "refused": exc.code})
                continue
            out.append({"set_id": set_id, "run_id": run["run_id"], "state": run["state"]})
        return out

    async def queued_run_ids(self, tenant_id: str) -> list[str]:
        """Admitted runs no worker has claimed yet (oldest first)."""
        rows = await self.runs.list(tenant_id, state="queued", limit=200)
        rows.sort(key=lambda r: str(r.get("requested_at") or r.get("created_at") or ""))
        return [str(r.get("run_id")) for r in rows if r.get("run_id")]

    async def run_due(self, tenant_id: str, now: Optional[datetime] = None) -> list[dict[str, Any]]:
        """Execute runs left queued (e.g. by a restart), then admit and execute every due set.

        ``execute`` claims a queued run atomically, so draining a run another
        worker is already executing is a no-op.
        """
        out = [await self.execute(tenant_id, run_id) for run_id in await self.queued_run_ids(tenant_id)]
        for item in await self.admit_due(tenant_id, now):
            out.append(await self.execute(tenant_id, item["run_id"]) if "state" in item else item)
        return out

__all__ = ["OPERATOR_SOURCE_EVENT", "Caps", "MAX_ANSWERS_PER_RUN", "PlanTooLarge", "operator_calls", "source_cost_for", "ProbeRefused", "ProbeService", "estimate", "is_entitled",
           "plan_cells", "plan_size", "record_usage"]
