"""
Profile 360 Intelligence Aggregator.

Implements the 14 intelligence extension endpoints that were previously stubs:
    /tier, /asset-composition, /pnl, /trading-profile, /location-history,
    /temporal-heatmap, /social-intelligence, /journey-economics,
    /device-performance, /funnel, /time-to-convert, /retarget-recommendations,
    /web2, /protocol-metrics, /governance-activity

Each method queries the appropriate Gold-tier repository and shapes the result
into the standard SubResourceEnvelope.  When the gold tier has no data for an
entity (e.g. the ETL pipeline hasn't run yet) the method returns an empty but
correctly-shaped response rather than 500-ing.  Consent enforcement is applied
in-band for the /web2 endpoint.
"""

from __future__ import annotations

import functools
import math
import statistics

import asyncio
from collections import Counter
from datetime import timedelta
from typing import Any, Optional

from shared.common.common import utc_now
from shared.logger.logger import get_logger
from identity.profile.read_result import DimensionReadResult
from governance.policy import consent_policy_engine

# Lazy type alias — avoid module-level lake/repos imports so tests can import
# this module without needing FastAPI installed.
GoldRepository = None  # resolved at runtime inside __init__

logger = get_logger("aether.profile.intelligence")

_WINDOW_DAYS: dict[str, Optional[int]] = {
    "30d": 30,
    "60d": 60,
    "90d": 90,
    "lifetime": None,
}


def _window_cutoff(window: str) -> Optional[str]:
    days = _WINDOW_DAYS.get(window)
    if days is None:
        return None
    return (utc_now() - timedelta(days=days)).isoformat()


# When the measured activity happened, most specific first. A record that was
# recomputed yesterday about activity six months ago belongs six months ago.
_OCCURRENCE_KEYS = ("occurred_at", "observed_at", "period_end", "last_activity_at", "last_seen_at")
_PROCESSING_KEYS = ("materialized_at", "updated_at", "created_at")


def measurement_instant(record: dict) -> tuple[Optional[Any], str]:
    """(instant, basis): the activity's own time, else processing time as a fallback."""
    from shared.temporal.instant import coerce_utc_lenient

    data = record.get("data") if isinstance(record.get("data"), dict) else {}
    for key in _OCCURRENCE_KEYS:
        for source in (record, data):
            at = coerce_utc_lenient(source.get(key))
            if at is not None:
                return at, "occurred"
    for key in _PROCESSING_KEYS:
        at = coerce_utc_lenient(record.get(key))
        if at is not None:
            return at, "processed"
    return None, "unknown"


def _in_window(record: dict, cutoff: Optional[str]) -> bool:
    """Whether the record's measured activity falls on or after ``cutoff``.

    Compared as UTC instants (strings in different offsets order wrongly). A
    record with no readable time is outside any bounded window."""
    if cutoff is None:
        return True
    from shared.temporal.instant import coerce_utc_lenient

    at, _basis = measurement_instant(record)
    bound = coerce_utc_lenient(cutoff)
    return at is not None and bound is not None and at >= bound


def _tenant_ok(record: dict, tenant_id: str) -> bool:
    t = record.get("tenant_id")
    return t in (None, "", tenant_id)


def _filter(rows: list[dict], tenant_id: str, cutoff: Optional[str]) -> list[dict]:
    return [r for r in rows if _tenant_ok(r, tenant_id) and _in_window(r, cutoff)]


def _fence_blocked(decision: Any) -> bool:
    """True when a tenant data-boundary fence, not missing consent, denied access."""
    reason = getattr(decision, "denied_reason", None) or ""
    return reason.startswith(("fence_", "signal_use_denied"))


def _fenced(data_category: str):
    """Withhold a Profile360 section the tenant fenced against viewing.

    Applies only tenant raises (``FenceResolver.raised_block``); consent and the
    category floor keep their own gates. The section keeps its envelope shape,
    with no items and ``summary.withheld``. An unreadable fence store withholds
    the section (``fence_unavailable``).

    Past the fence, the tenant's viewer rule for the category decides what this
    viewer sees: in full, redacted, existence only, or nothing
    (``governance/policy/viewer_rules.py``).
    """
    def wrap(fn):
        @functools.wraps(fn)
        async def guarded(self, entity_id: str, tenant_id: str, window: str = "30d", *args, **kwargs):
            from governance.policy.fences import fence_resolver

            verdict = await fence_resolver.raised_block(
                tenant_id=tenant_id, use="view", data_category=data_category,
            )
            if verdict is not None:
                return _envelope(
                    entity_id, tenant_id, fn.__name__, window, [],
                    {"withheld": True, "denied_reason": verdict.reason,
                     "fence": verdict.fence, "data_category": data_category},
                    [],
                )
            from governance.policy.viewer_rules import apply_view, current_viewer, viewer_rules

            view = await viewer_rules.view_for(tenant_id, data_category, current_viewer(tenant_id))
            if view == "none":
                # Not even computed: the viewer may not learn whether it holds anything.
                return apply_view(_envelope(entity_id, tenant_id, fn.__name__, window, [], {}, []),
                                  view, data_category)
            return apply_view(await fn(self, entity_id, tenant_id, window, *args, **kwargs),
                              view, data_category)
        guarded.fence_category = data_category  # type: ignore[attr-defined]
        return guarded
    return wrap


def _envelope(
    entity_id: str,
    tenant_id: str,
    kind: str,
    window: str,
    items: list,
    summary: dict,
    sources: list[str],
    *,
    limit: Optional[int] = None,
) -> dict:
    result: dict[str, Any] = {
        "entity_id": entity_id,
        "tenant_id": tenant_id,
        "kind": kind,
        "window": window,
        "items": items,
        "summary": summary,
        "computed_at": utc_now().isoformat(),
        "provenance": {"sources": sources},
    }
    if limit is not None:
        result["pagination"] = {
            "limit": limit,
            "count": len(items),
            "has_more": len(items) >= limit,
        }
    return result


async def _safe(label: str, coro) -> DimensionReadResult[Any]:
    """Return typed availability; empty values are not dependency failures."""
    try:
        return DimensionReadResult.success(label, await coro)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "intelligence_dimension_failed",
            extra={"dimension": label, "error_code": type(exc).__name__},
        )
        return DimensionReadResult.unavailable(label, type(exc).__name__)


def _val(r: dict) -> Any:
    return r.get("value") or {}


def _dims(r: dict) -> dict:
    return r.get("dimensions") or {}


def _shape(r: dict, **fallback_fields) -> dict:
    v = _val(r)
    if isinstance(v, dict) and v:
        return {**v, "computed_at": r.get("materialized_at")}
    d = _dims(r)
    return {**fallback_fields, **{k: d.get(k) for k in fallback_fields}, "computed_at": r.get("materialized_at")}


class IntelligenceAggregator:
    """Aggregator for the Profile 360 intelligence extension endpoints.

    Queries Gold-tier repositories and applies window-based filtering on
    ``materialized_at``.  All methods return the standard SubResourceEnvelope.
    """

    def __init__(
        self,
        *,
        entity_tiers_repo=None,
        asset_composition_repo=None,
        pnl_repo=None,
        trading_profile_repo=None,
        location_history_repo=None,
        temporal_heatmap_repo=None,
        social_intelligence_repo=None,
        journey_economics_repo=None,
        ad_spend_repo=None,
        credit_signals_repo=None,
        tradfi_portfolio_repo=None,
        web3_daily_metrics_repo=None,
        governance_repo=None,
        consent_repo=None,
        analytics_repo=None,
    ) -> None:
        # Lazy-import lake/repos so callers that inject their own collaborators
        # (e.g. tests) don't need FastAPI installed.
        if any(r is None for r in (
            entity_tiers_repo, asset_composition_repo, pnl_repo,
            trading_profile_repo, location_history_repo, temporal_heatmap_repo,
            social_intelligence_repo, journey_economics_repo, ad_spend_repo,
            credit_signals_repo, tradfi_portfolio_repo, web3_daily_metrics_repo,
            governance_repo,
        )):
            from repositories.lake import (
                gold_ad_spend as _gad,
                gold_asset_composition as _gac,
                gold_credit_signals as _gcs,
                gold_entity_pnl as _gpnl,
                gold_entity_tiers as _gt,
                gold_governance as _gg,
                gold_journey_economics as _gje,
                gold_location_history as _glh,
                gold_social_intelligence as _gsi,
                gold_temporal_heatmap as _gth,
                gold_tradfi_portfolio as _gtp,
                gold_trading_profile as _gtrp,
                gold_web3_daily_metrics as _gwdm,
            )
        else:
            _gt = _gac = _gpnl = _gtrp = _glh = _gth = _gsi = _gje = _gad = _gcs = _gtp = _gwdm = _gg = None  # type: ignore[assignment]

        if consent_repo is None:
            from repositories.repos import ConsentRepository
            consent_repo = ConsentRepository()

        self._tiers = entity_tiers_repo if entity_tiers_repo is not None else _gt
        self._asset_composition = asset_composition_repo if asset_composition_repo is not None else _gac
        self._pnl = pnl_repo if pnl_repo is not None else _gpnl
        self._trading_profile = trading_profile_repo if trading_profile_repo is not None else _gtrp
        self._location_history = location_history_repo if location_history_repo is not None else _glh
        self._temporal_heatmap = temporal_heatmap_repo if temporal_heatmap_repo is not None else _gth
        self._social = social_intelligence_repo if social_intelligence_repo is not None else _gsi
        self._journey_econ = journey_economics_repo if journey_economics_repo is not None else _gje
        self._ad_spend = ad_spend_repo if ad_spend_repo is not None else _gad
        self._credit_signals = credit_signals_repo if credit_signals_repo is not None else _gcs
        self._tradfi_portfolio = tradfi_portfolio_repo if tradfi_portfolio_repo is not None else _gtp
        self._web3_metrics = web3_daily_metrics_repo if web3_daily_metrics_repo is not None else _gwdm
        self._governance = governance_repo if governance_repo is not None else _gg
        self._consent = consent_repo
        self._analytics = analytics_repo

    def _analytics_repo(self):
        """The analytics store the session rollups live in (lazily, as the routes do)."""
        if self._analytics is None:
            try:
                from dependencies.providers import get_cache
                from repositories.repos import AnalyticsRepository

                self._analytics = AnalyticsRepository(get_cache())
            except Exception:  # noqa: BLE001 - no store means sessions are unavailable
                return None
        return self._analytics

    async def tier(self, entity_id: str, tenant_id: str, window: str = "30d") -> dict:
        """Entity tier (Whale/Shark/Dolphin/Fish/Shrimp) + percentile rank."""
        cutoff = _window_cutoff(window)
        rows = _filter((await _safe("tier", self._tiers.get_metrics(entity_id, tenant_id=tenant_id))).value_or([]), tenant_id, cutoff)
        items = []
        for r in rows:
            v, d = _val(r), _dims(r)
            items.append({
                "tier": (v.get("tier") if isinstance(v, dict) else str(v)) or d.get("tier"),
                "percentile": d.get("percentile"),
                "score": d.get("score"),
                "population_size": d.get("population_size"),
                "computed_at": r.get("materialized_at"),
            })
        summary = {
            "tier": items[0].get("tier") if items else None,
            "percentile": items[0].get("percentile") if items else None,
        }
        return _envelope(entity_id, tenant_id, "tier", window, items, summary, ["gold_entity_tiers"])

    @_fenced("onchain")
    async def asset_composition(self, entity_id: str, tenant_id: str, window: str = "30d") -> dict:
        """On-chain portfolio composition by asset category."""
        cutoff = _window_cutoff(window)
        rows = _filter((await _safe("asset_composition", self._asset_composition.get_metrics(entity_id, tenant_id=tenant_id))).value_or([]), tenant_id, cutoff)
        items = []
        total_value = 0.0
        for r in rows:
            v, d = _val(r), _dims(r)
            usd = d.get("value_usd") or (v if isinstance(v, (int, float)) else 0)
            try:
                total_value += float(usd)
            except (TypeError, ValueError):
                pass
            items.append({
                "category": d.get("category") or (r.get("metric_name", "").split(":")[-1] if r.get("metric_name") else None),
                "value_usd": usd,
                "percentage": d.get("percentage"),
                "top_assets": d.get("top_assets") or [],
                "computed_at": r.get("materialized_at"),
            })
        for item in items:
            if item["percentage"] is None and total_value > 0:
                try:
                    item["percentage"] = round(float(item["value_usd"]) / total_value, 4)
                except (TypeError, ValueError):
                    pass
        summary = {"total_value_usd": total_value, "category_count": len(items)}
        return _envelope(entity_id, tenant_id, "asset_composition", window, items, summary, ["gold_asset_composition", "moralis"])

    @_fenced("onchain")
    async def pnl(self, entity_id: str, tenant_id: str, window: str = "30d") -> dict:
        """Realized + unrealized PNL and TVL delta."""
        cutoff = _window_cutoff(window)
        rows = _filter((await _safe("pnl", self._pnl.get_metrics(entity_id, tenant_id=tenant_id))).value_or([]), tenant_id, cutoff)
        items = []
        for r in rows:
            v, d = _val(r), _dims(r)
            if isinstance(v, dict) and v:
                items.append({**v, "computed_at": r.get("materialized_at")})
            else:
                items.append({
                    "realized_pnl": d.get("realized_pnl"),
                    "unrealized_pnl": d.get("unrealized_pnl"),
                    "tvl_delta": d.get("tvl_delta"),
                    "cost_basis_method": d.get("cost_basis_method", "fifo"),
                    "computed_at": r.get("materialized_at"),
                })
        total_realized = sum(float(i.get("realized_pnl") or 0) for i in items)
        total_unrealized = sum(float(i.get("unrealized_pnl") or 0) for i in items)
        summary = {"total_realized_pnl": total_realized, "total_unrealized_pnl": total_unrealized}
        return _envelope(entity_id, tenant_id, "pnl", window, items, summary, ["gold_entity_pnl", "silver_web3_events", "coingecko"])

    @_fenced("onchain")
    async def trading_profile(self, entity_id: str, tenant_id: str, window: str = "30d") -> dict:
        """On-chain trading behavior: favorite pairs, protocol loyalty, gas strategy."""
        cutoff = _window_cutoff(window)
        rows = _filter((await _safe("trading_profile", self._trading_profile.get_metrics(entity_id, tenant_id=tenant_id))).value_or([]), tenant_id, cutoff)
        items = []
        for r in rows:
            v, d = _val(r), _dims(r)
            if isinstance(v, dict) and v:
                items.append({**v, "computed_at": r.get("materialized_at")})
            else:
                items.append({
                    "favorite_pairs": d.get("favorite_pairs") or [],
                    "protocol_loyalty": d.get("protocol_loyalty") or {},
                    "gas_strategy": d.get("gas_strategy") or {},
                    "avg_slippage": d.get("avg_slippage"),
                    "trade_count": d.get("trade_count"),
                    "computed_at": r.get("materialized_at"),
                })
        summary = {
            "trade_count": sum(int(i.get("trade_count") or 0) for i in items),
            "profile_computed": len(items) > 0,
        }
        return _envelope(entity_id, tenant_id, "trading_profile", window, items, summary, ["gold_trading_profile", "silver_web3_events"])

    @_fenced("precise_location")
    async def location_history(self, entity_id: str, tenant_id: str, window: str = "30d", limit: int = 20) -> dict:
        """City-level location history with classification."""
        cutoff = _window_cutoff(window)
        rows = _filter((await _safe("location_history", self._location_history.get_metrics(entity_id, tenant_id=tenant_id))).value_or([]), tenant_id, cutoff)
        items = []
        for r in rows:
            v, d = _val(r), _dims(r)
            if isinstance(v, dict) and v:
                items.append({**v, "computed_at": r.get("materialized_at")})
            else:
                items.append({
                    "city": d.get("city"),
                    "country": d.get("country"),
                    "region": d.get("region"),
                    "classification": d.get("classification", "unknown"),
                    "session_count": d.get("session_count"),
                    "first_seen": d.get("first_seen"),
                    "last_seen": d.get("last_seen"),
                    "computed_at": r.get("materialized_at"),
                })
        items = items[:limit]
        primary = next((i.get("city") for i in items if i.get("classification") == "primary"), None)
        from graph.geo.location_basis import (
            SELECTION_ROLLUP_CLASSIFICATION,
            SOURCE_GOLD_LOCATION_ROLLUP,
            location_basis,
        )

        summary = {
            "location_count": len(items),
            "primary_location": primary,
            # The rollup's own "primary" carries no location role; it is not
            # the Geographic360 primary, which is chosen from canonical facts.
            "location_basis": location_basis(
                SOURCE_GOLD_LOCATION_ROLLUP, selection=SELECTION_ROLLUP_CLASSIFICATION,
            ),
        }
        return _envelope(entity_id, tenant_id, "location_history", window, items, summary, ["gold_location_history"], limit=limit)

    async def temporal_heatmap(self, entity_id: str, tenant_id: str, window: str = "30d") -> dict:
        """Weekday x hour activity, in the subject's local time and in UTC.

        Read from the profile's analytics session rollups: windowed on when
        the activity happened, counted in event volume, and bucketed in each
        session's device zone (see ``identity.profile.session_activity``).
        When no session can be read, the older Gold place-observation counts
        are returned, labelled as such: they are lifetime UTC counts of
        recorded place observations, so no window applies to them.
        """
        from datetime import datetime as _dt

        from identity.profile.session_activity import activity_heatmap, read_entity_sessions

        cutoff = _window_cutoff(window)
        since = _dt.fromisoformat(cutoff) if cutoff else None
        read = await read_entity_sessions(self._analytics_repo(), tenant_id, entity_id, since=since)
        if read.available and read.user_id_count:
            items, summary = activity_heatmap(read.rows)
            # Cells stay in each session's own zone. The person's current zone
            # is the one shared resolution (``GET /timezone`` and action
            # prerequisites read the same): its own evidence window, device
            # and residence evidence, a disagreement conflicted.
            from identity.profile.subject_timezone import resolve_subject_timezone

            try:
                resolution = await resolve_subject_timezone(
                    tenant_id, entity_id, analytics=self._analytics_repo())
            except Exception as exc:  # noqa: BLE001 - the cells stand; the zone is unknown
                resolution = {"state": "unknown", "zone": None, "source": None, "confidence": None,
                              "reason": f"timezone_resolution_{type(exc).__name__}"}
            known = resolution["state"] == "known"
            summary.update({
                "timezone": resolution["zone"],
                "timezone_known": known,
                "timezone_state": resolution["state"],
                "timezone_reason": resolution["reason"],
                "timezone_source": resolution["source"],
                "timezone_confidence": resolution["confidence"],
                "aggregation_basis": "subject_local" if summary.get("local_coverage") else "utc",
                "window_basis": "activity_time",
                "complete": not read.truncated,
                "data_points": len(items),
            })
            return _envelope(entity_id, tenant_id, "temporal_heatmap", window, items, summary, ["analytics_sessions"])

        rows = _filter((await _safe("temporal_heatmap", self._temporal_heatmap.get_metrics(entity_id, tenant_id=tenant_id))).value_or([]), tenant_id, None)
        from graph.geo.location_producers import is_place_local_activity_row

        items = []
        hour_totals: dict[int, int] = {}
        local_hours: dict[int, int] = {}
        local_zones: dict[str, int] = {}
        for r in rows:
            v, d = _val(r), _dims(r)
            src = v if isinstance(v, dict) and v else d
            if is_place_local_activity_row(r):
                # The same place observations in the place's own local time.
                lhour, lcount, zone = src.get("hour_local"), src.get("activity_count", 0) or 0, src.get("local_timezone")
                items.append({
                    "basis": "place_local",
                    "day_of_week": src.get("day_of_week_local"),
                    "hour": lhour,
                    "timezone": zone,
                    "activity_count": lcount,
                    "computed_at": r.get("materialized_at"),
                })
                if isinstance(lhour, int) and isinstance(lcount, (int, float)):
                    local_hours[lhour] = local_hours.get(lhour, 0) + lcount
                    if isinstance(zone, str) and zone:
                        local_zones[zone] = local_zones.get(zone, 0) + lcount
                continue
            hour = src.get("hour_utc", d.get("hour_utc"))
            count = src.get("activity_count", d.get("activity_count", 0)) or 0
            items.append({
                "basis": "utc",
                "day_of_week": src.get("day_of_week", d.get("day_of_week")),
                "hour": hour,
                "activity_count": count,
                "computed_at": r.get("materialized_at"),
            })
            if isinstance(hour, int) and isinstance(count, (int, float)):
                hour_totals[hour] = hour_totals.get(hour, 0) + count
        best = max(hour_totals.values()) if hour_totals else None
        summary = {
            "measure": "recorded_place_observations",
            "sample_size": sum(hour_totals.values()),
            "data_points": len(items),
            "peak_hour_utc": min(h for h, c in hour_totals.items() if c == best) if hour_totals else None,
            # Local peaks come from the place-local bins: each observation in
            # the zone of the place it was seen at, at its own instant.
            "peak_hour_local": (min(h for h, c in local_hours.items() if c == best_local)
                                if (best_local := max(local_hours.values(), default=None)) is not None else None),
            "timezone": max(local_zones, key=lambda z: (local_zones[z], z)) if local_zones else None,
            "timezone_known": bool(local_zones),
            "timezone_source": "place_network_lookup" if local_zones else None,
            "timezones_observed": sorted(local_zones),
            "aggregation_basis": "utc",
            # Lifetime counters: the requested window cannot be applied.
            "window_basis": "lifetime_not_windowed",
            "complete": False,
            "sessions_unavailable_reason": read.reason or "no_sdk_user_ids",
        }
        return _envelope(entity_id, tenant_id, "temporal_heatmap", window, items, summary, ["gold_temporal_heatmap"])

    async def social_intelligence(self, entity_id: str, tenant_id: str, window: str = "30d") -> dict:
        """Cross-platform social aggregation."""
        cutoff = _window_cutoff(window)
        rows = _filter((await _safe("social_intelligence", self._social.get_metrics(entity_id, tenant_id=tenant_id))).value_or([]), tenant_id, cutoff)
        items = []
        for r in rows:
            v, d = _val(r), _dims(r)
            if isinstance(v, dict) and v:
                items.append({**v, "computed_at": r.get("materialized_at")})
            else:
                items.append({
                    "platform": d.get("platform"),
                    "handle": d.get("handle"),
                    "followers": d.get("followers"),
                    "following": d.get("following"),
                    "post_count": d.get("post_count") or d.get("posts"),
                    "engagement_rate": d.get("engagement_rate"),
                    "verified": d.get("verified"),
                    "computed_at": r.get("materialized_at"),
                })
        platforms = [i.get("platform") for i in items if i.get("platform")]
        summary = {"platform_count": len(items), "platforms": platforms}
        return _envelope(entity_id, tenant_id, "social_intelligence", window, items, summary, ["gold_social_intelligence", "twitter", "farcaster", "lens", "discord", "github"])

    @_fenced("journey")
    async def journey_economics(self, entity_id: str, tenant_id: str, window: str = "30d", limit: int = 20) -> dict:
        """Per-journey ROAS, CPA, LTV, and retarget score."""
        cutoff = _window_cutoff(window)
        rows = _filter((await _safe("journey_economics", self._journey_econ.get_metrics(entity_id, tenant_id=tenant_id))).value_or([]), tenant_id, cutoff)
        items = []
        for r in rows:
            v, d = _val(r), _dims(r)
            if isinstance(v, dict) and v:
                items.append({**v, "computed_at": r.get("materialized_at")})
            else:
                items.append({
                    "journey_id": d.get("journey_id"),
                    "roas": d.get("roas"),
                    "cpa": d.get("cpa"),
                    "ltv": d.get("ltv"),
                    "retarget_score": d.get("retarget_score"),
                    "campaign_id": d.get("campaign_id"),
                    "computed_at": r.get("materialized_at"),
                })
        total_journeys = len(items)
        # The summary covers every journey in the window, not just the page.
        roas_values = [float(i["roas"]) for i in items if i.get("roas") is not None]
        avg_roas = round(sum(roas_values) / len(roas_values), 4) if roas_values else None
        # Aggregate return: total revenue over total spend, over journeys that
        # report both. Spend-weighted, unlike the per-journey average.
        both = [
            (float(i["revenue_attributed_usd"]), float(i["ad_spend_usd"]))
            for i in items
            if i.get("revenue_attributed_usd") is not None and i.get("ad_spend_usd") is not None
        ]
        total_spend = sum(sp for _, sp in both)
        aggregate_roas = round(sum(rev for rev, _ in both) / total_spend, 4) if total_spend > 0 else None
        summary = {
            "journey_count": total_journeys,
            "returned": min(total_journeys, limit),
            # Mean of each journey's own ROAS: how a typical journey performs.
            "avg_roas": avg_roas,
            "avg_roas_sample_size": len(roas_values),
            # Combined return across journeys: what the money as a whole made.
            "aggregate_roas": aggregate_roas,
            "aggregate_roas_sample_size": len(both),
            "aggregate_spend_usd": round(total_spend, 2) if both else None,
        }
        items = items[:limit]
        return _envelope(entity_id, tenant_id, "journey_economics", window, items, summary, ["gold_journey_economics", "gold_ad_spend"], limit=limit)

    @_fenced("device")
    async def device_performance(self, entity_id: str, tenant_id: str, window: str = "30d") -> dict:
        """Conversion rate and average conversion value per device type."""
        cutoff = _window_cutoff(window)
        rows = _filter((await _safe("device_performance", self._journey_econ.get_metrics(entity_id, tenant_id=tenant_id))).value_or([]), tenant_id, cutoff)
        device_stats: dict[str, dict] = {}
        for r in rows:
            d = _dims(r)
            device = d.get("device_type") or d.get("device")
            if not device:
                continue
            slot = device_stats.setdefault(device, {"conversions": 0, "total": 0, "values": []})
            slot["total"] += 1
            if d.get("converted"):
                slot["conversions"] += 1
            cv = d.get("conversion_value")
            if cv is not None:
                try:
                    slot["values"].append(float(cv))
                except (TypeError, ValueError):
                    pass
        items = []
        for device, s in device_stats.items():
            avg_val = round(sum(s["values"]) / len(s["values"]), 4) if s["values"] else None
            items.append({
                "device_type": device,
                "conversion_rate": round(s["conversions"] / s["total"], 4) if s["total"] > 0 else 0.0,
                "avg_conversion_value": avg_val,
                "sample_size": s["total"],
            })
        items.sort(key=lambda x: x["conversion_rate"], reverse=True)
        summary = {"device_count": len(items)}
        return _envelope(entity_id, tenant_id, "device_performance", window, items, summary, ["gold_journey_economics", "event_extension"])

    async def funnel(
        self,
        entity_id: str,
        tenant_id: str,
        window: str = "30d",
        campaign_id: Optional[str] = None,
    ) -> dict:
        """Staged conversion funnel: Impression → Click → Visit → Connect → Swap → Liquidity."""
        cutoff = _window_cutoff(window)
        rows = _filter((await _safe("funnel", self._journey_econ.get_metrics(entity_id, tenant_id=tenant_id))).value_or([]), tenant_id, cutoff)
        if campaign_id:
            rows = [r for r in rows if _dims(r).get("campaign_id") == campaign_id]
        stage_order = ["Impression", "Click", "Visit", "Connect", "Swap", "Liquidity"]
        stage_counts: dict[str, int] = {s: 0 for s in stage_order}
        for r in rows:
            d = _dims(r)
            stage = d.get("funnel_stage") or d.get("stage")
            if stage in stage_counts:
                stage_counts[stage] += 1
        # Every stage is kept, zeros included, and each rate is measured from
        # the stage immediately before it. A stage after an empty one has no
        # rate (``after_empty_stage``): reaching it without the stage before
        # is a tracking gap or another path, not a conversion from further up.
        items = []
        gaps: list[str] = []
        for idx, stage in enumerate(stage_order):
            count = stage_counts[stage]
            prev = stage_counts[stage_order[idx - 1]] if idx else None
            after_empty = prev == 0 and count > 0
            if after_empty:
                gaps.append(stage)
            conversion_rate = round(count / prev, 4) if prev else None
            items.append({
                "stage": stage,
                "count": count,
                "conversion_rate": conversion_rate,
                "from_stage": stage_order[idx - 1] if idx else None,
                "after_empty_stage": after_empty,
            })
        active = [i for i in items if i["count"] > 0]
        summary = {
            "stages_with_data": len(active),
            "top_stage_count": max((i["count"] for i in items), default=0),
            "stages_after_an_empty_stage": gaps,
        }
        return _envelope(entity_id, tenant_id, "funnel", window, items, summary, ["gold_journey_economics", "event_extension"])

    async def time_to_convert(self, entity_id: str, tenant_id: str, window: str = "30d") -> dict:
        """Median time between each funnel stage conversion."""
        cutoff = _window_cutoff(window)
        rows = _filter((await _safe("time_to_convert", self._journey_econ.get_metrics(entity_id, tenant_id=tenant_id))).value_or([]), tenant_id, cutoff)
        stage_times: dict[str, list[float]] = {}
        for r in rows:
            d = _dims(r)
            from_stage = d.get("from_stage")
            to_stage = d.get("to_stage")
            seconds = d.get("time_seconds")
            if from_stage and to_stage and seconds is not None:
                key = f"{from_stage}->{to_stage}"
                try:
                    stage_times.setdefault(key, []).append(float(seconds))
                except (TypeError, ValueError):
                    pass
        items = []
        for key, times in stage_times.items():
            from_stage, to_stage = key.split("->", 1)
            sorted_times = sorted(times)
            n = len(sorted_times)
            median = statistics.median(sorted_times) if n else None
            p90 = sorted_times[math.ceil(n * 0.9) - 1] if n else None  # nearest rank
            items.append({
                "from_stage": from_stage,
                "to_stage": to_stage,
                "median_seconds": median,
                "p90_seconds": p90,
                "sample_size": n,
            })
        summary = {"transition_count": len(items)}
        return _envelope(entity_id, tenant_id, "time_to_convert", window, items, summary, ["gold_journey_economics"])

    async def retarget_recommendations(
        self,
        entity_id: str,
        tenant_id: str,
        status: Optional[str] = None,
        limit: int = 20,
    ) -> dict:
        """Pending and historical retargeting recommendations for analyst review."""
        rows = _filter((await _safe("retarget_recs", self._journey_econ.get_metrics(entity_id, tenant_id=tenant_id))).value_or([]), tenant_id, None)
        items = []
        for r in rows:
            d = _dims(r)
            score = d.get("retarget_score")
            if score is None:
                continue
            rec_status = d.get("retarget_status", "pending")
            if status and rec_status != status:
                continue
            items.append({
                "recommendation_id": r.get("id") or r.get("metric_name"),
                "type": d.get("recommendation_type", "retarget"),
                "reason": d.get("reason"),
                "status": rec_status,
                "score": score,
                "campaign_id": d.get("campaign_id"),
                "journey_id": d.get("journey_id"),
                "computed_at": r.get("materialized_at"),
            })
        items.sort(key=lambda x: x.get("score") or 0, reverse=True)
        items = items[:limit]
        summary = {"total": len(items), "by_status": dict(Counter(i["status"] for i in items))}
        return _envelope(entity_id, tenant_id, "retarget_recommendations", "all", items, summary, ["retarget_recommendations"], limit=limit)

    async def web2(self, entity_id: str, tenant_id: str, window: str = "30d") -> dict:
        """TradFi portfolio, bank accounts, credit signals (requires 'credit' consent)."""
        consent_read = await _safe(
            "web2.consent", self._consent.get_consent(tenant_id, entity_id)
        )
        consent = consent_read.value_or(None)
        grants: list[str] = []
        snapshot_id = None
        if isinstance(consent, dict):
            grants = list(consent.get("granted_purposes") or consent.get("purposes") or [])
            if consent.get("credit_consent") is True and "credit" not in grants:
                grants.append("credit")
            snapshot_id = consent.get("snapshot_id")

        # Central consent PolicyDecision — records explainable evidence
        # (policy_decision_id) for this sensitive credit-surface access. The gate
        # behavior is unchanged; the decision is additive.
        decision_read = await _safe("web2.policy", consent_policy_engine.decide(
            tenant_id=tenant_id, actor_id=tenant_id, action="render_profile360",
            resource_type="profile360.web2", resource_id=entity_id, subject_ref=entity_id,
            purpose="credit", granted_purposes=grants, consent_snapshot_id=snapshot_id,
            redactable_fields=["credit_signals", "tradfi_portfolio", "bank_accounts"],
        ))
        decision = decision_read.value_or(None)
        policy_decision_id = getattr(decision, "policy_decision_id", None)
        has_consent = bool(getattr(decision, "allowed", "credit" in grants))
        if not has_consent:
            return _envelope(
                entity_id, tenant_id, "web2", window, [],
                {"consent_required": not _fence_blocked(decision), "granted": False,
                 "policy_decision_id": policy_decision_id,
                 "denied_reason": getattr(decision, "denied_reason", None),
                 "fence": getattr(decision, "fence", None),
                 "redacted_fields": getattr(decision, "redacted_fields", [])},
                ["plaid", "gold_credit_signals", "gold_tradfi_portfolio"],
            )

        cutoff = _window_cutoff(window)
        tradfi_read, credit_read = await asyncio.gather(
            _safe("web2.tradfi", self._tradfi_portfolio.get_metrics(entity_id, tenant_id=tenant_id)),
            _safe("web2.credit", self._credit_signals.get_metrics(entity_id, tenant_id=tenant_id)),
        )
        tradfi_rows = _filter(tradfi_read.value_or([]), tenant_id, cutoff)
        credit_rows = _filter(credit_read.value_or([]), tenant_id, cutoff)
        items = []
        for r in tradfi_rows:
            v, d = _val(r), _dims(r)
            if isinstance(v, dict) and v:
                items.append({"data_type": "tradfi", **v, "computed_at": r.get("materialized_at")})
            else:
                items.append({"data_type": "tradfi", "account_type": d.get("account_type"), "balance_usd": d.get("balance_usd"), "institution": d.get("institution"), "computed_at": r.get("materialized_at")})
        for r in credit_rows:
            v, d = _val(r), _dims(r)
            if isinstance(v, dict) and v:
                items.append({"data_type": "credit", **v, "computed_at": r.get("materialized_at")})
            else:
                items.append({"data_type": "credit", "credit_score": d.get("credit_score"), "bureau": d.get("bureau"), "computed_at": r.get("materialized_at")})
        summary = {
            "tradfi_accounts": sum(1 for i in items if i.get("data_type") == "tradfi"),
            "credit_signals": sum(1 for i in items if i.get("data_type") == "credit"),
            "consent_granted": True,
            "policy_decision_id": policy_decision_id,
        }
        return _envelope(entity_id, tenant_id, "web2", window, items, summary, ["plaid", "gold_credit_signals", "gold_tradfi_portfolio"])

    async def protocol_metrics(self, entity_id: str, tenant_id: str, window: str = "30d") -> dict:
        """Protocol TVL history, volume, and fee revenue."""
        cutoff = _window_cutoff(window)
        rows = _filter((await _safe("protocol_metrics", self._web3_metrics.get_metrics(entity_id, tenant_id=tenant_id))).value_or([]), tenant_id, cutoff)
        items = []
        for r in rows:
            v, d = _val(r), _dims(r)
            if isinstance(v, dict) and v:
                items.append({**v, "computed_at": r.get("materialized_at")})
            else:
                items.append({
                    "date": d.get("date"),
                    "tvl_usd": d.get("tvl_usd"),
                    "volume_usd": d.get("volume_usd"),
                    "fee_revenue_usd": d.get("fee_revenue_usd"),
                    "unique_users": d.get("unique_users"),
                    "computed_at": r.get("materialized_at"),
                })
        items.sort(key=lambda x: x.get("date") or "", reverse=True)
        tvl_values = [float(i["tvl_usd"]) for i in items if i.get("tvl_usd") is not None]
        avg_tvl = round(sum(tvl_values) / len(tvl_values), 2) if tvl_values else None
        summary = {"data_days": len(items), "avg_tvl_usd": avg_tvl}
        return _envelope(entity_id, tenant_id, "protocol_metrics", window, items, summary, ["defillama", "gold_web3_daily_metrics"])

    async def governance_activity(
        self,
        entity_id: str,
        tenant_id: str,
        window: str = "30d",
        limit: int = 20,
    ) -> dict:
        """Governance proposals, votes, and participation rate."""
        cutoff = _window_cutoff(window)
        all_rows = _filter((await _safe("governance_activity", self._governance.get_metrics(entity_id, tenant_id=tenant_id))).value_or([]), tenant_id, cutoff)
        items = []
        for r in all_rows:
            v, d = _val(r), _dims(r)
            if isinstance(v, dict) and v:
                items.append({**v, "computed_at": r.get("materialized_at")})
            else:
                items.append({
                    "proposal_id": d.get("proposal_id"),
                    "vote": d.get("vote"),
                    "voting_power": d.get("voting_power"),
                    "outcome": d.get("outcome"),
                    "protocol": d.get("protocol"),
                    "voted_at": d.get("voted_at"),
                    "computed_at": r.get("materialized_at"),
                })
        items = items[:limit]
        votes_for = sum(1 for i in items if i.get("vote") in ("for", "yes", "1", True))
        votes_against = sum(1 for i in items if i.get("vote") in ("against", "no", "0", False))
        participation_rate = round(len(items) / max(1, len(all_rows)), 4)
        summary = {
            "proposal_count": len(items),
            "votes_for": votes_for,
            "votes_against": votes_against,
            "participation_rate": participation_rate,
        }
        return _envelope(entity_id, tenant_id, "governance_activity", window, items, summary, ["snapshot", "silver_web3_events"], limit=limit)
