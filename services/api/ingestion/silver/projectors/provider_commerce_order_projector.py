"""Silver projection for provider ``commerce.order.*`` deliveries.

Provider orders (e.g. Shopify ``orders/create``) arrive on the shared bus as
canonical :class:`AetherEvent` dumps marked ``source_type=provider``. SDK-only
projectors defer them; this projector is the governed path that turns an order
lifecycle event into a ``silver_revenue_facts`` row carrying the provider's
explicit ``commerce_order_ref``.

* ``created`` / ``updated`` / ``paid`` → ``order_completed``; ``cancelled`` →
  ``order_cancelled``; ``refunded`` → ``order_refunded``.
* The idempotency key is the tenant, the order reference and the revenue type,
  so repeated provider snapshots of one order never add revenue.
* Rows are the authoritative order record but emit no canonical activity: the
  SDK checkout/order event that carries the same ``commerceOrderRef`` owns the
  activity (ADR-C4), so one order is never counted twice.
* An order without an explicit reference is not projected.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from .base import BaseProjector, ProjectionResult
from .revenue_projector import commerce_order_reference

PROVIDER_ORDER_REVENUE_TYPES = {
    "commerce.order.created": "order_completed",
    "commerce.order.updated": "order_completed",
    "commerce.order.paid": "order_completed",
    "commerce.order.cancelled": "order_cancelled",
    "commerce.order.refunded": "order_refunded",
}


def is_provider_commerce_order(payload: dict[str, Any]) -> bool:
    return payload.get("event_type") in PROVIDER_ORDER_REVENUE_TYPES


def _amount(total: Any) -> Optional[float]:
    raw = total.get("amount") if isinstance(total, dict) else total
    if raw is None or isinstance(raw, bool):
        return None
    try:
        return float(Decimal(str(raw)))
    except (InvalidOperation, ValueError):
        return None


class ProviderCommerceOrderProjector(BaseProjector):
    """Out-of-band projector: provider order lifecycle → silver_revenue_facts."""

    handles = frozenset(PROVIDER_ORDER_REVENUE_TYPES)

    def project(self, event: dict[str, Any]) -> ProjectionResult | None:
        event_type = event.get("event_type")
        revenue_type = PROVIDER_ORDER_REVENUE_TYPES.get(event_type or "")
        if revenue_type is None:
            return None
        context = event.get("context") if isinstance(event.get("context"), dict) else {}
        reference = commerce_order_reference(context.get("commerce_order_ref"))
        tenant_id = event.get("tenant_id")
        if reference is None or not tenant_id:
            return None
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        total = data.get("total")
        currency = data.get("currency") or (total.get("currency") if isinstance(total, dict) else None)
        row = {
            "source_event_id": event.get("event_id"),
            "source_event_type": event_type,
            "tenant_id": tenant_id,
            "actor_id": None,
            "user_id": None,
            "anonymous_id": None,
            "org_id": None,
            "occurred_at": event.get("occurred_at"),
            "surface": "provider",
            "sequence_key": None,
            "consent_snapshot_id": None,
            "privacy_class": "financial",
            "idempotency_key": f"provider-order:{tenant_id}:{reference}:{revenue_type}",
            "payload": {
                "provider": event.get("provider"),
                "provider_identity": event.get("provider_identity"),
                "source_record_id": event.get("source_record_id"),
                "account_id": event.get("account_id"),
                "order_id": data.get("order_id"),
                "order_status": data.get("status"),
            },
            "revenue_type": revenue_type,
            "amount": _amount(total),
            "currency": currency,
            "product_id": None,
            "plan_id": None,
            "subscription_id": None,
            "invoice_id": None,
            "mrr_delta": None,
            "arr_delta": None,
            "payment_method": None,
            "commerce_order_ref": reference,
        }
        return ProjectionResult(table="silver_revenue_facts", rows=[row])
