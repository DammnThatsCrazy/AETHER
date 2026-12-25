"""Profile activity read from whole sessions: local-time heatmap and session counts."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

import pytest

from identity.profile.session_activity import activity_heatmap, read_entity_sessions


@dataclass
class _Ids:
    user_ids: tuple = ("u1",)
    truncated: bool = False
    available: bool = True
    reason: str | None = None


class _Analytics:
    def __init__(self, rows_by_user: dict[str, list[dict]]):
        self.rows_by_user = rows_by_user

    async def query_sessions(self, tenant_id, params, limit=50):
        rows = [dict(r, tenant_id=tenant_id) for r in self.rows_by_user.get(params["user_id"], [])]
        rows.sort(key=lambda r: r["last_seen_at"], reverse=True)
        return rows[:limit]


def _session(sid, first, count=1, zone=None, last=None):
    row = {"session_id": sid, "first_seen_at": first, "last_seen_at": last or first, "event_count": count}
    if zone:
        row["device_timezone"] = zone
    return row


def _ids(*user_ids, available=True):
    async def resolve(tenant_id, entity_id):
        return _Ids(user_ids=user_ids, available=available)
    return resolve


def test_los_angeles_evening_activity_reads_as_evening_locally():
    # Monday 8 PM in Los Angeles (winter, UTC-8) is Tuesday 04:00 UTC.
    rows = [_session("s1", "2026-01-13T04:00:00Z", count=5, zone="America/Los_Angeles")]
    _, summary = activity_heatmap(rows)
    assert summary["peak_hour_utc"] == 4
    assert summary["peak_hour_local"] == 20
    assert summary["peak_day_local"] == "monday"
    assert summary["timezone"] == "America/Los_Angeles"
    assert summary["timezone_known"] is True
    assert summary["aggregation_basis"] == "subject_local"


def test_peak_comes_from_hour_totals_not_the_biggest_single_cell():
    # Hour 9 is busiest overall (3 weekdays x 4) though hour 22 has the single biggest cell (10).
    rows = [
        _session("a", "2026-03-02T09:00:00Z", 4, "UTC"),
        _session("b", "2026-03-03T09:00:00Z", 4, "UTC"),
        _session("c", "2026-03-04T09:00:00Z", 4, "UTC"),
        _session("d", "2026-03-05T22:00:00Z", 10, "UTC"),
    ]
    _, summary = activity_heatmap(rows)
    assert summary["peak_hour_utc"] == 9
    assert summary["peak_hour_local"] == 9


def test_event_volume_is_counted_not_one_per_place_and_hour():
    rows = [_session("s1", "2026-03-02T09:00:00Z", count=100, zone="UTC")]
    items, summary = activity_heatmap(rows)
    assert summary["sample_size"] == 100
    assert summary["measure"] == "session_event_volume"
    assert {i["activity_count"] for i in items} == {100}


def test_each_session_keeps_the_zone_it_happened_in():
    # Same UTC hour, two zones: London morning, Tokyo evening. Neither is reinterpreted.
    rows = [
        _session("ldn", "2026-01-12T09:00:00Z", 1, "Europe/London"),
        _session("tyo", "2026-01-12T09:00:00Z", 3, "Asia/Tokyo"),
    ]
    items, summary = activity_heatmap(rows)
    local_hours = {i["hour"]: i["activity_count"] for i in items if i["basis"] == "subject_local"}
    assert local_hours == {9: 1, 18: 3}
    assert summary["timezone"] == "Asia/Tokyo"
    assert summary["timezone_confidence"] == 0.75
    assert summary["timezones_observed"] == ["Asia/Tokyo", "Europe/London"]


def test_dst_is_resolved_for_the_actual_instant():
    # 17:00 UTC is 9 AM in LA in winter (PST) and 10 AM in summer (PDT).
    winter = activity_heatmap([_session("w", "2026-01-15T17:00:00Z", 1, "America/Los_Angeles")])[1]
    summer = activity_heatmap([_session("s", "2026-07-15T17:00:00Z", 1, "America/Los_Angeles")])[1]
    assert winter["peak_hour_local"] == 9
    assert summer["peak_hour_local"] == 10


def test_unknown_zone_is_reported_unknown_not_assumed_utc():
    rows = [_session("s1", "2026-01-13T04:00:00Z", 5), _session("s2", "2026-01-13T05:00:00Z", 5, "Not/AZone")]
    items, summary = activity_heatmap(rows)
    assert summary["timezone_known"] is False
    assert summary["timezone"] is None
    assert summary["peak_hour_local"] is None
    assert summary["local_coverage"] == 0
    assert summary["aggregation_basis"] == "utc"
    assert all(i["basis"] == "utc" for i in items)


@pytest.mark.asyncio
async def test_window_applies_to_when_activity_happened():
    analytics = _Analytics({"u1": [
        _session("old", "2025-06-01T10:00:00Z", 3, last="2026-12-20T10:00:00Z"),  # old start, recently touched
        _session("new", "2026-12-20T10:00:00Z", 2),
    ]})
    read = await read_entity_sessions(
        analytics, "t1", "e1", since=datetime(2026, 12, 1, tzinfo=timezone.utc), resolve_user_ids=_ids("u1")
    )
    assert [r["session_id"] for r in read.rows] == ["new"]


@pytest.mark.asyncio
async def test_sessions_are_read_per_session_across_every_user_id():
    # 30 sessions x 15 events: an event-capped read of 30 events would see 2 sessions.
    rows = [_session(f"s{i}", f"2026-12-{(i % 28) + 1:02d}T10:00:00Z", 15) for i in range(30)]
    analytics = _Analytics({"u1": rows[:20], "u2": rows[20:]})
    read = await read_entity_sessions(analytics, "t1", "e1", resolve_user_ids=_ids("u1", "u2"))
    assert len(read.rows) == 30
    assert read.truncated is False


@pytest.mark.asyncio
async def test_a_read_at_the_bound_is_reported_truncated():
    analytics = _Analytics({"u1": [_session(f"s{i}", "2026-12-01T10:00:00Z") for i in range(5)]})
    read = await read_entity_sessions(analytics, "t1", "e1", per_user_limit=5, resolve_user_ids=_ids("u1"))
    assert read.truncated is True


@pytest.mark.asyncio
async def test_unavailable_identity_is_unavailable_not_empty():
    read = await read_entity_sessions(_Analytics({}), "t1", "e1", resolve_user_ids=_ids(available=False))
    assert read.available is False


@pytest.mark.asyncio
async def test_profile_sessions_endpoint_counts_sessions_from_rollups(monkeypatch):
    from identity.profile import session_activity
    from identity.profile.aggregator import Profile360Aggregator

    rows = [_session(f"s{i}", f"2026-12-{i + 1:02d}T10:00:00Z", 15, "UTC") for i in range(30)]
    analytics = _Analytics({"u1": rows})

    real = session_activity.read_entity_sessions

    async def fake(analytics_repo, tenant_id, entity_id, **kw):
        return await real(analytics_repo, tenant_id, entity_id, resolve_user_ids=_ids("u1"), **kw)

    monkeypatch.setattr(session_activity, "read_entity_sessions", fake)
    agg = Profile360Aggregator.__new__(Profile360Aggregator)
    agg._analytics = analytics
    out = await agg.sessions("e1", "t1", limit=30)
    assert out["summary"]["session_count"] == 30
    assert out["summary"]["total_events"] == 450
    assert out["summary"]["basis"] == "session_rollups"
    assert out["items"][0]["session_id"] == "s29"
    assert out["items"][0]["started_at"] == "2026-12-30T10:00:00Z"


def test_ingestion_keeps_only_a_valid_device_zone():
    from ingestion.ingestion.workers import build_analytics_event_record

    base = {"event_type": "track", "timestamp": "2026-12-01T10:00:00Z", "user_id": "u1", "session_id": "s1"}
    good = build_analytics_event_record({**base, "context": {"timezone": "America/Los_Angeles"}}, tenant_id="t1", event_id="e1")
    bad = build_analytics_event_record({**base, "context": {"timezone": "EST"}}, tenant_id="t1", event_id="e2")
    none = build_analytics_event_record(base, tenant_id="t1", event_id="e3")
    assert good["device_timezone"] == "America/Los_Angeles"
    assert "device_timezone" not in bad
    assert "device_timezone" not in none


def test_session_rollup_carries_zone_platform_and_device():
    from repositories.repos import _SessionStore

    store = _SessionStore()
    event = {"tenant_id": "t1", "session_id": "s1", "user_id": "u1", "event_type": "page",
             "occurred_at": "2026-12-01T10:00:00.000000Z", "device_timezone": "Europe/Paris",
             "properties": {"platform": "web", "device_id": "d1"}}
    store.advance_in_memory("r1", event, "2026-12-01T10:00:01.000000Z")
    row = store._store["r1"]
    assert row["device_timezone"] == "Europe/Paris"
    assert row["platform"] == "web"
    assert row["device_id"] == "d1"


class _Gold:
    def __init__(self, rows):
        self.rows = rows

    async def get_metrics(self, entity_id, tenant_id=None):
        return self.rows


def _intel(analytics, gold_rows=()):
    from identity.profile.intelligence import IntelligenceAggregator

    stub = _Gold([])
    return IntelligenceAggregator(
        entity_tiers_repo=stub, asset_composition_repo=stub, pnl_repo=stub, trading_profile_repo=stub,
        location_history_repo=stub, temporal_heatmap_repo=_Gold(list(gold_rows)), social_intelligence_repo=stub,
        journey_economics_repo=stub, ad_spend_repo=stub, credit_signals_repo=stub, tradfi_portfolio_repo=stub,
        web3_daily_metrics_repo=stub, governance_repo=stub, consent_repo=object(), analytics_repo=analytics,
    )


@pytest.mark.asyncio
async def test_heatmap_endpoint_reads_sessions_in_local_time(monkeypatch):
    from identity.identity import profile_identity

    monkeypatch.setattr(profile_identity, "resolved_sdk_user_ids", _ids("u1"))
    from shared.common.common import utc_now

    recent = utc_now().replace(hour=4, minute=0, second=0, microsecond=0).isoformat()
    analytics = _Analytics({"u1": [_session("s1", recent, 7, "America/Los_Angeles")]})
    out = await _intel(analytics).temporal_heatmap("e1", "t1", window="30d")
    assert out["provenance"]["sources"] == ["analytics_sessions"]
    assert out["summary"]["window_basis"] == "activity_time"
    assert out["summary"]["peak_hour_utc"] == 4
    assert out["summary"]["peak_hour_local"] in (20, 21)  # PST or PDT
    assert out["summary"]["sample_size"] == 7


@pytest.mark.asyncio
async def test_heatmap_timezone_comes_from_the_shared_resolution(monkeypatch):
    """An even split between two offsets is conflicted, not the larger share."""
    from identity.identity import profile_identity

    monkeypatch.setattr(profile_identity, "resolved_sdk_user_ids", _ids("u1"))
    from shared.common.common import utc_now

    recent = utc_now().replace(minute=0, second=0, microsecond=0).isoformat()
    analytics = _Analytics({"u1": [
        _session("s1", recent, 5, "America/Los_Angeles"), _session("s2", recent, 5, "Asia/Tokyo"),
    ]})
    out = await _intel(analytics).temporal_heatmap("e1", "t1", window="30d")
    summary = out["summary"]
    assert summary["timezone_state"] == "conflicted" and summary["timezone_known"] is False
    assert summary["timezone"] is None and summary["timezone_reason"] == "device_zones_split"
    # Each event is still binned in its own session's zone.
    assert summary["aggregation_basis"] == "subject_local"


@pytest.mark.asyncio
async def test_heatmap_fallback_is_labelled_lifetime_utc_place_counts(monkeypatch):
    from identity.identity import profile_identity

    monkeypatch.setattr(profile_identity, "resolved_sdk_user_ids", _ids())  # no SDK ids
    gold = [
        {"tenant_id": "t1", "value": {"day_of_week": "monday", "hour_utc": 9, "activity_count": 4}},
        {"tenant_id": "t1", "value": {"day_of_week": "tuesday", "hour_utc": 9, "activity_count": 4}},
        {"tenant_id": "t1", "value": {"day_of_week": "friday", "hour_utc": 22, "activity_count": 6}},
    ]
    out = await _intel(_Analytics({}), gold).temporal_heatmap("e1", "t1", window="30d")
    s = out["summary"]
    assert s["measure"] == "recorded_place_observations"
    assert s["window_basis"] == "lifetime_not_windowed"
    assert s["peak_hour_utc"] == 9  # 8 across weekdays beats the single 6 cell
    assert s["timezone_known"] is False and s["peak_hour_local"] is None


@pytest.mark.asyncio
async def test_journey_economics_separates_average_from_aggregate_roas():
    gold = [
        {"tenant_id": "t1", "value": {"journey_id": "a", "roas": 10.0, "revenue_attributed_usd": 100.0, "ad_spend_usd": 10.0}},
        {"tenant_id": "t1", "value": {"journey_id": "b", "roas": 1.0, "revenue_attributed_usd": 1000.0, "ad_spend_usd": 1000.0}},
    ]
    from identity.profile.intelligence import IntelligenceAggregator

    stub = _Gold([])
    agg = IntelligenceAggregator(
        entity_tiers_repo=stub, asset_composition_repo=stub, pnl_repo=stub, trading_profile_repo=stub,
        location_history_repo=stub, temporal_heatmap_repo=stub, social_intelligence_repo=stub,
        journey_economics_repo=_Gold(gold), ad_spend_repo=stub, credit_signals_repo=stub, tradfi_portfolio_repo=stub,
        web3_daily_metrics_repo=stub, governance_repo=stub, consent_repo=object(),
    )
    out = await agg.journey_economics("e1", "t1", window="lifetime", limit=1)
    s = out["summary"]
    assert s["avg_roas"] == 5.5
    assert s["aggregate_roas"] == round(1100 / 1010, 4)  # 1.09x, not 5.5x
    assert s["journey_count"] == 2 and s["returned"] == 1  # summary covers both, page has one


@pytest.mark.asyncio
async def test_funnel_keeps_zero_stages_and_never_skips_one_for_a_rate():
    def stage(name, n):
        return [{"tenant_id": "t1", "dimensions": {"funnel_stage": name}} for _ in range(n)]

    from identity.profile.intelligence import IntelligenceAggregator

    stub = _Gold([])
    agg = IntelligenceAggregator(
        entity_tiers_repo=stub, asset_composition_repo=stub, pnl_repo=stub, trading_profile_repo=stub,
        location_history_repo=stub, temporal_heatmap_repo=stub, social_intelligence_repo=stub,
        journey_economics_repo=_Gold(stage("Impression", 100) + stage("Visit", 20)), ad_spend_repo=stub,
        credit_signals_repo=stub, tradfi_portfolio_repo=stub, web3_daily_metrics_repo=stub,
        governance_repo=stub, consent_repo=object(),
    )
    out = await agg.funnel("e1", "t1", window="lifetime")
    by = {i["stage"]: i for i in out["items"]}
    assert by["Click"]["count"] == 0 and by["Click"]["conversion_rate"] == 0.0
    # Visit is not 20% of impressions: the stage before it is empty.
    assert by["Visit"]["conversion_rate"] is None and by["Visit"]["after_empty_stage"] is True
    assert out["summary"]["stages_after_an_empty_stage"] == ["Visit"]


@pytest.mark.asyncio
async def test_heatmap_timezone_agrees_with_the_timezone_endpoint_when_residence_disagrees(monkeypatch):
    """Tokyo device evidence against a Chicago residence is conflicted here, as in GET /timezone."""
    from identity.identity import profile_identity
    from identity.profile import subject_timezone
    from shared.common.common import utc_now

    monkeypatch.setattr(profile_identity, "resolved_sdk_user_ids", _ids("u1"))

    async def _chicago(tenant_id, entity_id, now):
        return subject_timezone.PlaceZoneEvidence(zone="America/Chicago", location_id="loc-home")

    monkeypatch.setattr(subject_timezone, "_residence_place_zone", _chicago)
    recent = utc_now().replace(minute=0, second=0, microsecond=0).isoformat()
    analytics = _Analytics({"u1": [_session("s1", recent, 9, "Asia/Tokyo")]})

    endpoint = await subject_timezone.resolve_subject_timezone("t1", "e1", analytics=analytics)
    summary = (await _intel(analytics).temporal_heatmap("e1", "t1", window="30d"))["summary"]
    assert endpoint["state"] == "conflicted"
    assert (summary["timezone_state"], summary["timezone_known"], summary["timezone"]) == (
        "conflicted", False, None)
    assert summary["timezone_reason"] == endpoint["reason"]
    # The cells themselves are still in the session's own zone.
    assert summary["aggregation_basis"] == "subject_local"
