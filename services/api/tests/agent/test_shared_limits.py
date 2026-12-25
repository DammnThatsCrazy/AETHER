"""What counts towards a spending limit: whose permission it was spent under, in which currency, and which agents share it."""
from __future__ import annotations

import pytest

from actions.agent.behavior_read_model import read_agent_behavior
from actions.delegation.authority_boundary import ObservedAction, check_action
from ingestion.silver import writer as silver_writer
from repositories.repos import DelegationRepository, reset_in_memory_stores

from . import shopping_run as shop

T = shop.T


@pytest.fixture(autouse=True)
def stores():
    reset_in_memory_stores()
    silver_writer.reset_local_tables()
    yield
    reset_in_memory_stores()
    silver_writer.reset_local_tables()


def spend(event, minute, amount, *, agent="buyer", currency="USD", grant="del-sam", **extra):
    return ObservedAction(event_id=event, actor_ref=agent, action="purchase", occurred_at=f"2026-12-10T10:{minute:02d}:00Z",
                          amount=amount, asset=currency, grant_ref=grant, **extra)


def grant(name="del-sam", agent="buyer", person="sam", **scope):
    return {"delegation_id": name, "grantor_entity_id": person, "grantee_entity_id": agent, "tenant_id": T,
            "starts_at": "2026-12-01T00:00:00Z", "scope": {"actions": ["*"], **scope}}


def test_what_was_spent_under_another_persons_permission_does_not_use_up_this_one():
    sams, pats = grant(daily_limit="50.00"), grant("del-pat", person="pat", daily_limit="50.00")
    before = [spend("pats", 1, "40.00", grant="del-pat")]
    assert check_action(spend("sams", 5, "20.00"), [sams, pats], before).status == "inside"
    assert check_action(spend("sams", 5, "20.00"), [sams, pats], [spend("own", 1, "40.00")]).reasons == ["daily_limit_exceeded"]
    # An earlier spend that names no permission may have been under this one.
    unsaid = check_action(spend("sams", 5, "20.00"), [sams, pats], [spend("unsaid", 1, "40.00", grant=None)])
    assert (unsaid.status, unsaid.reasons) == ("unknown", ["prior_spend_grant_unknown"])
    # With one permission only, there is no other that it could have been.
    assert check_action(spend("sams", 5, "20.00"), [sams], [spend("unsaid", 1, "40.00", grant=None)]).status == "outside"


def test_a_stated_exchange_rate_is_used_and_without_one_nothing_is_converted():
    euro = [spend("eur", 1, "40.00", currency="EUR")]
    rated = grant(daily_limit="50.00", limit_currency="USD", exchange_rates={"eur": "1.10"})
    over = check_action(spend("usd", 5, "10.00"), [rated], euro)                      # 44.00 + 10.00
    assert (over.status, over.reasons) == ("outside", ["daily_limit_exceeded"]) and "limit_converted_at_stated_rate" in over.notes
    assert check_action(spend("usd", 5, "6.00"), [rated], euro).status == "inside"     # 44.00 + 6.00
    assert check_action(spend("eur-2", 5, "46.00", currency="EUR"), [rated]).reasons == ["daily_limit_exceeded"]    # 50.60
    assert check_action(spend("usd", 5, "10.00"), [grant(daily_limit="50.00")], euro).status == "inside"            # each on its own
    assert check_action(spend("gbp", 5, "46.00", currency="GBP"), [rated]).reasons == ["exchange_rate_not_stated"]
    for rate in ("0", "-1", "soon", None):
        broken = grant(daily_limit="50.00", limit_currency="USD", exchange_rates={"EUR": rate})
        assert check_action(spend("eur-2", 5, "46.00", currency="EUR"), [broken]).status == "unknown", rate


def test_a_rate_applies_to_every_limit_on_an_amount():
    rated = dict(limit_currency="USD", exchange_rates={"EUR": "1.10"})
    assert check_action(spend("e", 5, "95.00", currency="EUR"), [grant(max_amount="100.00", **rated)]).reasons == ["max_transaction_exceeded"]
    asked = check_action(spend("e", 5, "46.00", currency="EUR"), [grant(human_approval_threshold="50.00", **rated)])
    assert asked.reasons == ["human_approval_required_not_observed"]


async def both_spend(**theirs):
    """The helper spends 40.00 and then the buyer 20.00, each with Sam's permission for at most 50.00 a day."""
    repo = DelegationRepository()
    trip = {"actions": ["*"], "daily_limit": "50.00", "budget_ref": "trip"}
    await repo.grant("del-sam", T, "sam", "buyer", trip, starts_at="2026-12-01T00:00:00+00:00")
    await repo.grant("del-helper", T, theirs.pop("person", "sam"), "helper", {**trip, **theirs}, starts_at="2026-12-01T00:00:00+00:00")
    reports = [shop.event("sam", kind, minute, run="run-h", amount="40.00", currency="USD", delegationId="del-helper", actionId="h-1")
               for minute, kind in enumerate(("agent_transaction_initiated", "agent_transaction_settled"), start=1)]
    for one in reports:
        one["validated_agent_deployment"] = {"deployment_id": "dep-2", "agent_id": "helper"}
        one["properties"]["agentId"] = "helper"
    await shop.deliver([*reports, shop.event("sam", "agent_transaction_settled", 5, amount="20.00", currency="USD")])


async def checked(agent):
    return (await read_agent_behavior(T, agent))["sections"]["authority"]["data"][-1]


@pytest.mark.asyncio
async def test_agents_share_a_budget_when_one_person_says_so():
    await both_spend()
    mine = await checked("buyer")
    assert (mine["status"], mine["reasons"]) == ("outside", ["daily_limit_exceeded"])       # 40.00 once, and 20.00
    assert (await checked("helper"))["status"] == "inside"                                  # it came first


@pytest.mark.asyncio
@pytest.mark.parametrize("theirs", [{"budget_ref": None}, {"budget_ref": "food"}, {"person": "pat"}])
async def test_without_a_common_budget_of_one_person_nothing_is_shared(theirs):
    await both_spend(**theirs)
    assert (await checked("buyer"))["status"] == "inside"


@pytest.mark.asyncio
async def test_a_budget_that_could_not_be_read_whole_is_a_gap(monkeypatch):
    from actions.agent import behavior_read_model

    monkeypatch.setattr(behavior_read_model, "MAX_BUDGET_AGENTS", 0)
    await both_spend()
    mine = await checked("buyer")
    assert (mine["status"], mine["reasons"]) == ("unknown", ["shared_budget_not_read_whole"])
