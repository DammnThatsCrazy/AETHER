"""Gold temporal heatmap rows for recorded places (Location360 activity_density)."""

from __future__ import annotations

import asyncio

import pytest

from graph.geo import location_producers as lp
from repositories.lake import GoldRepository


@pytest.fixture
def gold(monkeypatch):
    repo = GoldRepository("temporal_heatmap_activity_test")
    import repositories.lake as lake

    monkeypatch.setattr(lake, "gold_temporal_heatmap", repo)
    repo._store.clear()
    yield repo
    repo._store.clear()


def _payload(event_id, ts="2026-12-01T18:30:00-08:00"):
    return {"event_id": event_id, "timestamp": ts}


def test_counts_recorded_place_in_utc_bin_naming_the_location(gold):
    row = asyncio.run(lp.record_location_activity("t1", "ent", "loc-1", _payload("e1")))
    assert row["value"] == {"location_id": "loc-1", "day_of_week": "wednesday",
                            "hour_utc": 2, "activity_count": 1}
    assert row["dimensions"]["location_id"] == "loc-1"
    assert row["dimensions"]["source_event_ids"] == ["e1"]
    row = asyncio.run(lp.record_location_activity("t1", "ent", "loc-1", _payload("e2", "2026-12-02T02:05:00Z")))
    assert row["value"]["activity_count"] == 2
    assert len(gold._store) == 1


def test_redelivered_event_is_not_counted_twice(gold):
    asyncio.run(lp.record_location_activity("t1", "ent", "loc-1", _payload("e1")))
    assert asyncio.run(lp.record_location_activity("t1", "ent", "loc-1", _payload("e1"))) is None
    (row,) = gold._store.values()
    assert row["value"]["activity_count"] == 1
    assert row["dimensions"]["source_event_ids"] == ["e1"]


def test_concurrent_observations_in_one_bin_are_all_counted(gold):
    async def run():
        await asyncio.gather(*(
            lp.record_location_activity("t1", "ent", "loc-1", _payload(f"c{i}")) for i in range(20)))

    asyncio.run(run())
    (row,) = gold._store.values()
    assert row["value"]["activity_count"] == 20
    assert sorted(row["dimensions"]["source_event_ids"]) == sorted(f"c{i}" for i in range(20))


def test_event_memory_keeps_the_latest_events(gold, monkeypatch):
    monkeypatch.setattr(lp, "LOCATION_ACTIVITY_EVENT_MEMORY", 2)
    for event in ("m1", "m2", "m3"):
        asyncio.run(lp.record_location_activity("t1", "ent", "loc-1", _payload(event)))
    (row,) = gold._store.values()
    assert row["value"]["activity_count"] == 3
    assert row["dimensions"]["source_event_ids"] == ["m2", "m3"]


def test_another_tenants_row_is_never_counted_into(gold):
    rid = GoldRepository.compute_record_id("t1", "m", "ent", "entity")
    gold._store[rid] = {"id": rid, "tenant_id": "other", "value": {"activity_count": 5},
                        "dimensions": {"source_event_ids": []}}
    assert asyncio.run(gold.increment_counted_event(
        metric_name="m", entity_id="ent", entity_type="entity", tenant_id="t1",
        event_id="x", value={}, dimensions={})) is None
    assert gold._store[rid]["value"]["activity_count"] == 5


@pytest.mark.parametrize("args", [
    ("", "ent", "loc", _payload("e1")),
    ("t1", "", "loc", _payload("e1")),
    ("t1", "ent", None, _payload("e1")),
    ("t1", "ent", "loc", {"event_id": "", "timestamp": "2026-12-01T00:00:00Z"}),
    ("t1", "ent", "loc", {"event_id": "e1", "timestamp": "2026-12-01T00:00:00"}),
])
def test_incomplete_inputs_record_nothing(gold, args):
    assert asyncio.run(lp.record_location_activity(*args)) is None
    assert gold._store == {}


def test_store_errors_never_fail_ingestion(monkeypatch):
    class _Broken:
        async def increment_counted_event(self, **_):
            raise RuntimeError("down")

    import repositories.lake as lake

    monkeypatch.setattr(lake, "gold_temporal_heatmap", _Broken())
    assert asyncio.run(lp.record_location_activity("t1", "ent", "loc", _payload("e1"))) is None
