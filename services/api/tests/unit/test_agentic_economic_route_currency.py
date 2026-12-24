"""/v1/profile/{id}/economic/agentic never adds mixed native currencies 1:1.

Spend per currency goes through the FX seam (``_aggregate_spend``); an
unpriced currency leaves the USD total None with a warning; and the service
call count is the execution count only, never the payment-intent count.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from value.economic import routes


class _Tenant:
    tenant_id = "t1"

    def require_permission(self, _perm: str) -> None:
        return None


def _call(monkeypatch, composed: dict) -> dict:
    class _Composer:
        async def compose(self, agent_id: str, tenant_id: str) -> dict:
            return composed

    monkeypatch.setattr(routes, "AgentProfile360EconomicComposer", _Composer)
    monkeypatch.setattr(routes, "trace_request", lambda _r: "rid")
    monkeypatch.setattr(routes, "emit_latency", lambda *_a, **_k: None)
    request = SimpleNamespace(state=SimpleNamespace(tenant=_Tenant()))
    body = asyncio.run(routes.get_entity_agentic_economic(request, "agent-1", window="lifetime"))
    return body["data"]


def test_mixed_currencies_are_converted_not_summed(monkeypatch):
    data = _call(monkeypatch, {"economic": {"spend_by_currency": {"EUR": "100", "GBP": "100"}}})

    # 100 EUR x 1.08 + 100 GBP x 1.27 = 235, not 200 labeled USD.
    assert data["spend"]["usd_amount"] == pytest.approx(235.0)
    assert data["spend"]["normalized_currency"] == "USD"
    assert data["warnings"] == []


def test_unpriced_currency_leaves_total_unknown_with_warning(monkeypatch):
    data = _call(monkeypatch, {"economic": {"spend_by_currency": {"USD": "50", "XYZ": "100"}}})

    assert data["spend"]["usd_amount"] is None
    assert [w["code"] for w in data["warnings"]] == ["MISSING_PRICE"]
    assert "XYZ" in data["warnings"][0]["message"]


def test_service_call_count_never_borrows_payment_intents(monkeypatch):
    data = _call(monkeypatch, {
        "economic": {"spend_by_currency": {}, "payment_intent_count": 40},
        "behavioral": {"execution_count": 0},
    })
    assert data["service_call_count"] == 0
    assert data["spend"] is None

    data = _call(monkeypatch, {"economic": {"payment_intent_count": 40}, "behavioral": {}})
    assert data["service_call_count"] is None
