"""The generic SDK ``conversion`` event becomes a canonical conversion.

It is client-observed (authority 50, below commerce webhooks), keeps the
reported value and currency, and is persisted through the same
ConversionRepository path (FX normalization + authority ranking) as
``order_completed``.
"""

from __future__ import annotations

import json
from pathlib import Path

from ingestion.silver.dispatcher import _ALL_PROJECTORS
from ingestion.silver.projectors.conversion_projector import ConversionProjector

ROOT = Path(__file__).resolve().parents[4]


def _event(**props):
    return {
        "type": "conversion",
        "id": "evt-conv-1",
        "userId": "user-1",
        "timestamp": "2026-11-21T10:00:00Z",
        "context": {"tenantId": "t-conv"},
        "properties": props,
    }


def test_generic_conversion_projects_value_and_currency():
    result = ConversionProjector().project(
        _event(value=42.5, currency="eur", conversion_name="newsletter_upgrade")
    )
    assert not result.skipped
    row = result.rows[0]
    assert result.table == "canonical_conversions"
    assert row["conversion_type"] == "conversion"
    assert row["conversion_source"] == "conversion"
    assert row["gross_value"] == "42.5"
    assert row["currency"] == "EUR"
    assert row["authority_rank"] == 50
    assert row["conversion_name"] == "newsletter_upgrade"


def test_order_completed_still_outranks_a_generic_conversion():
    order = ConversionProjector().project({**_event(revenue=10, order_id="o-1"), "type": "order_completed"})
    generic = ConversionProjector().project(_event(value=10, order_id="o-1"))
    assert order.rows[0]["authority_rank"] > generic.rows[0]["authority_rank"]


def test_dispatcher_routes_conversion_and_registry_declares_projection():
    assert any("conversion" in projector.handles for projector in _ALL_PROJECTORS)
    registry = json.loads((ROOT / "packages/shared/contracts/event-registry.json").read_text())
    conversion = next(e for e in registry["events"] if e["type"] == "conversion")
    assert conversion["silverProjection"] == "conversion_facts"


def test_an_order_reference_keys_purchases_but_not_payments():
    """Two payments against one order stay two conversions; the order's
    purchase reports converge on the order reference."""
    def project(event_type, **props):
        event = {**_event(**props), "type": event_type, "id": f"evt-{event_type}-{props.get('paymentId', 'x')}"}
        return ConversionProjector().project(event).rows[0]["deduplication_key"]

    first = project("payment_confirmed", commerceOrderRef="shop:order-1", paymentId="pay-1", amount=5)
    second = project("payment_confirmed", commerceOrderRef="shop:order-1", paymentId="pay-2", amount=5)
    assert first != second
    sdk = project("order_completed", commerceOrderRef="shop:order-1", revenue=10)
    other_report = project("checkout_completed", commerceOrderRef="shop:order-1", total=10)
    assert sdk == other_report
