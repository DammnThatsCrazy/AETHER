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


def grants_for(grants: list[dict[str, Any]], group: list[AgentFact]) -> list[dict[str, Any]]:
    """The grants that can explain a run: one given to a bound Agent counts only for the name and deployment bound to it."""
    places, names = {f.deployment_id for f in group}, {f.agent_ref for f in group}
    return [g for g in grants if g.get("bound_deployment") is None
            or places == {g["bound_deployment"]} and names == {g["grantee_entity_id"]}]


def _runs(facts: list[AgentFact]) -> dict[tuple, list[AgentFact]]:
    """The facts by agent, run and deployment: two deployments may use the same run ID. A fact without a deployment
    belongs to the only one its run has."""
    places: dict[tuple, set[str]] = defaultdict(set)
    for f in facts:
        if f.deployment_id:
            places[(f.agent_ref, f.run_id)].add(f.deployment_id)
    runs: dict[tuple, list[AgentFact]] = defaultdict(list)
    for f in facts:
        if f.run_id:
            of_run = places[(f.agent_ref, f.run_id)]
            place = f.deployment_id or (next(iter(of_run)) if len(of_run) == 1 else None)
            runs[(f.agent_ref, f.run_id, place)].append(f)
    return runs


def _instruction(name: str, runs: list[tuple[tuple, list[AgentFact]]], states: list[tuple[Any, str]],
                 grants: list[dict[str, Any]]) -> dict[str, Any]:
    listed = []
    for (agent, run, place), group in runs:
        first = group[0]
        began = moment(first.occurred_at)
        before = [state for at, state in states if at <= began]
        end = next((f for f in reversed(group) if f.event_type in _ENDS), None)
        listed.append({
            "agent": agent, "run": run, "place": place, "at": first.occurred_at, "task": first.task_ref,
            "version": next((v for f in group if (v := code_of(f.attr(*_VERSION)))), None),
            "trigger": next(((place, str(t)) for f in group if (t := f.attr(*_TRIGGER))), None),
            "grant": decision_assignment(group, group, grants_for(grants, group))["grant"]["state"],
            "end": _ENDS[end.event_type] if end else None, "after_stop": bool(before) and before[-1] != "active",
        })
    listed.sort(key=lambda run: (moment(run["at"]), run["run"]), reverse=True)
    return {
        "name": name, "state": states[-1][1] if states else "not_recorded",
        "versions": sorted({run["version"] for run in listed if run["version"]}),
        "triggers": len({run["trigger"] or (run["agent"], run["run"], run["place"]) for run in listed}), "runs": len(listed),
        "grants": dict(sorted(Counter(run["grant"] for run in listed).items())),
        "after_stop": sum(run["after_stop"] for run in listed),
        "first": listed[-1]["at"] if listed else None, "last": listed[0]["at"] if listed else None,
        "list": [{key: value for key, value in run.items() if key not in ("trigger", "place")} for run in listed[:MAX_RUNS]],
    }


def _older(key: tuple, group: list[AgentFact], begun: frozenset) -> bool:
    """Whether the run has facts from before those that were read, so that its first one here did not open it."""
    return any((*key[:2], f.task_ref) in begun for f in group)


def _repeat(runs: dict[tuple, list[AgentFact]], begun: frozenset, first: Any, last: Any, now: Any) -> dict[str, Any]:
    """How many people who asked for a kind of work asked for it again. Retries, helpers and schedules are not requests."""
    asked: dict[tuple, dict[str, Any]] = defaultdict(dict)
    for key, group in runs.items():
        start = group[0]
        person = next((f.principal_id for f in group if f.principal_id), None)
        kind = next((v for f in group if (v := code_of(f.attr(*_KIND)))), None)
        if not (person and kind and start.task_ref) or any(
                f.parent_agent_ref or f.parent_run_id or _scheduled(f) for f in group):
            continue
        # A documented instruction is one request, however often it runs.
        request = next((v for f in group if (v := f.attr(*_REF))), None) or start.task_ref
        # When older work was asked for is not known here, only that it was before the period.
        at = first - timedelta(days=1) if _older(key, group, begun) else moment(start.occurred_at)
        asked[(person, kind)][request] = min(at, asked[(person, kind)].get(request, at))
    done, again, open_ = 0, 0, 0
    for requests in asked.values():
        began = min((at for at in requests.values() if first <= at <= last), default=None)
        if began is None:
            continue
        # The period picks the first request; its thirty days may end after the period does.
        repeated = sum(began <= at <= began + REPEAT for at in requests.values()) > 1
        if now < began + REPEAT:        # also for one who repeated: only people watched equally long compare
            open_ += 1
            continue
        done += 1
        again += repeated
    return rate(again, done, excluded=+Counter(follow_up_not_over=open_), nothing="nobody_qualifies", days=REPEAT.days)


def standing(facts: Iterable[AgentFact], start: Optional[str], end: Optional[str], *, grants: Iterable[dict[str, Any]] = (),
             as_of: Optional[str] = None, truncated: bool = False, begun: frozenset = frozenset()) -> dict[str, Any]:
    """``begun``: agent, run and task of work with facts from before those given here."""
    facts, grants = sorted((f for f in facts if f.agent_ref), key=fact_order), list(grants)
    first, last = moment(start), moment(end)
    runs = _runs(facts)
    states: dict[str, list[tuple[Any, str]]] = defaultdict(list)
    for f in facts:
        name, state = code_of(f.attr(*_REF)), f.attr(*_STATE)
        if name and isinstance(state, str) and state in STATES:
            states[name].append((moment(f.occurred_at), state))
    linked: dict[str, list[tuple[tuple, list[AgentFact]]]] = defaultdict(list)
    unlinked, older = 0, 0
    for key, group in runs.items():
        if not first <= moment(group[0].occurred_at) <= last:
            continue
        if _older(key, group, begun):
            older += 1
            continue
        names = {name for f in group if (name := code_of(f.attr(*_REF)))}
        unlinked += not names
        for name in names:
            linked[name].append((key, group))
    made = [_instruction(name, found, states[name], grants) for name, found in linked.items()]
    made.sort(key=lambda one: (-one["runs"], one["name"]))
    repeat = _repeat(runs, begun, first, last, moment(as_of or end))
    if truncated:
        repeat.update(rate=None, withheld="source_truncated")
    return {"instructions": made[:MAX_INSTRUCTIONS], "instructions_total": len(made), "unlinked": unlinked,
            "began_earlier": older, "repeat": repeat}
