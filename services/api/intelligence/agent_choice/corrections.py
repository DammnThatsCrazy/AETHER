"""Which work relied on a version of a source that was corrected later.

A task *used* a version only when a step says so (``reliedOn``). Reading it is *retrieved*, and having
it at hand is *available*. A correction is a step that names the version it replaces
(``supersedesVersion``). Later use of the old version is shown as it was recorded, never as caused by
anything. Nothing is said about learning. Only references are read, never the content of a source.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any, Iterable, Optional

from intelligence.agent_behavior.facts import AgentFact, fact_order
from intelligence.agent_choice.ghosts import moment
from intelligence.agent_choice.measures import rate
from intelligence.agent_choice.weather import code_of

LEVELS = ("used", "retrieved", "available")
MAX_SOURCES = 100
MAX_TASKS = 50
#: A reference. One with a query, spaces or an at sign could hold text or a secret, and is only counted.
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/+-]{0,127}")


def _level(fact: AgentFact) -> str:
    if fact.attr("reliedOn", "relied_on") is True:
        return "used"
    return "available" if fact.event_type == "agent_context_received" else "retrieved"


def _tasks(facts: list[AgentFact]) -> dict[int, tuple]:
    """The piece of work each step belongs to. A task ID is local to its run and deployment: a step of another
    run joins only as that run's helper, and one that names no run joins only where a single one fits."""
    known: dict[tuple, dict[Optional[str], set[Optional[str]]]] = defaultdict(lambda: defaultdict(set))
    parents: dict[tuple, str] = {}
    for f in facts:
        task = (f.agent_ref, f.task_ref or f.run_id)
        known[task][f.run_id].add(f.deployment_id)
        if f.run_id and f.parent_run_id and f.parent_agent_ref in (None, f.agent_ref):
            parents[(task, f.run_id)] = f.parent_run_id
    placed = {}
    for f in facts:
        task = (f.agent_ref, f.task_ref or f.run_id)
        runs, run, deployment = known[task], f.run_id, f.deployment_id
        if run is None and len(named := [each for each in runs if each]) == 1:
            run = named[0]
        passed = {run}
        while (parent := parents.get((task, run))) and parent in runs and parent not in passed:
            passed.add(run := parent)
        if deployment is None and len(places := runs[run] - {None}) == 1:
            deployment, = places
        placed[id(f)] = (*task, run, deployment)
    return placed


def _source(name: str, facts: list[AgentFact], first: Any, last: Any, truncated: bool) -> dict[str, Any]:
    best: dict[Optional[str], dict[tuple, tuple[str, AgentFact]]] = defaultdict(dict)
    steps: dict[tuple, list[tuple[Any, str, Optional[str]]]] = defaultdict(list)
    corrected: dict[str, tuple[Any, Optional[str], str]] = {}
    latest: dict[str, Optional[str]] = {}
    work = _tasks(facts)
    for f in facts:
        version = code_of(f.attr("sourceVersion", "source_version", "memoryVersion", "memory_version"))
        old = code_of(f.attr("supersedesVersion", "supersedes_version"))
        if old and old != version:
            corrected.setdefault(old, (moment(f.occurred_at), version, f.occurred_at))
        if f.event_type == "agent_memory_invalidated":
            if version:
                corrected.setdefault(version, (moment(f.occurred_at), None, f.occurred_at))
            continue
        level, key = _level(f), work[id(f)]
        steps[key].append((moment(f.occurred_at), level, version))
        if level != "available":
            latest[f.agent_ref or ""] = version
        if not first <= moment(f.occurred_at) <= last:
            continue
        held = best[version].get(key)
        if held is None or LEVELS.index(level) < LEVELS.index(held[0]):
            best[version][key] = (level, f)
    versions, affected, again, left = [], 0, 0, Counter()
    for version, tasks in best.items():
        fix = corrected.get(version or "")
        count = Counter(level for level, _ in tasks.values())
        after = {key for key, taken in steps.items() if fix
                 and any(at > fix[0] and level == "used" and each == version for at, level, each in taken)}
        ordered = sorted(tasks.values(), key=lambda item: (LEVELS.index(item[0]), fact_order(item[1])))
        versions.append({
            "version": version, **{level: count[level] for level in LEVELS}, "first_seen": min(f.occurred_at for _, f in ordered),
            "superseded_by": fix[1] if fix else None, "superseded_at": fix[2] if fix else None, "used_after": len(after),
            "list": [{"agent": f.agent_ref, "task": f.task_ref, "run": f.run_id, "at": f.occurred_at, "level": level,
                      "decision_ref": f.decision_ref} for level, f in ordered[:MAX_TASKS]]})
        for key in tasks if fix else ():
            before = {level for at, level, each in steps[key] if each == version and at <= fix[0]}
            later = [(level, each) for at, level, each in steps[key] if at > fix[0]]
            if "used" not in before:
                left["retrieved_only"] += "retrieved" in before
            elif not later:
                left["no_follow_up"] += 1
            else:
                affected += 1
                again += any(level == "used" and each == fix[1] and each is not None for level, each in later)
    versions.sort(key=lambda each: moment(each["first_seen"]), reverse=True)
    old = sorted(agent for agent, version in latest.items() if version in corrected)
    return {"source": name, "versions": versions, "agents_on_old": old[:MAX_TASKS], "agents_on_old_total": len(old), "agents": len(latest),
            "reach": rate(again, affected, excluded=+left, withheld="source_truncated" if truncated else None, nothing="no_task_qualifies")}


def corrections(facts: Iterable[AgentFact], start: Optional[str], end: Optional[str], *, truncated: bool = False) -> dict[str, Any]:
    """Every source with a recorded read in the period, the corrected ones first."""
    first, last = moment(start), moment(end)
    by_name: dict[str, list[AgentFact]] = defaultdict(list)
    for f in sorted((f for f in facts if f.agent_ref), key=fact_order):
        name = f.information_source_ref or f.memory_ref
        if name and moment(f.occurred_at) <= last:
            by_name[name].append(f)
    named = {name: group for name, group in by_name.items() if _NAME.fullmatch(name)}
    made = [one for name, group in named.items() if (one := _source(name, group, first, last, truncated))["versions"]]
    made.sort(key=lambda one: (not any(each["superseded_at"] for each in one["versions"]), one["source"]))
    return {"sources": made[:MAX_SOURCES], "sources_total": len(made), "not_named": len(by_name) - len(named)}
