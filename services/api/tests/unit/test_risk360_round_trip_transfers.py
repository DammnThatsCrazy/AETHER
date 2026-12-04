"""Round-trip transfer cycles become transaction risk (Risk360 financial_contagion)."""

from __future__ import annotations

import asyncio

from intelligence.risk360.signals import signals_from_round_trip_transfers

NODES = ["A", "B", "C", "A"]


def _transfers(amounts=("100", "95", "90"), assets=("USD", "USD", "USD"), tenant="T"):
    times = ("2026-12-01T10:00:00+00:00", "2026-12-01T10:01:00+00:00", "2026-12-01T10:02:00+00:00")
    return [
        {"transfer_id": f"t{i}", "tenant_id": tenant, "from_entity_id": NODES[i],
         "to_entity_id": NODES[i + 1], "asset_id": assets[i], "amount": amounts[i], "occurred_at": times[i]}
        for i in range(3)
    ]


def test_each_entity_and_the_path_carry_the_measured_return_ratio():
    signals = signals_from_round_trip_transfers(NODES, _transfers(), tenant_id="T", path_id="p1")
    subjects = [(s.subject_kind, s.subject_id) for s in signals]
    assert subjects == [("entity", "A"), ("entity", "B"), ("entity", "C"), ("contagion_path", "p1")]
    for signal in signals:
        assert signal.risk_dimension == "transaction"
        assert signal.score == 0.9
        assert [(r.id, r.type, r.source, r.uri) for r in signal.evidence_refs] == [
            (f"t{i}", "transaction", "transfers", f"store://transfers/t{i}") for i in range(3)]


def test_mixed_assets_carry_no_score():
    signals = signals_from_round_trip_transfers(
        NODES, _transfers(assets=("USD", "EUR", "USD")), tenant_id="T", path_id="p1")
    assert signals and all(s.score is None for s in signals)


def test_non_cycles_and_inexact_transfers_yield_nothing():
    assert signals_from_round_trip_transfers(["A", "B", "C"], _transfers()[:2], tenant_id="T", path_id="p") == []
    assert signals_from_round_trip_transfers(NODES, _transfers(tenant="other"), tenant_id="T", path_id="p") == []
    assert signals_from_round_trip_transfers(NODES, _transfers(amounts=("100", "0", "90")),
                                             tenant_id="T", path_id="p") == []
    backwards = _transfers()
    backwards[0]["occurred_at"] = "2026-12-01T11:00:00+00:00"
    assert signals_from_round_trip_transfers(NODES, backwards, tenant_id="T", path_id="p") == []


def test_producer_assesses_cycle_subjects_and_skips_ambiguous_edges():
    from intelligence.risk360.assessment_producer import assess_round_trip_flow_paths
    from repositories.repos import TransferRepository

    async def run():
        repo = TransferRepository()
        for tid, a, b, amt in (("rt-a", "RA", "RB", "100"), ("rt-b", "RB", "RC", "95"),
                               ("rt-c", "RC", "RA", "90")):
            await repo.record_transfer(transfer_id=tid, tenant_id="T-rt", from_entity_id=a,
                                       to_entity_id=b, asset_id="USD", amount=amt)
        cycle = {"id": "p-rt", "tenant_id": "T-rt", "path_nodes": ["RA", "RB", "RC", "RA"],
                 "contains_cycle": True}
        straight = {"id": "p-st", "tenant_id": "T-rt", "path_nodes": ["RA", "RB", "RC"],
                    "contains_cycle": False}
        first = await assess_round_trip_flow_paths(tenant_id="T-rt", paths=[cycle, straight])
        await repo.record_transfer(transfer_id="rt-d", tenant_id="T-rt", from_entity_id="RA",
                                   to_entity_id="RB", asset_id="USD", amount="5")
        ambiguous = await assess_round_trip_flow_paths(tenant_id="T-rt", paths=[cycle])
        return first, ambiguous

    assert asyncio.run(run()) == (4, 0)


def test_a_feeder_prefix_is_cut_from_the_closed_cycle():
    from intelligence.risk360.assessment_producer import (
        _closed_cycle_suffix,
        assess_round_trip_flow_paths,
    )
    from repositories.repos import TransferRepository

    assert _closed_cycle_suffix(["X", "A", "B", "A"]) == ["A", "B", "A"]
    assert _closed_cycle_suffix(["A", "B", "A"]) == ["A", "B", "A"]
    assert _closed_cycle_suffix(["A", "B", "C"]) is None
    assert _closed_cycle_suffix(["A", "B", "B"]) is None

    async def run():
        repo = TransferRepository()
        for tid, a, b, amt in (("fx-x", "FX", "FA", "200"), ("fx-a", "FA", "FB", "100"),
                               ("fx-b", "FB", "FA", "90")):
            await repo.record_transfer(transfer_id=tid, tenant_id="T-fx", from_entity_id=a,
                                       to_entity_id=b, asset_id="USD", amount=amt)
        path = {"id": "p-fx", "tenant_id": "T-fx", "path_nodes": ["FX", "FA", "FB", "FA"],
                "contains_cycle": True}
        return await assess_round_trip_flow_paths(tenant_id="T-fx", paths=[path])

    # FA, FB and the path are assessed; the feeder FX is not on the cycle.
    assert asyncio.run(run()) == 3
