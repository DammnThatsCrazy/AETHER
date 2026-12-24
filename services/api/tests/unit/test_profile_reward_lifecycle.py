"""Reward events are lifecycle steps, summed apart and per unit."""

from __future__ import annotations

import pytest

from identity.profile.aggregator import Profile360Aggregator


class _Analytics:
    def __init__(self, events):
        self.events = events

    async def query_events(self, tenant_id, params, limit=100):
        return list(self.events)


def _agg(events):
    agg = Profile360Aggregator.__new__(Profile360Aggregator)
    agg._analytics = _Analytics(events)
    return agg


def _ev(event_type, value, **props):
    return {"event_type": event_type, "properties": {"value": value, **props}}


@pytest.mark.asyncio
async def test_evaluated_granted_claimed_is_100_earned_not_300():
    out = await _agg([
        _ev("rewards.evaluated", 100), _ev("rewards.granted", 100), _ev("rewards.claimed", 100),
    ]).rewards("p1", "t1")
    s = out["summary"]
    assert s["total_value"] == 100.0 and s["total_value_basis"] == "granted"
    assert s["evaluated"] == {"points": "100"} and s["granted"] == {"points": "100"} and s["claimed"] == {"points": "100"}
    assert s["available_balance"] == {"points": "0"}


@pytest.mark.asyncio
async def test_units_are_never_added_together():
    out = await _agg([
        _ev("rewards.granted", 50, currency="USD"), _ev("rewards.granted", 200),
        _ev("reward_expired", 20), _ev("rewards.revoked", 5, currency="USD"),
    ]).rewards("p1", "t1")
    s = out["summary"]
    assert s["total_value"] is None  # two units: no single total
    assert s["granted"] == {"USD": "50", "points": "200"}
    assert s["available_balance"] == {"USD": "45", "points": "180"}


@pytest.mark.asyncio
async def test_an_unrecognised_reward_event_is_listed_but_not_counted():
    out = await _agg([_ev("reward_ping", 999), _ev("rewards.granted", 10)]).rewards("p1", "t1")
    s = out["summary"]
    assert s["unclassified_count"] == 1 and s["total_value"] == 10.0
    assert {i["stage"] for i in out["items"]} == {"unclassified", "granted"}


@pytest.mark.asyncio
async def test_a_truncated_history_reports_no_available_balance():
    """A grant outside the events read with its claim inside must not read as -100."""
    events = [_ev("rewards.claimed", 100)] + [_ev("page_view", 0) for _ in range(299)]
    out = await _agg(events).rewards("p1", "t1")
    s = out["summary"]
    assert s["complete"] is False
    assert s["available_balance"] is None
    assert s["available_balance_state"] == "not_established_history_truncated"
    full = await _agg([_ev("rewards.granted", 100), _ev("rewards.claimed", 100)]).rewards("p1", "t1")
    assert full["summary"]["available_balance"] == {"points": "0"}
    assert full["summary"]["available_balance_state"] == "computed"
