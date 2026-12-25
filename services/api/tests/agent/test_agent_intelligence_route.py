"""The workspace's agent run rates: over the window asked for, and none without runs."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from intelligence.intelligence import routes
from shared.common.common import BadRequestError


def _request():
    tenant = SimpleNamespace(tenant_id="t", require_permission=lambda _name: None)
    return SimpleNamespace(state=SimpleNamespace(tenant=tenant))


def _run(days_ago, **payload):
    return {"occurred_at": (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat(), "payload": payload}


async def _metrics(monkeypatch, rows, window="30d"):
    async def read(*_args, **_kwargs):
        return rows, False

    monkeypatch.setattr(routes, "_query_silver", read)
    return (await routes.get_agent_intelligence(_request(), window=window))["data"]


@pytest.mark.asyncio
async def test_no_runs_gives_no_rates(monkeypatch):
    data = await _metrics(monkeypatch, [])
    assert data["metrics"] == {"execution_count": 0, "reliability_rate": None, "escalation_rate": None,
                               "human_override_rate": None, "total_cost_usd": 0, "cost_per_outcome_usd": None}


@pytest.mark.asyncio
async def test_only_runs_inside_the_window_count(monkeypatch):
    rows = [_run(1, outcome="success", cost_usd=2), _run(2, outcome="failed", cost_usd=4), _run(20, outcome="success", cost_usd=9)]
    data = await _metrics(monkeypatch, rows, "7d")
    assert data["metrics"]["execution_count"] == 2 and data["metrics"]["reliability_rate"] == 0.5
    assert data["metrics"]["cost_per_outcome_usd"] == 6 and data["truncated"] is False


@pytest.mark.asyncio
async def test_a_cost_with_no_success_has_no_cost_per_success(monkeypatch):
    data = await _metrics(monkeypatch, [_run(1, outcome="failed", cost_usd=4)])
    assert data["metrics"]["cost_per_outcome_usd"] is None and data["metrics"]["total_cost_usd"] == 4


@pytest.mark.asyncio
async def test_a_read_that_was_cut_short_says_so(monkeypatch):
    data = await _metrics(monkeypatch, [_run(1, outcome="success")] * routes.AGENT_RUN_LIMIT)
    assert data["truncated"] is True


@pytest.mark.asyncio
async def test_an_unreadable_window_is_refused(monkeypatch):
    with pytest.raises(BadRequestError):
        await _metrics(monkeypatch, [], "soon")
