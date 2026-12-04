"""Revenue adjustments from reported refunds and chargebacks on exact orders.

A tenant's ``order_refunded`` or ``chargeback_observed`` event names the order
it reverses. The adjustment is recorded on the canonical purchase conversion
for that same order, found by the exact key the conversion projector stores
(the order's commerce reference, else its order id); an event that names no
order, or whose order has no canonical purchase, writes nothing. The amount is
the reported refund, recorded as a negative adjustment in the conversion's own
currency; a different currency is not converted and writes nothing. The row is
an adjustment observation, not recognized revenue. A chargeback is also observed
payment risk on the canonical entity of the matched purchase's own buyer
(Risk360); a report naming another user assesses no one. Failures never fail
Silver.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.value.refund_adjustments")

ADJUSTMENT_EVENTS = {"order_refunded": "refund", "chargeback_observed": "chargeback"}


def _amount(props: dict[str, Any]) -> Optional[Decimal]:
    for key in ("refund", "refund_value", "refundAmount", "amount", "revenue", "total", "value"):
        raw = props.get(key)
        if raw is None or isinstance(raw, bool):
            continue
        try:
            value = Decimal(str(raw))
        except (InvalidOperation, ValueError):
            return None
        return value.copy_abs() if value.is_finite() and value != 0 else None
    return None


async def record_reported_adjustment(
    event: dict[str, Any], *, conversions: Any = None, adjustments: Any = None, assess: bool = True,
) -> Optional[dict[str, Any]]:
    """Record one reported refund or chargeback against its exact purchase."""
    adjustment_type = ADJUSTMENT_EVENTS.get(str(event.get("type") or ""))
    if adjustment_type is None:
        return None
    from ingestion.silver.projectors.conversion_projector import conversion_deduplication_key
    from ingestion.silver.projectors.revenue_projector import commerce_order_reference

    context = event.get("context") or {}
    props = event.get("properties") or {}
    tenant_id = context.get("tenantId") or event.get("tenantId")
    source_event_id = event.get("messageId") or event.get("id")
    order_named = commerce_order_reference(
        props.get("commerceOrderRef") or props.get("commerce_order_ref")
    ) or commerce_order_reference(props.get("order_id") or props.get("orderId"))
    amount = _amount(props)
    occurred_at = event.get("timestamp") or props.get("occurred_at")
    if not (tenant_id and source_event_id and order_named and amount is not None and occurred_at):
        metrics.increment("revenue_adjustment_skipped", labels={"reason": "incomplete_reference"})
        return None
    if conversions is None:
        from journeys.measurement.repositories.conversion_repo import ConversionRepository

        conversions = ConversionRepository()
    key = conversion_deduplication_key(str(tenant_id), "purchase", props, None)
    conversion = await conversions.get_by_dedup_key(str(tenant_id), key)
    currency = str(props.get("currency") or "").strip().upper()
    if (
        not isinstance(conversion, dict)
        or conversion.get("tenant_id") != tenant_id
        or conversion.get("conversion_type") != "purchase"
        or not conversion.get("conversion_id")
    ):
        metrics.increment("revenue_adjustment_skipped", labels={"reason": "conversion_not_found"})
        return None
    conversion_currency = str(conversion.get("currency") or "").strip().upper()
    if not currency or currency != conversion_currency:
        metrics.increment("revenue_adjustment_skipped", labels={"reason": "currency_mismatch"})
        return None
    if adjustments is None:
        from journeys.measurement.repositories.adjustment_repo import AdjustmentRepository

        adjustments = AdjustmentRepository()
    row = {
        "tenant_id": tenant_id,
        "conversion_id": str(conversion["conversion_id"]),
        "adjustment_type": adjustment_type,
        "amount": str(-amount),
        "currency": currency,
        "occurred_at": occurred_at,
        "reason": props.get("reason") if isinstance(props.get("reason"), str) else None,
        "source_event_id": str(source_event_id),
        "evidence_ids": [str(source_event_id)],
        "idempotency_key": f"reported_adjustment:{source_event_id}",
    }
    stored = await adjustments.append(row)
    metrics.increment("revenue_adjustment_recorded", labels={"type": adjustment_type})
    if adjustment_type == "chargeback" and assess:
        # A disputed payment is observed payment risk on the buyer: the SDK
        # user who owns the matched purchase, never whoever sent the report.
        from intelligence.risk360.assessment_producer import assess_reported_chargeback

        from value.economic.commerce_conversion_producer import COMMERCE_CONVERSION_SOURCE

        owner = conversion.get("profile_id")
        reporter = event.get("userId") if isinstance(event.get("userId"), str) else None
        # A provider-confirmed purchase is owned by its canonical entity; an
        # SDK-reported purchase by the SDK user that reported it.
        provider_confirmed = conversion.get("conversion_source") == COMMERCE_CONVERSION_SOURCE
        if (
            not isinstance(owner, str) or not owner
            or (not provider_confirmed and reporter and reporter != owner)
        ):
            metrics.increment("chargeback_assessment_skipped", labels={"reason": "buyer_not_exact"})
        elif stored.get("tenant_id") == tenant_id and str(stored.get("conversion_id")) == row["conversion_id"]:
            await assess_reported_chargeback(
                tenant_id=str(tenant_id),
                entity_id=owner if provider_confirmed else None,
                user_id=None if provider_confirmed else owner,
                reporter_user_id=reporter,
                adjustment=stored,
                purchase_amount=conversion.get("gross_value"),
            )
        if stored.get("tenant_id") == tenant_id and str(stored.get("conversion_id")) == row["conversion_id"]:
            # The same dispute is observed payment risk on each catalog product
            # the purchase named (Commerce360 risk), never a product defect.
            from intelligence.risk360.assessment_producer import assess_disputed_products

            await assess_disputed_products(
                tenant_id=str(tenant_id),
                adjustment=stored,
                product_ids=conversion.get("product_ids") or [],
            )
    return stored
