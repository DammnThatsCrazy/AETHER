"""Reported refunds and chargebacks adjust the exact canonical purchase."""

from __future__ import annotations

import pytest

from ingestion.silver.projectors.conversion_projector import (
    ConversionProjector,
    conversion_deduplication_key,
)
from value.economic.refund_adjustments import record_reported_adjustment

TENANT = "tenant-refund"


class _Conversions:
    def __init__(self, rows):
        self.rows = rows

    async def get_by_dedup_key(self, tenant_id, key):
        return next((r for r in self.rows if r["tenant_id"] == tenant_id and r["deduplication_key"] == key), None)


class _Adjustments:
    def __init__(self):
        self.rows = []

    async def append(self, row):
        self.rows.append(row)
        return row


def _purchase(user_id=None, **props):
    event = {"id": "evt-order", "type": "order_completed", "timestamp": "2026-11-24T09:03:00Z",
             "userId": user_id,
             "context": {"tenantId": TENANT}, "properties": {"currency": "USD", "revenue": 42.5, **props}}
    [row] = ConversionProjector().project(event).rows
    return {**row, "conversion_id": "conv-1"}


def _refund(event_type="order_refunded", **props):
    return {"id": "evt-refund", "type": event_type, "timestamp": "2026-11-24T09:30:00Z",
            "context": {"tenantId": TENANT},
            "properties": {"currency": "USD", "refund": 5, **props}}


@pytest.mark.asyncio
@pytest.mark.parametrize("keys", [
    {"commerceOrderRef": "shop:1"},
    {"orderId": "order-1"},
    {"commerceOrderRef": "shop:1", "orderId": "order-1"},
])
async def test_refund_adjusts_the_purchase_keyed_like_the_projector(keys):
    adjustments = _Adjustments()
    stored = await record_reported_adjustment(
        _refund(**keys), conversions=_Conversions([_purchase(**keys)]), adjustments=adjustments,
    )
    assert stored["conversion_id"] == "conv-1"
    assert stored["adjustment_type"] == "refund"
    assert stored["amount"] == "-5"
    assert stored["currency"] == "USD"
    assert stored["idempotency_key"] == "reported_adjustment:evt-refund"


@pytest.mark.asyncio
async def test_chargeback_is_its_own_adjustment_type():
    adjustments = _Adjustments()
    stored = await record_reported_adjustment(
        _refund("chargeback_observed", orderId="order-1", refund=None, amount="42.50"),
        conversions=_Conversions([_purchase(orderId="order-1")]), adjustments=adjustments,
    )
    assert (stored["adjustment_type"], stored["amount"]) == ("chargeback", "-42.50")


@pytest.mark.asyncio
@pytest.mark.parametrize("event", [
    _refund(),                                        # names no order
    _refund(orderId="order-2"),                       # another order
    _refund(orderId="order-1", currency="EUR"),       # different currency
    _refund(orderId="order-1", refund=0),             # no amount
    _refund(orderId="order-1", refund="abc"),         # unusable amount
    _refund("order_completed", orderId="order-1"),    # not an adjustment event
])
async def test_no_exact_purchase_writes_nothing(event):
    adjustments = _Adjustments()
    assert await record_reported_adjustment(
        event, conversions=_Conversions([_purchase(orderId="order-1")]), adjustments=adjustments,
    ) is None
    assert adjustments.rows == []


def test_dedup_key_matches_projector_output():
    row = _purchase(commerceOrderRef="shop:1")
    assert row["deduplication_key"] == conversion_deduplication_key(
        TENANT, "purchase", {"commerceOrderRef": "shop:1"}, None)


@pytest.mark.asyncio
async def test_a_stored_chargeback_is_assessed_with_the_purchase_value(monkeypatch):
    calls = []

    async def assess(**kwargs):
        calls.append(kwargs)

    monkeypatch.setattr(
        "intelligence.risk360.assessment_producer.assess_reported_chargeback", assess,
    )
    event = {**_refund("chargeback_observed", orderId="order-1", refund=None, amount=7.5), "userId": "buyer-1"}
    stored = await record_reported_adjustment(
        event, conversions=_Conversions([_purchase("buyer-1", orderId="order-1")]), adjustments=_Adjustments(),
    )
    [call] = calls
    assert call["user_id"] == "buyer-1" and call["adjustment"] is stored
    assert float(call["purchase_amount"]) == 42.5


@pytest.mark.asyncio
async def test_refunds_are_not_assessed_as_payment_risk(monkeypatch):
    async def assess(**kwargs):  # pragma: no cover - must not be reached
        raise AssertionError("refund assessed")

    monkeypatch.setattr(
        "intelligence.risk360.assessment_producer.assess_reported_chargeback", assess,
    )
    event = {**_refund(orderId="order-1"), "userId": "buyer-1"}
    assert await record_reported_adjustment(
        event, conversions=_Conversions([_purchase(orderId="order-1")]), adjustments=_Adjustments(),
    ) is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("reporter", [None, "buyer-1"])
async def test_the_assessed_buyer_is_the_purchase_owner(monkeypatch, reporter):
    calls = []

    async def assess(**kwargs):
        calls.append(kwargs)

    monkeypatch.setattr("intelligence.risk360.assessment_producer.assess_reported_chargeback", assess)
    event = {**_refund("chargeback_observed", orderId="order-1", refund=None, amount=7.5), "userId": reporter}
    await record_reported_adjustment(
        event, conversions=_Conversions([_purchase("buyer-1", orderId="order-1")]), adjustments=_Adjustments(),
    )
    assert [call["user_id"] for call in calls] == ["buyer-1"]


@pytest.mark.asyncio
@pytest.mark.parametrize("owner, reporter", [("buyer-1", "someone-else"), (None, "buyer-1")])
async def test_a_chargeback_not_bound_to_the_purchase_owner_assesses_no_one(monkeypatch, owner, reporter):
    async def assess(**kwargs):  # pragma: no cover - must not be reached
        raise AssertionError("assessed a person who is not the purchase's buyer")

    monkeypatch.setattr("intelligence.risk360.assessment_producer.assess_reported_chargeback", assess)
    event = {**_refund("chargeback_observed", orderId="order-1", refund=None, amount=7.5), "userId": reporter}
    stored = await record_reported_adjustment(
        event, conversions=_Conversions([_purchase(owner, orderId="order-1")]), adjustments=_Adjustments(),
    )
    assert stored is not None  # the revenue adjustment itself is still recorded


@pytest.mark.asyncio
async def test_a_replayed_chargeback_reuses_the_persisted_adjustment(monkeypatch):
    from journeys.measurement.repositories import adjustment_repo

    calls = []

    async def assess(**kwargs):
        calls.append(kwargs["adjustment"]["adjustment_id"])

    async def no_pool(self):
        return None

    monkeypatch.setattr("intelligence.risk360.assessment_producer.assess_reported_chargeback", assess)
    monkeypatch.setattr(adjustment_repo.AdjustmentRepository, "_pool", no_pool)
    monkeypatch.setattr(adjustment_repo, "_local_store", {})
    repo = adjustment_repo.AdjustmentRepository()
    conversions = _Conversions([_purchase("buyer-1", orderId="order-1")])
    for _ in range(2):
        event = {**_refund("chargeback_observed", orderId="order-1", refund=None, amount=7.5), "userId": "buyer-1"}
        await record_reported_adjustment(event, conversions=conversions, adjustments=repo)
    assert len(adjustment_repo._local_store) == 1
    assert len(calls) == 2 and calls[0] == calls[1]


@pytest.mark.asyncio
async def test_a_provider_confirmed_purchase_passes_its_canonical_owner(monkeypatch):
    from value.economic.commerce_conversion_producer import COMMERCE_CONVERSION_SOURCE

    calls = []

    async def assess(**kwargs):
        calls.append(kwargs)

    monkeypatch.setattr("intelligence.risk360.assessment_producer.assess_reported_chargeback", assess)
    purchase = {**_purchase("ent-1", orderId="order-1"), "conversion_source": COMMERCE_CONVERSION_SOURCE}
    event = {**_refund("chargeback_observed", orderId="order-1", refund=None, amount=7.5), "userId": "buyer-1"}
    await record_reported_adjustment(event, conversions=_Conversions([purchase]), adjustments=_Adjustments())
    [call] = calls
    assert (call["entity_id"], call["user_id"], call["reporter_user_id"]) == ("ent-1", None, "buyer-1")
