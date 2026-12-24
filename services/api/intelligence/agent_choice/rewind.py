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
from intelligence.agent_choice.held import TAKEN_BACK, Work, outcome_of, place, works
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


def _dropped(read: Optional[dict[str, Any]]) -> dict[str, list[str]]:
    """What became of the options that were not used. One that the agent called not permitted, or unable, was not open."""
    found: dict[str, list[str]] = {"others": [], "tried": [], "refused": [], "unfit": []}
    for ghost in read["dropped"] if read else ():
        kind = {"passed_over": {"not_permitted": "refused", "missing_capability": "unfit"}.get(ghost["reason"], "others"), "blocked": "refused"}
        found[kind.get(ghost["kind"], "tried")].append(ghost["option"])
    return found


def _fork(one: _Read) -> dict[str, Any]:
    envelope, _, read = one
    known = _known(one)
    return {
        "decision_ref": envelope["decision_id"], "at": envelope["opened_at"], "known": known, "used": read["used"] if read else [],
        **{kind: names if known or kind == "tried" else [] for kind, names in _dropped(read).items()},
        "list_complete": envelope["opportunity"]["completeness"] == "complete"}


def rewind(facts: list[AgentFact], start: Optional[str], end: Optional[str], agent: str, decision_ref: str, *, run: Optional[str] = None,
           earlier: frozenset = frozenset(), begun: frozenset = frozenset()) -> Optional[dict[str, Any]]:
    """The forks of the task that this decision belongs to, newest first, or None when the decision was not read."""
    everybodys = sorted((f for f in facts if f.agent_ref), key=fact_order)
    facts = [f for f in everybodys if f.agent_ref == agent]
    if not facts:
        return None
    # A decision just outside the period is part of the way back too, as long as it was read.
    made = list(decisions_in(facts, facts[0].occurred_at, facts[-1].occurred_at, agent, earlier))
    found = [one for one in _find(made, decision_ref, run) if moment(start) <= moment(one[0]["opened_at"]) <= moment(end)]
    if len(found) != 1:
        return _several(found) if found else None
    ids = {f.event_id for f in found[0][1]}
    ends = []
    placed = place(everybodys)
    tasks = [task for task in placed.tasks if any(f.event_id in ids for f in task.facts)]
    for task in tasks:
        ends += [(moment(f.occurred_at), outcome_of(f) or "failed", f, task) for f in task.facts
                 if f is task.end and f.event_type == "agent_task_failed" or outcome_of(f) in TAKEN_BACK]
    if not ends:
        if any(placed.doubts.get((task.agent, task.run, task.ref), set()) & TAKEN_BACK for task in tasks):
            return {"state": "unknown", "reason": "outcome_not_placed"}
        return {"state": "not_taken_back"} if tasks else {"state": "unknown", "reason": "task_not_recorded"}
    when, outcome, last, task = max(ends, key=lambda one: (one[0], one[2].event_id))
    inside = {f.event_id for f in task.facts}
    # What was reported about the task as a whole, such as its end, is no decision.
    forks = sorted((one for one in made if (one[2] or any(f.decision_ref for f in one[1])) and moment(one[0]["opened_at"]) <= when and any(f.event_id in inside for f in one[1])),
                   key=lambda one: (moment(one[0]["opened_at"]), one[0]["decision_id"]), reverse=True)
    answer = [_fork(one) for one in forks]
    return {
        "state": "observed", "agent": agent, "run": task.run, "task": task.ref, "ended": {"outcome": outcome, "at": last.occurred_at},
        "accepted_later": next((f.occurred_at for f in task.facts if outcome_of(f) == "accepted" and fact_order(f) > fact_order(last)), None),
        "forks": answer, "earliest": next((fork["decision_ref"] for fork in reversed(answer) if fork["others"]), None),
        # Older decisions of the same work may not have been read.
        "complete": not any((agent, name, ref) in earlier or (agent, name, ref) in begun for f in task.facts for name in {task.run, f.run_id} for ref in (f.decision_ref, task.ref) if ref)}


def _shape(one: _Read) -> dict[str, Any]:
    read = one[2]
    dropped = _dropped(read)
    return {"options": sorted(read["options"]), "refused": sorted(dropped["refused"]), "tried": sorted(dropped["tried"]),
            "used": read["used"], "worked": read["worked"]}


_WORK = ("taken_back", "failed", "unclear", "not_over", "no_verdict", "held")


def _became(work: Work) -> str:
    """What is on record about the work now, without waiting for its seven days."""
    if work.state in ("held", "taken_back", "unclear"):
        return work.state
    if work.lost or work.accepted_at is None and work.taken_back:
        return "taken_back"
    return "not_over" if work.accepted_at else "failed" if work.end == "failed" else "no_verdict"


def echoes(facts: list[AgentFact], start: Optional[str], end: Optional[str], agent: str, decision_ref: str, *, run: Optional[str] = None,
           limit: int = 20, earlier: frozenset = frozenset(), begun: frozenset = frozenset(), as_of: Optional[str] = None) -> Optional[dict[str, Any]]:
    """Other decisions of the workspace with the shape of this one, and whether their work held."""
    made = list(decisions_in(facts, start, end, None, earlier))
    found = _find([one for one in made if one[0]["decision_actor"].get("value") == agent], decision_ref, run)
    if len(found) != 1:
        return _several(found) if found else None
    if not _known(found[0]):
        return {"state": "unknown", "reason": "options_not_recorded"}
    shape = _shape(found[0])
    same = [one for one in made if one is not found[0] and _known(one) and _shape(one) == shape]
    ordered = sorted((f for f in facts if f.agent_ref), key=fact_order)
    states = {(work.agent, work.run, work.task): _became(work)
              for work in works(ordered, ordered[0].occurred_at, ordered[-1].occurred_at, earlier=earlier, begun=begun, as_of=as_of)}
    piece = {f.event_id: (task.agent, task.run, task.ref) for task in place(ordered).tasks for f in task.facts}
    rows = []
    for envelope, group, read in same:
        # A piece that was not read from its beginning is unclear, and a decision of no piece has no verdict.
        ends = {states.get(piece[f.event_id], "unclear") for f in group if f.event_id in piece} or {"no_verdict"}
        work = next(state for state in _WORK if state in ends)
        rows.append({"decision_ref": envelope["decision_id"], "agent": read["agent"], "run": read["run"], "at": read["at"], "work": work})
    rows.sort(key=lambda row: (moment(row["at"]), row["agent"] or "", row["run"] or "", row["decision_ref"]), reverse=True)
    count = Counter(row["work"] for row in rows)
    return {"state": "observed", "shape": shape, "found": rows[:limit], "total": len(rows),
            "counts": {name: count[name] for name in ("held", "taken_back", "failed", "not_over", "unclear", "no_verdict")}}
