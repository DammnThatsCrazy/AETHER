"""One shopping run read from every side: the same facts, one payment, and nothing of anybody else's."""
from __future__ import annotations

import dataclasses

import pytest

from actions.agent.behavior_read_model import build_principal_agents, load_decision_detail, read_agent_behavior
from actions.agent.work_lookup import find_work
from actions.agent_marketplace.identity_binding import AgentDeploymentIdentityBindingRepository
from ingestion.silver import writer as silver_writer
from intelligence.agent_behavior.work_scope import action_keys
from repositories.repos import DelegationRepository, reset_in_memory_stores
from value.attribution.agent_activity_reader import BindingSilverAgentActivityReader

from . import shopping_run as shop
from .test_behavior_attribution import fact

T = shop.T


@pytest.fixture(autouse=True)
def stores():
    reset_in_memory_stores()
    silver_writer.reset_local_tables()
    yield
    reset_in_memory_stores()
    silver_writer.reset_local_tables()


async def one(by, ref):
    [run] = (await find_work(T, by, ref, show_people=True))["runs"]
    return run


async def paid():
    await AgentDeploymentIdentityBindingRepository().bind(
        tenant_id=T, source_namespace="vendor", source_agent_ref="buyer", canonical_agent_entity_id="ent-buyer",
        bound_by="admin", source_deployment_id="dep-1")
    return (await BindingSilverAgentActivityReader().activity(T, "ent-buyer"))["attribution"]


@pytest.mark.asyncio
async def test_a_payment_leads_to_the_run_the_child_and_the_refund():
    await shop.shop()
    run = await one("payment", "pi-sam")
    assert run["states"] == {"invocation": "succeeded", "authority": "applied", "settlement": "settled", "outcome": "refunded"}
    assert [(e["object"], e["amount"], e["currency"]) for e in run["effects"]] == [("order:order-sam", "40.00", "USD")]
    assert [m["model"] for m in run["models"]] == ["m-1", "m-2"] and run["person"]["ref"] == "sam" and run["gaps"] == []
    child = await one("run", "run-sam-child")
    assert (child["parent_run_id"], child["agent_ref"], child["states"]["invocation"]) == ("run-sam", "buyer/finder", "succeeded")
    assert child["effects"] == [] and not set(child["evidence"]) & set(run["evidence"])
    assert {r["run_id"] for r in (await find_work(T, "task", "task-sam", show_people=True))["runs"]} == {"run-sam", "run-sam-child"}
    assert (await one("run", "run-nobody"))["person"]["state"] == "unknown"


@pytest.mark.asyncio
async def test_every_view_rests_on_the_same_records():
    await shop.shop()
    run = await one("object", "order-sam")
    detail, _ = await load_decision_detail(T, "buyer", "choose-1", run_id="run-sam")
    of_decision = set(detail["envelope"]["evidence"])
    assert of_decision <= set(run["evidence"]) and "sam-3-0" in of_decision
    assert detail["envelope"]["outcome"]["value"] == run["states"]["outcome"] == "refunded"
    people = await build_principal_agents(T, "sam")
    assert {a["agent_ref"] for a in people["agents"]} == {"buyer", "buyer/finder"}
    ran = [r for r in (await find_work(T, "person", "sam", show_people=True))["runs"]]
    assert {r["agent_ref"] for r in ran} == {"buyer", "buyer/finder"}
    [action] = [a for a in (await paid())["actions"] if a["event_id"] in run["evidence"]]
    assert action["event_id"] == run["effects"][0]["evidence"] and action["amount"] == run["effects"][0]["amount"]
    model = await read_agent_behavior(T, "buyer")
    assert run["effects"][0]["evidence"] in str(model["sections"])


@pytest.mark.asyncio
async def test_two_purchases_that_share_a_local_action_id_are_both_counted():
    await shop.shop()
    assert [(t["currency"], t["amount"]) for t in (await paid())["totals"]] == [("USD", "55.00")]
    assert len((await find_work(T, "action", "buy-1", show_people=True))["runs"]) == 2


@pytest.mark.asyncio
async def test_somebody_elses_purchase_changes_nothing_of_mine():
    async def mine():
        people = await build_principal_agents(T, "sam")
        return (await find_work(T, "person", "sam", show_people=True), {k: people[k] for k in ("agents", "agent_mediated_actions")})

    await shop.shop(others=False)
    alone = await mine()
    await shop.shop()
    assert await mine() == alone


@pytest.mark.asyncio
async def test_a_replay_a_late_refund_and_an_ended_grant_each_change_only_their_own_part():
    await shop.grant("sam")
    events = shop.bought("sam", "40.00")
    await shop.deliver(events)
    before = await one("run", "run-sam")
    await shop.deliver(events[::-1])                                    # everything arrives again, newest first
    assert await one("run", "run-sam") == before
    await shop.deliver([shop.refund("sam", "10.00", day=6)])            # and the refund six days later
    after = await one("run", "run-sam")
    assert after["states"] == {**before["states"], "outcome": "refunded"} and before["states"]["outcome"] == "accepted"
    assert after["effects"] == before["effects"]
    await DelegationRepository().revoke("del-sam", T)                   # ended today: what it allowed then stays allowed
    assert (await one("run", "run-sam"))["states"]["authority"] == "applied"


@pytest.mark.asyncio
async def test_a_grant_that_ended_mid_run_never_becomes_a_permission_for_what_came_after():
    await shop.grant("sam", ends_at="2026-12-10T10:05:30+00:00")
    await shop.deliver(shop.bought("sam", "40.00"))
    run = await one("run", "run-sam")
    assert run["states"]["authority"] == "not_in_force" and run["states"]["settlement"] == "settled"


def _paid(event, *, run="r1", order=None, action="a-1"):
    return dataclasses.replace(fact(event, "agent_transaction_settled", 1, run=run, action_ref=action),
                               object_type="order" if order else None, object_id=order)


@pytest.mark.parametrize("facts, purchases", [
    ([_paid("1", order="o1"), _paid("2", order="o2")], 2),                         # two orders are two purchases
    ([_paid("1", order="o1"), _paid("2", order="o1", run="r2")], 1),               # one order, reported by two runs
    ([_paid("1", order="o1"), _paid("2")], 1),                                     # a phase that leaves the order out
    ([_paid("1"), _paid("2", run="r2")], 2),                                       # nothing says that two runs mean one
    ([_paid("1"), _paid("2", run=None)], 1),                                       # the only run that used the ID
    ([_paid("1", order="o1"), _paid("2", order="o2", run="r2"), _paid("3", run="r2")], 2),
    ([_paid("1", order="o1"), _paid("2", order="o2"), _paid("3")], 3),             # it may be either, so it is neither
])
def test_an_action_id_joins_reports_only_while_nothing_contradicts_it(facts, purchases):
    assert len(set(action_keys(facts).values())) == purchases
    assert len(set(action_keys(facts[::-1]).values())) == purchases
