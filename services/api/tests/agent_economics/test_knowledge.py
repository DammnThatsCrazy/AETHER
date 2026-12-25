"""The evidence time machine: what was known, what arrived since, and what it changed."""
from __future__ import annotations

import pytest

from intelligence.work_evidence.economics import engine, knowledge, store
from intelligence.work_evidence.economics.contracts import parse_record
from intelligence.work_evidence.economics.synthetic import GROUP, START, day

from .conftest import raw

T = "tenant-a"
EARLY, THEN, LATE, NOW = day(100), day(101), day(110), day(120)
PARAMS = {"start": START, "periods": 3, "days": 30, "unit": "USD", "decimals": 2}


async def load(rows, recorded_at=EARLY, reason=None):
    repo = store.EconomicRecordRepository()
    for row in rows:
        await repo.append(T, parse_record(row), recorded_at=recorded_at, correction_reason=reason)


def pick(rows, record_id):
    return next(r for r in rows if r["record_id"] == record_id and r["kind"] in ("line", "coverage"))


async def compare(scope=GROUP, then=THEN, now=NOW):
    return knowledge.compare(await store.read_rows(T), tenant=T, scope=scope, then=then, now=now, start=START)


def names(result):
    return [(b["record_id"], b["change"], b["restores"]) for b in result["because"]]


async def test_nothing_new_changes_nothing():
    await load(raw())
    got = await compare()
    assert (got["changed"], got["because"], got["withdrawn"]) == (False, [], 0)


async def test_a_late_receipt_changes_the_answer_and_is_named():
    rows = raw()
    receipt = pick(rows, "client-2")
    await load([r for r in rows if r is not receipt])
    await load([receipt], LATE)
    got = await compare()
    last = got["periods"][-1]
    assert (last["then"]["state"], last["now"]["state"]) == ("shortfall", "covered")
    assert last["changed"] == ["state", "independent", "margin"] and got["periods"][0]["changed"] == []
    assert names(got) == [("client-2", "added", True)]
    assert (await compare(then=LATE))["changed"] is False  # known from the moment it was recorded


async def test_a_correction_carries_its_reason():
    rows = raw()
    await load(rows)
    bill = pick(rows, "hosting-2")
    await load([{**bill, "money": {**bill["money"], "amount": "9000"}}], LATE, "The first bill left out a server.")
    got = await compare()
    assert names(got) == [("hosting-2", "corrected", True)]
    assert (got["because"][0]["revision"], got["because"][0]["correction_reason"]) == (
        2, "The first bill left out a server.")


async def test_records_that_do_not_matter_to_the_scope_are_left_out():
    rows = raw()
    late = [pick(rows, "client-2"), pick(rows, "tools-2")]
    await load([r for r in rows if r not in late])
    await load(late, LATE)
    assert names(await compare("mandate/desk")) == [("client-2", "added", True)]
    # Neither one alone brings the group's earlier answer back.
    assert names(await compare()) == [("client-2", "added", False), ("tools-2", "added", False)]


async def test_two_copies_of_a_late_receipt_are_both_named():
    rows = raw()
    receipt = pick(rows, "client-2")
    await load([r for r in rows if r is not receipt])
    await load([receipt, {**receipt, "record_id": "webhook", "source_ref": "webhook"}], LATE)
    assert names(await compare()) == [("client-2", "added", False), ("webhook", "added", False)]


async def test_arrival_order_does_not_change_the_reading():
    rows = raw()
    late = [pick(rows, "client-2"), pick(rows, "audit-2")]
    await load([r for r in rows if r not in late][::-1])
    await load(late[::-1], LATE)
    held = await store.read_rows(T)
    options = {"tenant": T, "scope": GROUP, "then": THEN, "now": NOW, "start": START}
    assert knowledge.compare(held, **options) == knowledge.compare(held[::-1], **options)


async def test_a_late_withdrawal_leaves_both_readings_and_is_only_counted():
    rows = raw()
    await load(rows)
    repo = store.EconomicRecordRepository()
    await repo.withdraw(T, "line", "client-2", "secret reason", recorded_at=LATE)
    await load([pick(rows, "client-2")], NOW)  # a replay does not bring it back
    got = await compare(now=None)
    assert (got["changed"], got["withdrawn"], got["because"]) == (False, 1, [])
    assert got["periods"][-1]["then"]["independent"] == "2000"
    assert "client-2" not in str(got) and "secret" not in str(got)


async def test_a_scope_that_did_not_exist_yet_has_no_earlier_answer():
    await load(raw(), LATE)
    got = await compare("mandate/desk")
    assert got["coverage_then"] is None and got["periods"][0]["then"] is None and got["changed"]


async def test_unknown_scopes_and_reversed_times_are_refused():
    await load(raw())
    with pytest.raises(KeyError, match="scope_not_found"):
        await compare("mandate/none")
    with pytest.raises(ValueError, match="then_is_after_now"):
        await compare(then=NOW, now=THEN)


async def test_records_beyond_the_limit_are_counted_as_not_tested(monkeypatch):
    monkeypatch.setattr(knowledge, "MAX_TESTED", 1)
    rows = raw()
    late = [pick(rows, "client-2"), pick(rows, "client-1")]
    await load([r for r in rows if r not in late])
    await load(late, LATE)
    got = await compare()
    assert (len(got["because"]), got["not_tested"]) == (1, 1)


# ---- snapshots

async def keep(scope=None):
    rows = store.standing(await store.read_rows(T))
    cut = engine.build_cut(store.as_records(rows), tenant=T, **PARAMS)
    result = engine.project(cut) if scope is None else engine.project(cut, [scope])
    return await store.keep_snapshot(T, rows, {**PARAMS, "scope": scope}, result)


async def verify(snapshot):
    row = await store.EconomicSnapshotRepository().get(T, snapshot["snapshot_id"])
    return knowledge.verify_snapshot(row, await store.read_rows(T))


@pytest.mark.parametrize("scope", [None, GROUP])
async def test_a_kept_result_is_rebuilt_from_its_own_revisions(scope):
    rows = raw()
    await load(rows)
    kept = await keep(scope)
    bill = pick(rows, "hosting-2")
    await load([{**bill, "money": {**bill["money"], "amount": "9000"}}], LATE, "Corrected.")
    got = await verify(kept)
    assert (got["state"], got["rebuilt_digest"]) == ("matches", kept["digest"])


async def test_a_changed_result_or_digest_differs():
    await load(raw())
    kept = await keep(GROUP)
    rows = await store.read_rows(T)
    assert knowledge.verify_snapshot({**kept, "digest": "sha256:0"}, rows)["state"] == "differs"
    edited = {**kept, "result": {**kept["result"], "unit": "EUR"}}
    assert knowledge.verify_snapshot(edited, rows)["state"] == "differs"


async def test_a_withdrawn_record_stops_the_rebuild():
    await load(raw())
    kept = await keep()
    await store.EconomicRecordRepository().withdraw(T, "line", "client-2", "asked to")
    await store.empty_snapshots(T, ["line|client-2"], "withdrawn")
    got = await verify(kept)
    assert got["state"] == "cannot_rebuild" and [(w["code"], w["count"]) for w in got["why"]] == [("withdrawn", 1)]
    assert "client-2" not in str(got)


async def test_erased_and_missing_records_stop_the_rebuild():
    await load(raw())
    kept = await keep()
    await store.erase_economic_refs(T, {"client-a"})
    assert [w["code"] for w in (await verify(kept))["why"]] == ["erased"]
    rows = [r for r in await store.read_rows(T) if r["key"] != "line|hosting-0" and not r.get("subject_erased")]
    assert {w["code"] for w in knowledge.verify_snapshot(kept, rows)["why"]} == {"missing"}


async def test_a_payment_the_network_took_back_is_named():
    await load(raw())
    sale = pick(raw(), "client-2")
    await load([{"kind": "route_leg", "record_id": "leg", "source_system": "chain", "source_ref": "leg",
                 "verification": "verified", "operation": sale["operation"], "leg": "destination_payout",
                 "network": "base", "protocol": "direct", "tx_ref": "0x1", "at": sale["at"], "state": "reorged"}], LATE)
    got = await compare()
    assert got["changed"] and names(got) == [("leg", "added", True)]


async def test_an_account_that_ends_a_payers_independence_is_named():
    await load(raw())
    sale = pick(raw(), "client-2")
    await load([{"kind": "account_link", "record_id": "own", "source_system": "p", "source_ref": "own",
                 "verification": "verified", "account_ref": sale["payer"], "network": "base", "role": "payer",
                 "valid_from": START, "actor_ref": "team", "proof": "provider_record"}], LATE)
    got = await compare()
    assert got["changed"] and names(got) == [("own", "added", True)]


async def test_a_result_kept_after_an_erasure_can_still_be_checked():
    await load(raw())
    await store.erase_economic_refs(T, {"client-a"})
    assert (await verify(await keep()))["state"] == "matches"
