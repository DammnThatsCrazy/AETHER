"""Exact-ID reconciliation of purchase conversions to the commerce ledger."""

from __future__ import annotations

from shared.intelligence_projections.contracts import ProjectionSubject
from value.economic.economic360_provider import _reconcile_conversions_to_ledger

SUBJECT = ProjectionSubject(kind="entity", id="person_1")


def _ref(ref_id: str) -> dict:
    return {"id": ref_id, "type": "document", "source": "test", "uri": f"store://test/{ref_id}"}


def _fact(kind, fact_id, amount, currency="USD", *, order="ord_1", record=None, state=None):
    return {
        "kind": kind, "factId": fact_id, "commerceOrderRef": order, "amount": amount,
        "currency": currency, "sourceRecordId": record or fact_id, "lifecycleState": state,
        "evidenceRefs": [_ref(fact_id)],
    }


def _inventory(*records):
    return {"records": list(records), "completeness": "complete"}


def _purchase(order="ord_1", payment="pi_1", gross="42.50", refund=None, currency="USD"):
    return {
        "conversionId": f"conv_{order}", "conversionType": "purchase", "orderId": order,
        "paymentId": payment, "grossValue": gross, "refundValue": refund, "currency": currency,
        "evidenceRefs": [_ref(f"conv_{order}")],
    }


LEDGER = [
    _fact("order", "o1", "42.50"),
    _fact("payment", "p1", "42.50", record="pi_1", state="completed"),
]


def test_exact_ids_amount_and_currency_match():
    result, claims = _reconcile_conversions_to_ledger(SUBJECT, _inventory(_purchase()), LEDGER)
    assert [row["state"] for row in result["rows"]] == ["matched"]
    assert result["matchedCount"] == 1
    assert result["ledgerOrdersWithoutEconomicRecord"] == []
    assert [claim.kind for claim in claims] == ["purchase_conversion_reconciled_to_commerce_ledger"]
    assert {ref.id for ref in claims[0].evidenceRefs} == {"conv_ord_1", "o1", "p1"}


def test_row_without_exact_ids_is_not_matched():
    row = {**_purchase(), "paymentId": None}
    result, claims = _reconcile_conversions_to_ledger(SUBJECT, _inventory(row), LEDGER)
    assert result["rows"][0]["state"] == "no_exact_ledger_ids"
    assert not claims
    # The ledger order has no matched economic row, so it is listed.
    assert result["ledgerOrdersWithoutEconomicRecord"] == ["ord_1"]


def test_second_completed_payment_blocks_reconciliation():
    ledger = LEDGER + [_fact("payment", "p2", "42.50", record="onramp_1", state="completed")]
    result, claims = _reconcile_conversions_to_ledger(SUBJECT, _inventory(_purchase()), ledger)
    assert result["rows"][0]["state"] == "additional_completed_payment"
    assert result["reason"] == "purchase_conversion_additional_completed_payment"
    assert not claims


def test_amounts_are_never_converted_between_currencies():
    result, _ = _reconcile_conversions_to_ledger(
        SUBJECT, _inventory(_purchase(currency="EUR")), LEDGER
    )
    assert result["rows"][0]["state"] == "currency_mismatch"


def test_amount_and_refund_must_equal_the_ledger():
    result, _ = _reconcile_conversions_to_ledger(SUBJECT, _inventory(_purchase(gross="40.00")), LEDGER)
    assert result["rows"][0]["state"] == "amount_mismatch"
    ledger = LEDGER + [_fact("refund", "r1", "-5.00")]
    result, _ = _reconcile_conversions_to_ledger(SUBJECT, _inventory(_purchase()), ledger)
    assert result["rows"][0]["state"] == "refund_mismatch"
    result, claims = _reconcile_conversions_to_ledger(
        SUBJECT, _inventory(_purchase(refund="5.00")), ledger
    )
    assert result["rows"][0]["state"] == "matched" and claims


def test_missing_ledger_order_and_payment_are_named():
    result, _ = _reconcile_conversions_to_ledger(SUBJECT, _inventory(_purchase(order="ord_9")), LEDGER)
    assert result["rows"][0]["state"] == "ledger_order_missing"
    result, _ = _reconcile_conversions_to_ledger(SUBJECT, _inventory(_purchase(payment="pi_x")), LEDGER)
    assert result["rows"][0]["state"] == "ledger_payment_missing"


def test_ledger_order_without_a_conversion_is_listed_not_matched():
    ledger = LEDGER + [_fact("order", "o2", "10.00", order="ord_2")]
    result, claims = _reconcile_conversions_to_ledger(SUBJECT, _inventory(_purchase()), ledger)
    assert result["ledgerOrdersWithoutEconomicRecord"] == ["ord_2"]
    assert result["reason"] == "ledger_orders_without_purchase_conversion"
    assert len(claims) == 1


def test_a_superseded_order_revision_is_not_a_competing_amount():
    """The order was revised from 40.00 to 42.50; the current revision reconciles."""
    ledger = [_fact("order", "o0", "40.00")] + LEDGER
    meta = {
        "o0": {"providerOrderId": "shop_1", "sourceRevisionAt": "2026-11-01T10:00:00+00:00"},
        "o1": {"providerOrderId": "shop_1", "sourceRevisionAt": "2026-11-01T11:00:00+00:00"},
    }
    result, claims = _reconcile_conversions_to_ledger(SUBJECT, _inventory(_purchase()), ledger, meta)
    assert result["rows"][0]["state"] == "matched"
    assert claims
    # Without revision times the effective revision is undetermined.
    result, claims = _reconcile_conversions_to_ledger(SUBJECT, _inventory(_purchase()), ledger)
    assert result["rows"][0]["state"] == "ledger_order_amount_ambiguous"
    assert not claims


def test_a_ledger_conflict_blocks_reconciliation_even_when_amounts_agree():
    """Two provider orders share one reference and amount: the ledger rejects the association."""
    ledger = [_fact("order", "o2", "42.50")] + LEDGER
    meta = {
        "o1": {"providerOrderId": "shop_1", "conflictReason": "reference_maps_to_multiple_orders"},
        "o2": {"providerOrderId": "shop_2", "conflictReason": "reference_maps_to_multiple_orders"},
    }
    result, claims = _reconcile_conversions_to_ledger(SUBJECT, _inventory(_purchase()), ledger, meta)
    assert result["rows"][0]["state"] == "ledger_conflict"
    assert result["reason"] == "purchase_conversion_ledger_conflict"
    assert not claims
    # A conflict state on the rendered fact blocks it too.
    flagged = [dict(LEDGER[0], reconciliationState="conflict"), LEDGER[1]]
    result, claims = _reconcile_conversions_to_ledger(SUBJECT, _inventory(_purchase()), flagged)
    assert result["rows"][0]["state"] == "ledger_conflict" and not claims


def test_one_reference_naming_two_provider_orders_is_ambiguous():
    ledger = [_fact("order", "o2", "10.00")] + LEDGER
    meta = {"o1": {"providerOrderId": "shop_1"}, "o2": {"providerOrderId": "shop_2"}}
    result, _ = _reconcile_conversions_to_ledger(SUBJECT, _inventory(_purchase()), ledger, meta)
    assert result["rows"][0]["state"] == "ledger_order_amount_ambiguous"
