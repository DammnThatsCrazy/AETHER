"""/v1/profile/{id}/economic/campaigns reports the person's own contribution.

Campaign-wide revenue is a separate, labelled metric over the same window,
and spend is converted, never summed across currencies.
"""

from __future__ import annotations

import asyncio
from decimal import Decimal
from types import SimpleNamespace

from value.economic import routes


class _Tenant:
    tenant_id = "t1"

    def require_permission(self, _perm: str) -> None:
        return None


def _call(monkeypatch, *, conversions, credits, campaign_total="100000", spend_rows=(), campaign_id="camp-1",
          campaign_unconverted=0):
    import journeys.measurement.repositories.attribution_run_repo as runs
    import journeys.measurement.repositories.conversion_repo as convs
    import journeys.measurement.repositories.spend_repo as spend

    seen = {}

    class _Conv:
        async def list_by_profile(self, tenant_id, profile_id, **kw):
            return conversions

    class _Runs:
        async def list_credits_for_conversion(self, tenant_id, conversion_id, active_only=True):
            return credits.get(conversion_id, [])

        async def campaign_credit_summary(self, tenant_id, campaign_id, **kw):
            seen["summary_kwargs"] = kw
            return {"total_attributed_net_revenue": Decimal(campaign_total),
                    "unconverted_credit_count": campaign_unconverted}

    class _Spend(spend.SpendRepository):
        async def list_by_campaign(self, tenant_id, campaign_id, **kw):
            return list(spend_rows)

    monkeypatch.setattr(convs, "ConversionRepository", _Conv)
    monkeypatch.setattr(runs, "AttributionRunRepository", _Runs)
    monkeypatch.setattr(spend, "SpendRepository", _Spend)
    monkeypatch.setattr(routes, "trace_request", lambda _r: "rid")
    monkeypatch.setattr(routes, "emit_latency", lambda *_a, **_k: None)
    request = SimpleNamespace(state=SimpleNamespace(tenant=_Tenant()))
    data = asyncio.run(routes.get_entity_campaign_economic(request, "p1", window="30d", campaign_id=campaign_id))["data"]
    return data, seen


def _usd(cost):
    return {"total_cost": cost, "billing_currency": "USD", "normalized_currency": "USD", "exchange_rate": "1.0"}


def test_a_person_gets_their_own_credits_not_the_campaign_total(monkeypatch):
    data, seen = _call(
        monkeypatch,
        conversions=[{"conversion_id": "c1"}, {"conversion_id": "c2"}],
        credits={
            "c1": [{"campaign_id": "camp-1", "attributed_net_revenue": "100"},
                   {"campaign_id": "camp-2", "attributed_net_revenue": "40"}],
            "c2": [{"campaign_id": "camp-1", "attributed_net_revenue": "50"}],
        },
        spend_rows=[_usd("1000")],
    )
    assert data["attributed_revenue"]["usd_amount"] == 150.0  # camp-1 credits only, not 100,000
    assert data["campaign_attributed_revenue"]["usd_amount"] == 100000.0
    assert data["conversions"] == 2
    # Campaign ROAS from campaign revenue and spend in the same window.
    assert data["roas"] == 100.0 and data["roas_scope"] == "campaign"
    assert "start_date" in seen["summary_kwargs"]


def test_campaign_spend_with_no_rate_is_not_stated(monkeypatch):
    unpriced = {"total_cost": "5000", "billing_currency": "JPY", "normalized_currency": "USD", "exchange_rate": None}
    data, _ = _call(monkeypatch, conversions=[], credits={}, spend_rows=[_usd("100"), unpriced])
    assert data["spend"]["usd_amount"] is None
    assert data["roas"] is None
    assert any(w["code"] == "UNPRICED_SPEND" for w in data["quality"]["warnings"])


def test_without_a_campaign_no_spend_or_roas_is_invented(monkeypatch):
    data, _ = _call(monkeypatch, conversions=[{"conversion_id": "c1"}],
                    credits={"c1": [{"campaign_id": "x", "attributed_net_revenue": "75"}]}, campaign_id=None)
    assert data["attributed_revenue"]["usd_amount"] == 75.0
    assert data["spend"] is None and data["roas"] is None


def test_unpriced_campaign_credits_withhold_campaign_revenue_and_roas(monkeypatch):
    """Another profile's unpriced conversion makes the campaign total a subtotal."""
    data, _ = _call(monkeypatch, conversions=[], credits={}, campaign_total="0",
                    campaign_unconverted=1, spend_rows=[_usd("100")])
    assert data["campaign_attributed_revenue"]["usd_amount"] is None
    assert data["roas"] is None
    assert data["quality"]["status"] == "partial"
    assert any(w["code"] == "UNPRICED_CAMPAIGN_REVENUE" for w in data["quality"]["warnings"])
