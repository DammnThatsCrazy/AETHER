"""Standing instructions: one documented request, each time it set work off, and the grant that each run cited.

An instruction is named by ``instructionRef``. What sets it off is a trigger; a second run of the same
trigger is a retry. A run that names no instruction stays unlinked: nothing here guesses one. Aether
reports a pause, a revocation or a missing grant and stops nothing. People are counted, never named.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import timedelta
from typing import Any, Iterable, Optional

from intelligence.agent_behavior.assignment import decision_assignment
from intelligence.agent_behavior.facts import AgentFact, fact_order
from intelligence.agent_choice.ghosts import moment
from intelligence.agent_choice.measures import rate
from intelligence.agent_choice.weather import code_of

STATES = ("active", "paused", "revoked")
REPEAT = timedelta(days=30)
MAX_INSTRUCTIONS = 100
MAX_RUNS = 50
_REF = ("instructionRef", "instruction_ref")
_VERSION = ("instructionVersion", "instruction_version")
_STATE = ("instructionState", "instruction_state")
_TRIGGER = ("triggerId", "trigger_id")
_KIND = ("taskType", "task_type", "objectiveType", "objective_type")
_ENDS = {"agent_task_completed": "finished", "agent_task_failed": "failed"}


def _scheduled(fact: AgentFact) -> bool:
    return fact.attr("triggerType", "trigger_type") in ("schedule", "scheduled", "cron")


def _instruction(name: str, runs: list[tuple[tuple, list[AgentFact]]], states: list[tuple[Any, str]],
                 grants: list[dict[str, Any]]) -> dict[str, Any]:
    listed = []
    for (agent, run), group in runs:
        first = group[0]
        began = moment(first.occurred_at)
        before = [state for at, state in states if at <= began]
        end = next((f for f in reversed(group) if f.event_type in _ENDS), None)
        listed.append({
            "agent": agent, "run": run, "at": first.occurred_at, "task": first.task_ref,
            "version": next((v for f in group if (v := code_of(f.attr(*_VERSION)))), None),
            "trigger": next((str(t) for f in group if (t := f.attr(*_TRIGGER))), None),
            "grant": decision_assignment(group, group, grants)["grant"]["state"],
            "end": _ENDS[end.event_type] if end else None, "after_stop": bool(before) and before[-1] != "active",
        })
    listed.sort(key=lambda run: (moment(run["at"]), run["run"]), reverse=True)
    return {
        "name": name, "state": states[-1][1] if states else "not_recorded",
        "versions": sorted({run["version"] for run in listed if run["version"]}),
        "triggers": len({run["trigger"] or (run["agent"], run["run"]) for run in listed}), "runs": len(listed),
        "grants": dict(sorted(Counter(run["grant"] for run in listed).items())),
        "after_stop": sum(run["after_stop"] for run in listed),
        "first": listed[-1]["at"] if listed else None, "last": listed[0]["at"] if listed else None,
        "list": [{key: value for key, value in run.items() if key != "trigger"} for run in listed[:MAX_RUNS]],
    }


def _repeat(runs: dict[tuple, list[AgentFact]], first: Any, last: Any, now: Any) -> dict[str, Any]:
    """How many people who asked for a kind of work asked for it again. Retries, helpers and schedules are not requests."""
    asked: dict[tuple, dict[str, Any]] = defaultdict(dict)
    for group in runs.values():
        start = group[0]
        person = next((f.principal_id for f in group if f.principal_id), None)
        kind = next((v for f in group if (v := code_of(f.attr(*_KIND)))), None)
        if not (person and kind and start.task_ref) or any(
                f.parent_agent_ref or f.parent_run_id or _scheduled(f) for f in group):
            continue
        # A documented instruction is one request, however often it runs.
        request = next((v for f in group if (v := f.attr(*_REF))), None) or start.task_ref
        at = moment(start.occurred_at)
        asked[(person, kind)][request] = min(at, asked[(person, kind)].get(request, at))
    done, again, open_ = 0, 0, 0
    for requests in asked.values():
        began = min((at for at in requests.values() if first <= at <= last), default=None)
        if began is None:
            continue
        # The period picks the first request; its thirty days may end after the period does.
        repeated = sum(began <= at <= min(began + REPEAT, now) for at in requests.values()) > 1
        if not repeated and now < began + REPEAT:
            open_ += 1
            continue
        done += 1
        again += repeated
    return rate(again, done, excluded=+Counter(follow_up_not_over=open_), nothing="nobody_qualifies", days=REPEAT.days)


def standing(facts: Iterable[AgentFact], start: Optional[str], end: Optional[str], *, grants: Iterable[dict[str, Any]] = (),
             as_of: Optional[str] = None, truncated: bool = False) -> dict[str, Any]:
    facts, grants = sorted((f for f in facts if f.agent_ref), key=fact_order), list(grants)
    first, last = moment(start), moment(end)
    runs: dict[tuple, list[AgentFact]] = defaultdict(list)
    states: dict[str, list[tuple[Any, str]]] = defaultdict(list)
    for f in facts:
        if f.run_id:
            runs[(f.agent_ref, f.run_id)].append(f)
        name, state = code_of(f.attr(*_REF)), f.attr(*_STATE)
        if name and isinstance(state, str) and state in STATES:
            states[name].append((moment(f.occurred_at), state))
    linked: dict[str, list[tuple[tuple, list[AgentFact]]]] = defaultdict(list)
    unlinked = 0
    for key, group in runs.items():
        if not first <= moment(group[0].occurred_at) <= last:
            continue
        names = {name for f in group if (name := code_of(f.attr(*_REF)))}
        unlinked += not names
        for name in names:
            linked[name].append((key, group))
    made = [_instruction(name, found, states[name], grants) for name, found in linked.items()]
    made.sort(key=lambda one: (-one["runs"], one["name"]))
    repeat = _repeat(runs, first, last, moment(as_of or end))
    if truncated:
        repeat.update(rate=None, withheld="source_truncated")
    return {"instructions": made[:MAX_INSTRUCTIONS], "instructions_total": len(made), "unlinked": unlinked, "repeat": repeat}
