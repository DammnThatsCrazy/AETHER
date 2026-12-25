"""How many people, tasks, agents and running copies there were, and which agents worked for several people."""
from __future__ import annotations

import dataclasses

import json
import random
from collections import Counter

import pytest

from intelligence.agent_choice.assignments import CursorOutdated, PAGE, assignments

from .test_behavior_attribution import SAM_GRANT, fact
from .test_choice_scenarios_work import FROM, TO, on


def work(person, number, agent, *, day=0.0, long=0.01, copy=None, **more):
    who = {"agent": agent, "run": f"run-{person}-{number}", "task_ref": f"task-{person}-{number}", "principal_id": person,
           "instance_ref": copy, **more}
    return [on(day, f"{person}-{number}-start", "agent_task_started", **who),
            on(day + long, f"{person}-{number}-end", "agent_task_completed", **who)]


def read(facts, **more):
    return assignments(facts, FROM, TO, **more)


def every_page(facts, **more):
    found, cursor = [], None
    while True:
        page = read(facts, after=cursor, **more)
        assert len(page["agents"]) <= PAGE
        found.append(page)
        cursor = page["next"]
        if not cursor:
            return found


def swarm(shared):
    """Two people with 100 tasks each and 100 agents each, ``shared`` of which are the same agents."""
    return [f for person, first in (("sam", 0), ("pat", 100 - shared)) for n in range(100) for f in work(person, n, f"bot-{first + n:03}")]


@pytest.mark.parametrize("shared", [0, 1, 25, 50, 99, 100])
def test_the_tasks_stay_the_same_whatever_the_overlap_of_the_agents(shared):
    pages = every_page(swarm(shared))
    for page in pages:                                      # the totals are of the whole, on every page
        assert page["tasks"] == {"all": 200, "bound": 200, "ambiguous": 0, "unassigned": 0, "began_earlier": 0}
        assert (page["people"], page["agents_total"], page["shared"]) == (2, 200 - shared, shared)
        assert page["kinds"] == {"exclusive": 0, "several": shared, "one_seen": 200 - 2 * shared, "unknown": 0}
    rows = [row for page in pages for row in page["agents"]]
    assert len({row["agent"] for row in rows}) == len(rows) == 200 - shared
    assert sum(row["tasks"]["all"] for row in rows) == 200
    assert Counter(row["people"] for row in rows)[2] == shared


def test_nobody_is_named():
    assert not {"sam", "pat"} & set(json.dumps([{**row, "work": None} for row in read(swarm(5))["agents"]]).replace('"', " ").split())
    assert "sam" not in {value for row in read(work("sam", 1, "bot"))["agents"] for value in row["work"][0].values()}


def test_one_person_seen_is_not_an_agent_that_works_for_nobody_else():
    facts = work("sam", 1, "a", delegation_id="del-sam")
    grant = {**SAM_GRANT, "grantee_entity_id": "a"}
    alone = {**grant, "scope": {**(SAM_GRANT.get("scope") or {}), "exclusive": True}}

    def kind(facts, grants):
        return [row["kind"] for row in read(facts, grants=grants)["agents"]]

    assert kind(facts, [grant]) == ["one_seen"]
    assert kind(facts, [alone]) == ["exclusive"]
    assert kind(facts + work("pat", 1, "a"), [alone]) == ["several"]                       # what happened wins over what was said
    assert kind(facts + work(None, 1, "a"), [alone]) == ["one_seen"]                       # somebody unknown was there too
    assert kind(work(None, 1, "a"), []) == ["unknown"]
    assert read(facts, grants=[alone], truncated=True)["agents"][0]["kind"] == "one_seen"  # older work was not read


def test_a_task_that_names_two_people_belongs_to_neither():
    facts = [*work("sam", 1, "a"), on(0.005, "x", "agent_tool_call_completed", agent="a", run="run-sam-1", task_ref="task-sam-1", principal_id="pat")]
    found = read(facts)
    assert found["tasks"]["ambiguous"] == 1 and found["people"] == 0
    assert found["agents"][0]["kind"] == "unknown"


def test_running_copies_are_counted_and_missing_names_are_not_one_copy():
    facts = [*work("sam", 1, "a", copy="c1"), *work("sam", 2, "a", copy="c2"), *work("sam", 3, "a", copy="c1"), *work("sam", 4, "a")]
    row, = read(facts)["agents"]
    assert row["copies"] == {"seen": 2, "tasks_without": 1}
    assert read(facts)["copies"] == {"seen": 2, "tasks_without": 1}


def test_when_an_agent_was_active_and_how_much_at_once():
    facts = [*work("sam", 1, "a", day=0, long=1), *work("pat", 1, "a", day=0.5, long=1), *work("sam", 2, "a", day=5, long=1)]
    found = read(facts)
    row, = found["agents"]
    assert row["at_once"] == found["at_once"] == 2
    assert [(span["start"][:13], span["end"][:13]) for span in row["active"]] == [("2026-12-10T10", "2026-12-11T22"), ("2026-12-15T10", "2026-12-16T10")]


def test_one_message_that_reached_three_agents_is_one_message():
    said = {"attributes": {"messageId": "m1"}}
    facts = [on(0, "sent", "agent_message_sent_observed", agent="a", run="r", task_ref="t", **said),
             *[on(0.1, f"got-{who}", "agent_message_received_observed", agent=who, run=f"r-{who}", task_ref=f"t-{who}", **said) for who in "bcd"]]
    assert read(facts)["messages"] == {"sent": 1, "reached": 3}


def test_the_order_of_arrival_and_a_second_delivery_change_nothing():
    facts = swarm(30)
    mixed = facts + facts[:50]
    random.Random(7).shuffle(mixed)
    assert every_page(facts) == every_page(mixed)


def test_every_task_is_reached_once_past_the_limits():
    """Fifty agents and two hundred tasks, one agent with far more than a page of them."""
    facts = [f for n in range(150) for f in work("sam", n, "bot-00")] + [f for n in range(51) for f in work("pat", n, f"bot-{n % 50:02}")]
    everything = every_page(facts)
    row = next(row for page in everything for row in page["agents"] if row["agent"] == "bot-00")
    assert row["tasks"]["all"] == 152 and len(row["work"]) == PAGE and row["more"]
    seen, cursor = [], None
    while True:
        page = read(facts, agent="bot-00", after=cursor)
        assert page["tasks"]["all"] == 201 and page["agents"][0]["tasks"]["all"] == 152 and page["people"] == 2
        seen += [item["task"] for item in page["agents"][0]["work"]]
        cursor = page["next"]
        if not cursor:
            break
    assert len(seen) == len(set(seen)) == 152
    whole = [item["task"] for page in everything for row in page["agents"] if row["agent"] != "bot-00" for item in row["work"]]
    assert len(whole) == len(set(whole)) == 49


def test_a_page_of_other_evidence_is_refused():
    facts = swarm(0)
    cursor = read(facts)["next"]
    with pytest.raises(CursorOutdated):
        read(facts + work("zoe", 1, "bot-000"), after=cursor)
    with pytest.raises(CursorOutdated):
        read(facts, after="nonsense")
    with pytest.raises(CursorOutdated):
        read(facts, agent="bot-001", after=cursor)


def test_work_of_before_the_period_is_counted_apart():
    facts = work("sam", 1, "a")
    found = assignments(facts, FROM, TO, begun=[("a", "run-sam-1", "task-sam-1")])
    assert (found["tasks"]["all"], found["tasks"]["began_earlier"], found["agents"]) == (0, 1, [])


def test_two_agents_bound_to_one_agent_each_keep_its_grant():
    from .test_choice_scenarios_work import SAM_GRANT, scheduled

    first = scheduled(1)
    other = [dataclasses.replace(f, event_id=f"{f.event_id}-2", agent_ref="second") for f in scheduled(2)]
    grants = [{**SAM_GRANT, "grantee_entity_id": agent, "bound_deployment": first[0].deployment_id} for agent in (first[0].agent_ref, "second")]
    for order in (grants, grants[::-1]):
        found = assignments([*first, *other], FROM, TO, grants=order)
        assert found["tasks"]["bound"] == 2


def test_two_tasks_that_start_together_may_leave_out_the_run():
    together = [on(1, "a", "agent_task_started", agent="bot", run=None, task_ref="t-1", principal_id="sam"),
                on(1, "b", "agent_task_started", agent="bot", run="run-2", task_ref="t-2", principal_id="sam")]
    assert read(together)["tasks"]["all"] == 2 and read(together) == read(together[::-1])
