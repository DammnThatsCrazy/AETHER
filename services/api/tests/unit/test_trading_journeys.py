"""WO-18 S7: recorded fixture journeys, end to end through intake and reads.

The fixtures under tests/fixtures/trading are synthetic, in each provider's
report shape (Phantom/Jupiter/Raydium on Solana, Alpaca paper, Hyperliquid
testnet). Live captures happen at staging, with approval. Aether only
observes these reports; it never trades, signs or moves funds.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.unit.test_trading_observations import REVOKED, T, _env, _run  # noqa: F401  (autouse fixture)

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "trading"


def _journey(name: str) -> list[dict]:
    body = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    assert "Synthetic fixture" in body["provenance"]
    return body["observations"]


def _ingest(name: str) -> dict:
    from connectors.external_account_observability import trading_service as svc

    return _run(svc.ingest_batch(T, _journey(name)))


@pytest.mark.parametrize("name", [
    "solana_phantom_jupiter_raydium.json", "alpaca_paper_bracket.json", "hyperliquid_testnet.json",
])
def test_every_fixture_observation_is_accepted_once_and_replays_as_duplicates(name):
    first = _ingest(name)
    assert first["counts"] == {"accepted": len(_journey(name))}, first["results"]
    again = _ingest(name)
    assert again["counts"] == {"duplicate": len(_journey(name))}


def test_solana_route_is_classified_step_by_step_and_the_rejection_is_kept():
    out = _ingest("solana_phantom_jupiter_raydium.json")
    fill = next(r for r in out["results"] if r["index"] == 3)
    statuses = [(s["role"], s["status"]) for s in fill["route"]]
    assert statuses[:3] == [("wallet_app", "known"), ("aggregator", "known"), ("venue", "known")]
    # The pool contract is not in any label source: it stays unknown, never guessed.
    assert statuses[3] == ("pool", "unknown")
    from identity.profile.trading import agent_trading

    profile = _run(agent_trading(T, "sniper-1"))
    kinds = {d["kind"] for d in profile["decisions"]}
    assert {"review", "intent", "rejection"} <= kinds
    assert profile["principals"] == [{"kind": "human", "id": "user-7"}]
    assert {p["platform_id"] for p in profile["platforms"]} >= {"phantom", "raydium"}
    assert profile["summary"]["inconsistent_reviews"] == 0


def test_alpaca_paper_bracket_partial_fills_fee_and_broker_held_stop():
    _ingest("alpaca_paper_bracket.json")
    from identity.profile.trading import recent_activity

    activity = _run(recent_activity(T, "user-7"))
    assert activity["state"] == "available"
    fills = [i for i in activity["items"] if i["kind"] == "fill"]
    assert sorted(f["details"]["quantity"] for f in fills) == ["4", "6"]
    # Decimals stay exact strings as reported (Decimal("0.00") keeps its scale).
    assert {f["details"]["fee"] for f in fills} == {"0.00", "0.02"}
    order = next(i for i in activity["items"] if i["details"].get("order_class") == "bracket")
    assert order["mode"] == "paper"
    assert order["details"]["stop"]["kind"] == "broker_held"
    # The person is both the owner and the principal; the agent is the actor.
    assert all(set(i["roles"]) == {"owner", "principal"} for i in activity["items"])
    assert all(i["actor"] == {"kind": "agent", "id": "equity-bot"} for i in activity["items"])


def test_hyperliquid_testnet_is_practice_mode_and_needs_no_human_consent():
    out = _ingest("hyperliquid_testnet.json")
    assert out["counts"] == {"accepted": 5}
    from identity.profile.trading import agent_trading

    profile = _run(agent_trading(T, "perp-agent"))
    assert profile["summary"]["by_mode"] == {"practice": 5}
    assert profile["strategies"] == ["funding-carry-v2"]
    assert profile["principals"] == []
    assert {"strategy", "control"} <= {d["kind"] for d in profile["decisions"]}


def test_coverage_across_the_three_journeys_counts_each_source_with_denominators():
    for name in ("solana_phantom_jupiter_raydium.json", "alpaca_paper_bracket.json", "hyperliquid_testnet.json"):
        _ingest(name)
    _ingest("alpaca_paper_bracket.json")  # a full replay
    from connectors.external_account_observability.trading_coverage import coverage

    out = _run(coverage(T, days=90))
    by = {s["provider"]: s for s in out["sources"]}
    assert set(by) == {"phantom", "alpaca_paper", "hyperliquid_testnet"}
    assert by["alpaca_paper"]["attempts"] == 10 and by["alpaca_paper"]["accepted"] == 5
    assert by["alpaca_paper"]["duplicates"] == {"numerator": 5, "denominator": 10, "rate": 0.5}
    # Two Solana route steps reached the pool contract and stayed unknown.
    assert by["phantom"]["unknown_route_steps"]["numerator"] == 2
    assert by["phantom"]["unknown_route_steps"]["denominator"] == 8


def test_revoking_the_principal_consent_hides_reports_and_refuses_new_ones():
    _ingest("alpaca_paper_bracket.json")
    REVOKED.add(("user-7", "financial_activity"))
    from identity.profile.trading import recent_activity

    assert _run(recent_activity(T, "user-7"))["state"] == "suppressed"
    late = _journey("solana_phantom_jupiter_raydium.json")
    out = _run(__import__("connectors.external_account_observability.trading_service",
                          fromlist=["ingest_batch"]).ingest_batch(T, late))
    assert out["counts"] == {"consent_denied": len(late)}


def _value360_section(kind: str, subject_id: str):
    from shared.intelligence_projections import ProjectionRequest, ProjectionSubject
    from value.economic.economic360_provider import Economic360Provider

    request = ProjectionRequest(projectionId="economic360", tenantId=T,
                                subject=ProjectionSubject(kind=kind, id=subject_id))
    return _run(Economic360Provider()._reported_trading_section(request))  # noqa: SLF001


def test_value360_reported_trading_keeps_modes_apart_and_computes_no_return():
    _ingest("alpaca_paper_bracket.json")
    _ingest("hyperliquid_testnet.json")
    person = _value360_section("entity", "user-7")
    assert person.state == "available"
    assert person.content["by_mode"] == {"paper": len(_journey("alpaca_paper_bracket.json"))}
    assert person.content["verified"] is False and person.content["executionByAether"] is False
    assert {r["kind"] for r in person.content["positionsAndResults"]} == {"fill", "position"}
    assert all(r["mode"] == "paper" for r in person.content["positionsAndResults"])
    # No figure is summed or turned into a return.
    assert not any(k in person.content for k in ("pnl", "return", "total_usd", "net_return"))
    agent = _value360_section("agent", "perp-agent")
    assert set(agent.content["by_mode"]) == {"practice"}


def test_value360_reported_trading_states():
    assert _value360_section("campaign", "camp-1").state == "not_applicable"
    assert _value360_section("entity", "nobody").state == "empty"


def test_value360_reported_trading_is_unknown_with_the_feature_off(monkeypatch):
    from config import settings as settings_mod

    cfg = settings_mod.settings.trading_observability
    monkeypatch.setattr(settings_mod.settings, "trading_observability", type(cfg)())
    section = _value360_section("entity", "user-7")
    assert section.state == "unknown"
    assert section.content["reason"] == "feature_off"


def _value360_frame_slot(subject_id: str):
    from shared.intelligence_projections import ProjectionSubject
    from shared.intelligence_projections.contracts import (
        Experience360FrameRequest,
        Experience360PolicyDisposition,
        Experience360PolicyEvaluation,
    )
    from shared.intelligence_projections.frame_runtime import build_experience360_frame
    from shared.intelligence_projections.registry import ProviderRegistry
    from shared.projection_engine.executor import ProjectionExecutor
    from shared.projection_engine.runtime import ProjectionRuntime
    from value.economic.economic360_provider import Economic360Provider

    registry = ProviderRegistry()
    registry.register(Economic360Provider(), source="test")
    runtime = ProjectionRuntime(executor=ProjectionExecutor(registry=registry))
    at = "2026-12-21T00:00:00Z"

    class AllowReportedTrading:
        async def evaluate(self, request):
            allowed = Experience360PolicyDisposition(state="allowed", policyIds=["access_control.evaluate"],
                                                     evaluatedAt=at)
            return Experience360PolicyEvaluation(
                surfaceId=request.surfaceId, tenantId=request.tenantId, evaluatedAt=at,
                frameDisposition=Experience360PolicyDisposition(state="allowed", evaluatedAt=at),
                slotDispositions={"reported_trading": allowed},
            )

    frame = _run(build_experience360_frame(
        Experience360FrameRequest(surfaceId="value360", tenantId=T,
                                  subject=ProjectionSubject(kind="entity", id=subject_id),
                                  requestedSlotIds=["reported_trading"]),
        policy_evaluator=AllowReportedTrading(), projection_runtime=runtime,
    ))
    data = frame.model_dump(mode="json", by_alias=True)
    slots = data["slots"]
    if isinstance(slots, dict):
        return slots["reported_trading"]
    return next(s for s in slots if s.get("id") == "reported_trading")


def test_value360_frame_binds_reported_trading_with_observation_evidence():
    _ingest("alpaca_paper_bracket.json")
    slot = _value360_frame_slot("user-7")
    assert slot["state"] == "available", slot.get("limitations")
    assert slot["evidenceRefs"] and all(r["source"] == "trading_observations" for r in slot["evidenceRefs"])


def test_value360_reported_trading_honours_the_requested_window():
    from shared.intelligence_projections import ProjectionRequest, ProjectionSubject
    from value.economic.economic360_provider import Economic360Provider

    _ingest("alpaca_paper_bracket.json")

    def section(**window):
        request = ProjectionRequest(projectionId="economic360", tenantId=T,
                                    subject=ProjectionSubject(kind="entity", id="user-7"),
                                    timeRange=window or None)
        return _run(Economic360Provider()._reported_trading_section(request))  # noqa: SLF001

    assert section().state == "available"
    old = section(**{"from": "2025-01-01T00:00:00Z", "to": "2025-02-01T00:00:00Z"})
    assert old.state == "empty" and old.content["timeScope"]["mode"] == "explicit_observed_at_window"
    assert section(**{"from": "January"}).content["reason"] == "reported_trading_time_range_invalid"
