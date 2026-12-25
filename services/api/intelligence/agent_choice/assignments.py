"""How many people the agents worked for, and which agents worked for several of them.

Tasks, people, agents and running copies are counted apart, so that sharing an agent never changes how much
work there was. A task that names two people belongs to neither. Sharing an agent says nothing about the people:
it is no tie between them, and nothing here is written to the graph. People are counted and never named.
"""
from __future__ import annotations

import base64
import hashlib
import json
from collections import Counter, defaultdict
from typing import Any, Iterable, Optional

from intelligence.agent_behavior.assignment import APPLIED, decision_assignment
from intelligence.agent_behavior.facts import AgentFact, fact_order
from intelligence.agent_choice.ghosts import moment
from intelligence.agent_choice.standing import grants_for
from intelligence.agent_choice.weather import tasks_of

PAGE = 50               # agents, or tasks of one agent, in one answer
MAX_SPANS = 20          # newest periods of activity shown for each agent
KINDS = ("exclusive", "several", "one_seen", "unknown")


class CursorOutdated(ValueError):
    """The evidence changed since the page that gave this cursor, or the cursor is of another question."""


def _spans(tasks: list[Any]) -> list[tuple[str, str]]:
    """The periods in which at least one of the tasks went on."""
    found: list[tuple[str, str]] = []
    for task in sorted(tasks, key=lambda task: moment(task.facts[0].occurred_at)):
        begin, end = task.facts[0].occurred_at, task.last
        if found and moment(begin) <= moment(found[-1][1]):
            found[-1] = (found[-1][0], max(found[-1][1], end, key=moment))
        else:
            found.append((begin, end))
    return found


def _at_once(tasks: list[Any]) -> int:
    """The most tasks that went on at the same moment. One that ends as another begins does not overlap it."""
    steps = sorted((moment(at), step) for task in tasks for at, step in ((task.facts[0].occurred_at, 1), (task.last, -1))
                   if moment(task.facts[0].occurred_at) < moment(task.last))
    most, now = min(len(tasks), 1), 0
    for _, step in steps:
        now += step
        most = max(most, now)
    return most


def _copies(tasks: list[Any]) -> dict[str, int]:
    named = [{(f.agent_ref, f.deployment_id, f.instance_ref) for f in task.facts if f.instance_ref} for task in tasks]
    return {"seen": len(set().union(*named)), "tasks_without": sum(not one for one in named)}


def _messages(facts: list[AgentFact], first: Any, last: Any) -> dict[str, int]:
    """A message that reached many agents is one message."""
    within = [(f, ref) for f in facts if (ref := f.attr("messageId", "message_id")) and first <= moment(f.occurred_at) <= last]
    return {"sent": len({ref for f, ref in within if f.event_type == "agent_message_sent_observed"}),
            "reached": len({(ref, f.agent_ref) for f, ref in within if f.event_type == "agent_message_received_observed"})}


def _kind(states: Counter, people: set[str], alone: bool, whole: bool) -> str:
    if len(people) > 1:
        return "several"
    if not people:
        return "unknown"
    return "exclusive" if alone and whole and set(states) == {"bound"} else "one_seen"


def _place(names: list[Any], after: Optional[list[Any]]) -> int:
    """Where the page after ``after`` begins."""
    return names.index(after) + 1 if after in names else 0


def assignments(facts: Iterable[AgentFact], start: Optional[str], end: Optional[str], *, grants: Iterable[dict[str, Any]] = (),
                truncated: bool = False, begun: Iterable[tuple] = (), agent: Optional[str] = None,
                after: Optional[str] = None) -> dict[str, Any]:
    """The totals are of the whole period on every page. ``agent`` lists the tasks of one agent, ``after`` the next page."""
    first, last = moment(start), moment(end)
    facts = sorted({f.event_id: f for f in facts if f.agent_ref}.values(), key=fact_order)
    grants, begun = list(grants), set(begun)
    alone = {str(g.get("delegation_id") or g.get("id")) for g in grants if (g.get("scope") or {}).get("exclusive") is True}
    given: dict[Optional[str], list[AgentFact]] = defaultdict(list)     # by task; a hand-over may name none
    for f in facts:
        given[f.task_ref].append(f)
    passed = [f for f in given[None] if f.delegated_to_ref or f.child_agent_ref]

    tasks = [task for task in tasks_of(facts) if task.ref and first <= moment(task.facts[0].occurred_at) <= last]
    older = [task for task in tasks if (task.agent, task.run, task.ref) in begun]
    tasks = [task for task in tasks if (task.agent, task.run, task.ref) not in begun]
    said: dict[int, str] = {}
    of_agent: dict[str, list[Any]] = defaultdict(list)
    people: dict[str, set[str]] = defaultdict(set)
    only: set[str] = set()                                              # agents that a permission in force keeps to one person
    for task in tasks:
        found = decision_assignment(task.facts, given[task.ref] + passed, grants_for(grants, task.facts))
        said[id(task)] = found["state"]
        of_agent[task.agent].append(task)
        if found["state"] == "bound":
            people[task.agent].add(found["person"]["value"])
        if found["grant"]["state"] == APPLIED and found["grant"]["ref"] in alone:
            only.add(task.agent)

    def key(task: Any) -> list[Any]:
        return [task.facts[0].occurred_at, task.run or "", task.ref]

    seal = hashlib.sha256(json.dumps(sorted(
        [task.agent, *key(task), said[id(task)]] for task in tasks), default=str).encode()).hexdigest()[:16]
    place = None
    if after is not None:
        try:
            was, of, place = json.loads(base64.urlsafe_b64decode(after.encode()))
        except (ValueError, TypeError) as error:
            raise CursorOutdated("unreadable") from error
        if (was, of) != (seal, agent):
            raise CursorOutdated("changed")

    def cursor(at: Any) -> str:
        return base64.urlsafe_b64encode(json.dumps([seal, agent, at]).encode()).decode()

    def row(name: str, begin: int = 0) -> dict[str, Any]:
        own = sorted(of_agent[name], key=lambda task: (moment(task.facts[0].occurred_at), task.run or "", task.ref), reverse=True)
        states, spans = Counter(said[id(task)] for task in own), _spans(own)
        shown = own[begin:begin + PAGE]
        return {"agent": name, "kind": kinds[name], "people": len(people[name]), "copies": _copies(own), "at_once": _at_once(own),
                "tasks": {"all": len(own), **{state: states[state] for state in ("bound", "ambiguous", "unassigned")}},
                "active": [{"start": a, "end": b} for a, b in spans[-MAX_SPANS:]], "active_total": len(spans),
                "work": [{"task": task.ref, "run": task.run, "at": task.facts[0].occurred_at, "until": task.last, "person": said[id(task)],
                          "end": task.end.event_type.removeprefix("agent_task_") if task.end else None} for task in shown],
                "more": len(own) > begin + len(shown), "keys": [key(task) for task in own]}

    kinds = {name: _kind(Counter(said[id(task)] for task in own), people[name], name in only, not truncated) for name, own in of_agent.items()}
    names = sorted(of_agent, key=lambda name: (-len(people[name]), -len(of_agent[name]), name))
    following = None
    if agent is None:
        begin = _place(names, place)
        rows = [row(name) for name in names[begin:begin + PAGE]]
        if begin + PAGE < len(names):
            following = cursor(names[begin + PAGE - 1])
    else:
        rows = []
        if agent in of_agent:
            keys = row(agent)["keys"]
            begin = _place(keys, place)
            rows = [row(agent, begin)]
            if rows[0]["more"]:
                following = cursor(keys[begin + PAGE - 1])
    for each in rows:
        del each["keys"]
    states, counted = Counter(said.values()), Counter(kinds.values())
    return {"tasks": {"all": len(tasks), **{state: states[state] for state in ("bound", "ambiguous", "unassigned")}, "began_earlier": len(older)},
            "people": len(set().union(*people.values())), "agents_total": len(names), "shared": counted["several"],
            "kinds": {kind: counted[kind] for kind in KINDS}, "copies": _copies(tasks), "at_once": _at_once(tasks),
            "messages": _messages(facts, first, last), "agents": rows, "next": following}
