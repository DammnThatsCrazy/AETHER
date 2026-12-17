"""Does AI visibility bring customers? (the post's "track AI referrals, signups and demos").

First-party evidence comes from Aether's own touchpoints: visitors classified
``ai_referral`` (by provider and product), the pages they land on, and the AI
crawlers and agents that fetched the site (``visiting_agents``). Conversions
and revenue come from ``canonical_conversions`` (the Silver conversion
authority) recorded for each referred person after their first AI arrival,
credited to that arrival's engine; conversions flagged on touchpoints count
only for visitors with no canonical conversion, so one purchase is never
counted twice. Connected GA4 and PostHog snapshots are shown beside it
as the tenant's own analytics, never merged into Aether's counts.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from .contracts import AI_CRAWLERS


MAX_VISITORS = 2000
_PER_VISITOR = 200


def _usd(row: dict[str, Any]) -> Optional[Decimal]:
    """The conversion's value in USD, or None when no recorded FX rate prices it.

    Uses the canonical ledger's pricing rule (``normalized_money``), so a legacy
    foreign row stored with ``exchange_rate = 1.0`` and
    ``provenance.fx_conversion.priced = false`` stays unpriced, never 1:1.
    """
    from journeys.measurement.repositories.conversion_repo import normalized_money

    if row.get("gross_value") in (None, ""):
        return Decimal("0")  # a conversion with no value (signup) adds no revenue
    currency = str(row.get("currency") or "USD").strip().upper()
    if str(row.get("normalized_currency") or "USD").strip().upper() != "USD":
        if currency != "USD":
            return None
        row = {**row, "normalized_currency": "USD"}
    try:
        return normalized_money(row, "gross_value")
    except (InvalidOperation, ValueError, TypeError):
        return None


def _parse(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


async def _sdk_user_entity(tenant_id: str, user_id: str) -> Optional[str]:
    from identity.identity.profile_identity import canonical_entity_for_sdk_user

    try:
        return await canonical_entity_for_sdk_user(tenant_id, user_id)
    except Exception:  # noqa: BLE001 — an unavailable crosswalk leaves the raw id only
        return None


async def _canonical(tenant_id: str, visitors: list[dict[str, Any]], conversions: Any,
                     resolve: Any = _sdk_user_entity) -> dict[str, Any]:
    """Per-visitor canonical conversions after the first AI arrival, merged with touchpoint flags.

    A visitor's conversions are looked up under its raw profile id (Silver
    conversions), its cluster, and the canonical entity its SDK user id
    resolves to (commerce-producer purchases are keyed by that entity).
    """
    seen: set[str] = set()
    per_engine: dict[tuple, dict[str, Any]] = {}
    totals = {"conversions": 0, "converters": 0, "revenue_usd": Decimal(0), "unpriced_conversions": 0,
              "canonical_conversions": 0, "touchpoint_flagged_conversions": 0}
    for v in visitors:
        found: list[dict[str, Any]] = []
        after = _parse(v.get("first_at"))
        identities = [("profile", v.get("profile_id")), ("cluster", v.get("cluster_id"))]
        if v.get("profile_id"):
            identities.append(("profile", await resolve(tenant_id, str(v["profile_id"]))))
        for identity, value in dict.fromkeys(identities):
            if not value:
                continue
            rows = await conversions.list_by_profile(tenant_id, value, identity_type=identity, status="confirmed",
                                                     after_occurred=after, limit=_PER_VISITOR)
            for row in rows:
                key = str(row.get("conversion_id") or row.get("deduplication_key") or id(row))
                occurred = _parse(row.get("occurred_at"))
                if key in seen or (after and occurred and occurred < after):
                    continue
                seen.add(key)
                found.append(row)
        g = per_engine.setdefault((v.get("ai_provider"), v.get("ai_product")),
                                  {"converters": 0, "conversions": 0, "revenue_usd": Decimal(0)})
        if found:
            count, value = len(found), Decimal(0)
            for row in found:
                usd = _usd(row)
                if usd is None:
                    totals["unpriced_conversions"] += 1
                else:
                    value += usd
            totals["canonical_conversions"] += count
        else:
            count, value = int(v.get("conversions") or 0), Decimal(str(v.get("revenue_usd") or 0))
            totals["touchpoint_flagged_conversions"] += count
        if count:
            g["converters"] += 1
            g["conversions"] += count
            g["revenue_usd"] += value
            totals["converters"] += 1
            totals["conversions"] += count
            totals["revenue_usd"] += value
    return {"totals": totals, "per_engine": per_engine}


async def ai_referrals(tenant_id: str, *, days: int = 28, touchpoints: Any = None,
                       sources: Any = None, conversions: Any = None, resolve: Any = None) -> dict[str, Any]:
    if touchpoints is None:
        from journeys.measurement.repositories.touchpoint_repo import TouchpointRepository
        touchpoints = TouchpointRepository()
    if conversions is None:
        from journeys.measurement.repositories.conversion_repo import ConversionRepository
        conversions = ConversionRepository()
    days = max(1, min(365, int(days)))
    since = datetime.now(timezone.utc) - timedelta(days=days)
    referrals = await touchpoints.ai_referrals(tenant_id, since=since)
    visitors = await touchpoints.ai_referred_visitors(tenant_id, since=since, limit=MAX_VISITORS + 1)
    truncated_visitors = len(visitors) > MAX_VISITORS
    merged = await _canonical(tenant_id, visitors[:MAX_VISITORS], conversions,
                              **({"resolve": resolve} if resolve is not None else {}))
    mt = merged["totals"]
    referrals["totals"] = {**(referrals.get("totals") or {}), "converters": mt["converters"],
                           "conversions": mt["conversions"], "revenue_usd": round(float(mt["revenue_usd"]), 2)}
    for row in referrals.get("by_engine") or []:
        g = merged["per_engine"].get((row.get("provider"), row.get("product")),
                                     {"converters": 0, "conversions": 0, "revenue_usd": Decimal(0)})
        row.update({"converters": g["converters"], "conversions": g["conversions"],
                    "revenue_usd": round(float(g["revenue_usd"]), 2)})
    referrals["conversion_sources"] = {
        "canonical_conversions": mt["canonical_conversions"],
        "touchpoint_flagged_conversions": mt["touchpoint_flagged_conversions"],
        "unpriced_conversions": mt["unpriced_conversions"],
        "visitors_checked": min(len(visitors), MAX_VISITORS), "truncated": truncated_visitors,
        "credit": "first_ai_arrival",
    }
    visiting = await touchpoints.visiting_agents(tenant_id, since=since)
    crawler_products = {(c["provider"], c["product"]) for c in AI_CRAWLERS}
    crawlers = [a for a in visiting.get("agents") or []
                if (a.get("provider"), a.get("product")) in crawler_products or a.get("actor_type") == "machine"]
    analytics: dict[str, Optional[dict[str, Any]]] = {}
    if sources is not None:
        for source in ("ga4", "posthog"):
            try:
                analytics[source] = await sources.snapshot(tenant_id, source)
            except Exception:  # an analytics source is optional context
                analytics[source] = None
    t = referrals.get("totals") or {}
    return {
        "days": days,
        "first_party": referrals,
        "crawler_activity": crawlers,
        "agent_totals": visiting.get("totals"),
        "tenant_analytics": analytics,
        "conversion_rate": round(t["converters"] / t["visitors"], 4) if t.get("visitors") else None,
        "value_per_visitor_usd": round(t["revenue_usd"] / t["visitors"], 2) if t.get("visitors") else None,
    }


__all__ = ["ai_referrals"]
