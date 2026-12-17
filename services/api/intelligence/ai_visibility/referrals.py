"""Does AI visibility bring customers? (the post's "track AI referrals, signups and demos").

First-party evidence comes from Aether's own touchpoints: visitors classified
``ai_referral`` (by provider and product), their conversions and revenue, the
pages they land on, and the AI crawlers and agents that fetched the site
(``visiting_agents``). Connected GA4 and PostHog snapshots are shown beside it
as the tenant's own analytics, never merged into Aether's counts.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from .contracts import AI_CRAWLERS


async def ai_referrals(tenant_id: str, *, days: int = 28, touchpoints: Any = None,
                       sources: Any = None) -> dict[str, Any]:
    if touchpoints is None:
        from journeys.measurement.repositories.touchpoint_repo import TouchpointRepository
        touchpoints = TouchpointRepository()
    days = max(1, min(365, int(days)))
    since = datetime.now(timezone.utc) - timedelta(days=days)
    referrals = await touchpoints.ai_referrals(tenant_id, since=since)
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
