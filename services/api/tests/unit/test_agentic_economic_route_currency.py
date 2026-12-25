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


calls: list = []


def _call(monkeypatch, composed: dict, window: str = "lifetime") -> dict:
    class _Composer:
        async def compose(self, agent_id: str, tenant_id: str, since=None) -> dict:
            calls.append(since)
            return composed

    monkeypatch.setattr(routes, "AgentProfile360EconomicComposer", _Composer)
    monkeypatch.setattr(routes, "trace_request", lambda _r: "rid")
    monkeypatch.setattr(routes, "emit_latency", lambda *_a, **_k: None)
    request = SimpleNamespace(state=SimpleNamespace(tenant=_Tenant()))
    body = asyncio.run(routes.get_entity_agentic_economic(request, "agent-1", window=window))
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


def test_the_window_reaches_the_composer(monkeypatch):
    calls.clear()
    _call(monkeypatch, {"economic": {}}, window="30d")
    _call(monkeypatch, {"economic": {}}, window="lifetime")
    assert calls[0] is not None and calls[1] is None


def test_composer_keeps_only_activity_in_the_window_and_orders_by_instant():
    from datetime import datetime, timezone

    from identity.profile.economic import AgentProfile360EconomicComposer

    class _Rows:
        def __init__(self, rows):
            self.rows = rows

        async def list_for_agent(self, agent_id, tenant_id, limit=100):
            return self.rows

        async def find_for_agent(self, agent_id, tenant_id):
            return None

        async def active_for(self, agent_id, tenant_id):
            return []

        async def find_for_entity(self, tenant_id, agent_id):
            return None

    intents = [
        {"intent_id": "old", "occurred_at": "2026-01-01T00:00:00Z", "amount": "5", "currency": "USD", "settlement_status": "settled"},
        # 10:00+02:00 is 08:00 UTC: earlier than 09:00Z though it sorts later as text.
        {"intent_id": "paris", "occurred_at": "2026-12-20T10:00:00+02:00", "amount": "1", "currency": "USD", "settlement_status": "settled"},
        {"intent_id": "utc", "occurred_at": "2026-12-20T09:00:00Z", "amount": "2", "currency": "USD", "settlement_status": "settled"},
    ]
    c = AgentProfile360EconomicComposer.__new__(AgentProfile360EconomicComposer)
    c._payment_intents, c._settlements, c._executions = _Rows(intents), _Rows([]), _Rows([])
    c._economic_identities, c._delegations, c._behavior_profiles = _Rows([]), _Rows([]), _Rows([])
    out = asyncio.run(c.compose("a1", "t1", since=datetime(2026, 12, 1, tzinfo=timezone.utc)))
    assert out["economic"]["spend_by_currency"] == {"USD": "3"}  # the January intent is outside
    assert [r["id"] for r in out["temporal"]["timeline"]] == ["utc", "paris"]
    assert out["temporal"]["first_seen_at"] == "2026-12-20T10:00:00+02:00"
