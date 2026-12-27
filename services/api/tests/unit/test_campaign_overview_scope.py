"""Workstream D: one filter governs the campaign overview.

The credit summary takes the same reporting window as spend and touches, and a
failed credit read is unavailable, never zero."""
from __future__ import annotations

import pytest

from journeys.campaign.exploration import CampaignPopulationExplorer


class _Touchpoints:
    async def population_summary(self, *_a, **_k):
        return {"observed": 4, "resolved": 3, "engaged": 2}

    async def list_by_campaign(self, *_a, **_k):
        return []


class _Conversions:
    async def campaign_population_summary(self, *_a, **_k):
        return {"converted_count": 2, "attributed_count": 1,
                "attributed_gross_revenue": 120.0, "attributed_net_revenue": 100.0}


class _Spend:
    async def list_by_campaign(self, *_a, **_k):
        return []


class _Runs:
    def __init__(self, fail: bool = False):
        self.calls: list[dict] = []
        self.fail = fail

    async def campaign_credit_summary(self, tenant_id, campaign_id, **kwargs):
        self.calls.append(kwargs)
        if self.fail:
            raise RuntimeError("attribution store down")
        return {"credit_count": 2, "total_attributed_conversions": 1.0,
                "credits": [{"conversion_id": "a", "credit_weight": 0.5},
                            {"conversion_id": "b", "credit_weight": 0.5}]}


def _explorer(runs: _Runs) -> CampaignPopulationExplorer:
    return CampaignPopulationExplorer(_Touchpoints(), _Conversions(), runs, None, _Spend())


@pytest.mark.asyncio
async def test_overview_credit_summary_uses_the_window():
    runs = _Runs()
    await _explorer(runs).get_overview(
        "t-a", "c-1", time_range={"start": "2026-11-01T00:00:00Z", "end": "2026-12-01T00:00:00Z"},
        attribution_model="linear",
    )
    (call,) = runs.calls
    assert call["model_type"] == "linear"
    assert call["start_date"].isoformat() == "2026-11-01T00:00:00+00:00"
    assert call["end_date"].isoformat() == "2026-12-01T00:00:00+00:00"


@pytest.mark.asyncio
async def test_overview_failed_credit_read_is_unavailable_not_zero():
    result = await _explorer(_Runs(fail=True)).get_overview("t-a", "c-1")
    assert result["credit_state"] == "unavailable"
    assert result["conversion_count"] is None
    assert result["fractional_attributed_conversions"] is None
    assert result["total_credit_weight"] is None
    assert result["data_quality"]["attribution_run_freshness"] == "unavailable"


@pytest.mark.asyncio
async def test_overview_successful_credit_read_is_available():
    result = await _explorer(_Runs()).get_overview("t-a", "c-1")
    assert result["credit_state"] == "available"
    assert result["conversion_count"] == 2


@pytest.mark.asyncio
async def test_overview_date_only_window_uses_the_shared_attribution_boundary():
    runs = _Runs()
    result = await _explorer(runs).get_overview(
        "t-a", "c-1", time_range={"start": "2026-10-01", "end": "2026-10-05"})
    (call,) = runs.calls
    # Aware UTC instants, and a date-only end includes that whole day, as on
    # the reader routes and the graph view.
    assert call["start_date"].isoformat() == "2026-10-01T00:00:00+00:00"
    assert call["end_date"].isoformat() == "2026-10-06T00:00:00+00:00"
    assert result["credit_state"] == "available"



@pytest.mark.asyncio
async def test_split_credit_is_one_conversion_and_two_credits():
    runs = _Runs()

    async def split(*args, **kwargs):
        return {"credit_count": 2, "total_attributed_conversions": 1.0,
                "credits": [{"conversion_id": "a", "credit_weight": 0.5}] * 2}

    runs.campaign_credit_summary = split
    report = await _explorer(runs).get_overview("t-a", "c-1")
    assert report["conversion_count"] == report["converted_count"] == 1
    assert report["credit_count"] == 2
    assert report["net_attributed_revenue"] is None


@pytest.mark.asyncio
async def test_overview_excludes_adjacent_spend_and_withholds_a_split_period(monkeypatch):
    from journeys.measurement.repositories import spend_repo

    def row(start, end, amount):
        return dict(tenant_id="t", campaign_id="c", period_start=start, period_end=end,
                    billing_currency="USD", normalized_currency="USD", media_spend=amount, impressions=10)

    midnight = "2026-11-01T00:00:00Z"
    rows = {"previous": row("2026-10-31T00:00:00Z", midnight, 80),
            "point": row(midnight, midnight, 5),
            "daily": row(midnight, "2026-11-02T00:00:00Z", 20)}
    monkeypatch.setattr(spend_repo, "_local_store", rows)
    explorer = CampaignPopulationExplorer(_Touchpoints(), None, _Runs(), None, spend_repo.SpendRepository())
    report = await explorer.get_overview("t", "c", time_range={"start": midnight, "end": "2026-11-01"})
    assert report["spend_usd"] == 25 and report["impressions"] == 20
    for window in [{"start": "2026-11-01T01:00:00Z"}, {"end": "2026-11-01T23:00:00Z"}]:
        report = await explorer.get_overview("t", "c", time_range=window)
        assert report["spend_state"] == "unavailable"
        assert report["spend_usd"] is report["roas"] is report["impressions"] is None
