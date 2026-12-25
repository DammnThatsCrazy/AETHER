"""First and last touch come from when touches happened, inside the window."""

from __future__ import annotations

from datetime import timedelta

import pytest

from identity.profile.aggregator import Profile360Aggregator
from shared.common.common import utc_now


class _Analytics:
    def __init__(self, events):
        self.events = events
        self.params = None

    async def query_events(self, tenant_id, params, limit=100):
        self.params = dict(params)
        return list(self.events)


def _agg(events):
    agg = Profile360Aggregator.__new__(Profile360Aggregator)
    agg._analytics = _Analytics(events)
    return agg


def _ev(campaign, days_ago, n=1, offset="+00:00"):
    at = (utc_now() - timedelta(days=days_ago)).replace(microsecond=0)
    stamp = at.isoformat().replace("+00:00", offset) if offset != "+00:00" else at.isoformat()
    return [{"occurred_at": stamp, "properties": {"campaign_id": campaign}} for _ in range(n)]


@pytest.mark.asyncio
async def test_first_and_last_touch_are_chronological_not_by_frequency():
    events = _ev("instagram", 25, 20) + _ev("email", 20, 10) + _ev("google", 29, 5)
    out = await _agg(events).attribution("p1", "t1", window="30d")
    assert out["first_touch"]["id"] == "google"
    assert out["last_touch"]["id"] == "email"
    assert out["most_frequent"]["id"] == "instagram"
    assert [t["id"] for t in out["touchpoints"]] == ["google", "instagram", "email"]


@pytest.mark.asyncio
async def test_the_window_is_applied_to_the_read_and_the_touches():
    agg = _agg(_ev("old", 60) + _ev("new", 3))
    out = await agg.attribution("p1", "t1", window="30d")
    assert "start_date" in agg._analytics.params
    assert [t["id"] for t in out["touchpoints"]] == ["new"]
    assert out["window_basis"] == "event_occurred_at"


@pytest.mark.asyncio
async def test_offsets_compare_as_instants():
    # 10:00+02:00 is 08:00 UTC, earlier than 09:00 UTC.
    events = [
        {"occurred_at": "2026-12-20T09:00:00+00:00", "properties": {"campaign_id": "utc"}},
        {"occurred_at": "2026-12-20T10:00:00+02:00", "properties": {"campaign_id": "paris"}},
    ]
    out = await _agg(events).attribution("p1", "t1", window="lifetime")
    assert out["first_touch"]["id"] == "paris" and out["last_touch"]["id"] == "utc"


@pytest.mark.asyncio
async def test_a_read_at_its_bound_is_not_complete():
    out = await _agg(_ev("a", 1, 1000)).attribution("p1", "t1", window="30d")
    assert out["complete"] is False
