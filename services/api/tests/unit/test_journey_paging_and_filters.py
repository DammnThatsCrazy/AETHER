"""Journey pages never repeat steps; unreadable filters never widen the read."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from unittest.mock import patch

import pytest

from identity.profile.aggregator import (
    JourneyCursorError,
    Profile360Aggregator,
    decode_journey_cursor,
    encode_journey_cursor,
)
from shared.temporal.instant import TemporalError
from shared.temporal.windows import resolve_filter_bound

_STEPS = [
    # The compiler numbers steps from 0 in time order.
    {"step_id": f"s-{i + 1}", "step_position": i, "activity_family": "web2", "activity_type": "page_view",
     "occurred_at": f"2026-06-01T00:{i:02d}:00Z", "evidence_summary": {}}
    for i in range(7)
]


class _Steps:
    def __init__(self):
        self.calls = []

    async def list_by_version(self, tenant_id, version, *, limit, cursor=None, families=None, after=None, before=None, **_):
        self.calls.append({"limit": limit, "cursor": cursor, "after": after, "before": before})
        rows = [s for s in _STEPS if cursor is None or s["step_position"] > int(cursor)]
        return [dict(r) for r in rows[:limit]]


class _Journeys:
    def __init__(self, version="jv-1"):
        self.version = version

    async def find_current_for_profile(self, tenant_id, entity_id):
        return [{"journey_id": "j-1", "journey_version_id": self.version, "compiler_version": "2.0",
                 "step_count": len(_STEPS), "conversion_ids": []}]


class _Credits:
    async def list_active_credits_for_conversions(self, tenant_id, ids):
        return []


def _page(cursor=None, version="jv-1", steps=None, **kw):
    steps = steps or _Steps()
    agg = Profile360Aggregator.__new__(Profile360Aggregator)
    with patch("journeys.measurement.repositories.journey_repo.JourneyRepository", lambda: _Journeys(version)), \
         patch("journeys.measurement.repositories.journey_step_repo.JourneyStepRepository", lambda: steps), \
         patch("journeys.measurement.repositories.attribution_run_repo.AttributionRunRepository", _Credits):
        return asyncio.run(agg.unified_journey("p1", "t1", steps_limit=3, cursor=cursor, **kw)), steps


def test_load_more_returns_the_next_steps_never_the_first_page_again():
    first, _ = _page()
    assert [s["step_id"] for s in first["steps"]] == ["s-1", "s-2", "s-3"]
    assert first["pagination"]["has_more"] is True
    second, _ = _page(cursor=first["pagination"]["next_cursor"])
    assert [s["step_id"] for s in second["steps"]] == ["s-4", "s-5", "s-6"]
    third, _ = _page(cursor=second["pagination"]["next_cursor"])
    assert [s["step_id"] for s in third["steps"]] == ["s-7"]
    assert third["pagination"]["has_more"] is False and third["pagination"]["next_cursor"] is None


def test_a_cursor_from_an_earlier_journey_version_is_refused():
    with pytest.raises(JourneyCursorError) as exc:
        _page(cursor=encode_journey_cursor("jv-0", 2))
    assert exc.value.code == "journey_version_changed"


def test_an_unreadable_cursor_is_refused_not_restarted():
    with pytest.raises(JourneyCursorError) as exc:
        decode_journey_cursor("not-a-cursor")
    assert exc.value.code == "cursor_invalid"


def test_date_filters_resolve_in_the_named_zone_and_cover_the_end_day():
    out, steps = _page(after="2026-06-01", before="2026-06-01", zone_id="America/New_York")
    call = steps.calls[0]
    assert call["after"] == datetime(2026, 6, 1, 4, tzinfo=timezone.utc)
    assert call["before"] == datetime(2026, 6, 2, 4, tzinfo=timezone.utc)
    assert out["filters"]["time_zone"] == "America/New_York"


@pytest.mark.parametrize("value, zone, code", [
    ("2026-06-01", None, "timezone_invalid"),
    ("2026-06-01T09:00:00", None, "timestamp_naive"),
    ("yesterday", None, "timestamp_invalid"),
])
def test_unreadable_filters_raise_instead_of_becoming_unrestricted(value, zone, code):
    with pytest.raises(TemporalError) as exc:
        resolve_filter_bound(value, zone_id=zone)
    assert exc.value.reason_code == code


def test_the_local_step_store_filters_by_instant_not_text():
    from journeys.measurement.repositories import journey_step_repo as repo

    key = repo._version_key("t1", "jv-x")
    repo._local_store[key] = [
        # 10:00+02:00 is 08:00 UTC, before the 09:00Z bound, though later as text.
        {"step_position": 1, "occurred_at": "2026-06-01T10:00:00+02:00"},
        {"step_position": 2, "occurred_at": "2026-06-01T09:30:00Z"},
    ]
    try:
        with patch.object(repo.JourneyStepRepository, "_pool", lambda self: asyncio.sleep(0, None)):
            rows = asyncio.run(repo.JourneyStepRepository().list_by_version(
                "t1", "jv-x", after=datetime(2026, 6, 1, 9, tzinfo=timezone.utc)))
    finally:
        repo._local_store.pop(key, None)
    assert [r["step_position"] for r in rows] == [2]


def test_first_and_last_touch_are_journey_wide_not_the_page_edges():
    out, _ = _page()
    bounds = out["summary"]["journey_bounds"]
    assert bounds["first_step_id"] == "s-1" and bounds["last_step_id"] == "s-7"
    assert [s["step_id"] for s in out["steps"]][-1] == "s-3"  # the page ends earlier
