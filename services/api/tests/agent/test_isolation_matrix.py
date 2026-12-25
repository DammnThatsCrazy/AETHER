"""What other people, workspaces and paths may never change, and one effect however many ways lead to it."""
from __future__ import annotations

import json

import pytest

from actions.agent.behavior_read_model import build_principal_agents, load_tenant_facts
from actions.agent.work_lookup import find_work
from governance.consent.erasure_planes import ErasureSubject, erase_silver_plane
from ingestion.silver import writer as silver_writer
from intelligence.agent_choice.assignments import CursorOutdated, assignments
from repositories.repos import DelegationRepository, reset_in_memory_stores

from . import shopping_run as shop
from .test_one_shopping_run import one, paid

T = shop.T


@pytest.fixture(autouse=True)
def stores():
    reset_in_memory_stores()
    silver_writer.reset_local_tables()
    yield
    reset_in_memory_stores()
    silver_writer.reset_local_tables()


async def sams():
    """Everything that is Sam's own: the runs, the purchase, and the counts beside each agent."""
    roster = await build_principal_agents(T, "sam")
    return {"runs": (await find_work(T, "person", "sam", show_people=True))["runs"], "order": await one("object", "order-sam"),
            "roster": [(a["agent_ref"], a["decisions"]) for a in roster["agents"]]}


async def another_workspace():
    """The same IDs in another workspace."""
    from ingestion.silver.projectors.agent_execution_projector import AgentExecutionProjector

    await silver_writer.SilverFactWriter().persist([
        AgentExecutionProjector().project({**one_event, "tenantId": "t-other"}) for one_event in shop.bought("sam", "999.00")])


async def an_approver():
    """Sam approves a purchase of Pat's: a part in Pat's work, and not work for Sam."""
    await shop.deliver([shop.event("pat", "agent_authorization_granted", 20, approverId="sam", approvedBy="sam", decisionId="choose-1")])


async def another_grant():
    """Sam also permits a second agent, which works for somebody unknown."""
    await DelegationRepository().grant("del-more", T, "sam", "helper", {"actions": ["*"]}, starts_at="2026-12-01T00:00:00+00:00")
    await shop.deliver([shop.event("nobody", "agent_transaction_settled", 21, agent="helper", run="run-h", actionId="buy-1", objectType="order",
                                   objectId="order-h", amount="5.00", currency="USD")])


async def at_the_same_time():
    await shop.grant("pat")
    await shop.deliver(shop.bought("pat", "15.00"))


async def a_fork():
    """Pat's run says that it came from Sam's run."""
    await shop.deliver([shop.event("pat", "agent_execution_started", 22, run="fork", parentRunId="run-sam"),
                        shop.event("pat", "agent_transaction_settled", 23, run="fork", parentRunId="run-sam", actionId="buy-1",
                                   objectType="order", objectId="order-fork", amount="8.00", currency="USD")])


async def moved_to_another_place():
    """The same agent goes on for Pat from another deployment, with the run ID that Sam's work had."""
    moved = shop.event("pat", "agent_transaction_settled", 24, run="run-sam", actionId="buy-1", objectType="order", objectId="order-moved",
                       amount="3.00", currency="USD")
    await shop.deliver([{**moved, "validated_agent_deployment": {"deployment_id": "dep-cloud", "agent_id": "buyer"}}])


@pytest.mark.asyncio
@pytest.mark.parametrize("happens", [another_workspace, an_approver, another_grant, at_the_same_time, a_fork, moved_to_another_place],
                         ids=lambda f: f.__name__)
async def test_what_others_do_changes_nothing_of_sams(happens):
    await shop.shop(others=False)
    before = await sams()
    assert [r["run_id"] for r in before["runs"]] and before["order"]["effects"][0]["amount"] == "40.00"
    await happens()
    after = await sams()
    assert after["runs"] == before["runs"] and after["order"] == before["order"]
    assert [row for row in after["roster"] if row[0] != "helper"] == before["roster"]
    assert dict(after["roster"]).get("helper", 0) == 0
    await happens()                                                     # and again, now that both were read
    assert await sams() == after


@pytest.mark.asyncio
async def test_new_work_of_sams_own_is_seen_at_once_and_an_earlier_day_stays_as_it_was():
    await shop.shop()
    before = await find_work(T, "person", "sam", show_people=True, before="2026-12-11T00:00:00Z")
    await shop.deliver([shop.event("sam", "agent_execution_started", 0, day=5, run="later")])
    now = await find_work(T, "person", "sam", show_people=True)
    assert now["runs"][0]["run_id"] == "later"
    then = await find_work(T, "person", "sam", show_people=True, before="2026-12-11T00:00:00Z")
    assert [r["run_id"] for r in then["runs"]] == [r["run_id"] for r in before["runs"]] and "later" not in json.dumps(then)


@pytest.mark.asyncio
async def test_two_groups_three_roles_and_several_paths_are_one_payment():
    """Two agents and three people have a part in one purchase, which is reported again on the way back up."""
    await shop.shop(others=False)
    again = {"actionId": "buy-1", "decisionId": "choose-1", "objectType": "order", "objectId": "order-sam", "amount": "40.00", "currency": "USD"}
    await shop.deliver([
        shop.event("sam", "agent_authorization_granted", 30, approverId="pat", decisionId="choose-1"),
        shop.event("sam", "agent_task_completed", 31, objectType="order", objectId="order-sam", paymentIntentId="pi-sam"),
        shop.event("sam", "agent_transaction_settled", 32, **again),                                # the same settlement, reported twice
    ])
    run = await one("object", "order-sam")
    assert [(e["object"], e["amount"]) for e in run["effects"]] == [("order:order-sam", "40.00")]
    value = await paid()
    assert [(t["currency"], t["amount"]) for t in value["totals"]] == [("USD", "40.00")]
    ways = [await find_work(T, by, ref, show_people=True) for by, ref in (
        ("payment", "pi-sam"), ("object", "order-sam"), ("task", "task-sam"), ("person", "sam"), ("agent", "buyer"), ("model", "m-2"))]
    assert {e["evidence"] for way in ways for r in way["runs"] for e in r["effects"]} == {run["effects"][0]["evidence"]}
    assert (await find_work(T, "person", "pat", show_people=True))["runs"] == []     # a part in it is not a share of it


@pytest.mark.asyncio
async def test_a_person_who_is_erased_between_two_pages_is_on_neither_of_the_next():
    await shop.grant("sam")
    for n in range(60):
        await shop.deliver([shop.event("sam", "agent_execution_started", n, run=f"run-{n}", taskId=f"task-{n}"),
                            shop.event("pat", "agent_execution_started", n, run=f"other-{n}", agent=f"bot-{n:02}", taskId=f"other-{n}")])
    first = await find_work(T, "agent", "buyer", show_people=True)
    listed = await load_tenant_facts(T)
    page = assignments(listed.facts, listed.start, listed.end)
    assert first["next_before"] and page["next"]
    await erase_silver_plane(ErasureSubject(T, "sam"))
    second = await find_work(T, "agent", "buyer", show_people=True, before=first["next_before"])
    assert "sam" not in json.dumps(second["runs"], default=str)
    left = await load_tenant_facts(T, page and listed.start, listed.end)
    with pytest.raises(CursorOutdated):
        assignments(left.facts, left.start, left.end, after=page["next"])
    assert assignments(left.facts, left.start, left.end)["people"] == 1
