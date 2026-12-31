"""Payment processor phases from a fixed, read-only event history.

An authorization, a capture, a refund and a dispute are separate facts about one
payment. They share an event reference and are never netted by this reader.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from aether_agentic.http_reads import read_json
from aether_agentic.mcp_feed import MCPFeed
from aether_agentic.settings import settings

PAYMENTS = ("stripe",)
# Minor-unit digits. Other currencies stay unsupported rather than off by a power of ten.
DIGITS = {"USD": 2, "EUR": 2, "GBP": 2, "CAD": 2, "AUD": 2, "CHF": 2, "SGD": 2, "NZD": 2, "MXN": 2, "BRL": 2, "INR": 2,
          "JPY": 0, "KRW": 0, "VND": 0, "CLP": 0}
_TYPES = ("charge.succeeded", "charge.captured", "charge.failed", "charge.expired", "charge.refunded",
          "charge.dispute.created", "charge.dispute.closed")


def payment_plan(provider: str) -> dict:
    if provider not in PAYMENTS:
        raise ValueError("unsupported payment provider")
    feed = dict(
        provider=provider, integration_id=f"{provider}-payments-v1", server_name="payment-history",
        tool_name="read_payment_events", category="payment", activity="card_payment", rows="", timestamp="/at",
        id_paths=["/id"], correlation_namespace=f"{provider}-charge-v1", correlation_paths=["/charge"],
        metrics={"amount": "/amount"}, metric_unit_paths={"amount": "/currency"},
        unit_aliases={code: code for code in DIGITS}, dimensions={"rail": "card"},
        stage_path="/stage", stages={stage: stage for stage in (
            "authorized", "captured", "failed", "expired", "refunded", "disputed", "charged_back", "dispute_won")})
    return {f"{provider}_payments": {"reader": "payment", "arguments": {}, "feed": feed}}


def major_units(amount: int, currency: str) -> tuple[str, str]:
    code = currency.upper()
    if type(amount) is not int or amount < 0 or code not in DIGITS:
        raise ValueError("unsupported currency or amount")
    return format(Decimal(amount).scaleb(-DIGITS[code]), "f"), code


def stripe_event(event: dict) -> dict:
    """Name the phase that this event states. Amounts are for the phase, not a running total."""
    kind, item = event["type"], event["data"]["object"]
    charge, amount = item.get("charge") if kind.startswith("charge.dispute.") else item["id"], item["amount"]
    if kind == "charge.succeeded":
        stage = "captured" if item["captured"] else "authorized"
    elif kind == "charge.captured":
        stage, amount = "captured", item["amount_captured"]
    elif kind == "charge.refunded":
        # The charge holds a running total. Only the change belongs to this event.
        before = event["data"].get("previous_attributes", {}).get("amount_refunded")
        if type(before) is not int or item["amount_refunded"] <= before:
            raise ValueError("refund event lacks its previous total")
        stage, amount = "refunded", item["amount_refunded"] - before
    elif kind == "charge.dispute.closed":
        outcome = {"lost": "charged_back", "won": "dispute_won", "warning_closed": "dispute_won"}
        if item["status"] not in outcome:
            raise ValueError("unsupported dispute outcome")
        stage = outcome[item["status"]]
    else:
        stage = {"charge.failed": "failed", "charge.expired": "expired", "charge.dispute.created": "disputed"}[kind]
    if not isinstance(charge, str) or not charge:
        raise ValueError("payment event lacks a charge reference")
    value, currency = major_units(amount, item["currency"])
    return {"id": event["id"], "at": event["created"], "charge": charge, "stage": stage, "amount": value,
            "currency": currency}


async def payment_history(case, scope, window=None) -> list[dict]:
    """Read one complete window of payment events. The key needs read access to events only."""
    import httpx

    feed = MCPFeed(**case["feed"])
    expected = payment_plan(feed.provider)[f"{feed.provider}_payments"]["feed"]
    if ({k: v for k, v in case["feed"].items() if k not in ("subject_alias", "role_paths")} != expected
            or case.get("arguments")):
        raise ValueError("use the reviewed payment mapping")
    now = datetime.now(timezone.utc)
    start, end = window or (now - timedelta(days=1), now)
    if start < now - timedelta(days=30):
        raise ValueError("the provider keeps 30 days of events. Use an export for older history")
    headers = {"Authorization": "Bearer " + settings["STRIPE_READ_KEY"]}
    if not settings["STRIPE_READ_KEY"].startswith("rk_"):
        raise ValueError("use a restricted read-only key")
    events, cursor = [], None
    async with httpx.AsyncClient(timeout=30, follow_redirects=False, trust_env=False) as client:
        for _ in range(10):
            params = [("types[]", kind) for kind in _TYPES] + [
                ("created[gte]", int(start.timestamp())), ("created[lt]", int(end.timestamp()) + 1), ("limit", 100)]
            if cursor:
                params.append(("starting_after", cursor))
            data = await read_json(client, lambda: httpx.Request(
                "GET", "https://api.stripe.com/v1/events", params=params, headers=headers))
            if data["object"] != "list" or any(e["type"] not in _TYPES for e in data["data"]):
                raise ValueError("unexpected event page")
            events += data["data"]
            if data["has_more"] is False:
                break
            following = data["data"][-1]["id"]
            if following == cursor:
                raise ValueError("repeated event cursor")
            cursor = following
        else:
            raise ValueError("narrow the payment window")
    rows = feed.map_page([stripe_event(event) for event in events], channel="rest", **scope)
    if len({row["record_id"] for row in rows}) != len(rows):
        raise ValueError("repeated payment event")
    return [row for row in rows if start <= datetime.fromisoformat(row["observed_at"]) < end]
