"""Stripe charge normalization (:class:`EventNormalizer`), deterministic and network-free.

One charge revision becomes one ``commerce.order.*`` event whose snapshot is a
:class:`CommerceOrder` keyed by the charge id. A charge carries one amount and
no line items, so subtotal and total are the charged amount and the other totals
are zero in the charge's currency.

Status, from the charge itself:

* ``succeeded`` and fully refunded: ``refunded``; partly refunded:
  ``partially_refunded``; captured: ``paid``; authorized but not captured:
  ``created``.
* ``pending``: ``created``.
* ``failed``: an honest drop (``known_unsupported_behavior``). A failed charge
  is not an order; it is still kept in Bronze with its raw payload.

Amounts are Stripe minor units converted with the currency's exponent. A
currency without a known exponent is dropped rather than guessed.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Optional

from shared.geo.coarse_address import coarse_address
from shared.commerce_contracts.money import Money
from shared.commerce_contracts.order import (
    CommerceOrder,
    OrderCustomer,
    OrderStatus,
    OrderTotals,
    order_to_snapshot,
)
from shared.integration_contracts.events import AetherEvent, RawProviderRecord
from shared.integration_contracts.normalization import NormalizationResult

NORMALIZER_VERSION = "1"

# Stripe minor-unit exponents (https://docs.stripe.com/currencies).
_ZERO_DECIMAL = frozenset(
    {"bif", "clp", "djf", "gnf", "isk", "jpy", "kmf", "krw", "mga",
     "pyg", "rwf", "ugx", "vnd", "vuv", "xaf", "xof", "xpf"}
)
_THREE_DECIMAL = frozenset({"bhd", "jod", "kwd", "omr", "tnd"})
_TWO_DECIMAL = frozenset(
    {"usd", "eur", "gbp", "aud", "cad", "chf", "cny", "hkd", "sgd", "nzd", "sek",
     "nok", "dkk", "mxn", "brl", "inr", "zar", "aed", "pln", "try", "ils", "thb",
     "myr", "php", "idr", "twd", "czk", "huf", "ron", "sar", "qar", "kes", "ngn",
     "egp", "cop", "ars"}
)

_EVENT_TYPE: dict[OrderStatus, str] = {
    OrderStatus.created: "commerce.order.created",
    OrderStatus.paid: "commerce.order.paid",
    OrderStatus.refunded: "commerce.order.refunded",
    OrderStatus.partially_refunded: "commerce.order.partially_refunded",
}


def _exponent(currency: str) -> Optional[int]:
    code = currency.lower()
    if code in _ZERO_DECIMAL:
        return 0
    if code in _THREE_DECIMAL:
        return 3
    if code in _TWO_DECIMAL:
        return 2
    return None


def _status(charge: dict[str, Any]) -> Optional[OrderStatus]:
    status = charge.get("status")
    if status == "pending":
        return OrderStatus.created
    if status != "succeeded":
        return None
    if charge.get("refunded"):
        return OrderStatus.refunded
    if int(charge.get("amount_refunded") or 0) > 0:
        return OrderStatus.partially_refunded
    if charge.get("captured") is False:
        return OrderStatus.created
    return OrderStatus.paid


def _customer(charge: dict[str, Any]) -> Optional[OrderCustomer]:
    billing = charge.get("billing_details") or {}
    customer_id = charge.get("customer")
    if isinstance(customer_id, dict):
        customer_id = customer_id.get("id")
    email = billing.get("email") or charge.get("receipt_email")
    if not customer_id and not email:
        return None
    name = str(billing.get("name") or "").strip()
    first, _, last = name.partition(" ")
    return OrderCustomer(
        customer_id=str(customer_id or f"email:{email}"),
        email=email,
        phone=billing.get("phone"),
        first_name=first or None,
        last_name=last or None,
    )


def _drop(raw: RawProviderRecord, reason: str) -> NormalizationResult:
    return NormalizationResult(
        events=[], skipped=0, dropped=[f"{raw.record_id}:{reason}"],
        normalizer_version=NORMALIZER_VERSION,
    )


class StripeChargeNormalizer:
    normalizer_version = NORMALIZER_VERSION

    def normalize(self, raw: RawProviderRecord) -> NormalizationResult:
        if raw.provider_record_type != "charge":
            return _drop(raw, str(raw.provider_record_type))
        charge = raw.payload if isinstance(raw.payload, dict) else {}
        if not charge.get("id"):
            return _drop(raw, "unparseable:missing_id")
        status = _status(charge)
        if status is None:
            return _drop(raw, f"known_unsupported_behavior:status:{charge.get('status')}")
        currency = str(charge.get("currency") or "").upper()
        exponent = _exponent(currency)
        if exponent is None:
            return _drop(raw, f"known_unsupported_behavior:currency:{currency or 'missing'}")
        try:
            scale = Decimal(10) ** exponent
            amount = Decimal(int(charge.get("amount") or 0)) / scale
            refunded = Decimal(int(charge.get("amount_refunded") or 0)) / scale
        except (TypeError, ValueError):
            return _drop(raw, "unparseable:amount")
        zero = Money(amount=Decimal(0), currency=currency)
        total = Money(amount=amount, currency=currency)
        account_id = raw.account_id or "default"
        order = CommerceOrder(
            order_id=str(charge["id"]),
            external_id=charge.get("payment_intent") if isinstance(charge.get("payment_intent"), str) else None,
            account_id=account_id,
            status=status,
            currency=currency,
            totals=OrderTotals(subtotal=total, shipping=zero, tax=zero, discount=zero, total=total),
            line_items=[],
            customer=_customer(charge),
            created_at=raw.provider_occurred_at,
            updated_at=raw.provider_occurred_at,
            note=charge.get("description"),
            properties={},
        )
        event_type = _EVENT_TYPE[status]
        data: dict[str, Any] = order_to_snapshot(order).model_dump()
        customer_ref = charge.get("customer")
        if isinstance(customer_ref, dict):
            customer_ref = customer_ref.get("id")
        if isinstance(customer_ref, str) and customer_ref.startswith("cus_"):
            # The provider customer id (never the email fallback) lets the
            # location producer resolve the order's canonical entity.
            data["customer_ref"] = customer_ref
            billing = coarse_address(((charge.get("billing_details") or {}).get("address")) or {})
            if billing:
                data["customer_locations"] = {"billing_address": billing}
        data["provider"] = {
            "status": charge.get("status"),
            "amount_refunded": str(refunded),
            "payment_intent": order.external_id,
            "metadata": charge.get("metadata") or {},
        }
        return NormalizationResult(
            events=[
                AetherEvent(
                    event_id=f"{raw.record_id}:{event_type}",
                    event_type=event_type,
                    event_family="commerce",
                    tenant_id=raw.tenant_id,
                    provider="stripe",
                    provider_identity=raw.provider_identity,
                    source_record_id=raw.record_id,
                    occurred_at=raw.provider_occurred_at or raw.observed_at,
                    observed_at=raw.observed_at,
                    account_id=account_id,
                    data=data,
                    context={
                        "acquisition_mode": raw.acquisition_mode,
                        "connection_id": raw.connection_id,
                        "raw_provider_event_type": f"charge.{charge.get('status')}",
                        "status": charge.get("status"),
                        "raw_provider_payload": charge,
                    },
                    schema_version="1",
                )
            ],
            skipped=0,
            dropped=[],
            normalizer_version=NORMALIZER_VERSION,
        )


__all__ = ["NORMALIZER_VERSION", "StripeChargeNormalizer"]
