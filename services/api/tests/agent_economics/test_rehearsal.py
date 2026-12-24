"""The rehearsal runs the real store end to end, reports a break, and always cleans up."""
from __future__ import annotations

import json

import pytest

from intelligence.work_evidence.economics import rehearsal, synthetic
from intelligence.work_evidence.economics.contracts import parse_record
from intelligence.work_evidence.economics.store import EconomicRecordRepository, EconomicSnapshotRepository


async def _left_behind() -> list[str]:
    return [*await EconomicRecordRepository().distinct_tenant_ids(),
            *await EconomicSnapshotRepository().distinct_tenant_ids()]


async def test_every_check_passes_and_nothing_is_left_behind():
    out = await rehearsal.rehearse(tenant="rehearsal-t1")
    assert [c for c in out["checks"] if c["state"] != "pass"] == []
    assert out["state"] == "pass" and all(c["compared"] > 0 for c in out["checks"])
    assert await _left_behind() == []


async def test_it_feeds_the_technical_gates_and_no_others():
    out = await rehearsal.rehearse(tenant="rehearsal-t2")
    met = {g["id"] for g in out["gates"]["gates"] if g["state"] == "met"}
    assert met == set(out["evidence"]) == {
        "unauthorized_joins", "tenant_leaks", "duplicate_amounts", "unsupported_settlement_claims",
        "replay_differences", "rewind_shown", "withdrawal_shown", "deletion_shown"}
    assert out["gates"]["state"] == "blocked"


async def test_a_store_that_brings_back_a_withdrawn_record_fails(monkeypatch):
    async def nothing(self, tenant_id, kind, record_id, reason, *, recorded_at=None):
        return None

    monkeypatch.setattr(EconomicRecordRepository, "withdraw", nothing)
    out = await rehearsal.rehearse(tenant="rehearsal-t3")
    assert out["state"] == "fail"
    assert next(g for g in out["gates"]["gates"] if g["id"] == "withdrawal_shown")["state"] == "not_met"
    assert await _left_behind() == []


async def test_a_store_that_leaks_to_another_tenant_fails(monkeypatch):
    real = rehearsal.read_rows

    async def leaky(tenant_id):
        return await real(tenant_id.replace("-other", "-main"))

    monkeypatch.setattr(rehearsal, "read_rows", leaky)
    out = await rehearsal.rehearse(tenant="rehearsal-t4")
    assert next(g for g in out["gates"]["gates"] if g["id"] == "tenant_leaks")["state"] == "not_met"


async def test_it_never_touches_a_tenant_that_holds_records():
    repo = EconomicRecordRepository()
    await repo.append("rehearsal-real-main", parse_record(synthetic.records()[0]))
    with pytest.raises(rehearsal.RehearsalRefused):
        await rehearsal.rehearse(tenant="rehearsal-real")
    assert await _left_behind() == ["rehearsal-real-main"]
    with pytest.raises(rehearsal.RehearsalRefused):
        await rehearsal.rehearse(tenant="customer")


@pytest.mark.parametrize("name", ["production", " PROD "])
def test_it_refuses_to_run_in_production(name, monkeypatch, capsys):
    monkeypatch.setenv("AETHER_ENV", name)
    assert rehearsal.main() == 1
    assert json.loads(capsys.readouterr().out)["state"] == "refused"


async def test_a_staging_run_counts_as_the_staging_rehearsal(monkeypatch):
    monkeypatch.setenv("AETHER_ENV", "staging")
    out = await rehearsal.rehearse(tenant="rehearsal-t5")
    assert next(g for g in out["gates"]["gates"] if g["id"] == "staging_rehearsal")["state"] == "met"
