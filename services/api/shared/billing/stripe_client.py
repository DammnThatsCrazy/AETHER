"""Aether Billing — Stripe client.

Thin wrapper around the Stripe Python SDK. Plan identity is sourced from
shared.plans.catalog.PLAN_CATALOG; pricing amounts live in the catalog (and
in Stripe's Dashboard). This module only maps PlanTier <-> Stripe Price ID.

Missing SDK/configuration is an explicit unavailable error in every
environment. Local development never fabricates Stripe resources or URLs.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Optional

from config.settings import settings
from shared.auth.auth import PlanTier
from shared.common.common import BadRequestError, ServiceUnavailableError
from shared.logger.logger import get_logger
from shared.plans.catalog import PLAN_CATALOG

logger = get_logger("aether.billing.stripe")

try:
    import stripe  # type: ignore
    STRIPE_SDK_AVAILABLE = True
except ImportError:
    stripe = None  # type: ignore[assignment]
    STRIPE_SDK_AVAILABLE = False


def capability_status() -> dict[str, Any]:
    """Return a secret-free, deterministic Stripe readiness description.

    ``not_configured`` is intentionally distinct from ``degraded``: operators
    can leave billing disabled before provisioning Stripe, while an enabled but
    incomplete integration is an actionable configuration error.
    """
    cfg = settings.stripe_billing
    if not cfg.enabled:
        return {"provider": "stripe", "status": "not_configured", "enabled": False}

    missing: list[str] = []
    if not STRIPE_SDK_AVAILABLE:
        missing.append("stripe_sdk")
    # Alpha–Delta are the self-service checkout tiers. Epsilon/Omicron/Omega
    # remain supported for contract/operator flows, but their Stripe Price IDs
    # are optional in the pilot lane because those tiers are not self-service.
    for field, value in (
        ("secret_key", cfg.secret_key),
        ("webhook_secret", cfg.webhook_secret),
        ("price_alpha", cfg.price_alpha),
        ("price_beta", cfg.price_beta),
        ("price_gamma", cfg.price_gamma),
        ("price_delta", cfg.price_delta),
        ("checkout_success_url", cfg.checkout_success_url),
        ("checkout_cancel_url", cfg.checkout_cancel_url),
        ("portal_return_url", cfg.portal_return_url),
    ):
        if not value:
            missing.append(field)
    return {
        "provider": "stripe",
        "status": "degraded" if missing else "available",
        "enabled": True,
        "missing": missing,
        # Paid tiers whose yearly price is configured; the rest bill monthly.
        "annual_plans": [tier.value for tier, price in _annual_price_ids().items() if price],
    }


def _ensure_real_stripe() -> None:
    """Raise if Stripe SDK or configuration is unavailable."""
    if not STRIPE_SDK_AVAILABLE:
        raise ServiceUnavailableError(
            "Stripe SDK not installed. Install with: pip install 'stripe>=10.0.0'"
        )
    cfg = settings.stripe_billing
    if not cfg.enabled:
        raise ServiceUnavailableError("Stripe Billing is not enabled")
    if not cfg.secret_key:
        raise ServiceUnavailableError("Stripe secret key is not configured")
    stripe.api_key = cfg.secret_key  # type: ignore[union-attr]


# ---------------------------------------------------------------------------
# Plan <-> Price ID mapping
# ---------------------------------------------------------------------------

BILLING_INTERVALS = ("monthly", "annual")


def _annual_price_ids() -> dict[PlanTier, str]:
    cfg = settings.stripe_billing
    return {
        PlanTier.BETA: cfg.price_beta_annual,
        PlanTier.GAMMA: cfg.price_gamma_annual,
        PlanTier.DELTA: cfg.price_delta_annual,
    }


def get_stripe_price_id(plan_tier: PlanTier, billing_interval: str = "monthly") -> str:
    """Return the configured Stripe Price ID for a PlanTier and interval.

    Raises BadRequestError if the plan_tier has no configured Price ID for
    that interval (annual prices exist only for Beta, Gamma and Delta).
    """
    if billing_interval not in BILLING_INTERVALS:
        raise BadRequestError(f"Invalid billing_interval: {billing_interval!r}. Valid: monthly annual")
    if billing_interval == "annual":
        price_id = _annual_price_ids().get(plan_tier, "")
        if not price_id:
            raise BadRequestError(
                f"Annual billing is not available for plan {plan_tier.value}. "
                "Choose monthly billing."
            )
        return price_id
    cfg = settings.stripe_billing
    mapping = {
        PlanTier.ALPHA: cfg.price_alpha,
        PlanTier.BETA: cfg.price_beta,
        PlanTier.GAMMA: cfg.price_gamma,
        PlanTier.DELTA: cfg.price_delta,
        PlanTier.EPSILON: cfg.price_epsilon,
        PlanTier.OMICRON: cfg.price_omicron,
        PlanTier.OMEGA: cfg.price_omega,
    }
    price_id = mapping.get(plan_tier, "")
    if not price_id:
        raise BadRequestError(
            f"No Stripe Price ID configured for plan {plan_tier.value}. "
            f"Set STRIPE_PRICE_{plan_tier.name} in env."
        )
    return price_id


def get_plan_for_price_id(price_id: str) -> Optional[PlanTier]:
    """Reverse lookup: configured Stripe Price ID -> PlanTier.

    Returns None if the price_id does not match any configured plan.
    """
    if not price_id:
        return None
    cfg = settings.stripe_billing
    reverse = {
        cfg.price_alpha: PlanTier.ALPHA,
        cfg.price_beta: PlanTier.BETA,
        cfg.price_gamma: PlanTier.GAMMA,
        cfg.price_delta: PlanTier.DELTA,
        cfg.price_epsilon: PlanTier.EPSILON,
        cfg.price_omicron: PlanTier.OMICRON,
        cfg.price_omega: PlanTier.OMEGA,
    }
    # Yearly prices resolve to the same tier (subscription webhooks carry the
    # price the customer actually bought).
    for tier, annual_price in _annual_price_ids().items():
        reverse.setdefault(annual_price, tier)
    # Strip empty keys to avoid matching a stub against unconfigured plans.
    reverse.pop("", None)
    return reverse.get(price_id)


# ---------------------------------------------------------------------------
# Result containers
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class CheckoutSession:
    session_id: str
    url: str


@dataclass(frozen=True)
class PortalSession:
    url: str


# ---------------------------------------------------------------------------
# Customer
# ---------------------------------------------------------------------------

async def create_or_get_customer(
    tenant_id: str,
    contact_email: Optional[str] = None,
    existing_customer_id: Optional[str] = None,
) -> Optional[str]:
    """Return a Stripe customer ID for a tenant. Creates one if needed.

    The provider must be configured; no local customer is synthesized.
    """
    _ensure_real_stripe()

    if existing_customer_id:
        # Optionally update mapping/email — keep best-effort.
        try:
            stripe.Customer.modify(  # type: ignore[union-attr]
                existing_customer_id,
                email=contact_email or None,
                metadata={"tenant_id": tenant_id},
                idempotency_key=f"customer-update:{tenant_id}",
            )
        except Exception as e:  # pragma: no cover — best-effort sync
            logger.debug(f"Stripe customer update failed: {e}")
        return existing_customer_id

    try:
        customer = stripe.Customer.create(  # type: ignore[union-attr]
            email=contact_email or None,
            metadata={"tenant_id": tenant_id, "contact_email": contact_email or ""},
            idempotency_key=f"customer:{tenant_id}",
        )
        return customer["id"]
    except Exception as e:
        logger.warning(f"Stripe customer create failed: {e}")
        raise ServiceUnavailableError(f"Stripe customer create failed: {e}")


# ---------------------------------------------------------------------------
# Checkout / Portal
# ---------------------------------------------------------------------------

async def create_checkout_session(
    tenant_id: str,
    plan_tier: PlanTier,
    contact_email: Optional[str] = None,
    customer_id: Optional[str] = None,
    billing_interval: str = "monthly",
) -> CheckoutSession:
    """Create a Stripe subscription Checkout Session for a plan_tier.

    billing_interval is ``monthly`` (default) or ``annual``; annual uses the
    tier's yearly price and fails with a BadRequestError when none is set.

    Metadata always includes tenant_id, requested_plan_tier, and (when known)
    contact_email so the webhook can resolve the Aether tenant on completion.
    """
    if plan_tier not in PLAN_CATALOG:
        raise BadRequestError(f"Unknown plan_tier: {plan_tier!r}")

    _ensure_real_stripe()
    cfg = settings.stripe_billing
    price_id = get_stripe_price_id(plan_tier, billing_interval)
    metadata = {
        "tenant_id": tenant_id,
        "requested_plan_tier": plan_tier.value,
        "billing_interval": billing_interval,
    }
    if contact_email:
        metadata["contact_email"] = contact_email

    kwargs: dict[str, Any] = {
        "mode": "subscription",
        "client_reference_id": tenant_id,
        "metadata": metadata,
        "subscription_data": {"metadata": metadata},
        "line_items": [{"price": price_id, "quantity": 1}],
        "success_url": cfg.checkout_success_url,
        "cancel_url": cfg.checkout_cancel_url,
    }
    if customer_id:
        kwargs["customer"] = customer_id
    elif contact_email:
        kwargs["customer_email"] = contact_email

    try:
        session = stripe.checkout.Session.create(  # type: ignore[union-attr]
            idempotency_key=f"checkout:{tenant_id}:{plan_tier.value}:{billing_interval}",
            **kwargs,
        )
        return CheckoutSession(
            session_id=session["id"],
            url=session.get("url") or "",
        )
    except Exception as e:
        logger.warning(f"Stripe checkout create failed: {e}")
        raise ServiceUnavailableError(f"Stripe checkout create failed: {e}")


async def create_portal_session(
    tenant_id: str,
    customer_id: Optional[str] = None,
) -> PortalSession:
    """Create a Stripe Billing Portal session for a customer."""
    _ensure_real_stripe()
    if not customer_id:
        raise BadRequestError(
            "Stripe customer ID is required to open the Billing Portal. "
            "Run a Checkout flow first."
        )
    cfg = settings.stripe_billing
    try:
        portal = stripe.billing_portal.Session.create(  # type: ignore[union-attr]
            customer=customer_id,
            return_url=cfg.portal_return_url,
            idempotency_key=f"portal:{tenant_id}",
        )
        return PortalSession(url=portal["url"])
    except Exception as e:
        logger.warning(f"Stripe portal create failed: {e}")
        raise ServiceUnavailableError(f"Stripe portal create failed: {e}")


# ---------------------------------------------------------------------------
# Webhooks
# ---------------------------------------------------------------------------

def construct_webhook_event(payload: bytes, sig_header: str) -> Any:
    """Verify a Stripe webhook signature and return the parsed event.

    Raises BadRequestError on missing/invalid signature.
    """
    if not STRIPE_SDK_AVAILABLE:
        raise ServiceUnavailableError("Stripe SDK not installed")
    cfg = settings.stripe_billing
    if not cfg.webhook_secret:
        raise ServiceUnavailableError("Stripe webhook secret not configured")
    if not sig_header:
        raise BadRequestError("Missing Stripe-Signature header")
    try:
        return stripe.Webhook.construct_event(  # type: ignore[union-attr]
            payload, sig_header, cfg.webhook_secret,
        )
    except Exception as e:
        raise BadRequestError(f"Invalid Stripe-Signature: {e}")


# ---------------------------------------------------------------------------
# Overage invoicing (only when STRIPE_OVERAGE_PRICE_ID is configured)
# ---------------------------------------------------------------------------

async def create_overage_invoice_item(
    tenant_id: str,
    customer_id: str,
    billing_period: str,
    overage_requests: int,
    amount_cents: int,
    currency: str = "usd",
) -> dict[str, Any]:
    """Create a Stripe invoice item + finalize an invoice for an overage charge.

    Disabled unless STRIPE_OVERAGE_PRICE_ID is configured. Idempotent on
    (tenant_id, billing_period). Returns dict with invoice_item_id and (if
    successful) invoice_id.
    """
    cfg = settings.stripe_billing
    if not cfg.overage_invoicing_enabled:
        raise BadRequestError(
            "Stripe overage invoicing is not configured "
            "(set STRIPE_OVERAGE_PRICE_ID)."
        )
    _ensure_real_stripe()
    if not customer_id:
        raise BadRequestError("Stripe customer ID required for overage invoice")

    metadata = {
        "tenant_id": tenant_id,
        "billing_period": billing_period,
        "overage_requests": str(overage_requests),
    }
    try:
        item = stripe.InvoiceItem.create(  # type: ignore[union-attr]
            customer=customer_id,
            price=cfg.overage_price_id,
            quantity=max(1, overage_requests),
            currency=currency,
            metadata=metadata,
            idempotency_key=f"invoice-overage:{tenant_id}:{billing_period}",
        )
        invoice = stripe.Invoice.create(  # type: ignore[union-attr]
            customer=customer_id,
            auto_advance=True,
            metadata=metadata,
            idempotency_key=f"invoice-overage-finalize:{tenant_id}:{billing_period}",
        )
        return {
            "stripe_invoice_item_id": item["id"],
            "stripe_invoice_id": invoice["id"],
            "amount_cents": amount_cents,
        }
    except Exception as e:
        logger.warning(f"Stripe overage invoice failed: {e}")
        raise ServiceUnavailableError(f"Stripe overage invoice failed: {e}")


# ---------------------------------------------------------------------------
# Subscription changes
# ---------------------------------------------------------------------------

async def _change_subscription(call: Any, subscription_id: str, **changes: Any) -> dict[str, Any]:
    """Run one Stripe subscription call, or raise. Never reports a change Stripe did not make."""
    _ensure_real_stripe()
    try:
        return dict(await asyncio.to_thread(call, subscription_id, **changes))
    except Exception as e:
        logger.error(f"Stripe subscription change failed: {type(e).__name__}")
        raise ServiceUnavailableError(
            "Stripe did not accept the subscription change, or was unavailable. Nothing was changed.") from e


async def cancel_subscription(subscription_id: str) -> bool:
    """End a subscription now, so nothing more is charged. False when it had already ended."""
    _ensure_real_stripe()
    current = await _change_subscription(
        stripe.Subscription.retrieve, subscription_id)  # type: ignore[union-attr]
    if current.get("status") in {"canceled", "incomplete_expired"}:
        return False
    await _change_subscription(stripe.Subscription.cancel, subscription_id)  # type: ignore[union-attr]
    return True


async def set_cancel_at_period_end(subscription_id: str, cancel: bool) -> dict[str, Any]:
    """Stop (or resume) renewal at the end of the period already paid for."""
    _ensure_real_stripe()
    return await _change_subscription(
        stripe.Subscription.modify, subscription_id, cancel_at_period_end=cancel)  # type: ignore[union-attr]


async def change_subscription_plan(subscription_id: str, plan_tier: PlanTier) -> dict[str, Any]:
    """Move a subscription to another plan, keeping monthly or annual billing. Stripe prorates."""
    _ensure_real_stripe()
    current = await _change_subscription(
        stripe.Subscription.retrieve, subscription_id)  # type: ignore[union-attr]
    item = dict(dict(current["items"])["data"][0])
    recurring = dict(dict(item.get("price") or {}).get("recurring") or {})
    price_id = get_stripe_price_id(plan_tier, "annual" if recurring.get("interval") == "year" else "monthly")
    return await _change_subscription(
        stripe.Subscription.modify, subscription_id,  # type: ignore[union-attr]
        items=[{"id": item["id"], "price": price_id}],
        metadata={**dict(current.get("metadata") or {}), "plan_tier": plan_tier.value},
    )


# ---------------------------------------------------------------------------
# Invoices
# ---------------------------------------------------------------------------

async def list_customer_invoices(
    customer_id: str, limit: int = 50, starting_after: Optional[str] = None,
) -> list[dict[str, Any]]:
    """List invoices for a Stripe customer (live data, not local cache)."""
    _ensure_real_stripe()
    kwargs: dict[str, Any] = {"customer": customer_id, "limit": min(100, limit)}
    if starting_after:
        kwargs["starting_after"] = starting_after
    try:
        result = stripe.Invoice.list(**kwargs)  # type: ignore[union-attr]
        return list(result["data"])
    except Exception as e:
        logger.warning(f"Stripe invoice list failed: {e}")
        return []


async def retrieve_invoice(stripe_invoice_id: str) -> Optional[dict[str, Any]]:
    """Retrieve a single Stripe invoice (live data)."""
    _ensure_real_stripe()
    try:
        return dict(stripe.Invoice.retrieve(stripe_invoice_id))  # type: ignore[union-attr]
    except Exception as e:
        logger.warning(f"Stripe invoice retrieve failed: {e}")
        return None
