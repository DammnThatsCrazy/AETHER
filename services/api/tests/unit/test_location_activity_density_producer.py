"""Gold temporal heatmap rows for recorded places (Location360 activity_density)."""

from __future__ import annotations

import asyncio

import pytest

from graph.geo import location_producers as lp
from repositories.lake import GoldRepository


class _Gold:
    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}

    async def find_by_id(self, record_id):
        return self.rows.get(record_id)

    async def materialize(self, *, metric_name, entity_id, entity_type, value, dimensions, source_tag, tenant_id):
        rid = GoldRepository.compute_record_id(tenant_id, metric_name, entity_id, entity_type)
        row = {"id": rid, "metric_name": metric_name, "entity_id": entity_id, "tenant_id": tenant_id,
               "value": value, "dimensions": dimensions, "source_tag": source_tag,
               "materialized_at": "2026-12-01T10:00:00+00:00"}
        self.rows[rid] = row
        return row


@pytest.fixture
def gold(monkeypatch):
    fake = _Gold()
    import repositories.lake as lake

    monkeypatch.setattr(lake, "gold_temporal_heatmap", fake)
    return fake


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
    assert len(gold.rows) == 1


def test_redelivered_event_is_not_counted_twice(gold):
    asyncio.run(lp.record_location_activity("t1", "ent", "loc-1", _payload("e1")))
    row = asyncio.run(lp.record_location_activity("t1", "ent", "loc-1", _payload("e1")))
    assert row["value"]["activity_count"] == 1


@pytest.mark.parametrize("args", [
    ("", "ent", "loc", _payload("e1")),
    ("t1", "", "loc", _payload("e1")),
    ("t1", "ent", None, _payload("e1")),
    ("t1", "ent", "loc", {"event_id": "", "timestamp": "2026-12-01T00:00:00Z"}),
    ("t1", "ent", "loc", {"event_id": "e1", "timestamp": "2026-12-01T00:00:00"}),
])
def test_incomplete_inputs_record_nothing(gold, args):
    assert asyncio.run(lp.record_location_activity(*args)) is None
    assert gold.rows == {}


def test_store_errors_never_fail_ingestion(monkeypatch):
    class _Broken:
        async def find_by_id(self, _):
            raise RuntimeError("down")

    import repositories.lake as lake

    monkeypatch.setattr(lake, "gold_temporal_heatmap", _Broken())
    assert asyncio.run(lp.record_location_activity("t1", "ent", "loc", _payload("e1"))) is None
