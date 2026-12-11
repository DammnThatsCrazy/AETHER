"""Account subscription contracts from signed Stripe subscription events.

A tenant's billing provider is where a business customer's contract lives. A
signature-verified ``customer.subscription.created|updated|deleted`` webhook
becomes one contract record per subscription, bound to an Account360 account
only by an explicit tenant assertion: the subscription's
``metadata.aether_account_id`` names an existing ``account`` or
``organization`` entity in the same tenant. Nothing is inferred from the Stripe
customer, an email or tenant membership; an untagged or unknown account id is
kept unbound (``account_id`` unset) and never reaches Account360.

Only typed, bounded contract terms are stored (status, billing model and
period, product and price references, currency and dates); amounts stay with
the payment and revenue authorities. A newer event (by Stripe ``created``)
replaces an older one; an older or equal redelivery never regresses the record.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Optional

from repositories.repos import BaseRepository

TABLE = "account_subscription_contracts"
PROVIDER = "stripe"
SUBSCRIPTION_EVENT_TYPES = frozenset({
    "customer.subscription.created",
    "customer.subscription.updated",
    "customer.subscription.deleted",
})
ACCOUNT_METADATA_KEY = "aether_account_id"
_ACCOUNT_ENTITY_TYPES = frozenset({"account", "organization"})
_REF = re.compile(r"^[A-Za-z0-9_.:\-]{1,200}$")

#: Stripe subscription status -> the contract status vocabulary Account360 reads.
_STATUS = {
    "active": "active",
    "trialing": "active",
    "past_due": "renewal_pending",
    "unpaid": "renewal_pending",
    "canceled": "cancelled",
    "incomplete": "draft",
    "incomplete_expired": "expired",
}


class AccountSubscriptionContractRepository(BaseRepository):
    """Provider subscription contracts keyed by tenant, provider and subscription."""

    def __init__(self) -> None:
        super().__init__(TABLE)


def _ref(value: Any) -> Optional[str]:
    return value if isinstance(value, str) and _REF.fullmatch(value) else None


def _date(value: Any) -> Optional[str]:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        return None
    return datetime.fromtimestamp(value, tz=timezone.utc).date().isoformat()


def _instant(value: Any) -> Optional[str]:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        return None
    return datetime.fromtimestamp(value, tz=timezone.utc).isoformat()


def _billing_period(recurring: dict[str, Any]) -> Optional[str]:
    interval, count = recurring.get("interval"), recurring.get("interval_count") or 1
    if interval == "month" and count == 1:
        return "monthly"
    if interval == "month" and count == 3:
        return "quarterly"
    if interval == "year" and count == 1:
        return "annual"
    return "custom" if interval in {"day", "week", "month", "year"} else None


def contract_terms(subscription: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Typed contract terms of one Stripe subscription object (else ``None``)."""
    subscription_id = _ref(subscription.get("id"))
    if not subscription_id or subscription.get("object") != "subscription":
        return None
    items = ((subscription.get("items") or {}).get("data")) or []
    prices = [item.get("price") for item in items
              if isinstance(item, dict) and isinstance(item.get("price"), dict)]
    usage = {(price.get("recurring") or {}).get("usage_type") or "licensed" for price in prices}
    periods = {_billing_period(price.get("recurring") or {}) for price in prices}
    products = sorted({ref for price in prices if (ref := _ref(price.get("product")))})
    first = prices[0] if prices else {}
    currency = subscription.get("currency") or first.get("currency")
    ended = subscription.get("ended_at") or subscription.get("cancel_at")
    return {
        "subscription_id": subscription_id,
        "contract_status": _STATUS.get(str(subscription.get("status") or "")),
        "billing_model": (
            None if not prices
            else "hybrid" if len(usage) > 1
            else "usage_based" if usage == {"metered"}
            else "flat_subscription"
        ),
        "billing_period": periods.pop() if len(periods) == 1 else ("custom" if periods else None),
        "package_id": products[0] if len(products) == 1 else None,
        "plan_tier": _ref(first.get("lookup_key")) or _ref(first.get("id")),
        "currency": currency.upper() if isinstance(currency, str) and len(currency) == 3
        and currency.isalpha() else None,
        "contract_start_date": _date(subscription.get("start_date")),
        "contract_end_date": _date(ended),
        "renewal_date": (
            None if ended or subscription.get("cancel_at_period_end")
            else _date(subscription.get("current_period_end")
                       or (items[0] if items and isinstance(items[0], dict) else {})
                       .get("current_period_end"))
        ),
        "account_ref": _ref((subscription.get("metadata") or {}).get(ACCOUNT_METADATA_KEY)),
    }


async def _account_entity(tenant_id: str, account_ref: Optional[str]) -> Optional[str]:
    """The tenant's account/organization entity the subscription names, if it exists."""
    if not account_ref:
        return None
    from repositories.repos import EntityRepository

    rows, ambiguous = await EntityRepository().find_many_for_tenant_entity_ids(
        tenant_id, [account_ref])
    if ambiguous or len(rows) != 1:
        return None
    for row in rows:
        if (
            isinstance(row, dict)
            and row.get("tenant_id") == tenant_id
            and row.get("entity_id") == account_ref
            and row.get("entity_type") in _ACCOUNT_ENTITY_TYPES
        ):
            return account_ref
    return None



# Stripe ``created`` has one-second resolution, so a create followed by an
# update or a deletion can share it. A tie between distinct events resolves by
# lifecycle order (deleted > updated > created), then by a terminal contract
# state, then by event id, so every redelivery order converges on one row.
_EVENT_RANK = {
    "customer.subscription.created": 1,
    "customer.subscription.updated": 2,
    "customer.subscription.deleted": 3,
}
MAX_WRITE_ATTEMPTS = 5


class SubscriptionContractConflict(RuntimeError):
    """Concurrent events kept moving the stored contract; the delivery should retry."""


_TERMINAL_STATUSES = frozenset({"cancelled", "expired"})


def _supersedes(
    existing: dict[str, Any],
    event_type: str,
    provider_event_id: str,
    created: float,
    terms: dict[str, Any],
) -> bool:
    """Whether this event should replace the stored contract row."""
    stored_created = existing["source_event_created"]
    if created != stored_created:
        return created > stored_created
    stored_event_id = str(existing.get("source_event_id") or "")
    if provider_event_id == stored_event_id:
        return False  # the same event redelivered
    new_key = (
        _EVENT_RANK.get(event_type, 0),
        terms.get("contract_status") in _TERMINAL_STATUSES,
        provider_event_id,
    )
    stored_key = (
        _EVENT_RANK.get(str(existing.get("source_event_type") or ""), 0),
        existing.get("contract_status") in _TERMINAL_STATUSES,
        stored_event_id,
    )
    return new_key > stored_key

async def record_stripe_subscription_event(
    tenant_id: str, *, event_type: str, provider_event_id: str, payload: dict[str, Any],
    repository: Optional[AccountSubscriptionContractRepository] = None,
) -> Optional[dict[str, Any]]:
    """Persist the subscription contract one verified Stripe event reports."""
    if event_type not in SUBSCRIPTION_EVENT_TYPES or not tenant_id:
        return None
    subscription = (payload.get("data") or {}).get("object")
    if not isinstance(subscription, dict):
        return None
    terms = contract_terms(subscription)
    if terms is None:
        return None
    created = payload.get("created")
    observed_at = _instant(created)
    repo = repository or AccountSubscriptionContractRepository()
    record_id = f"{PROVIDER}:{tenant_id}:{terms['subscription_id']}"
    account_id = await _account_entity(tenant_id, terms.pop("account_ref"))
    subscription_id = terms.pop("subscription_id")
    row = {
        "tenant_id": tenant_id,
        "provider": PROVIDER,
        "subscription_id": subscription_id,
        "contract_profile_id": f"{PROVIDER}:{subscription_id}",
        "account_id": account_id,
        **terms,
        "source_event_id": provider_event_id,
        "source_event_type": event_type,
        "source_event_created": created if isinstance(created, (int, float)) else None,
        "updated_at": observed_at,
    }
    # The ordering decision and the write are one compare-and-set: the row is
    # created only if absent, or replaced only while it still holds the event
    # this call compared against. Two overlapping webhooks therefore cannot
    # both pass ``_supersedes`` on the same stored row and let the older one
    # land last; the loser re-reads and re-decides.
    for _ in range(MAX_WRITE_ATTEMPTS):
        existing = await repo.find_by_id(record_id)
        if not isinstance(existing, dict) or existing.get("tenant_id") != tenant_id:
            if existing is None and await repo.insert_if_absent(record_id, dict(row), tenant_id):
                return dict(row)
            if existing is not None:
                return None  # a row this tenant does not own is never replaced
            continue
        if (
            isinstance(existing.get("source_event_created"), (int, float))
            and isinstance(created, (int, float))
            and not _supersedes(existing, event_type, provider_event_id, created, terms)
        ):
            return existing
        expected = {"source_event_id": existing.get("source_event_id")}
        if await repo.replace_if_matches(
            record_id, {**row, "created_at": existing.get("created_at")}, tenant_id, expected,
        ):
            return {**row, "created_at": existing.get("created_at")}
    raise SubscriptionContractConflict(f"subscription {subscription_id} changed concurrently; retry")


__all__ = [
    "ACCOUNT_METADATA_KEY",
    "AccountSubscriptionContractRepository",
    "SUBSCRIPTION_EVENT_TYPES",
    "SubscriptionContractConflict",
    "contract_terms",
    "record_stripe_subscription_event",
]
