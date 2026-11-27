"""Tenant-side computed commerce value per subject."""

from __future__ import annotations

import pytest

from value.economic import commerce_value_producer as producer


def _fact(kind: str, amount: str, currency: str = "USD", *, ref: str = "ref-1", **extra) -> dict:
    return {"kind": kind, "amount": amount, "currency": currency, "commerceOrderRef": ref, **extra}


def test_totals_sum_orders_and_refunds_and_ignore_settling_payments() -> None:
    totals = producer.commerce_value_totals([
        _fact("order", "42.50"), _fact("order", "7.50", ref="ref-2"), _fact("payment", "42.50"),
        _fact("refund", "5.00", sourceRecordId="re-1"), _fact("settlement", "42.50"),
    ])
    assert totals == {"gross": producer.Decimal("50.00"), "refunds": producer.Decimal("5.00"),
                      "net": producer.Decimal("45.00"), "orders": 2}


@pytest.mark.parametrize("facts", [
    [_fact("order", "10", "EUR")],          # no FX rate is invented
    [_fact("order", "not-a-number")],
    [_fact("payment", "10")],               # no admitted order: nothing to value
    [],
    # Divergent revisions with no strictly latest source time: value undetermined.
    [_fact("order", "100", sourceRevisionAt="2026-01-01T00:00:00Z"),
     _fact("order", "120", sourceRevisionAt="2026-01-01T00:00:00Z")],
    [_fact("order", "100"), _fact("order", "120", sourceRevisionAt="2026-01-02T00:00:00Z")],
    [_fact("order", "100", conflictReason="reference_maps_to_multiple_orders")],
    [_fact("order", "100"), _fact("refund", "5", sourceRecordId="re-1"),
     _fact("refund", "6", sourceRecordId="re-1")],
    [_fact("order", "100"), _fact("adjustment", "5")],   # not a kind the ledger defines
])
def test_totals_write_nothing_without_complete_usd_orders(facts) -> None:
    assert producer.commerce_value_totals(facts) is None


def test_revisions_of_one_order_count_once_at_the_latest_source_revision() -> None:
    totals = producer.commerce_value_totals([
        _fact("order", "100", revisionId="r1", sourceRevisionAt="2026-01-01T00:00:00Z"),
        _fact("order", "120", revisionId="r2", sourceRevisionAt="2026-01-02T00:00:00Z"),
    ])
    assert totals["gross"] == producer.Decimal("120") and totals["orders"] == 1


def test_identical_revision_snapshots_are_one_order() -> None:
    totals = producer.commerce_value_totals([_fact("order", "100"), _fact("order", "100.00")])
    assert totals["gross"] == producer.Decimal("100") and totals["orders"] == 1


def test_ledger_refund_facts_reduce_net_once_per_refund_id() -> None:
    totals = producer.commerce_value_totals([
        _fact("order", "100"),
        _fact("refund", "20", sourceRecordId="re-1"), _fact("refund", "20", sourceRecordId="re-1"),
    ])
    assert totals["refunds"] == producer.Decimal("20") and totals["net"] == producer.Decimal("80")


@pytest.mark.asyncio
async def test_partial_evidence_writes_no_result(monkeypatch) -> None:
    async def partial(tenant_id, kind, subject_id):
        return {"payment_facts": [_fact("order", "10")], "evidence_truncated": True}

    written = []

    async def persist(results, **kwargs):  # pragma: no cover - must not be called
        written.append(results)

    monkeypatch.setattr(producer, "_evidence", partial)
    monkeypatch.setattr("value.economic.computed_results.persist_computed_results", persist)
    assert await producer.materialize_subject_commerce_value("t-1", "entity", "e-1") is None
    assert written == []


@pytest.mark.asyncio
async def test_complete_evidence_persists_gross_refunds_and_net_for_the_subject(monkeypatch) -> None:
    async def complete(tenant_id, kind, subject_id):
        return {"payment_facts": [_fact("order", "42.50"), _fact("refund", "2.50", sourceRecordId="re-1")],
                "join_basis": "explicit_canonical_profile_scoped_activity_commerce_order_ref"}

    captured = {}

    async def persist(results, *, tenant_id, **kwargs):
        captured["results"] = results
        captured["tenant_id"] = tenant_id
        return {"recorded": len(results)}

    monkeypatch.setattr(producer, "_evidence", complete)
    monkeypatch.setattr("value.economic.computed_results.persist_computed_results", persist)

    assert await producer.materialize_subject_commerce_value("t-1", "entity", "e-1") == {"recorded": 3}
    by_definition = {r.definition_id: r for r in captured["results"]}
    assert {k: producer.Decimal(str(v.value)) for k, v in by_definition.items()} == {
        "measurement.gross_value": producer.Decimal("42.50"), "measurement.refunds": producer.Decimal("2.50"),
        "measurement.net_value": producer.Decimal("40.00")}
    for result in captured["results"]:
        assert result.currency == "USD" and result.tenant_id == "t-1"
        assert result.dimensions["subject_type"] == "entity" and result.dimensions["subject_id"] == "e-1"
