"""Attribution coverage by source, with denominators.

Coverage is measured, not claimed. For each reporting source it reports the
intake outcomes (accepted, duplicates, conflicts, consent denials, invalid and
missing actor evidence), the route steps that stayed unknown or ambiguous, and
how old the newest accepted report is. Label feeds report their last pull, how
many queries failed and each source's state. Every rate carries its numerator
and denominator so a gap can be compared against provider totals.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional


def _rate(numerator: int, denominator: int) -> dict[str, Any]:
    return {"numerator": numerator, "denominator": denominator,
            "rate": (round(numerator / denominator, 4) if denominator else None)}


def _age_seconds(ts: Optional[str]) -> Optional[int]:
    from connectors.external_account_observability.trading import observed_instant

    when = observed_instant(ts) if ts else None
    if when is None:
        return None
    return max(0, int((datetime.now(timezone.utc) - when).total_seconds()))


async def coverage(tenant_id: str, *, days: int = 30) -> dict[str, Any]:
    from connectors.dune_feeder.platform_labels import get_feed, get_grant, grant_allows, visible_label_sources
    from connectors.external_account_observability.trading_service import repo, stats_repo

    stats = await stats_repo().find_many(filters={"tenant_id": tenant_id}, limit=days * 200,
                                         sort_by="day", sort_order="desc")
    # Stats rows are one per provider per UTC day; count only the window.
    first_day = (datetime.now(timezone.utc) - timedelta(days=days - 1)).date().isoformat()
    by_source: dict[str, dict[str, int]] = {}
    for row in stats:
        if str(row.get("day") or "") < first_day:
            continue
        acc = by_source.setdefault(row["provider"], {})
        for key, value in (row.get("counts") or {}).items():
            acc[key] = acc.get(key, 0) + int(value)
    sources = []
    for provider, c in sorted(by_source.items()):
        attempts = sum(c.get(k, 0) for k in ("accepted", "duplicate", "conflict", "consent_denied", "invalid"))
        latest = await repo().newest_observed(tenant_id, "provider", provider, limit=1)
        newest = latest[0]["observed_at"] if latest else None
        steps = c.get("route_steps", 0)
        sources.append({
            "provider": provider,
            "attempts": attempts,
            "accepted": c.get("accepted", 0),
            "duplicates": _rate(c.get("duplicate", 0), attempts),
            "conflicts": _rate(c.get("conflict", 0), attempts),
            "consent_denied": _rate(c.get("consent_denied", 0), attempts),
            "invalid": _rate(c.get("invalid", 0), attempts),
            "missing_actor_evidence": _rate(c.get("missing_actor_evidence", 0), attempts),
            "unknown_route_steps": _rate(c.get("route_unknown", 0), steps),
            "ambiguous_route_steps": _rate(c.get("route_ambiguous", 0), steps),
            "newest_observed_at": newest,
            "data_age_seconds": _age_seconds(newest),
        })
    _, states = await visible_label_sources(tenant_id)
    feeds = {}
    for source in ("tenant_dune", "olympus_dune"):
        # The shared Olympus feed's refresh diagnostics (when it last ran and how
        # many pulls failed, never its rows) are shown only to a workspace whose
        # grant lets it read that feed.
        readable = source == "tenant_dune" or (
            grant_allows(await get_grant(tenant_id, source), source, tenant_id)[0])
        feed = await get_feed(source, tenant_id) if readable else None
        run = (feed or {}).get("last_run") or {}
        queries = run.get("queries") or []
        failed = sum(1 for q in queries if q.get("status") in ("pull_failed", "refused", "kept_previous"))
        feeds[source] = {
            "state": states.get(source, {}).get("state"),
            "rows": states.get(source, {}).get("rows"),
            "published_at": states.get(source, {}).get("published_at"),
            "label_age_seconds": _age_seconds(states.get(source, {}).get("published_at")),
            "last_refresh_at": run.get("refreshed_at"),
            "failed_pulls": _rate(failed, len(queries)),
        }
    feeds["tenant_registry"] = states.get("tenant_registry")
    return {
        "tenant_id": tenant_id,
        "window_days": days,
        "sources": sources,
        "label_feeds": feeds,
        "note": "Compare these denominators with provider totals before claiming coverage.",
    }
