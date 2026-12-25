"""The append-only store: revisions, withdrawal, erasure, retention and tenant isolation."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from intelligence.work_evidence import store as work_evidence
from intelligence.work_evidence.economics import engine, store, synthetic
from intelligence.work_evidence.economics.contracts import parse_record

from .conftest import raw

pytestmark = pytest.mark.asyncio


async def load(tenant: str, rows=None, **options) -> list[tuple[str, int]]:
    repo = store.EconomicRecordRepository()
    return [await repo.append(tenant, parse_record(r), **options) for r in (raw() if rows is None else rows)]


async def digest(tenant: str) -> str:
    rows = store.standing(await store.read_rows(tenant))
    return engine.project(engine.build_cut(store.as_records(rows), tenant=tenant, start=synthetic.START))["digest"]


def sale(**changes):
    row = next(r for r in raw() if r["kind"] == "line" and r["line_kind"] == "sale")
    return {**row, **changes}


async def test_the_same_records_in_any_order_give_the_same_digest():
    await load("a")
    await load("b", list(reversed(raw())))
    assert await digest("a") == await digest("b")


async def test_sending_a_record_again_changes_nothing():
    await load("a", [sale()])
    assert await load("a", [sale()]) == [("unchanged", 1)]
    assert len(await store.read_rows("a")) == 1


async def test_a_changed_record_needs_a_reason_and_keeps_its_history():
    changed = sale(money={"amount": "5", "asset": "USD", "decimals": 2})
    await load("a", [sale()])
    with pytest.raises(store.EconomicConflict):
        await load("a", [changed])
    assert await load("a", [changed], correction_reason="wrong amount") == [("corrected", 2)]
    assert await load("a", [sale()]) == [("superseded", 2)]
    assert [r["revision"] for r in await store.EconomicRecordRepository().revisions("a", "line", changed["record_id"])
            ] == [1, 2]


async def test_a_correction_can_bring_back_an_earlier_value():
    await load("a", [sale()])
    await load("a", [sale(money={"amount": "5", "asset": "USD", "decimals": 2})], correction_reason="a typing mistake")
    assert await load("a", [sale()], correction_reason="it was right before") == [("corrected", 3)]
    [now] = store.standing(await store.read_rows("a"))
    assert now["body"]["money"] == sale()["money"]


async def test_the_store_answers_what_was_known_then():
    early, late = "2026-04-01T00:00:00+00:00", "2026-04-09T00:00:00+00:00"
    await load("a", [sale()], recorded_at=early)
    await load("a", [sale(money={"amount": "5", "asset": "USD", "decimals": 2})], correction_reason="x",
               recorded_at=late)
    rows = await store.read_rows("a")
    assert store.standing(rows, datetime(2026, 4, 2, tzinfo=timezone.utc))[0]["revision"] == 1
    assert store.standing(rows)[0]["revision"] == 2
    assert store.standing(rows, datetime(2026, 3, 1, tzinfo=timezone.utc)) == []


async def test_a_withdrawn_record_does_not_come_back_and_its_content_is_gone():
    await load("a", [sale()])
    repo = store.EconomicRecordRepository()
    assert await repo.withdraw("a", "line", sale()["record_id"], "sent by mistake") == 2
    assert await load("a", [sale()]) == [("withdrawn", 2)]
    assert await load("a", [sale()], correction_reason="again") == [("withdrawn", 2)]
    rows = await store.read_rows("a")
    assert store.standing(rows) == []
    assert store.standing(rows, datetime(2020, 1, 1, tzinfo=timezone.utc)) == []
    assert all(r["body"] is None and r["digest"] is None for r in rows)


async def test_tenants_never_share_a_record():
    await load("a", [sale()])
    assert await store.read_rows("b") == []
    assert await store.EconomicRecordRepository().withdraw("b", "line", sale()["record_id"], "x") is None
    assert (await load("b", [sale(money={"amount": "5", "asset": "USD", "decimals": 2})])) == [("stored", 1)]


async def _kept(tenant: str, scope=None) -> dict:
    rows = store.standing(await store.read_rows(tenant))
    cut = engine.build_cut(store.as_records(rows), tenant=tenant, start=synthetic.START)
    result = engine.project(cut, [scope] if scope else None)
    return await store.keep_snapshot(tenant, rows, {"start": synthetic.START, "scope": scope}, result)


async def test_erasing_a_person_removes_them_everywhere_and_totals_still_add_up():
    await load("a")
    actor = next(r["actor_ref"] for r in raw() if r["kind"] == "mandate" and r["actor_kind"] == "human")
    before = engine.project(engine.build_cut(store.as_records(store.standing(await store.read_rows("a"))),
                                             tenant="a", start=synthetic.START))
    kept = await _kept("a", f"actor/{actor}")
    assert await work_evidence.erase_subject_refs("a", [actor]) > 0

    rows = await store.read_rows("a")
    assert f'"{actor}"' not in repr(rows).replace("'", '"')
    snapshot = await store.EconomicSnapshotRepository().get("a", kept["snapshot_id"])
    assert snapshot["state"] == "erased" and snapshot["result"] is None
    assert actor not in repr({k: v for k, v in snapshot.items() if k != "manifest"})
    after = engine.project(engine.build_cut(store.as_records(store.standing(rows)), tenant="a", start=synthetic.START))
    assert after["views"][synthetic.GROUP]["periods"] == before["views"][synthetic.GROUP]["periods"]


async def test_sending_the_original_again_does_not_bring_an_erased_person_back():
    await load("a")
    actor = next(r["actor_ref"] for r in raw() if r["kind"] == "mandate")
    await work_evidence.erase_subject_refs("a", [actor])
    outcomes = {o for o, _ in await load("a")}
    assert outcomes == {"unchanged"}
    mandates = [r for r in raw() if r["kind"] == "mandate"]
    await load("a", [{**m, "cap": None} for m in mandates], correction_reason="no cap")
    held = [r["body"]["actor_ref"] for r in await store.read_rows("a") if r["kind"] == "mandate"]
    assert actor not in held


async def test_offboarding_deletes_both_tables_for_that_tenant_only():
    await load("a")
    await load("b")
    await _kept("a")
    counts = await work_evidence.erase_tenant("a")
    assert set(work_evidence.TABLES) == set(counts)
    assert counts["work_evidence_economic_records"] == len(raw())
    assert await store.read_rows("a") == [] and len(await store.read_rows("b")) == len(raw())


def rights(days):
    return {"kind": "rights", "record_id": "use", "source_system": "t", "source_ref": "r", "purpose": "reconciliation",
            "granted_by": "user:1", "valid_from": synthetic.START, "retention_days": days}


async def test_retention_deletes_old_records_and_empties_what_used_them():
    old, now = "2026-01-05T00:00:00+00:00", datetime(2026, 6, 1, tzinfo=timezone.utc)
    await load("keeps", recorded_at=old)
    await load("a", recorded_at=old)
    kept = await _kept("a")
    assert await store.purge_expired(now) == 0  # no retention set, so nothing goes
    await load("a", [rights(30)], recorded_at=old)
    await load("a", [sale(record_id="new", operation="new", source_ref="new")], recorded_at=now.isoformat())
    assert await store.purge_expired(now) == len(raw())
    assert sorted(r["natural_id"] for r in await store.read_rows("a")) == ["new", "use"]
    assert (await store.EconomicSnapshotRepository().get("a", kept["snapshot_id"]))["state"] == "expired"
    assert len(await store.read_rows("keeps")) == len(raw())


async def test_retention_keeps_a_withdrawal_so_a_replay_stays_out():
    old = "2026-01-05T00:00:00+00:00"
    await load("a", [sale(), rights(1)], recorded_at=old)
    await store.EconomicRecordRepository().withdraw("a", "line", sale()["record_id"], "x", recorded_at=old)
    await store.purge_expired(datetime(2026, 6, 1, tzinfo=timezone.utc))
    assert await load("a", [sale()]) == [("withdrawn", 2)]


async def test_a_legal_hold_stops_retention(monkeypatch):
    from shared.storage.lifecycle import StorageLifecycle

    async def held(self, tenant_id, resource_type, subject_ref=None):
        return {"hold_id": "h"} if resource_type == store.TABLES[0] else None

    monkeypatch.setattr(StorageLifecycle, "active_hold", held)
    await load("a", [sale(), rights(1)], recorded_at="2026-01-05T00:00:00+00:00")
    assert await store.purge_expired(datetime.now(timezone.utc) + timedelta(days=900)) == 0


async def test_a_legal_hold_on_either_table_covers_the_erasure_plane():
    assert set(store.TABLES) <= set(work_evidence.held_tables())


async def test_an_outside_supplier_who_is_a_person_is_erased_and_stays_erased():
    person = "user:freelancer-123"
    hire = next(r for r in raw() if r.get("line_kind") == "hire")
    rows = [{**r, "supplier": person} if r.get("operation") == hire["operation"] else r for r in raw()]
    await load("a", rows)
    assert await work_evidence.erase_subject_refs("a", [person]) == 1
    assert {o for o, _ in await load("a", rows)} == {"unchanged"}
    assert person not in repr(await store.read_rows("a"))


# References that never name a person: ids of records, jobs, rules and networks.
NOT_A_PERSON = {
    "record_id", "source_system", "source_ref", "parent_mandate", "grant_id", "deployment_ref", "project_ref",
    "allowed_networks", "policy_version", "network", "mandate", "parent_order", "task_ref", "attempt_id", "operation",
    "order", "original", "category", "credit_pool", "quantity_unit", "protocol", "instrument", "tx_ref", "position",
    "replaces", "run_ref", "signal_kind", "case_id",
    "purpose", "code_digest", "peer"}  # ``peer`` is another workspace


def test_every_reference_is_either_erasable_or_known_not_to_name_a_person():
    from typing import get_args

    from intelligence.work_evidence.economics import contracts

    for record in get_args(get_args(contracts.Record)[0]):
        kind = get_args(record.model_fields["kind"].annotation)[0]
        refs = {n for n, f in record.model_fields.items()
                if "[^" in repr(f)}
        assert refs - NOT_A_PERSON == set(contracts.PERSON_FIELDS.get(kind, ())), kind
