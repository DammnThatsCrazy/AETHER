"""Six kinds of path, each delivered to the real store and read back whole (WO-56).

Every kind passes the same checks: each event is in exactly one run, the money of the runs is the money the activity
reader counts, somebody else's work changes nothing, and whatever stays open names who can close it.
"""
from __future__ import annotations

import random
from collections import Counter
from decimal import Decimal

import pytest

from actions.agent.work_lookup import find_work
from shared.agents.gap_owners import with_owners

from . import shopping_run as shop
from .test_one_shopping_run import paid, stores  # noqa: F401 - the fixture empties the stores

T, event = shop.T, shop.event


def purchase(who, minute, amount, *, run, stop=None):
    """One order, with its own IDs. ``stop`` is the event it ends at, for one that never got further."""
    order = {"run": run, "actionId": f"buy-{run}", "objectType": "order", "objectId": f"order-{run}", "amount": amount, "currency": "USD"}
    steps = ["agent_transaction_initiated", "agent_transaction_authorized", "agent_transaction_settled"]
    return [event(who, kind, minute + n, **order) for n, kind in enumerate(steps[:steps.index(stop) + 1] if stop else steps)]


def ended(who, minute, run, kind="agent_execution_succeeded"):
    return [event(who, kind, minute, run=run)]


async def low_volume():
    await shop.grant("sam")
    return [event("sam", "agent_tool_called", 0, run="r1", toolName="search")]


async def delayed():
    await shop.grant("sam")
    return [*purchase("sam", 0, "40.00", run="r1"), *ended("sam", 5, "r1"), shop.refund("sam", "10.00", day=6) | {
        "properties": {**shop.refund("sam", "10.00", day=6)["properties"], "runId": "r1"}}]


async def denied():
    await shop.grant("sam", ends_at="2026-12-09T00:00:00+00:00")
    return [event("sam", "agent_authorization_denied", 0, run="r1", decisionId="d", authorizationDecision="deny"),
            *ended("sam", 1, "r1", "agent_execution_failed")]


async def parallel():
    await shop.grant("sam")
    return [*purchase("sam", 0, "40.00", run="r1"), *purchase("sam", 10, "5.00", run="r2"), *ended("sam", 20, "r1"), *ended("sam", 21, "r2")]


async def reversed_():
    await shop.grant("sam")
    order = {"run": "r1", "objectType": "order", "objectId": "order-r1"}
    return [*purchase("sam", 0, "40.00", run="r1"), event("sam", "agent_outcome_recorded", 5, outcome="accepted", **order),
            event("sam", "agent_outcome_recorded", 9, outcome="refunded", amount="40.00", currency="USD", **order)]


async def mixed_actors():
    """A person steps in, a child agent looks, the agent buys, a reviewer accepts, and one step names nobody."""
    await shop.grant("sam")
    return [event("sam", "agent_human_override_observed", 0, run="r1", decisionId="d"),
            event("sam", "agent_tool_called", 1, agent="finder", run="r1-child", parentRunId="r1", toolName="search"),
            *purchase("sam", 2, "40.00", run="r1"),
            event("sam", "agent_outcome_recorded", 6, run="r1", outcome="accepted", evaluatorId="reviewer"),
            event("nobody", "agent_tool_called", 7, run="r-nobody", toolName="search")]


#: The path, its money, and what its own run says.
KINDS = {
    "low-volume": (low_volume, 0, {"invocation": "not_recorded", "settlement": "not_recorded", "outcome": "not_recorded"}),
    "delayed": (delayed, 40, {"invocation": "succeeded", "settlement": "settled", "outcome": "refunded"}),
    "denied": (denied, 0, {"invocation": "failed", "authority": "not_in_force", "settlement": "not_recorded"}),
    "parallel": (parallel, 45, {"invocation": "succeeded", "settlement": "settled"}),
    "reversed": (reversed_, 40, {"settlement": "settled", "outcome": "refunded"}),
    "mixed": (mixed_actors, 40, {"settlement": "settled", "outcome": "accepted"}),
}


async def runs(by="agent", ref="buyer"):
    return (await find_work(T, by, ref, show_people=True))["runs"]


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", KINDS)
async def test_every_event_and_every_amount_of_a_path_is_accounted_for(kind):
    build, money, says = KINDS[kind]
    events = await build()
    await shop.deliver(events)
    mine = await runs("person", "sam")
    [first] = [run for run in mine if run["run_id"] == "r1"]
    assert {key: first["states"][key] for key in says} == says

    everyone = mine + [run for run in await runs() if run["person"]["ref"] is None]
    seen = Counter(id_ for run in everyone for id_ in run["evidence"])
    assert seen == Counter(e["messageId"] for e in events)
    of_runs = sum(Decimal(e["amount"]) for run in everyone for e in run["effects"] if e["status"] == "settled")
    counted = sum(Decimal(t["amount"]) for t in (await paid())["totals"])
    assert of_runs == counted == money

    random.Random(7).shuffle(events)
    await shop.deliver(events)                                     # everything again, in another order
    await shop.grant("pat")
    await shop.deliver(shop.bought("pat", "15.00"))                # and somebody else's purchase through the same agent
    assert await runs("person", "sam") == mine


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", KINDS)
async def test_what_a_path_leaves_open_names_who_can_close_it(kind):
    await shop.deliver(await KINDS[kind][0]())
    found = with_owners(await find_work(T, "agent", "buyer", show_people=True))
    open_ends = {gap for run in found["runs"] for gap in run["gaps"]} | {gap["kind"] for gap in found["gaps"]}
    assert open_ends <= set(found["owners"])
    assert ("person_not_recorded" in open_ends) == (kind == "mixed")
