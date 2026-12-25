"""What a busy agent does for others never pushes one person's own work out of their profile."""
from __future__ import annotations

import time

import pytest

from actions.agent import behavior_read_model as model
from actions.agent.behavior_read_model import build_principal_agents
from actions.agent.work_lookup import find_work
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


def tasks(who, count, *, day=0, first=0, agent=None):
    """Each task decides once and calls its decision by the same local name."""
    found = []
    for n in range(first, first + count):
        said = {"run": f"run-{who}-{n}", "taskId": f"task-{who}-{n}", "decisionId": f"choose-{n % 7}", "agent": agent}
        for step, kind in enumerate(("agent_task_started", "agent_action_selected", "agent_task_completed")):
            found.append({**shop.event(who, kind, n % 600 + step / 10, day=day, **said), "messageId": f"{who}-{agent}-{day}-{n}-{step}"})
    return found


async def counts(who):
    data = await build_principal_agents(T, who)
    return data["agent_mediated_actions"], [(a["agent_ref"], a["decisions"]) for a in data["agents"]], data["source_truncated"]


@pytest.mark.asyncio
async def test_a_hundred_tasks_each_and_two_hundred_for_the_agent():
    await shop.grant("sam")
    await shop.grant("pat")
    await shop.deliver(tasks("sam", 100))
    alone = await counts("sam")
    assert alone == (100, [("buyer", 100)], False)
    await shop.deliver(tasks("pat", 100, day=1))
    assert await counts("sam") == alone and await counts("pat") == alone

    async def runs(by, ref):
        found, before = [], None
        while True:
            page = await find_work(T, by, ref, show_people=True, before=before)
            found += [r["run_id"] for r in page["runs"]]
            before = page["next_before"]
            if not before:
                return found

    for who in ("sam", "pat"):
        assert sorted(await runs("person", who)) == sorted(f"run-{who}-{n}" for n in range(100))
    everybody = await runs("agent", "buyer")
    assert len(everybody) == len(set(everybody)) == 200


@pytest.mark.asyncio
async def test_thousands_of_newer_facts_for_somebody_else_change_nothing():
    await shop.grant("sam")
    await shop.grant("pat")
    await shop.deliver(tasks("sam", 40))
    before = await counts("sam")
    await shop.deliver(tasks("pat", 600, day=2))                       # 1,800 newer facts of the same agent
    began = time.perf_counter()
    assert await counts("sam") == before == (40, [("buyer", 40)], False)
    assert time.perf_counter() - began < 5


@pytest.mark.asyncio
@pytest.mark.parametrize("many", [333, 334])
async def test_a_thousand_facts_of_ones_own_are_read_and_so_is_the_next(many):
    await shop.grant("sam")
    await shop.deliver(tasks("sam", many))                              # 999 and 1,002 facts
    assert await counts("sam") == (many, [("buyer", many)], False)


@pytest.mark.asyncio
async def test_work_that_was_not_read_whole_is_said(monkeypatch):
    monkeypatch.setattr(model, "PERSON_WORK_PAGES", 1)
    await shop.grant("sam")
    await shop.deliver(tasks("sam", 400))
    assert (await counts("sam"))[2] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("many", [100, 101])
async def test_a_hundred_permissions_and_one_more(many):
    for n in range(many):
        await DelegationRepository().grant(f"del-{n:03}", T, "sam", "buyer", {"actions": ["*"]}, starts_at="2026-12-01T00:00:00+00:00")
    await shop.deliver([{**e, "properties": {**e["properties"], "delegationId": f"del-{n // 3:03}"}} for n, e in enumerate(tasks("sam", many))])
    assert await counts("sam") == (many, [("buyer", many)], False)


@pytest.mark.asyncio
async def test_the_list_of_agents_does_not_depend_on_how_busy_one_of_them_is():
    """An agent that only says whom it works for is not listed for it, before and after."""
    await shop.grant("sam")
    await shop.grant("pat")
    await shop.deliver([*tasks("sam", 3), *[{**e, "properties": {k: v for k, v in e["properties"].items() if k != "delegationId"},
                                             "validated_agent_deployment": {"deployment_id": "dep-2", "agent_id": "loner"}}
                                            for e in tasks("sam", 2, first=50, agent="loner")]])
    before = await counts("sam")
    await shop.deliver(tasks("pat", 400, day=2))
    assert await counts("sam") == before


@pytest.mark.asyncio
async def test_work_handed_to_a_child_or_another_agent_is_found_too():
    """Beyond the newest facts of the agent, the steps that name neither the person nor the permission still count."""
    await shop.grant("sam")
    await shop.grant("pat")
    plain = {"context": {}}

    def quiet(one):
        said = {k: v for k, v in one["properties"].items() if k != "delegationId"}
        return {**one, **plain, "properties": said}

    await shop.deliver([*tasks("sam", 1), quiet(shop.event("sam", "agent_action_selected", 5, run="run-sam-0", taskId="task-sam-0", decisionId="quiet")),
                        quiet(shop.event("sam", "agent_action_selected", 6, run="child", parentRunId="run-sam-0", taskId="task-sam-0", decisionId="kid"))])
    before = await counts("sam")
    await shop.deliver(tasks("pat", 400, day=2))
    assert await counts("sam") == before and before[0] == 3
