"""Agent work by harness, model, agent or campaign: each case once, and no ratio without its cost. Synthetic data only."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from intelligence.work_evidence import service as work_service
from intelligence.work_evidence.durable import durable_acceptance
from intelligence.work_evidence.outcomes import by_group, order_money
from tests.unit.test_work_evidence_durable import AS_OF, _cost, _seen

OPENED = "2026-12-01T09:00:00Z"


def _case(case_id, cls="amount_mismatch", order=None):
    return {"case_id": case_id, "exception_class": cls, "commerce_order_ref": order or f"shop:{case_id}"}


def _priced(case_id, amount="1"):
    return [_cost(case_id, "model", amount), _cost(case_id, "reviewer", "1")]


def _order(ref, amount, *back, state="matched", currency="USD"):
    return {"commerceOrderRef": ref, "state": state, "order": {"amount": amount, "currency": currency, "providerOrderId": ref, "provider": "shopify"},
            "payments": {"stripe:p": {"provider": "stripe", "providerPaymentId": "p", "amount": amount, "currency": currency, "status": "completed"}},
            "adjustments": {f"stripe:r{i}": {"reversesPaymentId": "p", "provider": "stripe", "amount": a, "currency": currency} for i, a in enumerate(back)}}


def _find(cases, groups, *, history, costs, orders=(), minimum=2):
    kept = durable_acceptance({c["case_id"]: OPENED for c in cases}, history, as_of=AS_OF)
    found = by_group(cases, groups, kept, costs, {o["commerceOrderRef"]: o for o in orders}, minimum=minimum)
    return found, {row["group"]: row for row in found["groups"]}


def test_each_case_is_in_one_group_and_a_failed_one_is_paid_for_by_the_accepted_one():
    cases = [_case("a"), _case("b"), _case("c"), _case("d")]
    history = [_seen(c, "accepted", 1, 1) for c in "ab"] + [_seen("b", "reopened", 3, 2), _seen("d", "commented", 12, 1)]
    found, rows = _find(cases, {"a": {"claude-code"}, "b": {"claude-code"}, "c": {"claude-code", "codex"}, "d": set()},
                        history=history, costs=[*_priced("a", "4"), *_priced("b", "2"), *_priced("c")])
    assert {name: row["cases"] for name, row in rows.items()} == {"claude-code": 2, "several": 1, "not_reported": 1}
    assert found["cases"] == 4 == sum(row["cases"] for row in found["groups"])
    mine = rows["claude-code"]
    assert (mine["accepted"], mine["failed"], mine["undecided"], mine["failure_rate"]["rate"]) == (1, 1, 0, 0.5)
    assert mine["cost"] == {"total": {"USD": "8"}, "per_accepted": {"USD": "8"}, "withheld": None, "not_priced": 0}
    assert rows["not_reported"]["cost"]["withheld"] == "cost_not_complete" and rows["not_reported"]["cost"]["per_accepted"] is None
    assert rows["several"]["cost"]["withheld"] == "no_accepted_case"


def test_an_order_counts_once_and_a_refund_lowers_it():
    cases = [_case("a", order="o-1"), _case("b", order="o-1"), _case("c", order="o-2"), _case("d", order="o-3")]
    history = [_seen(c, "accepted", 1, 1) for c in "abcd"]
    groups = {"a": {"x"}, "b": {"x"}, "c": {"x"}, "d": {"y"}}
    found, rows = _find(cases, groups, history=history, costs=[], orders=[_order("o-1", "100", "20"), _order("o-2", "50", state="amount_conflict"), _order("o-3", "7", currency="EUR")])
    assert rows["x"]["orders"] == {"count": 2, "verified": 1, "not_verified": 1, "paid": {"USD": "100"}, "refunded": {"USD": "20"}, "net": {"USD": "80"}}
    assert rows["y"]["orders"]["net"] == {"EUR": "7"}
    _, rows = _find(cases, {**groups, "b": {"y"}}, history=history, costs=[], orders=[_order("o-1", "100", "20")])
    assert rows["x"]["orders"]["net"] == {} and rows["several"]["orders"]["net"] == {"USD": "80"} and rows["several"]["cases"] == 0


@pytest.mark.parametrize("record", [None, _order("o", "10", state="order_only"), {**_order("o", "10"), "adjustments": {"r": {"provider": "stripe", "reversesPaymentId": "p", "amount": "1", "currency": "EUR"}}}])
def test_an_order_the_ledger_cannot_vouch_for_has_no_amount(record):
    assert order_money(record) is None


def test_groups_are_compared_only_on_the_same_kind_of_case_with_enough_of_them():
    cases = [_case("a"), _case("b"), _case("c"), _case("d"), _case("e", "duplicate_charge")]
    history = [_seen(c, "accepted", 1, 1) for c in "abce"]
    groups = {"a": {"x"}, "b": {"x"}, "c": {"y"}, "d": {"y"}, "e": {"x"}}
    found, _ = _find(cases, groups, history=history, costs=[])
    assert found["basis"] == "observed_association"
    [row] = found["comparison"]["classes"]
    assert row["exception_class"] == "amount_mismatch"
    assert {g["group"]: (g["decided"], g["failure_rate"]["rate"]) for g in row["groups"]} == {"x": (2, 0.0), "y": (2, 0.5)}
    found, _ = _find(cases, groups, history=history, costs=[], minimum=3)
    assert found["comparison"] == {"classes": [], "minimum": 3, "withheld": "no_shared_kind_with_enough_cases"}
    # Cases that several harnesses worked on, or that name none, are not a cohort.
    found, _ = _find(cases, {**groups, "c": set(), "d": set()}, history=history, costs=[])
    assert found["comparison"]["classes"] == []


@pytest.fixture
async def service(monkeypatch):
    from repositories.repos import reset_in_memory_stores
    from shared.store import InMemoryStore
    from value.commerce.order_payment_reconciliation import CommerceOrderPaymentLedger

    reset_in_memory_stores()
    ledger = CommerceOrderPaymentLedger(InMemoryStore("orders"))

    async def yes(*_a):
        return True

    async def nothing(*_a, **_k):
        return {}

    svc = work_service.WorkEvidenceService(ledger=ledger.get, ledger_at=ledger.get_as_of, chains=nothing, entitled=yes, meter=nothing, allowance=50, verify=None)
    svc.test_ledger = ledger
    yield svc
    reset_in_memory_stores()


async def _worked(svc, case_id, *, order="shop:o-1", **attempt):
    await svc.record_case("t", {"case_id": case_id, "exception_class": "amount_mismatch", "commerce_order_ref": order, "opened_at": OPENED})
    await svc.record_attempt("t", {"attempt_id": f"{case_id}-1", "case_id": case_id, "agent_ref": "agent:a", "started_at": OPENED, **attempt})


@pytest.mark.asyncio
async def test_the_harness_and_model_come_from_the_attempt_or_from_the_recorded_model_calls(service, monkeypatch):
    async def facts(tenant_id, **_):
        return [{"workflow_run_id": "run-2", "model": "gpt-x", "observed_at": OPENED}, {"workflow_run_id": "other", "model": "zzz", "observed_at": OPENED}]

    monkeypatch.setattr("value.economic.ai_aggregation.list_facts", facts)
    await _worked(service, "c-1", harness="claude-code", model="opus")
    await _worked(service, "c-2", order="shop:o-2", task_ref="run-2")
    await _worked(service, "c-3", order="shop:o-3")
    found = await service.outcomes("t", by="model", as_of=AS_OF)
    assert {row["group"]: row["cases"] for row in found["groups"]} == {"opus": 1, "gpt-x": 1, "not_reported": 1}
    found = await service.outcomes("t", by="harness", as_of=AS_OF)
    assert {row["group"]: row["cases"] for row in found["groups"]} == {"claude-code": 1, "not_reported": 2}
    with pytest.raises(work_service.Refused):
        await service.record_attempt("t", {"attempt_id": "c-1-1", "case_id": "c-1", "agent_ref": "agent:a", "started_at": OPENED, "harness": "codex"})


@pytest.mark.asyncio
async def test_a_campaign_gets_the_cases_about_the_orders_it_is_credited_with_once(service, monkeypatch):
    for ref, number in (("shop:o-1", "1"), ("shop:o-2", "2")):
        await service.test_ledger.record_order("t", commerce_order_ref=ref, provider="shopify", provider_order_id=number, amount="30", currency="USD",
                                               revision_id="r1", source_revision_at=None, occurred_at=OPENED)
        await service.test_ledger.record_payment("t", commerce_order_ref=ref, provider="stripe", provider_payment_id=f"p{number}", amount="30",
                                                 currency="USD", status="completed", occurred_at=OPENED)
    await _worked(service, "c-1", order="shop:o-1")
    await _worked(service, "c-2", order="shop:o-2")
    await _worked(service, "c-3", order="shop:o-9")

    class Conversions:
        async def list_by_orders(self, tenant_id, order_ids):
            assert sorted(order_ids) == ["1", "2"]
            return [{"conversion_id": "v1", "order_id": "1", "conversion_source": "shopify"}, {"conversion_id": "v2", "order_id": "2", "conversion_source": "shopify"},
                    {"conversion_id": "v3", "order_id": "2", "conversion_source": "other-shop"}]

    class Runs:
        async def list_active_credits_for_conversions(self, tenant_id, ids):
            assert sorted(ids) == ["v1", "v2"]
            return [{"conversion_id": "v1", "campaign_id": "spring"}, {"conversion_id": "v1", "campaign_id": "spring"},
                    {"conversion_id": "v2", "campaign_id": "spring"}, {"conversion_id": "v2", "campaign_id": "summer"}]

    monkeypatch.setattr(work_service, "campaign_repositories", lambda: SimpleNamespace(conversions=Conversions(), runs=Runs()))
    found = await service.outcomes("t", by="campaign")
    rows = {row["group"]: row for row in found["groups"]}
    assert {name: row["cases"] for name, row in rows.items()} == {"spring": 1, "several": 1, "not_reported": 1}
    assert rows["spring"]["orders"]["net"] == {"USD": "30"}
    # One campaign: every case about an order it has any credit for, and which of them it shares.
    found = await service.outcomes("t", by="harness", campaign_id="summer")
    assert (found["cases"], found["shared_with_other_campaigns"], found["campaign_id"]) == (1, 1, "summer")


@pytest.mark.asyncio
async def test_an_unknown_grouping_and_a_later_window_are_answered_plainly(service):
    await _worked(service, "c-1")
    with pytest.raises(work_service.Refused) as refused:
        await service.outcomes("t", by="person")
    assert refused.value.code == "unknown_grouping"
    assert (await service.outcomes("t", by="agent", since="2026-12-02T00:00:00Z", as_of=AS_OF))["groups"] == []
    assert (await service.outcomes("t", by="agent", until=OPENED, as_of=AS_OF))["cases"] == 0
    assert (await service.outcomes("another", by="agent", as_of=AS_OF))["cases"] == 0


@pytest.mark.asyncio
async def test_an_earlier_moment_does_not_know_a_later_payment_or_refund(service):
    from datetime import datetime, timezone

    def now():
        return datetime.now(timezone.utc).isoformat()

    async def orders(as_of=None):
        return (await service.outcomes("t", by="agent", as_of=as_of))["groups"][0]["orders"]

    await _worked(service, "c-1")
    of = {"commerce_order_ref": "shop:o-1", "amount": "30", "currency": "USD", "occurred_at": OPENED}
    await service.test_ledger.record_order("t", **of, provider="shopify", provider_order_id="1", revision_id="r1", source_revision_at=None)
    ordered = now()
    await service.test_ledger.record_payment("t", **of, provider="stripe", provider_payment_id="p1", status="completed")
    paid = now()
    await service.test_ledger.record_adjustment("t", **{**of, "amount": "10"}, provider="stripe", adjustment_id="r", reverses_payment_id="p1")
    assert (await orders())["net"] == {"USD": "20"}
    assert (await orders(paid))["net"] == {"USD": "30"}
    assert ((await orders(ordered))["verified"], (await orders(ordered))["net"]) == (0, {})


@pytest.mark.asyncio
async def test_an_earlier_moment_does_not_know_a_later_model_call(service, monkeypatch):
    calls = [{"workflow_run_id": "run-1", "model": "gpt-x", "observed_at": "2026-12-03T00:00:00+00:00"}]

    async def facts(tenant_id, **_):
        return calls

    async def models(as_of=None):
        return {row["group"] for row in (await service.outcomes("t", by="model", as_of=as_of))["groups"]}

    monkeypatch.setattr("value.economic.ai_aggregation.list_facts", facts)
    await _worked(service, "c-1", task_ref="run-1")
    assert await models("2026-12-02T00:00:00Z") == {"not_reported"}
    assert await models("2026-12-03T00:00:00Z") == await models() == {"gpt-x"}
    calls.append({"workflow_run_id": "run-1", "model": "opus", "observed_at": "2026-12-05T00:00:00Z"})
    assert await models("2026-12-04T00:00:00Z") == {"gpt-x"} and await models() == {"several"}
