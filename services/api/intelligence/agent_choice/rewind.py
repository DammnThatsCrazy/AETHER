"""Rewind: back from work that was taken back, fork by fork. Echoes: other decisions of the same shape.

Rewind marks the earliest decision at which an option was open that the agent did not use. It never
says that this option would have done any good. It stays inside one task of one run. An echo has the
same recorded options, the same refusals and the same path. Neither names a person or stores anything.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Optional

from intelligence.agent_behavior.facts import AgentFact, fact_order
from intelligence.agent_choice.ghosts import moment
from intelligence.agent_choice.held import TAKEN_BACK, outcome_of, works
from intelligence.agent_choice.weather import tasks_of
from intelligence.agent_choice.worlds import decisions_in

_Read = tuple[dict[str, Any], list[AgentFact], Optional[dict[str, Any]]]


def _known(one: _Read) -> bool:
    """Whether the record says which options were open."""
    envelope, group, read = one
    unlisted = set(envelope["opportunity"]["blocked"].get("*", ()))
    return read is not None and not any(f.object_ref for f in group if f.event_id in unlisted)


def _find(made: list[_Read], ref: str, run: Optional[str]) -> list[_Read]:
    return [one for one in made if one[0]["decision_id"] == ref and run in (None, one[0]["scope"]["run_id"])]


def _several(found: list[_Read]) -> dict[str, Any]:
    return {"state": "ambiguous", "runs": sorted({one[0]["scope"]["run_id"] or "" for one in found})}


def _dropped(read: Optional[dict[str, Any]], kind: str) -> list[str]:
    return [ghost["option"] for ghost in read["dropped"] if ghost["kind"] == kind] if read else []


def _fork(one: _Read) -> dict[str, Any]:
    envelope, _, read = one
    known = _known(one)
    return {
        "decision_ref": envelope["decision_id"], "at": envelope["opened_at"], "known": known, "used": read["used"] if read else [],
        "others": _dropped(read, "passed_over") if known else [], "tried": _dropped(read, "tried"), "refused": _dropped(read, "blocked") if known else [],
        "list_complete": envelope["opportunity"]["completeness"] == "complete"}


def rewind(facts: list[AgentFact], start: Optional[str], end: Optional[str], agent: str, decision_ref: str, *, run: Optional[str] = None,
           earlier: frozenset = frozenset()) -> Optional[dict[str, Any]]:
    """The forks of the task that this decision belongs to, newest first, or None when the decision was not read."""
    facts = sorted((f for f in facts if f.agent_ref == agent), key=fact_order)
    made = list(decisions_in(facts, start, end, agent, earlier))
    found = _find(made, decision_ref, run)
    if len(found) != 1:
        return _several(found) if found else None
    ids = {f.event_id for f in found[0][1]}
    ends = []
    tasks = [task for task in tasks_of(facts) if task.ref and any(f.event_id in ids for f in task.facts)]
    for task in tasks:
        ends += [(moment(f.occurred_at), outcome_of(f) or "failed", f, task) for f in task.facts
                 if f.event_type == "agent_task_failed" or outcome_of(f) in TAKEN_BACK]
    if not ends:
        return {"state": "not_taken_back"} if tasks else {"state": "unknown", "reason": "task_not_recorded"}
    when, outcome, last, task = max(ends, key=lambda one: (one[0], one[2].event_id))
    inside = {f.event_id for f in task.facts}
    # What was reported about the task as a whole, such as its end, is no decision.
    forks = sorted((one for one in made if (one[2] or any(f.decision_ref for f in one[1])) and moment(one[0]["opened_at"]) <= when and any(f.event_id in inside for f in one[1])),
                   key=lambda one: (moment(one[0]["opened_at"]), one[0]["decision_id"]), reverse=True)
    answer = [_fork(one) for one in forks]
    return {
        "state": "observed", "agent": agent, "run": task.run, "task": task.ref, "ended": {"outcome": outcome, "at": last.occurred_at},
        "forks": answer, "earliest": next((fork["decision_ref"] for fork in reversed(answer) if fork["others"]), None),
        # Older decisions of the same work may not have been read.
        "complete": not any((agent, name, ref) in earlier for f in task.facts for name in {task.run, f.run_id} for ref in (f.decision_ref, task.ref) if ref)}


def _shape(one: _Read) -> dict[str, Any]:
    read = one[2]
    return {"options": sorted(read["options"]), "refused": sorted(_dropped(read, "blocked")), "tried": sorted(_dropped(read, "tried")),
            "used": read["used"], "worked": read["worked"]}


def echoes(facts: list[AgentFact], start: Optional[str], end: Optional[str], agent: str, decision_ref: str, *, run: Optional[str] = None,
           limit: int = 20, earlier: frozenset = frozenset(), as_of: Optional[str] = None) -> Optional[dict[str, Any]]:
    """Other decisions of the workspace with the shape of this one, and whether their work held."""
    made = list(decisions_in(facts, start, end, None, earlier))
    found = _find([one for one in made if one[0]["decision_actor"].get("value") == agent], decision_ref, run)
    if len(found) != 1:
        return _several(found) if found else None
    if not _known(found[0]):
        return {"state": "unknown", "reason": "options_not_recorded"}
    shape = _shape(found[0])
    same = [one for one in made if one is not found[0] and _known(one) and _shape(one) == shape]
    states = {(work.agent, work.run, work.task): "failed" if work.end == "failed" and work.state == "not_accepted" else work.state for work in works(facts, start, end, earlier=earlier, as_of=as_of)}
    rows = []
    for envelope, _, read in same:
        ends = {states.get((by or None, name or None, task)) for by, name, task in read["tasks"]}
        work = next((state for state in ("taken_back", "failed") if state in ends), "held" if ends == {"held"} else "no_verdict")
        rows.append({"decision_ref": envelope["decision_id"], "agent": read["agent"], "run": read["run"], "at": read["at"], "work": work})
    rows.sort(key=lambda row: (moment(row["at"]), row["agent"] or "", row["run"] or "", row["decision_ref"]), reverse=True)
    count = Counter(row["work"] for row in rows)
    return {"state": "observed", "shape": shape, "found": rows[:limit], "total": len(rows),
            "counts": {name: count[name] for name in ("held", "taken_back", "failed", "no_verdict")}}
