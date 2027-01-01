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
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import cached_property
from typing import Any, Awaitable, Callable, Iterable, Mapping, Optional

from shared.logger.logger import get_logger

from ..contracts import ContractError, canonical_json, instant_key, iso, parse_time, sha256_digest
from ..service import Refused, WorkEvidenceService, _csv_safe, is_entitled
from ..store import (
    AttemptRepository, CaseRepository, CostRepository, DisclosureRepository, GrantRepository, now_iso,
)
from . import (
    accounts, bills, cash, continuity, counts, engine, explain, gaps, gates, importer, intake, knowledge, lenses, limits,
    measures, methods, minimum, orders, platform_view, reviews, shares, signals, stress, study, synthetic, transport,
)
from .contracts import CONTRACT_VERSION, KINDS, parse_record
from .freshness import Freshness
from .store import (
    ATTEMPTS, EconomicConflict, EconomicRecordRepository, EconomicSnapshotRepository, as_records, drop_if_changed,
    empty_snapshots, keep_snapshot, public_row, read_rows, retention_days, standing,
)

logger = get_logger("aether.service.work_evidence.economics")
USAGE_EVENT = "agent_economics_snapshot"
LENSES = ("operator", "seller", "buyer", "platform")
MAX_BATCH = 500
MAX_ALIASES = 10_000
MAX_REPLAYED = 20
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
    reviews: list[dict[str, Any]] = field(default_factory=list)  # who is looking at a signal; no figure reads them

    @cached_property
    def fresh(self) -> Freshness:
        return Freshness((r["body"] for r in self.used), _feeds(self.used, self.now), self.cut.bounds)

    def known(self) -> list[dict[str, Any]]:
        """Every revision that had arrived at the moment this reading is about."""
        return [r for r in self.rows if instant_key(r["recorded_at"]) <= self.now]

    def framed(self, result: Any, key: str = "result", *, about: Optional[Iterable[str]] = None) -> dict[str, Any]:
        """The answer with what a reader needs to interpret and repeat it.

        ``about`` names the permissions it rests on, so that only their quiet sources mark it out of date.
        """
        return {"freshness": self.fresh.read(about), "window": {**self.options, "end": iso(self.cut.end)}, "as_of": iso(self.now),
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
                record = parse_record(value)
                if record.kind not in KINDS:
                    raise ContractError("only Aether writes this kind")
                parsed.append(record)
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

    async def bring_in(self, tenant_id: str, organization: str, *, dry_run: bool) -> dict[str, Any]:
        """Turn what Aether already holds for this tenant into records, joined on exact ids only.

        Run it as often as needed: an unchanged source changes nothing, and a changed one is a correction.
        """
        rows = await read_rows(tenant_id)
        held, days = standing(rows), retention_days(rows)
        gone = {r["key"] for r in rows if r["state"] == "withdrawn"}
        before = self.clock() - timedelta(days=days) if days else None
        found = await _work(lambda s: intake.plan(s, held, organization=organization, withdrawn=gone, before=before),
                            await _sources(tenant_id, {r["body"]["actor_ref"] for r in held if r["kind"] == "mandate"}))
        out = {**found.show(), "dry_run": dry_run, "organization": organization}
        if dry_run:
            return {**out, "outcomes": {}}
        outcomes: Counter[str] = Counter()
        for i in range(0, len(found.records), MAX_BATCH):
            done = await self.store(tenant_id, found.records[i:i + MAX_BATCH], intake.REASON)
            outcomes.update(done["outcomes"])
        for changed, why in ((found.restated, intake.RESTATED), (found.doubted, intake.DOUBTED)):
            for i in range(0, len(changed), MAX_BATCH):
                done = await self.store(tenant_id, changed[i:i + MAX_BATCH], why)
                outcomes.update(done["outcomes"])
        return {**out, "outcomes": dict(outcomes)}

    async def read_file(self, tenant_id: str, kind: str, text: str, *, dry_run: bool,
                        correction_reason: Optional[str] = None) -> dict[str, Any]:
        """Records from a CSV file. One unreadable row stores nothing."""
        found = importer.read_csv(kind, text)
        shown = {"kind": kind, "rows": found["rows"], "errors": found["errors"][:50], "dry_run": dry_run}
        if dry_run or found["errors"]:
            return {**shown, "outcomes": {}, "results": []}
        done = await self.store(tenant_id, found["records"], correction_reason)
        return {**shown, "outcomes": done["outcomes"], "results": done["results"]}

    async def withdraw(self, tenant_id: str, kind: str, record_id: str, reason: str) -> dict[str, Any]:
        if kind not in KINDS:
            raise Refused("unknown_kind", {"kinds": list(KINDS)})
        revision = await self.records.withdraw(tenant_id, kind, record_id, reason)
        if revision is None:
            raise Refused("record_not_found")
        emptied = await empty_snapshots(tenant_id, [f"{kind}|{record_id}"], "withdrawn")
        await reviews.forget(tenant_id, kind, record_id)
        return {"kind": kind, "record_id": record_id, "revision": revision, "state": "withdrawn",
                "snapshots_emptied": emptied}

    async def list_records(self, tenant_id: str, *, kind: Optional[str] = None, record_id: Optional[str] = None,
                           limit: int = 200) -> dict[str, Any]:
        """The standing revision of each record, or every revision of one record."""
        if kind and record_id:
            rows = await self.records.revisions(tenant_id, kind, record_id)
        else:
            rows = [r for r in standing(await read_rows(tenant_id)) if r["kind"] in KINDS and kind in (None, r["kind"])]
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
        noted = [r["body"] for r in standing(rows) if r["kind"] == "review"]
        rows = [r for r in rows if r["kind"] in KINDS]
        used = standing(rows, known)
        _check_rights(standing(rows), now)  # ending the right to reconcile also closes the past

        def build() -> Reading:
            records = as_records(used)
            options = _window_options(records, w, now)
            return Reading(engine.build_cut(records, tenant=tenant_id, **options), rows, used, options, known or now, noted)

        return await _work(build)

    async def overview(self, tenant_id: str, w: Window) -> dict[str, Any]:
        r = await self.reading(tenant_id, w)
        shown = await _work(engine.project, r.cut)
        out = r.framed(shown, "projection")
        out["freshness"]["scopes"] = {name: f for name, v in shown["views"].items()
                                      if (f := r.fresh.read(v["mandates"]))["state"] != "current"}
        return out

    async def lens(self, tenant_id: str, w: Window, lens: str, scope: str) -> dict[str, Any]:
        r = await self.reading(tenant_id, w)
        read = {"operator": lambda: lenses.operator(r.cut, scope, now=r.now),
                "seller": lambda: lenses.seller(r.cut, scope, now=r.now),
                "buyer": lambda: lenses.buyer(r.cut, scope, now=r.now),
                "platform": lambda: platform_view.platform(r.cut, scope, now=r.now, feeds=_feeds(r.used, r.now)),
                }[lens]
        shown = await _work(read)
        return r.framed(shown, about=shown["mandates"])

    async def explain(self, tenant_id: str, w: Window, operation: str) -> dict[str, Any]:
        r = await self.reading(tenant_id, w)
        out = await _work(lambda: explain.explain(r.cut, operation, records=as_records(r.used)))
        return r.framed({**out, "who_acted": await _work(accounts.who_acted, r.cut, operation),
                         "who_chose": continuity.who_chose(r.cut, operation)},
                        about=[out["mandate"]])

    async def next_evidence(self, tenant_id: str, w: Window, scope: str, limit: int) -> dict[str, Any]:
        r = await self.reading(tenant_id, w)
        return r.framed(await _work(lambda: gaps.next_evidence(r.cut, scope, limit=limit)), "asks",
                        about=lenses.scope_keys(r.cut, scope))

    async def stress(self, tenant_id: str, w: Window, scope: str, shocks: list[dict[str, Any]]) -> dict[str, Any]:
        r = await self.reading(tenant_id, w)
        return r.framed(await _work(stress.stress, r.cut, scope, shocks), about=lenses.scope_keys(r.cut, scope))

    async def compare(self, tenant_id: str, w: Window, scope: str, then: str) -> dict[str, Any]:
        r = await self.reading(tenant_id, w)
        return r.framed(await _work(lambda: knowledge.compare(
            r.rows, tenant=tenant_id, scope=scope, then=parse_time(then, "then"),
            now=parse_time(w.known_at, "known_at") if w.known_at else None, **r.options)))

    async def orders(self, tenant_id: str, w: Window) -> dict[str, Any]:
        r = await self.reading(tenant_id, w)
        grants = [] if w.sample else await GrantRepository().list_all(tenant_id)
        return r.framed(await _work(lambda: {
            "tree": orders.order_tree(r.cut), "findings": orders.order_findings(r.cut, now=r.now, grants=grants)}))

    async def money(self, tenant_id: str, w: Window) -> dict[str, Any]:
        r = await self.reading(tenant_id, w)
        return r.framed(await _work(lambda: {
            "budgets": cash.budgets(r.cut, at=r.now), "liquidity": cash.liquidity(r.cut, at=r.now),
            "limits": limits.limits(r.cut, now=r.now), "runway": cash.runway(r.cut, at=r.now),
            "credit_pools": bills.credit_pools(r.cut), "bills": bills.bill_check(r.cut, [x for x in as_records(r.used) if x.kind == "line"])}))

    async def accounts(self, tenant_id: str, w: Window) -> dict[str, Any]:
        r = await self.reading(tenant_id, w)
        return r.framed(await _work(lambda: {
            "accounts": accounts.accounts(r.cut, at=r.now), "changes": accounts.changes(r.cut),
            "moves": continuity.moves(r.cut, r.cut.mandates, now=r.now), "routes": transport.routes(r.cut)}))

    async def signals(self, tenant_id: str, w: Window) -> dict[str, Any]:
        r = await self.reading(tenant_id, w)
        found = reviews.attach(await _signals(r), r.reviews)
        return {**r.framed(found["signals"], "signals"), "settled": found["settled"], "outcomes": reviews.OUTCOMES}

    async def open_review(self, tenant_id: str, signal_id: str, *, by: str) -> dict[str, Any]:
        """Start a review of one signal that the records raise now. Opening it twice changes nothing."""
        r = await self.reading(tenant_id, Window())
        signal = next((s for s in await _signals(r) if s["signal_id"] == signal_id), None)
        if signal is None:
            raise Refused("signal_not_found")
        held = next((x for x in r.reviews if x["record_id"] == signal_id), None)
        if held is None or held["state"] == "closed":
            held = reviews.opened(signal, by=by, at=iso(self.clock()))
            if held.get("case_id"):
                await WorkEvidenceService().record_case(tenant_id, {
                    "case_id": held["case_id"], "exception_class": reviews.CASE_CLASS[signal["kind"]],
                    "commerce_order_ref": signal["order"], "opened_at": held["opened_at"]})
            await self._keep_review(tenant_id, held, "Opened")
        return {"signal_id": signal_id, "state": "open", "case_id": held.get("case_id")}

    async def close_review(self, tenant_id: str, signal_id: str, outcome: str, *, by: str) -> dict[str, Any]:
        rows = standing(await self.records.revisions(tenant_id, "review", signal_id))
        if not rows:
            raise Refused("review_not_found")
        held = rows[0]["body"]
        if held["state"] == "closed" and held["outcome"] != outcome:
            raise Refused("review_already_closed")
        if held["state"] == "open":
            await self._keep_review(tenant_id, {**held, "state": "closed", "outcome": outcome, "closed_by": by,
                                                "closed_at": iso(self.clock())}, "Closed")
        return {"signal_id": signal_id, "state": "closed", "case_id": held.get("case_id")}

    async def _keep_review(self, tenant_id: str, review: Mapping[str, Any], reason: str) -> None:
        await self.records.append(tenant_id, parse_record(review), correction_reason=f"{reason} by the reviewer.")

    # ------------------------------------------------------------ orders shared with another customer

    async def shares(self, tenant_id: str) -> dict[str, Any]:
        found = []
        for row in standing(await self.records.list_all(tenant_id, kind="share")):
            found.append(shares.shown(row["body"], *await self._share_state(tenant_id, row["body"])))
        return {"shares": sorted(found, key=lambda s: (s["opened_at"], s["share_id"]), reverse=True)}

    async def offer_share(self, tenant_id: str, *, own_name: str, purpose: str, until: str,
                          orders: Mapping[str, str], by: str) -> dict[str, Any]:
        """Offer named orders. The code in the answer is shown this once and is the only way to accept."""
        now, share_id = self.clock(), f"share_{uuid.uuid4().hex}"
        if not now < parse_time(until, "until") <= now + shares.LONGEST:
            raise ContractError("until: it must end within a year from now")
        code, digest = shares.new_code(tenant_id, share_id)
        await self._keep_share(tenant_id, await self._half(
            tenant_id, share_id, orders, state="offered", own_name=own_name, purpose=purpose, until=until,
            opened_at=iso(now), opened_by=by, code_digest=digest), "Offered")
        return {"share_id": share_id, "code": code, "code_until": iso(now + shares.CODE_LASTS)}

    async def read_offer(self, tenant_id: str, code: str) -> dict[str, Any]:
        """What the code opens, before agreeing to anything."""
        _, offer, _ = await self._offer(tenant_id, code)
        return {"their_name": offer["own_name"], "purpose": offer["purpose"], "until": offer["until"],
                "references": [o["reference"] for o in offer["orders"]]}

    async def answer_share(self, tenant_id: str, code: str, *, own_name: str, orders: Mapping[str, str],
                           by: str) -> dict[str, Any]:
        _, share_id, _ = shares.read_code(code) or ("", "", "")
        held = await self.records.revisions(tenant_id, "share", share_id)  # before the offer, so that it is still open
        peer, offer, revision = await self._offer(tenant_id, code)
        if not set(orders) <= {o["reference"] for o in offer["orders"]}:
            raise ContractError("orders: a reference is not in the offer")
        mine = await self._half(tenant_id, share_id, orders, state="active", own_name=own_name, purpose=offer["purpose"],
                                until=offer["until"], opened_at=iso(self.clock()), opened_by=by, peer=peer)
        # Our half goes first, so that a crash leaves an offer that still opens.
        written = await self._keep_share(tenant_id, mine, "Answered", after=int(held[-1]["revision"]) if held else 0)
        claimed = {k: v for k, v in offer.items() if k != "code_digest"}
        done, _ = await self.records.append(peer, parse_record(
            {**claimed, "state": "answered", "peer": tenant_id}),
            correction_reason="Answered by the other side.", after=revision)
        if done != "corrected":  # someone else used the code first, or the offer has just ended
            now = standing(await self.records.revisions(peer, "share", share_id))
            if now and now[0]["body"].get("peer") == tenant_id and now[0]["body"]["state"] != "ended":
                return {"share_id": share_id, "state": "waiting"}  # a colleague did, for this same workspace
            await self._end(tenant_id, mine, by, after=written)
            raise Refused("code_not_usable")
        await self._tell(peer, share_id, "answered")
        return {"share_id": share_id, "state": "waiting"}

    async def confirm_share(self, tenant_id: str, share_id: str) -> dict[str, Any]:
        own, revision = await self._share(tenant_id, share_id)
        if (await self._share_state(tenant_id, own))[0] != "confirm":
            raise Refused("share_not_open")
        await self._keep_share(tenant_id, {**own, "state": "active"}, "Confirmed", after=revision)
        await self._tell(own["peer"], share_id, "open")
        return {"share_id": share_id, "state": "open"}

    async def end_share(self, tenant_id: str, share_id: str, *, by: str) -> dict[str, Any]:
        """Either side, alone and at once."""
        for _ in range(ATTEMPTS):
            own, revision = await self._share(tenant_id, share_id)
            if own["state"] == "ended":
                return {"share_id": share_id, "state": "ended"}
            before, _ = await self._share_state(tenant_id, own)
            if await self._end(tenant_id, own, by, after=revision):
                if before in ("open", "waiting", "confirm"):
                    await self._tell(own["peer"], share_id, "ended")
                return {"share_id": share_id, "state": "ended"}
        raise Refused("share_changed")

    async def shared_orders(self, tenant_id: str, share_id: str) -> dict[str, Any]:
        """Both sides of each order that both sides named, as their records stand now."""
        own, _ = await self._share(tenant_id, share_id)
        state, peer = await self._share_state(tenant_id, own)
        if state != "open" or peer is None:
            raise Refused("share_not_open")
        from tenancy.rights_authority.projection_shadow import may_release

        if not await may_release(own["peer"], "agent_economics_share", f"share:{share_id}"):
            raise Refused("share_not_open")
        here, there = ({o["reference"]: o["order"] for o in s["orders"]} for s in (own, peer))
        both = [ref for ref in here if ref in there]
        mine = await self.reading(tenant_id, Window())
        try:
            theirs = await self.reading(own["peer"], Window())
        except Refused:  # their own right to read these records ended, which is theirs to know
            raise Refused("share_not_open") from None

        def read() -> list[dict[str, Any]]:
            a = shares.sides(mine.cut, {ref: here[ref] for ref in both})
            b = shares.sides(theirs.cut, {ref: there[ref] for ref in both})
            return [{"reference": ref, "yours": a[ref], "theirs": b[ref], "checks": shares.compare(a[ref], b[ref])}
                    for ref in both]

        found = await _work(read)
        own, _ = await self._share(tenant_id, share_id)
        state, peer = await self._share_state(tenant_id, own)
        if state != "open":  # ended while this was being read
            raise Refused("share_not_open")
        return {**shares.shown(own, state, peer), "as_of": iso(mine.now), "found": found,
                "only_you": [ref for ref in here if ref not in there]}

    async def _tell(self, tenant_id: str, share_id: str, what: str) -> None:
        """An alert is a help: the agreement stands whether or not it could be written."""
        try:
            await reviews.write(tenant_id, [shares.alert(share_id, what)])
        except Exception as exc:  # noqa: BLE001
            logger.warning("shared order alert failed: %s", type(exc).__name__)

    async def _half(self, tenant_id: str, share_id: str, orders: Mapping[str, str], **fields: Any) -> dict[str, Any]:
        held = {r["natural_id"] for r in standing(await self.records.list_all(tenant_id, kind="engagement"))}
        if missing := [key for key in orders.values() if key not in held]:
            raise Refused("order_not_found", {"orders": missing[:10]})
        return {"kind": "share", "record_id": share_id, "source_system": shares.SYSTEM, "source_ref": share_id,
                "verification": "provider_reported", **fields,
                "orders": [{"reference": ref, "order": key} for ref, key in orders.items()]}

    async def _share(self, tenant_id: str, share_id: str) -> tuple[dict[str, Any], int]:
        rows = standing(await self.records.revisions(tenant_id, "share", share_id))
        if not rows:
            raise Refused("share_not_found")
        return rows[0]["body"], int(rows[0]["revision"])

    async def _share_state(self, tenant_id: str, own: Mapping[str, Any]) -> tuple[str, Optional[dict[str, Any]]]:
        """Reads the other half only from the tenant this half names, and only if that half names this tenant back."""
        peer = None
        if own.get("peer") and _on(own["peer"]):
            rows = standing(await self.records.revisions(own["peer"], "share", own["record_id"]))
            half = rows[0]["body"] if rows else None
            if half and (half.get("peer") == tenant_id or half["state"] == "offered"):
                peer = half
        return shares.status(own, peer, self.clock()), peer

    async def _offer(self, tenant_id: str, code: str) -> tuple[str, dict[str, Any], int]:
        """The offer a code opens. Every reason to refuse one reads the same."""
        parts = shares.read_code(code)
        if parts and parts[0] != tenant_id and _on(parts[0]):
            peer, share_id, secret = parts
            rows = standing(await self.records.revisions(peer, "share", share_id))
            if rows and shares.opens(rows[0]["body"], secret, self.clock()):
                return peer, rows[0]["body"], int(rows[0]["revision"])
        raise Refused("code_not_usable")

    async def _keep_share(self, tenant_id: str, half: Mapping[str, Any], reason: str, after: Optional[int] = None) -> int:
        done, revision = await self.records.append(tenant_id, parse_record(half), correction_reason=f"{reason} by this workspace.",
                                            after=after)
        if done not in ("stored", "corrected", "unchanged"):
            raise Refused("share_changed")
        return revision

    async def _end(self, tenant_id: str, half: Mapping[str, Any], by: str, after: Optional[int] = None) -> bool:
        kept = {k: v for k, v in half.items() if k != "code_digest"}
        done, _ = await self.records.append(tenant_id, parse_record(
            {**kept, "state": "ended", "ended_at": iso(self.clock()), "ended_by": by}),
            correction_reason="Ended by this workspace.", after=after)
        return done != "changed"

    async def alert(self, tenant_id: str) -> int:
        """Tell the workspace about recent signals that nobody has reviewed. Each is told once."""
        r = await self.reading(tenant_id, Window())
        soon = [s for s in (await self.shares(tenant_id))["shares"]
                if s["state"] == "open" and parse_time(s["until"], "until") - r.now <= shares.SOON]
        told = await reviews.write(tenant_id, [shares.alert(s["share_id"], "soon") for s in soon])
        return told + await reviews.write(tenant_id, reviews.alerts(
            await _signals(r), recorded={(x["kind"], x["natural_id"]): x["recorded_at"] for x in r.used},
            reviewed=[x["record_id"] for x in r.reviews], quiet=QUIET, now=r.now))

    async def methods(self, tenant_id: str, w: Window, scope: str) -> dict[str, Any]:
        """What simpler checks would have said about the last period and about who acted, next to this one."""
        r = await self.reading(tenant_id, w)
        records = as_records(r.used)
        return r.framed(await _work(lambda: {
            "scope": scope, "unit": r.cut.unit, "decimals": r.cut.decimals,
            "forecast": methods.look_back(r.cut, records, scope), "actors": methods.actors(r.cut),
            "measures": measures.measures(r.cut, r.known(), r.reviews, now=r.now)}),
            about=lenses.scope_keys(r.cut, scope))

    async def minimum(self, tenant_id: str, w: Window) -> dict[str, Any]:
        """Which groups of fields the answers need, found by leaving each one out."""
        r = await self.reading(tenant_id, w)
        return r.framed(await _work(lambda: minimum.minimum(r.known(), tenant=tenant_id, now=r.now, **r.options)))

    async def counts(self, tenant_id: str, w: Window) -> dict[str, Any]:
        r = await self.reading(tenant_id, w)
        return r.framed(await _work(counts.counts, r.cut, r.rows))

    async def compare_stored(self, tenant_id: str, source_tag: str, packets: list[dict[str, Any]],
                             expected: Optional[dict[str, str]]) -> dict[str, Any]:
        """The comparison over a Dune run this tenant already landed through the governed feeder."""
        from repositories.repos import DuneBronzeRepository

        rows = await DuneBronzeRepository().find_by_source_tag(source_tag, tenant_scope=tenant_id)
        rows = [r for r in rows if r.get("tenant_scope") == tenant_id]
        if not rows:
            raise Refused("source_run_not_found")
        runs = {tuple(str(r.get(f)) for f in ("query_id", "execution_id", "query_version", "pulled_at")) for r in rows}
        if len(runs) > 1:
            raise Refused("several_runs_under_one_tag", {"runs": len(runs)})
        first = rows[0]
        result = {**{f: first.get(f) for f in ("query_id", "execution_id", "query_name", "query_version", "pulled_at")},
                  "rows": [r["row_data"] for r in rows]}
        compared = await _work(lambda: transport.compare_sources(result, packets, expected=expected))
        # The feeder drops rows that fail its quality check, so a gap in the numbers is a row we never saw.
        seen = {int(r["row_index"]) for r in rows}
        return {**compared, "source_tag": source_tag, "landed_rows": len(seen),
                "rows_not_landed": max(seen) + 1 - len(seen)}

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
        lines = [x for x in r.cut.lines if x.record.task_ref in wanted or found & set(engine.orders_of(x.record))]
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
        _check_fresh(r, result)
        row = await keep_snapshot(tenant_id, r.used, {**r.options, "scope": scope}, result)
        if await drop_if_changed(tenant_id, row["snapshot_id"], r.used):
            raise Refused("records_changed")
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
        rows = await read_rows(tenant_id)
        _check_rights(standing(rows), self.clock())
        check = await _work(knowledge.verify_snapshot, row, rows)
        if check["state"] == "cannot_rebuild":  # never show a result whose records are gone
            row = {**row, "result": None, "digest": None, "params": {**row["params"], "scope": None}}
            check["kept_digest"] = None
        return {**_snapshot(row), "check": check}

    async def export_csv(self, tenant_id: str, w: Window) -> str:
        r = await self.reading(tenant_id, w)
        shown = await _work(engine.project, r.cut)
        fields = ["scope", "period_start", "period_end", "unit", "decimals", "coverage", "independent", "related",
                  "contract_income", "spend", "independent_margin", "seed", "debt", "subsidy", "paid_by_others",
                  "gaps", "basis", "out_of_date_since"]
        out = io.StringIO()
        writer = csv.DictWriter(out, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        for name, view in shown["views"].items():
            fresh = r.fresh.read(view["mandates"])
            for p in view["periods"]:
                row = {**p, "scope": _csv_safe(name), "period_start": p["start"], "period_end": p["end"],
                       "unit": _csv_safe(shown["unit"]), "decimals": shown["decimals"], "basis": shown["basis"],
                       "gaps": " ".join(p["gaps"]),
                       "out_of_date_since": fresh["since"] if p["index"] in fresh["periods"] else ""}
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
        _check_fresh(r, shown)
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
        rows = [r for r in await read_rows(tenant_id) if r["kind"] in KINDS]
        now_standing, kept = standing(rows), await self.snapshots.list_all(tenant_id)
        out = {
            "records": dict(sorted(Counter(r["kind"] for r in now_standing).items())),
            "revisions": len(rows), "corrected": sum(1 for r in now_standing if int(r["revision"]) > 1),
            "withdrawn": sum(1 for r in rows if r["state"] == "withdrawn"),
            "verification": dict(sorted(Counter(r["body"]["verification"] for r in now_standing).items())),
            "synthetic": sum(1 for r in now_standing if r["body"]["basis"] == "synthetic"),
            "last_recorded_at": max((r["recorded_at"] for r in rows), key=instant_key, default=None),
            "snapshots": dict(sorted(Counter(r["state"] for r in kept).items())),
            "reporting_lag": counts.lag(rows), "replay": await _work(_replay, kept, rows),
            "sources": dict(Counter("recent" if f["healthy"] else "quiet"
                                    for f in _feeds(now_standing, self.clock()).values())),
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


def _on(tenant_id: str) -> bool:
    from config.settings import settings

    return settings.work_evidence.economics_for(tenant_id)


async def _signals(r: Reading) -> list[dict[str, Any]]:
    return await _work(lambda: signals.signals(r.cut, now=r.now, feeds=_feeds(r.used, r.now), history=r.known()))


def _check_fresh(r: Reading, shown: Mapping[str, Any]) -> None:
    """A result is not kept or signed for a period that its sources stopped reporting in."""
    stale = [f for v in shown["views"].values() if (f := r.fresh.read(v["mandates"]))["periods"]]
    if stale:
        raise Refused("out_of_date", {"since": min(f["since"] for f in stale)})


async def _sources(tenant_id: str, actors: set[str]) -> intake.Sources:
    """Everything the rest of the platform already holds that can name a job.

    Linked accounts are asked for by agent, so a customer's own account is never read.
    """
    from actions.agent_correlation.bindings import verified_wallet_proof
    from actions.agent_marketplace.identity_binding import AgentDeploymentIdentityBindingRepository
    from identity.identity.verification_repository import VerificationEvidenceRepository
    from value.commerce.order_payment_reconciliation import CommerceOrderPaymentLedger
    from value.economic.ai_aggregation import list_facts
    from value.derivatives.account_links import VenueAccountLinkService
    from value.x402.commerce_store import get_commerce_store

    grants = await GrantRepository().list_all(tenant_id)
    aliases = await AgentDeploymentIdentityBindingRepository().find_many(
        filters={"tenant_id": tenant_id, "status": "active"}, limit=MAX_ALIASES)
    actors |= {g["grantee_agent_ref"] for g in grants if g.get("grantee_agent_ref")}
    pairs = [{a["source_agent_ref"], a["canonical_agent_entity_id"]} for a in aliases]
    asked = actors.union(*(pair for pair in pairs if pair & actors))
    links, proofs = VenueAccountLinkService(), VerificationEvidenceRepository()
    linked = [x for who in sorted(asked) for x in await links.list_links(tenant_id, subject_id=who, active_only=False)]
    receipts = await get_commerce_store().every_receipt(tenant_id)
    return intake.Sources(
        grants=grants, attempts=await AttemptRepository().list_all(tenant_id),
        costs=await CostRepository().list_all(tenant_id), ai_calls=await list_facts(tenant_id),
        orders=await CommerceOrderPaymentLedger().list_for_tenant(tenant_id, limit=None),
        x402=[r.model_dump(mode="json") for r in receipts],
        accounts=[{**x.to_record(), "proven": await verified_wallet_proof(proofs, tenant_id, x)} for x in linked],
        aliases=aliases)


def _replay(kept: Iterable[Mapping[str, Any]], rows: list[dict[str, Any]]) -> dict[str, int]:
    """Rebuild the newest kept results and count how many still match."""
    newest = sorted(kept, key=lambda r: (r["kept_at"], r["snapshot_id"]), reverse=True)[:MAX_REPLAYED]
    return dict(sorted(Counter(knowledge.verify_snapshot(r, rows)["state"] for r in newest).items()))


async def refresh_all(service: Optional[AgentEconomicsService] = None) -> int:
    """Bring in new source records for every tenant that has done it once by hand. Returns how many tenants.

    The first run is a person's choice. It names the organization, which the ledger then remembers.
    """
    from config.settings import settings

    run, done = service or AgentEconomicsService(), 0
    for tenant_id in await run.records.distinct_tenant_ids():
        if not settings.work_evidence.economics_for(tenant_id):
            continue
        names = {r["body"]["organization"] for r in standing(await read_rows(tenant_id))
                 if r["kind"] == "mandate" and r["body"]["source_system"] == intake.SYSTEM}
        if len(names) == 1:
            await run.bring_in(tenant_id, names.pop(), dry_run=False)
            done += 1
    return done


async def alert_all(service: Optional[AgentEconomicsService] = None) -> int:
    """Write the alerts of every tenant that has records. One tenant's failure never stops the next."""
    from config.settings import settings

    run, written = service or AgentEconomicsService(), 0
    for tenant_id in await run.records.distinct_tenant_ids():
        if not settings.work_evidence.economics_for(tenant_id):
            continue
        try:
            written += await run.alert(tenant_id)
        except Refused:
            continue  # the tenant ended the right to read its records
        except Exception as exc:  # noqa: BLE001 - an alert is a help and never stops the daily run
            logger.warning("agent economics alerts failed: %s", type(exc).__name__)
    return written


def _feeds(rows: Iterable[Mapping[str, Any]], now: datetime) -> dict[str, dict[str, Any]]:
    """When each source last reported anything, and whether that is recent enough to trust its silence."""
    last: dict[str, str] = {}
    for row in rows:
        if row["kind"] not in KINDS:
            continue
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


__all__ = ["AgentEconomicsService", "LENSES", "MAX_BATCH", "Reading", "USAGE_EVENT", "Window", "alert_all", "record_usage",
           "refresh_all"]
