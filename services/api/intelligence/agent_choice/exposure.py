"""What many tasks share, beside the paths by which one agent is known to have reached another.

Ten agents on one provider update met one common cause. That is neither ten endorsements nor something
that they passed on. A path is a handoff or a message that is on record, and it is confirmed only when
the other agent's own record shows it too. Tasks that name nothing they used are counted apart.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Iterable, Optional

from intelligence.agent_behavior.facts import AgentFact, fact_order
from intelligence.agent_behavior.taxonomy import DELEGATION_EVENTS
from intelligence.agent_choice.ghosts import moment
from intelligence.agent_choice.measures import rate
from intelligence.agent_choice.weather import ENDS, KINDS, Dependency, _counted, _ended, _named, code_of, tasks_of

MAX_DEPENDENCIES = 100
MAX_PATHS = 50
MAX_WORK = 20           # newest tasks shown for each

_MODEL_VERSION = ("modelRevision", "model_revision", "modelVersion", "model_version")


def _used(fact: AgentFact) -> list[Dependency]:
    """What the step names, a model with the version the agent reported, if it reported one."""
    return [(kind, name, code_of(fact.attr(*_MODEL_VERSION)) if kind == "model" else version) for kind, name, version in _named(fact)]


def _matches(dependency: Dependency, wanted: str) -> bool:
    """Whether every word of ``wanted`` is in the name or the version."""
    text = f"{dependency[1]} {dependency[2] or ''}".lower()
    return all(word in text for word in wanted.lower().split())


def _paths(facts: list[AgentFact], first: Any, last: Any) -> dict[tuple[str, str], dict[str, Any]]:
    given: dict[tuple[str, str], list[AgentFact]] = defaultdict(list)
    named_by: set[tuple[str, str]] = set()      # an agent whose own record names the one it got the work from
    sent, received = {}, {}
    agents_of: dict[Optional[str], set[str]] = defaultdict(set)
    for f in facts:
        agents_of[f.run_id].add(f.agent_ref or "")
    for f in facts:
        me = f.agent_ref or ""
        to = f.delegated_to_ref or f.child_agent_ref
        if f.event_type in DELEGATION_EVENTS and to and to != me:
            given[(me, to)].append(f)
        if f.parent_agent_ref:
            named_by.add((f.parent_agent_ref, me))
        elif f.parent_run_id and len(givers := agents_of[f.parent_run_id] - {me}) == 1:
            named_by.add((*givers, me))         # a run ID that several agents used names none of them
        message = f.attr("messageId", "message_id")
        if message and f.event_type == "agent_message_sent_observed":
            sent[message] = f
        elif message and f.event_type == "agent_message_received_observed":
            received[message] = f
    found = {}
    for pair, handed in given.items():
        within = [f.event_id for f in handed if first <= moment(f.occurred_at) <= last]
        if within:
            found[pair] = {"from": pair[0], "to": pair[1], "state": "both_sides" if pair in named_by else "one_side", "evidence": within}
    for message, out in sent.items():
        into = received.get(message)
        if into and into.agent_ref != out.agent_ref and first <= moment(out.occurred_at) <= last:
            pair = (out.agent_ref or "", into.agent_ref or "")
            path = found.setdefault(pair, {"from": pair[0], "to": pair[1], "state": "both_sides", "evidence": []})
            path["state"] = "both_sides"
            path["evidence"] = [*path["evidence"], out.event_id, into.event_id]
    return found


def exposure(facts: Iterable[AgentFact], start: Optional[str], end: Optional[str], *, as_of: Optional[str] = None,
             truncated: bool = False, used: Optional[str] = None, begun: frozenset = frozenset()) -> dict[str, Any]:
    """``begun``: agent, run and task of work with facts from before those given here, which is not of this period.

    ``used`` keeps the rows whose name and version hold its words. The base of every rate stays the same."""
    first, last = moment(start), moment(end)
    facts = sorted((f for f in facts if f.agent_ref), key=fact_order)
    named = {f.event_id: _used(f) for f in facts}
    tasks = [task for task in tasks_of(facts, named) if first <= moment(task.facts[0].occurred_at) <= last]
    older = sum((task.agent, task.run, task.ref) in begun for task in tasks)
    tasks = [task for task in tasks if (task.agent, task.run, task.ref) not in begun]
    known = [task for task in tasks if task.met]
    users: dict[Any, list[Any]] = defaultdict(list)
    for task in known:
        for dependency in task.met:
            users[dependency].append(task)
    paths = _paths(facts, first, last)
    asked = moment(as_of or end)
    rows = []
    for (kind, name, version), using in users.items():
        if used and not _matches((kind, name, version), used):
            continue
        agents = {task.agent for task in using}
        between = [path for pair, path in sorted(paths.items()) if agents.issuperset(pair)]
        rows.append({
            "kind": kind, "name": name, "version": version, "agents": len(agents), "ends": _counted(_ended(task, asked) for task in using),
            "share": rate(len(using), len(known), withheld="source_truncated" if truncated else None, nothing="no_task_qualifies"),
            "work": [{"agent": task.agent, "task": task.ref, "run": task.run, "at": task.facts[0].occurred_at,
                      "end": task.end.event_type.removeprefix("agent_task_") if task.end else None}
                     for task in sorted(using, key=lambda task: moment(task.facts[0].occurred_at), reverse=True)[:MAX_WORK]],
            "paths": between[:MAX_PATHS], "paths_total": len(between)})
    rows.sort(key=lambda row: (-row["share"]["numerator"], KINDS.index(row["kind"]), row["name"], row["version"] or ""))
    return {"dependencies": rows[:MAX_DEPENDENCIES], "dependencies_total": len(rows), "ends": list(ENDS),
            "tasks": {"all": len(tasks), "known": len(known), "unknown": len(tasks) - len(known), "began_earlier": older}}
