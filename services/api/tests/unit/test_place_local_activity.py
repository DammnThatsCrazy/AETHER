"""Where and when together: place observations binned in the place's own local time."""

from __future__ import annotations

import asyncio

import pytest

from graph.geo import location_producers as lp
from graph.geographic360.provider import _place_local_point
from repositories.lake import GoldRepository


@pytest.fixture
def gold(monkeypatch):
    repo = GoldRepository("temporal_heatmap_place_local_test")
    import repositories.lake as lake

    monkeypatch.setattr(lake, "gold_temporal_heatmap", repo)
    repo._store.clear()
    yield repo
    repo._store.clear()


def _payload(event_id, ts, zone="Asia/Tokyo"):
    payload = {"event_id": event_id, "timestamp": ts, "server_context": {}}
    if zone is not None:
        payload["server_context"]["time_zone"] = zone
    return payload


def _rows(gold):
    utc = [r for r in gold._store.values() if not lp.is_place_local_activity_row(r)]
    local = [r for r in gold._store.values() if lp.is_place_local_activity_row(r)]
    return utc, local


def test_an_observation_is_binned_in_utc_and_in_the_places_local_time(gold):
    # 01:30 UTC on a Wednesday is 10:30 on Wednesday in Tokyo.
    asyncio.run(lp.record_location_activity("t1", "ent", "loc-1", _payload("e1", "2026-12-02T01:30:00Z")))
    (utc,), (local,) = _rows(gold)
    assert (utc["value"]["day_of_week"], utc["value"]["hour_utc"]) == ("wednesday", 1)
    assert local["value"] == {"location_id": "loc-1", "local_timezone": "Asia/Tokyo",
                              "day_of_week_local": "wednesday", "hour_local": 10, "activity_count": 1}
    assert local["dimensions"]["source_event_ids"] == ["e1"]


def test_daylight_saving_is_applied_per_event(gold):
    # 13:00 UTC is 09:00 in New York in July (EDT) and 08:00 in January (EST):
    # one UTC bin, two local hours.
    asyncio.run(lp.record_location_activity(
        "t1", "ent", "loc-1", _payload("summer", "2026-07-01T13:00:00Z", "America/New_York")))
    asyncio.run(lp.record_location_activity(
        "t1", "ent", "loc-1", _payload("winter", "2026-01-07T13:00:00Z", "America/New_York")))
    utc, local = _rows(gold)
    assert len(utc) == 1 and utc[0]["value"]["activity_count"] == 2
    assert sorted(r["value"]["hour_local"] for r in local) == [8, 9]


def test_no_or_invalid_zone_records_only_the_utc_bin(gold):
    asyncio.run(lp.record_location_activity("t1", "ent", "loc-1", _payload("e1", "2026-12-02T01:30:00Z", None)))
    asyncio.run(lp.record_location_activity("t1", "ent", "loc-1", _payload("e2", "2026-12-02T01:30:00Z", "Mars/Olympus")))
    utc, local = _rows(gold)
    assert len(utc) == 1 and local == []


def test_a_redelivered_event_is_not_counted_twice_locally(gold):
    for _ in range(2):
        asyncio.run(lp.record_location_activity("t1", "ent", "loc-1", _payload("e1", "2026-12-02T01:30:00Z")))
    _, (local,) = _rows(gold)
    assert local["value"]["activity_count"] == 1


def test_geographic360_reads_a_local_bin_as_a_local_point():
    row = {"metric_name": "location_activity_local:loc-1:Asia/Tokyo:wednesday:10",
           "value": {"location_id": "loc-1", "local_timezone": "Asia/Tokyo",
                     "day_of_week_local": "wednesday", "hour_local": 10, "activity_count": 3}}
    assert lp.is_place_local_activity_row(row)
    point = _place_local_point(row, "loc-1")
    assert point["hourLocal"] == 10 and point["localTimezone"] == "Asia/Tokyo"
    assert point["activityCount"] == 3
    assert _place_local_point({**row, "value": {**row["value"], "hour_local": 24}}, "loc-1") is None
    assert not lp.is_place_local_activity_row(
        {"metric_name": "location_activity:loc-1:wednesday:01", "value": {"hour_utc": 1}})


def test_profile_fallback_heatmap_takes_its_local_peak_from_place_local_bins(monkeypatch):
    from identity.profile.intelligence import IntelligenceAggregator

    rows = [
        {"tenant_id": "t1", "entity_id": "ent", "metric_name": "location_activity:loc-1:wednesday:01",
         "value": {"location_id": "loc-1", "day_of_week": "wednesday", "hour_utc": 1, "activity_count": 4}},
        {"tenant_id": "t1", "entity_id": "ent", "metric_name": "location_activity_local:loc-1:Asia/Tokyo:wednesday:10",
         "value": {"location_id": "loc-1", "local_timezone": "Asia/Tokyo", "day_of_week_local": "wednesday",
                   "hour_local": 10, "activity_count": 4}},
    ]

    class _Heatmap:
        async def get_metrics(self, entity_id, tenant_id=None):
            return rows

    class _NoSessions:
        available, user_id_count, reason, rows, truncated = False, 0, "no_sdk_user_ids", [], False

    async def _no_sessions(*a, **k):
        return _NoSessions()

    import identity.profile.session_activity as sa

    monkeypatch.setattr(sa, "read_entity_sessions", _no_sessions)
    intel = IntelligenceAggregator.__new__(IntelligenceAggregator)
    intel._temporal_heatmap = _Heatmap()
    intel._analytics_repo = lambda: None
    out = asyncio.run(intel.temporal_heatmap("ent", "t1", window="30d"))
    summary = out["summary"] if "summary" in out else out["data"]["summary"]
    assert summary["peak_hour_utc"] == 1
    assert summary["peak_hour_local"] == 10
    assert summary["timezone"] == "Asia/Tokyo" and summary["timezone_known"] is True
    assert summary["timezone_source"] == "place_network_lookup"
    assert summary["sample_size"] == 4  # UTC bins only: local bins are the same observations
