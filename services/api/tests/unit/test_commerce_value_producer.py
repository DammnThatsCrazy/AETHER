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
async def test_partial_evidence_publishes_no_total(monkeypatch) -> None:
    async def partial(tenant_id, kind, subject_id):
        return {"payment_facts": [_fact("order", "10")], "evidence_truncated": True}

    written = []

    async def persist(results, **kwargs):
        written.extend(results)
        return {"recorded": len(results)}

    monkeypatch.setattr(producer, "_evidence", partial)
    monkeypatch.setattr("value.economic.computed_results.persist_computed_results", persist)
    await producer.materialize_subject_commerce_value("t-1", "entity", "e-1")
    # Only unavailable results, which supersede any earlier total for the scope.
    assert len(written) == 3
    assert all(r.value is None and r.status.value == "unavailable" for r in written)
    assert {r.lineage["unavailable_reason"] for r in written} == {"partial_evidence"}


@pytest.mark.asyncio
async def test_unusable_evidence_supersedes_an_earlier_total(monkeypatch) -> None:
    from value.economic.economic360_provider import RepositoryEconomicSourceReader
    from shared.intelligence_projections.contracts import ProjectionSubject

    facts = [_fact("order", "100")]

    async def evidence(tenant_id, kind, subject_id):
        return {"payment_facts": list(facts)}

    monkeypatch.setattr(producer, "_evidence", evidence)
    tenant = "t-supersede"
    subject = ProjectionSubject(kind="entity", id="e-supersede")
    reader = RepositoryEconomicSourceReader()

    await producer.materialize_subject_commerce_value(tenant, "entity", subject.id)
    before = await reader._computed_metric_records(tenant, subject)
    assert {r["_metric_name"]: r["amount"] for r in before}["net_value"] == 100.0

    facts.append(_fact("order", "20", "EUR"))  # no FX rate: no total is supportable
    await producer.materialize_subject_commerce_value(tenant, "entity", subject.id)
    after = await reader._computed_metric_records(tenant, subject)
    assert [r for r in after if r.get("amount") is not None] == []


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


@pytest.mark.asyncio
async def test_a_recompute_that_read_older_evidence_never_supersedes_newer_totals(monkeypatch) -> None:
    import asyncio

    from shared.intelligence_projections.contracts import ProjectionSubject
    from value.economic.economic360_provider import RepositoryEconomicSourceReader

    facts = [_fact("order", "100")]
    first_read, newer_written = asyncio.Event(), asyncio.Event()
    calls = {"n": 0}

    async def evidence(tenant_id, kind, subject_id):
        calls["n"] += 1
        snapshot = {"payment_facts": list(facts)}
        if calls["n"] == 1:
            # The first pass read the $100 order, then stalls until a newer
            # pass has persisted the refund that landed meanwhile.
            first_read.set()
            await asyncio.wait_for(newer_written.wait(), timeout=2)
        return snapshot

    monkeypatch.setattr(producer, "_evidence", evidence)
    tenant, subject = "t-race", ProjectionSubject(kind="entity", id="e-race")

    async def newer() -> None:
        await first_read.wait()
        facts.append(_fact("refund", "20"))
        await producer.materialize_subject_commerce_value(tenant, "entity", subject.id)
        newer_written.set()

    await asyncio.gather(producer.materialize_subject_commerce_value(tenant, "entity", subject.id), newer())

    records = await RepositoryEconomicSourceReader()._computed_metric_records(tenant, subject)
    current = {r["_metric_name"]: r["amount"] for r in records}
    assert current["refund_value"] == 20.0
    assert current["net_value"] == 80.0
