"""Agent economics service: store what a tenant's systems report, then answer questions about it (EC-02 to EC-11).

Every read follows one path: load the tenant's rows, keep the revisions known
at the asked moment, build one cut, and hand it to a pure module. A read can
instead name a ``sample``; it then runs the same code over a synthetic scenario
and touches no tenant data.

Reads write nothing and are free. Keeping a result needs the work evidence
entitlement and is metered once per result. Nothing here pays, signs, blocks or
revokes (ADR-012).
"""
from __future__ import annotations

import asyncio
import csv
import hashlib
import hmac
import io
import os
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Iterable, Mapping, Optional

from ..contracts import ContractError, canonical_json, instant_key, iso, parse_time, sha256_digest
from ..service import Refused, _csv_safe, is_entitled
from ..store import AttemptRepository, CaseRepository, DisclosureRepository, now_iso
from . import (
    accounts, bills, cash, engine, explain, gaps, gates, knowledge, lenses, orders, signals, stress, study, synthetic,
    transport,
)
from .contracts import CONTRACT_VERSION, KINDS, parse_record
from .store import (
    EconomicConflict, EconomicRecordRepository, EconomicSnapshotRepository, as_records, empty_snapshots,
    keep_snapshot, public_row, read_rows, standing,
)

USAGE_EVENT = "agent_economics_snapshot"
LENSES = ("operator", "seller", "buyer")
MAX_BATCH = 500
QUIET = timedelta(days=35)  # a source that bills monthly is not quiet between two bills


async def record_usage(tenant_id: str, snapshot_id: str) -> None:
    from billing.billing.revops import MeteringService, UsageMeteringEvent

    await MeteringService().record_event(UsageMeteringEvent(
        tenant_id=tenant_id, event_type=USAGE_EVENT, quantity=1, source_type=USAGE_EVENT, source_id=snapshot_id))


@dataclass(frozen=True)
class Window:
    """Which periods to read, in which unit, and as known at which moment."""

    start: Optional[str] = None
    periods: int = 3
    days: Optional[int] = None
    unit: str = "USD"
    decimals: int = 2
    known_at: Optional[str] = None
    sample: Optional[str] = None


@dataclass(frozen=True)
class Reading:
    cut: engine.Cut
    rows: list[dict[str, Any]]  # every revision, for the time machine
    used: list[dict[str, Any]]  # the revisions this cut was built from
    options: dict[str, Any]
    now: datetime

    def framed(self, result: Any, key: str = "result") -> dict[str, Any]:
        """The answer with what a reader needs to interpret and repeat it."""
        return {"window": {**self.options, "end": iso(self.cut.end)}, "as_of": iso(self.now),
                "basis": "synthetic" if any(r["body"].get("basis") == "synthetic" for r in self.used) else "observed",
                "inputs_digest": self.cut.inputs_digest, key: result}


def _window_options(records: Iterable[Any], w: Window, now: datetime) -> dict[str, Any]:
    """Without a start, read the periods the operator last confirmed; else the days up to the last line."""
    records = list(records)
    stated = [(parse_time(r.period_end, "end"), parse_time(r.period_start, "start"))
              for r in records if r.kind == "coverage"]
    days = w.days
    if stated:
        end, began = max(stated)
        days = days or min(366, max(1, (end - began).days))
    else:
        last = max((parse_time(r.at, "at") for r in records if r.kind == "line"), default=now)
        end = last.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    days = days or 30
    start = parse_time(w.start, "start") if w.start else end - timedelta(days=days * w.periods)
    return {"start": iso(start), "periods": w.periods, "days": days, "unit": w.unit, "decimals": w.decimals}


def _check_rights(rows: Iterable[Mapping[str, Any]], now: datetime) -> None:
    """A tenant that recorded a right to reconcile and then ended it gets no reading."""
    rights = [r["body"] for r in rows if r["kind"] == "rights" and r["body"]["purpose"] == "reconciliation"]
    if rights and not any(_live(r, now) for r in rights):
        raise Refused("rights_ended")


def _live(right: Mapping[str, Any], at: datetime) -> bool:
    ends = [parse_time(right[f], f) for f in ("valid_to", "withdrawn_at") if right.get(f)]
    return parse_time(right["valid_from"], "from") <= at and all(at < end for end in ends)


class AgentEconomicsService:
    def __init__(self, *, entitled: Callable[[str], Awaitable[bool]] = is_entitled,
                 meter: Callable[[str, str], Awaitable[None]] = record_usage,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self.entitled, self.meter, self.clock = entitled, meter, clock
        self.records, self.snapshots = EconomicRecordRepository(), EconomicSnapshotRepository()

    # ------------------------------------------------------------ writes

    async def store(self, tenant_id: str, raw: list[Mapping[str, Any]],
                    correction_reason: Optional[str] = None) -> dict[str, Any]:
        """Check the whole batch, then store it. One unreadable record stores nothing."""
        parsed, errors = [], []
        for index, value in enumerate(raw):
            try:
                parsed.append(parse_record(value))
            except ContractError as exc:
                errors.append({"index": index, "error": str(exc)})
        if errors:
            raise Refused("unreadable_records", {"errors": errors[:50], "stored": 0})
        results = []
        for record in parsed:
            try:
                outcome, revision = await self.records.append(tenant_id, record, correction_reason=correction_reason)
            except EconomicConflict as exc:
                outcome, revision = exc.code, None
            results.append({"kind": record.kind, "record_id": record.record_id, "outcome": outcome,
                            "revision": revision})
        return {"contract_version": CONTRACT_VERSION, "outcomes": dict(Counter(r["outcome"] for r in results)),
                "results": results}

    async def withdraw(self, tenant_id: str, kind: str, record_id: str, reason: str) -> dict[str, Any]:
        if kind not in KINDS:
            raise Refused("unknown_kind", {"kinds": list(KINDS)})
        revision = await self.records.withdraw(tenant_id, kind, record_id, reason)
        if revision is None:
            raise Refused("record_not_found")
        emptied = await empty_snapshots(tenant_id, [f"{kind}|{record_id}"], "withdrawn")
        return {"kind": kind, "record_id": record_id, "revision": revision, "state": "withdrawn",
                "snapshots_emptied": emptied}

    async def list_records(self, tenant_id: str, *, kind: Optional[str] = None, record_id: Optional[str] = None,
                           limit: int = 200) -> dict[str, Any]:
        """The standing revision of each record, or every revision of one record."""
        if kind and record_id:
            rows = await self.records.revisions(tenant_id, kind, record_id)
        else:
            rows = [r for r in standing(await read_rows(tenant_id)) if kind in (None, r["kind"])]
        rows.sort(key=lambda r: (instant_key(r["recorded_at"]), r["key"], r["revision"]), reverse=True)
        return {"total": len(rows), "records": [public_row(r) for r in rows[:limit]]}

    # ------------------------------------------------------------ reads

    async def reading(self, tenant_id: str, w: Window) -> Reading:
        if w.sample is not None:
            if w.sample not in synthetic.CASES:
                raise Refused("unknown_sample", {"samples": list(synthetic.CASES)})
            rows, now = synthetic.stored(w.sample), parse_time(synthetic.NOW, "now")
        else:
            rows, now = await read_rows(tenant_id), self.clock()
        known = parse_time(w.known_at, "known_at") if w.known_at else None
        used = standing(rows, known)
        _check_rights(used, now)

        def build() -> Reading:
            records = as_records(used)
            options = _window_options(records, w, now)
            return Reading(engine.build_cut(records, tenant=tenant_id, **options), rows, used, options, known or now)

        return await _work(build)

    async def overview(self, tenant_id: str, w: Window) -> dict[str, Any]:
        r = await self.reading(tenant_id, w)
        return r.framed(await _work(engine.project, r.cut), "projection")

    async def lens(self, tenant_id: str, w: Window, lens: str, scope: str) -> dict[str, Any]:
        r = await self.reading(tenant_id, w)
        read = {"operator": lambda: lenses.operator(r.cut, scope, now=r.now),
                "seller": lambda: lenses.seller(r.cut, scope, now=r.now),
                "buyer": lambda: lenses.buyer(r.cut, scope, now=r.now)}[lens]
        return r.framed(await _work(read))

    async def explain(self, tenant_id: str, w: Window, operation: str) -> dict[str, Any]:
        r = await self.reading(tenant_id, w)
        out = await _work(lambda: explain.explain(r.cut, operation, records=as_records(r.used)))
        return r.framed({**out, "who_acted": await _work(accounts.who_acted, r.cut, operation)})

    async def next_evidence(self, tenant_id: str, w: Window, scope: str, limit: int) -> dict[str, Any]:
        r = await self.reading(tenant_id, w)
        return r.framed(await _work(lambda: gaps.next_evidence(r.cut, scope, limit=limit)), "asks")

    async def stress(self, tenant_id: str, w: Window, scope: str, shocks: list[dict[str, Any]]) -> dict[str, Any]:
        r = await self.reading(tenant_id, w)
        return r.framed(await _work(stress.stress, r.cut, scope, shocks))

    async def compare(self, tenant_id: str, w: Window, scope: str, then: str) -> dict[str, Any]:
        r = await self.reading(tenant_id, w)
        return r.framed(await _work(lambda: knowledge.compare(
            r.rows, tenant=tenant_id, scope=scope, then=parse_time(then, "then"),
            now=parse_time(w.known_at, "known_at") if w.known_at else None, **r.options)))

    async def orders(self, tenant_id: str, w: Window) -> dict[str, Any]:
        r = await self.reading(tenant_id, w)
        from ..store import GrantRepository

        grants = [] if w.sample else await GrantRepository().list_all(tenant_id)
        return r.framed(await _work(lambda: {
            "tree": orders.order_tree(r.cut), "findings": orders.order_findings(r.cut, now=r.now, grants=grants)}))

    async def money(self, tenant_id: str, w: Window) -> dict[str, Any]:
        r = await self.reading(tenant_id, w)
        return r.framed(await _work(lambda: {
            "budgets": cash.budgets(r.cut, at=r.now), "liquidity": cash.liquidity(r.cut, at=r.now),
            "runway": cash.runway(r.cut, at=r.now), "credit_pools": bills.credit_pools(r.cut),
            "bills": bills.bill_check(r.cut, [x for x in as_records(r.used) if x.kind == "line"])}))

    async def accounts(self, tenant_id: str, w: Window) -> dict[str, Any]:
        r = await self.reading(tenant_id, w)
        return r.framed(await _work(lambda: {
            "accounts": accounts.accounts(r.cut, at=r.now), "changes": accounts.changes(r.cut),
            "routes": transport.routes(r.cut)}))

    async def signals(self, tenant_id: str, w: Window) -> dict[str, Any]:
        r = await self.reading(tenant_id, w)
        return r.framed(await _work(lambda: signals.signals(r.cut, now=r.now, feeds=_feeds(r.used, r.now))), "signals")

    # ------------------------------------------------------------ panels

    async def for_agent(self, tenant_id: str, refs: Iterable[str], w: Window) -> dict[str, Any]:
        """Every job this exact agent holds, each read on its own. Jobs are never added together here."""
        r = await self.reading(tenant_id, w)
        wanted = set(refs)
        held = [k for k, m in r.cut.mandates.items() if m.actor_ref in wanted]

        def read() -> list[dict[str, Any]]:
            return [{**engine.view(r.cut, f"mandate/{k}", [k]), "organization": r.cut.mandates[k].organization}
                    for k in held]

        return r.framed({"unit": r.cut.unit, "decimals": r.cut.decimals, "jobs": await _work(read),
                         "gap_text": engine.GAPS})

    async def for_task(self, tenant_id: str, refs: Iterable[str], w: Window) -> dict[str, Any]:
        """The lines that name one of these exact task or order ids, or an order that names the task."""
        r = await self.reading(tenant_id, w)
        wanted = set(refs)
        found = {k for k, e in r.cut.engagements.items() if wanted & {k, e.task_ref, e.attempt_id}}
        lines = [x for x in r.cut.lines if x.record.task_ref in wanted or x.record.order in found]
        return r.framed({"orders": sorted(found), "lines": [_line(x) for x in lines]})

    async def for_case(self, tenant_id: str, case_id: str, w: Window) -> dict[str, Any]:
        case = await CaseRepository().get(tenant_id, case_id)
        if case is None:
            raise Refused("case_not_found")
        attempts = await AttemptRepository().list_all(tenant_id, case_id=case_id)
        refs = {case["commerce_order_ref"], *(a["attempt_id"] for a in attempts),
                *(a["task_ref"] for a in attempts if a.get("task_ref"))}
        return await self.for_task(tenant_id, refs, w)

    # ------------------------------------------------------------ kept results and exports

    async def keep(self, tenant_id: str, w: Window, scope: Optional[str]) -> dict[str, Any]:
        if w.sample is not None or w.known_at is not None:
            raise Refused("only_current_results_are_kept")
        if not await self.entitled(tenant_id):
            raise Refused("not_entitled")
        r = await self.reading(tenant_id, w)
        result = await _work(engine.project, r.cut, [scope] if scope else None)
        row = await keep_snapshot(tenant_id, r.used, {**r.options, "scope": scope}, result)
        await self.meter(tenant_id, row["snapshot_id"])  # idempotent: one event per kept result
        return _snapshot(row)

    async def list_snapshots(self, tenant_id: str) -> list[dict[str, Any]]:
        rows = await self.snapshots.list_all(tenant_id)
        return [{k: v for k, v in _snapshot(r).items() if k != "result"}
                for r in sorted(rows, key=lambda r: (r["kept_at"], r["snapshot_id"]), reverse=True)]

    async def snapshot(self, tenant_id: str, snapshot_id: str) -> dict[str, Any]:
        row = await self.snapshots.get(tenant_id, snapshot_id)
        if row is None:
            raise Refused("snapshot_not_found")
        check = await _work(knowledge.verify_snapshot, row, await read_rows(tenant_id))
        return {**_snapshot(row), "check": check}

    async def export_csv(self, tenant_id: str, w: Window) -> str:
        r = await self.reading(tenant_id, w)
        shown = await _work(engine.project, r.cut)
        fields = ["scope", "period_start", "period_end", "unit", "decimals", "coverage", "independent", "related",
                  "contract_income", "spend", "independent_margin", "seed", "debt", "subsidy", "paid_by_others",
                  "gaps", "basis"]
        out = io.StringIO()
        writer = csv.DictWriter(out, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        for name, view in shown["views"].items():
            for p in view["periods"]:
                row = {**p, "scope": _csv_safe(name), "period_start": p["start"], "period_end": p["end"],
                       "unit": _csv_safe(shown["unit"]), "decimals": shown["decimals"], "basis": shown["basis"],
                       "gaps": " ".join(p["gaps"])}
                writer.writerow(row)  # amounts keep a leading minus: they are ours, and only digits follow
        return out.getvalue()

    async def signed_export(self, tenant_id: str, w: Window, *, scope: str, audience: str, purpose: str,
                            authorized_by: str) -> dict[str, Any]:
        """Totals for one organization or group, signed for one reader, with who allowed it on record."""
        key = os.getenv("WORK_EVIDENCE_SIGNING_KEY", "")
        if not key:
            raise Refused("signing_unavailable")
        if not scope.startswith(("org/", "group/")):  # an actor or a job can name a person
            raise Refused("only_organizations_and_groups_are_signed")
        r = await self.reading(tenant_id, w)
        shown = await _work(engine.project, r.cut, [scope])
        view = shown["views"][scope]
        summary = {
            "summary_version": 1, "engine": shown["engine"], "audience": audience, "scope": scope,
            "unit": shown["unit"], "decimals": shown["decimals"], "basis": shown["basis"],
            "inputs_digest": shown["inputs_digest"], "independent_coverage": view["independent_coverage"],
            "periods": [{k: p[k] for k in ("start", "end", "independent", "spend", "independent_margin", "coverage",
                                           "gaps")} for p in view["periods"]]}
        disclosure_id = "wd_" + sha256_digest([scope, audience, purpose, summary])[7:31]
        await DisclosureRepository().put(tenant_id, disclosure_id, {
            "disclosure_id": disclosure_id, "case_id": None, "economics_scope": scope, "audience": audience,
            "purpose": purpose, "authorized_by": authorized_by, "authorized_at": now_iso(),
            "summary_digest": sha256_digest(summary)})
        value = hmac.new(key.encode(), canonical_json(summary).encode(), hashlib.sha256).hexdigest()
        return {"disclosure_id": disclosure_id, "summary": summary, "signature": {
            "alg": "HS256", "key_id": os.getenv("WORK_EVIDENCE_SIGNING_KEY_ID", "default"), "value": value}}

    # ------------------------------------------------------------ operators and pilots

    async def diagnostics(self, tenant_id: str) -> dict[str, Any]:
        """Health of the evidence, in counts and codes. No amount, name, account or reference."""
        rows = await read_rows(tenant_id)
        now_standing, kept = standing(rows), await self.snapshots.list_all(tenant_id)
        out = {
            "records": dict(sorted(Counter(r["kind"] for r in now_standing).items())),
            "revisions": len(rows), "corrected": sum(1 for r in now_standing if int(r["revision"]) > 1),
            "withdrawn": sum(1 for r in rows if r["state"] == "withdrawn"),
            "verification": dict(sorted(Counter(r["body"]["verification"] for r in now_standing).items())),
            "synthetic": sum(1 for r in now_standing if r["body"]["basis"] == "synthetic"),
            "last_recorded_at": max((r["recorded_at"] for r in rows), key=instant_key, default=None),
            "snapshots": dict(sorted(Counter(r["state"] for r in kept).items())),
        }
        try:
            r = await self.reading(tenant_id, Window())
        except Refused as exc:
            return {**out, "reading": exc.code}
        shown = await _work(engine.project, r.cut)
        states = Counter(v["independent_coverage"] for v in shown["views"].values())
        missing = Counter(g for v in shown["views"].values() for g in {g for p in v["periods"] for g in p["gaps"]})
        return {**out, "reading": "available", "engine": shown["engine"], "digest": shown["digest"],
                "scopes": dict(sorted(states.items())), "gaps": dict(sorted(missing.items())),
                "set_aside": dict(sorted(Counter(q["reason"] for q in shown["quarantined"]).items())),
                "gap_text": engine.GAPS}

    def pilot(self) -> dict[str, Any]:
        """The study questions, the negative controls and every release gate that is still open."""
        return {"questions": [study.register(q) for q in study.QUESTIONS],
                "controls": [{k: v for k, v in c.items() if k != "records"} for c in study.negative_controls()],
                "gates": gates.release_gates({})}


async def _work(call: Callable[..., Any], *args: Any) -> Any:
    """Run a pure read off the event loop: a large tenant's cut can take a while."""
    return await asyncio.to_thread(call, *args)


def _feeds(rows: Iterable[Mapping[str, Any]], now: datetime) -> dict[str, dict[str, Any]]:
    """When each source last reported anything, and whether that is recent enough to trust its silence."""
    last: dict[str, str] = {}
    for row in rows:
        system = row["body"]["source_system"]
        last[system] = max(last.get(system, row["recorded_at"]), row["recorded_at"], key=instant_key)
    return {system: {"last_seen": at, "healthy": now - parse_time(at, "recorded_at") <= QUIET}
            for system, at in last.items()}


def _snapshot(row: Mapping[str, Any]) -> dict[str, Any]:
    return {k: row.get(k) for k in ("snapshot_id", "state", "kept_at", "emptied_at", "params", "digest", "result")}


def _line(line: engine.CutLine) -> dict[str, Any]:
    row = line.record
    return {"operation": row.operation, "kind": row.line_kind, "stage": row.stage, "at": row.at, "mandate": row.mandate,
            "supplier": row.supplier, "payer": row.payer, "order": row.order, "category": row.category,
            "amount": row.money.amount, "asset": row.money.asset, "decimals": row.money.decimals,
            "verification": row.verification, "reports": len(line.reports)}


__all__ = ["AgentEconomicsService", "LENSES", "MAX_BATCH", "Reading", "USAGE_EVENT", "Window", "record_usage"]
