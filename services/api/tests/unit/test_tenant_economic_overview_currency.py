"""/v1/economic/overview sums only USD-evidenced amounts and says when it cannot."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from value.economic import routes


class _Tenant:
    tenant_id = "t1"

    def require_permission(self, _perm: str) -> None:
        return None


def _overview(monkeypatch, spend_rows, conversions, credits_by_conversion):
    import journeys.measurement.repositories.attribution_run_repo as runs
    import journeys.measurement.repositories.conversion_repo as convs
    import journeys.measurement.repositories.spend_repo as spend

    class _Spend:
        async def list_by_tenant(self, tenant_id, period_start=None, limit=5000):
            return spend_rows

    class _Conv:
        async def list_by_tenant(self, tenant_id, after_occurred=None, limit=5000):
            return conversions

    class _Runs:
        async def list_credits_for_conversion(self, tenant_id, conversion_id, active_only=True):
            return credits_by_conversion.get(conversion_id, [])

    monkeypatch.setattr(spend, "SpendRepository", _Spend)
    monkeypatch.setattr(convs, "ConversionRepository", _Conv)
    monkeypatch.setattr(runs, "AttributionRunRepository", _Runs)
    monkeypatch.setattr(routes, "trace_request", lambda _r: "rid")
    monkeypatch.setattr(routes, "emit_latency", lambda *_a, **_k: None)
    request = SimpleNamespace(state=SimpleNamespace(tenant=_Tenant()))
    return asyncio.run(routes.get_tenant_economic_overview(request, window="30d"))["data"]


def _usd(cost):
    return {"total_cost": cost, "billing_currency": "USD", "normalized_currency": "USD", "exchange_rate": "1.0"}


def _eur(cost, rate="1.10"):
    return {"total_cost": cost, "billing_currency": "EUR", "normalized_currency": "USD", "exchange_rate": rate,
            "provenance": {"fx_conversion": {"priced": True, "exchange_rate": rate}}}


def _codes(data):
    return {w["code"] for w in data["warnings"]}


def test_foreign_spend_is_converted_with_its_evidenced_rate(monkeypatch):
    data = _overview(monkeypatch, [_usd("100"), _eur("100")], [], {})
    assert data["campaign_spend"]["usd_amount"] == 210.0  # 100 + 100 EUR x 1.10, not 200
    assert "UNPRICED_SPEND" not in _codes(data)


def test_spend_without_a_rate_leaves_the_total_unstated(monkeypatch):
    unpriced = {"total_cost": "10000", "billing_currency": "JPY", "normalized_currency": "USD", "exchange_rate": None}
    data = _overview(monkeypatch, [_usd("100"), unpriced], [], {})
    assert data["campaign_spend"]["usd_amount"] is None
    assert "UNPRICED_SPEND" in _codes(data)
    assert "JPY" in next(w["message"] for w in data["warnings"] if w["code"] == "UNPRICED_SPEND")
    assert "NO_SPEND_DATA" not in _codes(data)


def test_unpriced_credits_are_not_zero_revenue(monkeypatch):
    convs = [{"conversion_id": "c1", "profile_id": "p1"}, {"conversion_id": "c2", "profile_id": "p2"}]
    credits = {"c1": [{"attributed_net_revenue": "150"}], "c2": [{"attributed_net_revenue": None}]}
    data = _overview(monkeypatch, [_usd("50")], convs, credits)
    assert data["attributed_revenue"]["usd_amount"] is None
    assert "UNPRICED_REVENUE" in _codes(data)
    assert "NO_ATTRIBUTION_DATA" not in _codes(data)
    assert data["entity_count"] == 2


def test_a_genuine_zero_is_reported_as_zero(monkeypatch):
    data = _overview(monkeypatch, [_usd("0")], [{"conversion_id": "c1"}], {"c1": [{"attributed_net_revenue": "0"}]})
    assert data["campaign_spend"]["usd_amount"] == 0.0
    assert data["attributed_revenue"]["usd_amount"] == 0.0
    assert not {"UNPRICED_SPEND", "UNPRICED_REVENUE", "NO_ATTRIBUTION_DATA", "NO_SPEND_DATA"} & _codes(data)
