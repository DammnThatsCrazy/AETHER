"""Agent Weather: what many tasks shared, and how the tasks that met a new version of it ended.

A dependency is a provider (tool), a model or a rule that a recorded step names. A change is the
first recorded use of a version. A task that used it was *exposed* to it: this says nothing about why
the task ended as it did. Tasks at the same time that did not use it stand beside it, and those for
which that is not known are counted. Nothing here predicts, names a person or is stored.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Iterable, Optional

from intelligence.agent_behavior.facts import AgentFact, fact_order
from intelligence.agent_choice.ghosts import CODE
from shared.temporal.instant import MIN_INSTANT, coerce_utc_lenient

#: (kind, name, version). A model's ID is all that is recorded, so it has no version of its own.
Dependency = tuple[str, str, Optional[str]]
KINDS = ("provider", "model", "rule")
ENDS = ("finished", "recovered", "failed", "stalled", "open")
MAX_TASKS = 100
MAX_CHANGES = 100
MAX_NOW = 200
MAX_AGENTS = 50
_VERSION = ("providerVersion", "provider_version", "toolVersion", "tool_version", "serverVersion", "server_version")
_PROBLEMS = frozenset({"failed", "aborted", "cancelled", "canceled", "timed_out", "timeout", "error", "denied"})
_BLOCKS = frozenset({"deny", "denied", "block", "blocked"})
_QUIET = timedelta(days=1)


def _at(moment: Optional[str]) -> Any:
    return coerce_utc_lenient(moment) or MIN_INSTANT


def _code(value: Any) -> Optional[str]:
    """A version or a rule's name. Longer text is the agent's own and is not repeated."""
    text = str(value) if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ""
    return text if CODE.fullmatch(text) else None


def _named(fact: AgentFact) -> list[Dependency]:
    found: list[Dependency] = []
    if fact.tool_name and fact.event_type != "agent_tool_switched":     # a switch names it before it is used
        found.append(("provider", fact.tool_name, _code(fact.attr(*_VERSION))))
    if fact.model_id:
        found.append(("model", fact.model_id, None))
    rule = _code(fact.policy_id)
    if rule:
        found.append(("rule", rule, _code(fact.policy_version)))
    return found


@dataclass
class _Task:
    agent: str
    run: Optional[str]
    ref: Optional[str]
    facts: list[AgentFact] = field(default_factory=list)
    met: dict[Dependency, str] = field(default_factory=dict)       # when it first used each

    @property
    def last(self) -> str:
        return self.facts[-1].occurred_at

    def ended(self) -> Optional[AgentFact]:
        return next((f for f in reversed(self.facts) if f.event_type in ("agent_task_completed", "agent_task_failed")), None)

    def uses(self, kind: str, name: str) -> set[Optional[str]]:
        return {version for each, called, version in self.met if (each, called) == (kind, name)}


def _tasks(facts: list[AgentFact]) -> list[_Task]:
    tasks: dict[tuple, _Task] = {}
    for f in facts:
        if not f.agent_ref or not (f.task_ref or f.run_id):
            continue
        task = tasks.setdefault((f.agent_ref, f.run_id, f.task_ref), _Task(f.agent_ref, f.run_id, f.task_ref))
        task.facts.append(f)
        for dependency in _named(f):
            task.met.setdefault(dependency, f.occurred_at)
    return list(tasks.values())


def _troubled(fact: AgentFact, name: str) -> bool:
    if fact.event_type == "agent_tool_switched":
        return fact.previous_tool_name == name
    return name in (fact.tool_name, fact.model_id, fact.policy_id) and (
        fact.status in _PROBLEMS or fact.policy_decision in _BLOCKS or fact.event_type.endswith("_failed"))


def _end(task: _Task, newest: Any, name: Optional[str] = None, since: Optional[str] = None) -> tuple[str, Optional[AgentFact]]:
    """How the task ended. With ``name``: ``recovered`` when it had a problem with that after ``since`` and still finished."""
    end = task.ended()
    if end is None:
        return ("stalled" if newest - _at(task.last) >= _QUIET else "open"), None
    if end.event_type == "agent_task_failed":
        return "failed", end
    after = [f for f in task.facts if since is None or _at(f.occurred_at) >= _at(since)]
    troubled = any(_troubled(f, name) for f in after) if name else any(
        _troubled(f, called) for f in after for _, called, _ in task.met)
    return ("recovered" if troubled else "finished"), end


def _counted(ends: Iterable[str]) -> dict[str, int]:
    count = Counter(ends)
    return {end: count[end] for end in ENDS}


def _users(tasks: list[_Task]) -> dict[Dependency, list[_Task]]:
    users: dict[Dependency, list[_Task]] = defaultdict(list)
    for task in tasks:
        for dependency in task.met:
            users[dependency].append(task)
    return users


def _front(tasks: list[_Task], wanted: Dependency, seen: dict[Dependency, list[str]], first: Any, end: str,
           newest: Any, truncated: bool) -> dict[str, Any]:
    if wanted not in seen or _at(seen[wanted][0]) > _at(end) or _at(seen[wanted][-1]) < first:
        return {"state": "unknown" if truncated else "not_observed"}
    kind, name, version = wanted
    since = seen[wanted][0]
    nexts = [times[0] for (each, called, other), times in seen.items()
             if (each, called) == (kind, name) and other not in (None, version) and _at(times[0]) > _at(since)]
    until = min([*nexts, end], key=_at)
    exposed, beside, unsaid, nothing = [], [], 0, 0
    for task in tasks:
        if wanted in task.met:
            if _at(task.met[wanted]) <= _at(end):
                exposed.append(task)
            continue
        if _at(task.last) < _at(since) or _at(task.facts[0].occurred_at) > _at(until):
            continue                    # not at the same time
        if not task.met:
            nothing += 1
        elif task.uses(kind, name) == {None}:
            unsaid += 1
        elif not nexts or _at(task.facts[0].occurred_at) < _at(until):
            beside.append(task)
    listed = []
    for task in exposed:
        how, last = _end(task, newest, name, task.met[wanted])
        switch = next((f for f in task.facts if f.event_type == "agent_tool_switched" and f.previous_tool_name == name), None)
        listed.append({"task": task.ref, "agent": task.agent, "run": task.run, "started_at": task.facts[0].occurred_at,
                       "met_at": task.met[wanted], "ended_at": last.occurred_at if last else None, "last_at": task.last,
                       "end": how, "switched_to": switch.tool_name if switch else None,
                       "decision_ref": next((f.decision_ref for f in task.facts if f.decision_ref), None)})
    listed.sort(key=lambda task: (_at(task["met_at"]), task["agent"], task["task"] or ""))
    return {
        "state": "observed", "kind": kind, "name": name, "version": version, "previous": _previous(seen, wanted),
        "first_seen": since, "until": until,
        "exposed": {"tasks": len(exposed), "agents": len({task.agent for task in exposed}),
                    "ends": _counted(task["end"] for task in listed), "list": listed[:MAX_TASKS]},
        "not_exposed": {"tasks": len(beside), "ends": _counted(_end(task, newest)[0] for task in beside)},
        "unknown": {"tasks": unsaid + nothing, "version_not_recorded": unsaid, "nothing_recorded": nothing},
    }


def _previous(seen: dict[Dependency, list[str]], one: Dependency) -> Optional[str]:
    """The version in use just before this one first was."""
    before = [(max(at for at in map(_at, times) if at < _at(seen[one][0])), version) for (kind, name, version), times in seen.items()
              if (kind, name) == one[:2] and version not in (None, one[2]) and _at(times[0]) < _at(seen[one][0])]
    return max(before)[1] if before else None


def _now(tasks: list[_Task], users: dict[Dependency, list[_Task]], seen: dict[Dependency, list[str]], end: str) -> list[dict[str, Any]]:
    """Each agent's latest recorded version of everything that it used."""
    latest: dict[tuple[str, str, str], tuple[Any, Optional[str]]] = {}
    for task in tasks:
        for f in task.facts:
            if _at(f.occurred_at) > _at(end):
                continue
            for kind, name, version in _named(f):
                key = (task.agent, kind, name)
                if version is not None or key not in latest or latest[key][1] is None:
                    latest[key] = (_at(f.occurred_at), version)
    rows: dict[Dependency, set[str]] = defaultdict(set)
    for (agent, kind, name), (_, version) in latest.items():
        rows[(kind, name, version)].add(agent)
    newest = {}
    for (kind, name, version), times in seen.items():
        if version is not None and (_at(times[0]), version) > newest.get((kind, name), (MIN_INSTANT, "")):
            newest[(kind, name)] = (_at(times[0]), version)
    answer = [{
        "kind": kind, "name": name, "version": version, "agents": sorted(agents)[:MAX_AGENTS], "agents_total": len(agents),
        "tasks": len(users[(kind, name, version)]), "last_seen": seen[(kind, name, version)][-1],
        "newest": version == newest[(kind, name)][1] if version is not None else None,
    } for (kind, name, version), agents in rows.items()]
    return sorted(answer, key=lambda row: (-row["agents_total"], KINDS.index(row["kind"]), row["name"], row["version"] or ""))


def weather(facts: list[AgentFact], start: Optional[str], end: Optional[str], *, front: Optional[Dependency] = None,
            truncated: bool = False) -> dict[str, Any]:
    """The changes in the window, what depends on what at its end, and one change with the tasks that met it."""
    if end is None:
        return {"changes": [], "changes_total": 0, "now": [], "now_total": 0, "front": {"state": "not_observed"} if front else None}
    facts = sorted(facts, key=fact_order)
    tasks = _tasks(facts)
    seen: dict[Dependency, list[str]] = defaultdict(list)
    for task in tasks:
        for f in task.facts:
            if _at(f.occurred_at) <= _at(end):
                for dependency in _named(f):
                    seen[dependency].append(f.occurred_at)
    for times in seen.values():
        times.sort(key=_at)
    first = _at(start)
    newest = _at(facts[-1].occurred_at) if facts else MIN_INSTANT
    users = _users(tasks)
    versions: dict[tuple[str, str], dict[Dependency, list[str]]] = defaultdict(dict)
    for dependency, times in seen.items():
        versions[dependency[:2]][dependency] = times
    changes = [{"kind": kind, "name": name, "version": version, "first_seen": times[0], "last_seen": times[-1],
                "tasks": len(users[(kind, name, version)]), "agents": len({task.agent for task in users[(kind, name, version)]})}
               for (kind, name, version), times in seen.items()
               if _at(times[0]) >= first and (version is not None or kind == "model")]
    changes.sort(key=lambda change: (_at(change["first_seen"]), change["name"], change["version"] or ""), reverse=True)
    now = _now(tasks, users, seen, end)
    return {
        "changes": [{**change, "previous": _previous(versions[(change["kind"], change["name"])], (change["kind"], change["name"], change["version"]))}
                    for change in changes[:MAX_CHANGES]], "changes_total": len(changes), "now": now[:MAX_NOW], "now_total": len(now),
        "front": _front(tasks, front, seen, first, end, newest, truncated) if front else None,
    }


def session_weather(summaries: Iterable[dict[str, Any]], *, more: bool = False) -> dict[str, Any]:
    """The same question for a person's own imported sessions, by program version and by model."""
    rows: dict[Dependency, dict[str, Any]] = {}
    gaps, sessions = Counter(), 0
    for summary in summaries:
        sessions += 1
        for gap in summary["gaps"]:
            gaps[gap["kind"]] += gap["count"]
        used: list[Dependency] = [("program", summary["agent_product"], summary["agent_version"]),
                                  *(("model", model, None) for model in summary["models"])]
        for dependency in used:
            row = rows.setdefault(dependency, {
                "kind": dependency[0], "name": dependency[1], "version": dependency[2], "sessions": 0, "not_ended": 0, "calls": 0,
                "failed_calls": 0, "first_seen": summary["started_at"], "last_seen": summary["started_at"]})
            row["sessions"] += 1
            row["not_ended"] += not summary["ended"]
            row["calls"] += sum(tool["count"] for tool in summary["tools"])
            row["failed_calls"] += summary["failures"]
            row["first_seen"] = min(row["first_seen"], summary["started_at"], key=_at)
            row["last_seen"] = max(row["last_seen"], summary["started_at"], key=_at)
    ordered = sorted(rows.values(), key=lambda row: (row["kind"] == "program", row["version"] is not None or row["kind"] == "model", _at(row["first_seen"])),
                     reverse=True)
    return {"sessions": sessions, "more": more, "dependencies": ordered,
            "gaps": [{"kind": kind, "count": count} for kind, count in sorted(gaps.items())]}
