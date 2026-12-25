"""The agent-choice addendum's scenarios S06 (synthetic visibility) and S15 (market transfer), by number.

Synthetic data only. Both use the readers that already serve these pages: nothing here is a second path.
"""
from __future__ import annotations

from connectors.external_account_observability import trading_service
from identity.profile.trading import agent_trading, reconcile_orders
from intelligence.ai_visibility import harness
from intelligence.ai_visibility.referrals import ai_referrals
from intelligence.ai_visibility.store import AnswerRepository

from .test_trading_observations import T, _env, base  # noqa: F401  (the fixture applies to every test here)

# ── S06: an answer-engine probe is not a customer ────────────────────────────


async def test_s06_a_probe_that_names_a_gives_a_no_purchase_credit(monkeypatch):
    from journeys.measurement.repositories import conversion_repo, touchpoint_repo

    now = "2099-01-01T00:00:00+00:00"
    monkeypatch.setattr(touchpoint_repo, "_local_store", {
        "bought": {"tenant_id": "t", "source_class": "direct", "occurred_at": now, "profile_id": "customer",
                   "is_conversion": True, "revenue_usd": 499.0, "landing_url": "https://a.example/pricing"}})
    monkeypatch.setattr(conversion_repo, "_local_store", {})

    async def shown():
        found = await ai_referrals("t", days=7)
        found["first_party"].pop("since")               # the moment of reading
        return found

    before = await shown()
    await AnswerRepository().put("t", "answer", {"engine": "openai", "question_id": "q", "brand": "A", "kind": "recommended",
                                                 "asked_at": now})
    after = await shown()
    assert before == after
    assert after["first_party"]["totals"] == {"visitors": 0, "touchpoints": 0, "converters": 0, "conversions": 0, "revenue_usd": 0}


def test_s06_reading_the_docs_is_not_an_install_and_a_verified_run_is():
    task = harness.HarnessTask.from_dict({"task_id": "t1", "product": "A", "ecosystem": "npm", "package": "@a/sdk",
                                          "docs_url": "https://a.example/llms.txt", "real_task": "send an event"})

    def run(*steps):
        return harness.summarise("claude_code", task, harness.record_transcript([{"step": s, "ok": True} for s in steps]))

    read = run(*harness.DOCS_STEPS)
    assert (read["docs_ready"], read["certified"], read["missing_steps"]) == (True, False, ["real_task", "verify"])
    assert run(*harness.REQUIRED_STEPS)["certified"]
    assert not run("recommend")["certified"]


# ── S15: the same decision contract on a paper account and a live one ────────


def order(mode, **details):
    return base("order", provider_event_id=f"order-{mode}", mode=mode, market_family="brokerage", route=[],
                instrument={"asset_class": "stock", "symbol": "ACME"},
                details={"order_id": "o-1", "status": "filled", "side": "buy", "quantity": "10", **details})


def fill(name, mode, quantity):
    return base("fill", provider_event_id=name, mode=mode, market_family="brokerage", route=[],
                instrument={"asset_class": "stock", "symbol": "ACME"},
                details={"order_id": "o-1", "quantity": quantity, "price": "5"})


async def test_s15_one_route_in_two_environments_is_two_orders_and_two_fills_are_one():
    reports = [order("paper"), fill("p1", "paper", "10"), order("live"), fill("l1", "live", "4"), fill("l2", "live", "6")]
    out = await trading_service.ingest_batch(T, [*reports, reports[-1]])            # the last fill is delivered twice
    assert out["counts"] == {"accepted": 5, "duplicate": 1}
    found = {row["mode"]: row for row in (await reconcile_orders(T, "sniper-1"))["orders"]}
    assert set(found) == {"paper", "live"}
    assert [(m, found[m]["fills"], found[m]["issues"]) for m in ("paper", "live")] == [("paper", 1, []), ("live", 2, [])]
    assert (await agent_trading(T, "sniper-1"))["summary"]["by_mode"] == {"paper": 2, "live": 3}


async def test_s15_a_platform_label_names_no_trader_and_shows_no_execution():
    labelled = base("intent", route=[{"role": "venue", "platform_id": "raydium"}], details={"side": "buy", "quantity": "5"})
    out = await trading_service.ingest_batch(T, [labelled])
    assert out["counts"] == {"accepted": 1}
    assert (await reconcile_orders(T, "sniper-1"))["orders"] == []
    assert (await agent_trading(T, "raydium"))["state"] == "empty"


async def test_s15_a_rejected_route_is_shown_only_when_it_was_reported():
    await trading_service.ingest_batch(T, [order("live")])
    assert [i["kind"] for i in (await agent_trading(T, "sniper-1"))["decisions"]] == []
    await trading_service.ingest_batch(T, [base("rejection", details={"reason": "price moved", "intent_observation_id": "i-1"})])
    assert [i["kind"] for i in (await agent_trading(T, "sniper-1"))["decisions"]] == ["rejection"]
