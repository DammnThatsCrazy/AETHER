"""Rehearse the whole record lifecycle against the configured store (EC-13).

Loads the synthetic scenarios into throwaway tenants and tries what must hold
before anyone relies on this: replay, resend, correction, late withdrawal, a
kept result, another tenant, erasure and purge. Run it from ``services/api``::

    python -m intelligence.work_evidence.economics.rehearsal

It prints JSON and exits 1 if any check fails. It never runs in production, and
it refuses a tenant that already holds records, because it purges at the end.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import uuid
from collections import Counter
from typing import Any, Awaitable, Callable, Optional

from ..contracts import parse_time, sha256_digest
from . import engine, study, synthetic
from .contracts import parse_record
from .gates import release_gates
from .store import (
    EconomicConflict, EconomicRecordRepository, EconomicSnapshotRepository, as_records, empty_snapshots,
    erase_economic_refs, keep_snapshot, read_rows, standing,
)

PREFIX = "rehearsal"
LOADED, CORRECTED, WITHDRAWN = "2026-04-01T00:00:00Z", "2026-04-02T00:00:00Z", "2026-04-03T00:00:00Z"
PERSON = "lee"


class RehearsalRefused(RuntimeError):
    """The rehearsal may not run here."""


def _project(rows: list[dict[str, Any]], known_at: Optional[str] = None) -> dict[str, Any]:
    held = standing(rows, parse_time(known_at, "known_at") if known_at else None)
    return engine.project(engine.build_cut(as_records(held), tenant=PREFIX, start=synthetic.START))


def _want(ok: bool, detail: str) -> None:
    if not ok:
        raise AssertionError(detail)


class _Rehearsal:
    """The steps, in order. Each returns the number of things it compared, and raises on a difference."""

    def __init__(self, tenant: str) -> None:
        self.tenant, self.other = f"{tenant}-main", f"{tenant}-other"
        self.cases = {case: f"{tenant}-{case}" for case in synthetic.CASES}
        self.reversed = {case: f"{tenant}-{case}-reversed" for case in synthetic.CASES}
        self.records, self.snapshots = EconomicRecordRepository(), EconomicSnapshotRepository()
        self.snapshot: dict[str, Any] = {}

    @property
    def tenants(self) -> list[str]:
        return [self.tenant, self.other, *self.cases.values(), *self.reversed.values()]

    async def _load(self, tenant: str, rows: list[dict[str, Any]]) -> Counter[str]:
        states: Counter[str] = Counter()
        for row in rows:
            state, _ = await self.records.append(tenant, parse_record(row), recorded_at=LOADED)
            states[state] += 1
        return states

    async def _matches(self, tenants: dict[str, str]) -> int:
        for case, tenant in tenants.items():
            expected = engine.project(engine.build_cut(
                [parse_record(r) for r in synthetic.records(case)], tenant=PREFIX, start=synthetic.START))
            _want(_project(await read_rows(tenant))["digest"] == expected["digest"], f"{case} reads differently")
        return len(tenants)

    async def load(self) -> int:
        for case, tenant in self.cases.items():
            await self._load(tenant, synthetic.records(case))
        await self._load(self.tenant, synthetic.records())
        return await self._matches(self.cases)

    async def replay_reversed(self) -> int:
        for case, tenant in self.reversed.items():
            await self._load(tenant, synthetic.records(case)[::-1])
        return await self._matches(self.reversed)

    async def resend(self) -> int:
        """The same records again, then one more report of a payment under another record id."""
        rows = synthetic.records()
        before = _project(await read_rows(self.tenant))
        _want(await self._load(self.tenant, rows) == {"unchanged": len(rows)}, "a resent record was stored again")
        paid = [r for r in rows if r["kind"] == "line" and r["line_kind"] == "sale"]
        await self._load(self.tenant, [{**r, "record_id": f"{r['record_id']}-again",
                                        "source_ref": f"{r['source_ref']}-again"} for r in paid])
        after = _project(await read_rows(self.tenant))
        _want(after["views"] == before["views"], "a second report changed an amount")
        return len(rows) + len(paid)

    async def correct_and_rewind(self) -> int:
        bill = next(r for r in synthetic.records() if r["record_id"] == "hosting-2")
        fixed = parse_record({**bill, "money": {**bill["money"], "amount": "2500"}})
        try:
            await self.records.append(self.tenant, fixed, recorded_at=CORRECTED)
        except EconomicConflict:
            pass
        else:
            raise AssertionError("a changed record was taken without a reason")
        state, _ = await self.records.append(self.tenant, fixed, correction_reason="bill_restated",
                                             recorded_at=CORRECTED)
        _want(state == "corrected", "the correction was not stored")
        rows = await read_rows(self.tenant)

        def hosting(known_at: Optional[str]) -> str:
            return str(_project(rows, known_at)["views"][synthetic.GROUP]["periods"][-1]["costs"]["hosting"])

        _want((hosting(LOADED), hosting(None)) == ("2000", "2500"), "the earlier reading was not kept")
        return 3

    async def snapshot_verified(self) -> int:
        self.snapshot = await self._keep()
        found = await self._verify()
        _want(found == "matches", f"the kept result reads {found}")
        return 1

    async def _keep(self) -> dict[str, Any]:
        held = standing(await read_rows(self.tenant))
        result = _project(held)
        return await keep_snapshot(self.tenant, held, {"start": synthetic.START, "scope": None}, result)

    async def _verify(self) -> str:
        from .knowledge import verify_snapshot

        row = await self.snapshots.get(self.tenant, self.snapshot["snapshot_id"])
        return str(verify_snapshot(row, await read_rows(self.tenant))["state"])

    async def withdraw_then_resend(self) -> int:
        sale = next(r for r in synthetic.records() if r["record_id"] == "client-2")
        again = {**sale, "record_id": "client-2-again", "source_ref": f"{sale['source_ref']}-again"}
        for row in (sale, again):
            await self.records.withdraw(self.tenant, "line", row["record_id"], "source_withdrew", recorded_at=WITHDRAWN)
        await empty_snapshots(self.tenant, [f"line|{r['record_id']}" for r in (sale, again)], "withdrawn")
        states = await self._load(self.tenant, [sale, again])
        _want(states == {"withdrawn": 2}, "a withdrawn record came back")
        rows = await read_rows(self.tenant)
        for known_at in (None, LOADED):
            _want(_project(rows, known_at)["views"][synthetic.GROUP]["periods"][-1]["independent"] == "2000",
                  "a withdrawn sale is still counted")
        texts = [r["body"] for r in rows if r["natural_id"] in (sale["record_id"], again["record_id"])]
        _want(not any(texts), "the store still holds what a withdrawn record said")
        found = await self._verify()
        _want(found == "cannot_rebuild", f"a result that used a withdrawn record reads {found}")
        return 6

    async def other_tenant_sees_nothing(self) -> int:
        _want(not await read_rows(self.other), "another tenant can list records")
        _want(not await self.snapshots.list_all(self.other), "another tenant can list kept results")
        _want(await self.snapshots.get(self.other, self.snapshot["snapshot_id"]) is None,
              "another tenant can open a kept result")
        rows = await read_rows(self.tenant)
        for row in rows:
            _want(await self.records.get(self.other, row["record_id"]) is None, "another tenant can open a record")
        return len(rows) + 3

    async def erase_person(self) -> int:
        self.snapshot = await self._keep()
        before = _project(await read_rows(self.tenant))["views"][synthetic.GROUP]["periods"]
        changed = await erase_economic_refs(self.tenant, {PERSON})
        named = [r for r in synthetic.records() if PERSON in r.values()]
        _want(await self._load(self.tenant, named) == {"unchanged": len(named)}, "sending it again changed a record")
        rows = await read_rows(self.tenant)
        _want(changed > 0 and not any(PERSON in (r["body"] or {}).values() for r in rows), "the person is still named")
        kept = await self.snapshots.get(self.tenant, self.snapshot["snapshot_id"])
        _want(bool(kept) and kept["result"] is None, "a kept result still holds the person")
        _want(_project(rows)["views"][synthetic.GROUP]["periods"] == before, "erasing a person changed the totals")
        return changed + len(named) + 2

    async def joins_need_permission(self) -> int:
        """Without a group, one actor's work for two organizations is never read together."""
        rows = [r for r in standing(await read_rows(self.cases["baseline"])) if r["kind"] != "group"]
        names = engine.scopes(engine.build_cut(as_records(rows), tenant=PREFIX, start=synthetic.START))
        orgs = {r["natural_id"]: r["body"]["organization"] for r in rows if r["kind"] == "mandate"}
        joined = [name for name, keys in names.items() if len({orgs[k] for k in keys}) > 1]
        _want(not joined, f"{len(joined)} views join two organizations")
        return len(names)

    async def negative_controls(self) -> int:
        found = study.run_negative_controls()
        failed = [row["control"] for row in found if row["state"] == "failed"]
        _want(not failed, f"wrong answer on {', '.join(failed)}")
        return sum(row["state"] == "held" for row in found)

    async def claims_never_count(self) -> int:
        rows = [{**r, "verification": "claimed"} if r["kind"] == "line" and r["line_kind"] == "sale" else r
                for r in synthetic.records()]
        cut = engine.build_cut([parse_record(r) for r in rows], tenant=PREFIX, start=synthetic.START)
        periods = [p for v in engine.project(cut)["views"].values() for p in v["periods"]]
        _want(all(p["independent"] == "0" for p in periods), "a claimed sale was counted as collected")
        return len(periods)

    async def purge(self) -> int:
        for tenant in self.tenants:
            await self.records.purge_tenant(tenant)
            await self.snapshots.purge_tenant(tenant)
        for tenant in self.tenants:
            _want(not await read_rows(tenant) and not await self.snapshots.list_all(tenant), "rows are left behind")
        return len(self.tenants)


# Gate → the checks it rests on, and the value it needs when they all pass.
_GATE_CHECKS: dict[str, tuple[Any, tuple[str, ...]]] = {
    "unauthorized_joins": (0, ("joins_need_permission",)),
    "tenant_leaks": (0, ("other_tenant_sees_nothing",)),
    "duplicate_amounts": (0, ("resend",)),
    "unsupported_settlement_claims": (0, ("claims_never_count", "negative_controls")),
    "replay_differences": (0, ("load", "replay_reversed")),
    "rewind_shown": (True, ("correct_and_rewind", "snapshot_verified")),
    "withdrawal_shown": (True, ("withdraw_then_resend",)),
    "deletion_shown": (True, ("erase_person", "purge")),
}


async def _run(name: str, step: Callable[[], Awaitable[int]]) -> dict[str, Any]:
    try:
        return {"check": name, "state": "pass", "compared": await step(), "detail": None}
    except Exception as exc:  # one broken step must not stop the others, least of all the purge
        return {"check": name, "state": "fail", "compared": 0,
                "detail": str(exc) if isinstance(exc, AssertionError) else type(exc).__name__}


def _gate_evidence(checks: list[dict[str, Any]], environment: str) -> dict[str, dict[str, Any]]:
    by_name = {c["check"]: c for c in checks}
    ref = f"rehearsal:{environment}:{sha256_digest(checks)[7:31]}"
    out: dict[str, dict[str, Any]] = {}
    for gate, (good, names) in _GATE_CHECKS.items():
        failed = sum(by_name[n]["state"] == "fail" for n in names)
        compared = sum(by_name[n]["compared"] for n in names)
        out[gate] = {"value": failed if type(good) is int else not failed, "checked": max(compared, failed),
                     "evidence_ref": ref, "basis": "synthetic"}
    if environment == "staging":
        out["staging_rehearsal"] = {"value": all(c["state"] == "pass" for c in checks), "evidence_ref": ref,
                                    "basis": "synthetic"}
    return out


async def rehearse(*, tenant: str = PREFIX) -> dict[str, Any]:
    """Run every step for a throwaway ``tenant`` (it must start with ``rehearsal``) and purge it at the end."""
    environment = os.environ.get("AETHER_ENV", "local").strip().lower()
    if environment.startswith("prod"):
        raise RehearsalRefused("the rehearsal writes and purges records, so it never runs in production")
    if not tenant.startswith(PREFIX):
        raise RehearsalRefused(f"a rehearsal tenant must start with '{PREFIX}'")
    run = _Rehearsal(tenant)
    for name in run.tenants:
        if await read_rows(name) or await run.snapshots.list_all(name):
            raise RehearsalRefused("this tenant already holds records, and the rehearsal would purge them")
    steps = (run.load, run.replay_reversed, run.resend, run.correct_and_rewind, run.snapshot_verified,
             run.withdraw_then_resend, run.other_tenant_sees_nothing, run.erase_person, run.joins_need_permission,
             run.claims_never_count, run.negative_controls)
    checks: list[dict[str, Any]] = []
    try:
        for step in steps:
            checks.append(await _run(step.__name__, step))
    finally:  # also when the run is cancelled
        checks.append(await _run("purge", run.purge))
    evidence = _gate_evidence(checks, environment)
    return {"environment": environment, "state": "pass" if all(c["state"] == "pass" for c in checks) else "fail",
            "checks": checks, "evidence": evidence, "gates": release_gates(evidence)}


def main() -> int:
    logging.disable(logging.INFO)  # the store logs every write to stdout, where the JSON goes
    try:
        result = asyncio.run(rehearse(tenant=f"{PREFIX}-{uuid.uuid4().hex[:12]}"))
    except RehearsalRefused as exc:
        print(json.dumps({"state": "refused", "reason": str(exc)}))
        return 1
    print(json.dumps(result, indent=2))
    return 0 if result["state"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())


__all__ = ["RehearsalRefused", "main", "rehearse"]
