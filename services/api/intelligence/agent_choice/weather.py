"""Agent Weather: what many tasks shared, and how the tasks that met a new version of it ended.

A dependency is a provider (tool), a model, a rule or an instruction that a recorded step names. Of an
instruction only its name and its version or digest are read, never its text. A change is the
first recorded use of a version. A task that used it was *exposed* to it: this says nothing about why
the task ended as it did. Tasks at the same time that did not use it stand beside it, and those for
which that is not known are counted. Nothing here predicts, names a person or is stored.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import timedelta
from functools import lru_cache
from typing import Any, Iterable, Optional

from intelligence.agent_behavior.facts import AgentFact, fact_order
from intelligence.agent_choice.ghosts import moment

#: (kind, name, version). A model's ID is all that is recorded, so it has no version of its own.
Dependency = tuple[str, str, Optional[str]]
KINDS = ("provider", "model", "rule", "instruction")
ENDS = ("finished", "recovered", "failed", "stalled", "open")
MAX_TASKS = 100
MAX_CHANGES = 100
MAX_NOW = 200
MAX_AGENTS = 50
_VERSION = ("providerVersion", "provider_version", "toolVersion", "tool_version", "serverVersion", "server_version")
_CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:+-]{0,63}")
_PROBLEMS = frozenset({"failed", "aborted", "cancelled", "canceled", "timed_out", "timeout", "error", "denied"})
_BLOCKS = frozenset({"deny", "denied", "block", "blocked"})
_END = ("agent_task_completed", "agent_task_failed")
#: Steps that name a provider without using it. A switch names it before it is used.
_ONLY_NAMED = frozenset({"agent_tool_switched", "agent_candidate_considered", "agent_candidate_rejected", "agent_action_selected",
                         "agent_policy_evaluated", "agent_authorization_requested", "agent_authorization_denied"})
_QUIET = timedelta(days=1)

_at = lru_cache(maxsize=65536)(moment)


def code_of(value: Any) -> Optional[str]:
    """A version or a rule's name. Longer text is the agent's own and is not repeated."""
    text = str(value) if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ""
    return text if _CODE.fullmatch(text) else None


def _named(fact: AgentFact) -> list[Dependency]:
    found: list[Dependency] = []
    if fact.tool_name and fact.event_type not in _ONLY_NAMED:
        found.append(("provider", fact.tool_name, code_of(fact.attr(*_VERSION))))
    if fact.model_id:
        found.append(("model", fact.model_id, None))
    rule = code_of(fact.policy_id)
    if rule:
        found.append(("rule", rule, code_of(fact.policy_version)))
    told = code_of(fact.attr("instructionRef", "instruction_ref"))
    if told:
        version = code_of(fact.attr("instructionVersion", "instruction_version"))
        digest = fact.attr("instructionDigest", "instruction_digest")
        digest = code_of(digest.removeprefix("sha256:") if isinstance(digest, str) else digest)
        # The text can change under the same version, so both name it.
        found.append(("instruction", told, code_of(f"{version}+{digest[:12]}") if version and digest else version or digest))
    return found


@dataclass
class _Task:
    agent: str
    run: Optional[str]
    ref: Optional[str]
    facts: list[AgentFact] = field(default_factory=list)
    met: dict[Dependency, str] = field(default_factory=dict)       # when it first used each

    def close(self) -> "_Task":
        self.end = next((f for f in reversed(self.facts) if f.event_type in _END), None)
        #: The end, or the last step. What people did with the work afterwards is not work on it.
        self.last = (self.end or self.facts[-1]).occurred_at
        return self

    def uses(self, kind: str, name: str) -> set[Optional[str]]:
        return {version for each, called, version in self.met if (each, called) == (kind, name)}


def tasks_of(facts: list[AgentFact], named: Optional[dict[str, list[Dependency]]] = None) -> list[_Task]:
    """The facts of each task. A step that leaves out its run or its task belongs to the only one it can.

    A run that names no task is one when it names something that it used."""
    runs, refs = defaultdict(set), defaultdict(set)
    for f in facts:
        if f.agent_ref and f.run_id and f.task_ref:
            runs[(f.agent_ref, f.task_ref)].add(f.run_id)
            refs[(f.agent_ref, f.run_id)].add(f.task_ref)
    tasks: dict[tuple, _Task] = {}
    for f in facts:
        if not f.agent_ref or not (f.task_ref or f.run_id):
            continue
        run, ref = f.run_id, f.task_ref
        if run is None and len(runs[(f.agent_ref, ref)]) == 1:
            (run,) = runs[(f.agent_ref, ref)]
        elif ref is None and len(refs[(f.agent_ref, run)]) == 1:
            (ref,) = refs[(f.agent_ref, run)]
        elif run is None and runs[(f.agent_ref, ref)] or ref is None and refs[(f.agent_ref, run)]:
            continue                    # it could belong to several
        task = tasks.setdefault((f.agent_ref, run, ref), _Task(f.agent_ref, run, ref))
        task.facts.append(f)
        for dependency in named[f.event_id] if named else ():
            task.met.setdefault(dependency, f.occurred_at)
    return [task.close() for task in tasks.values() if task.ref or task.met]


def _blocked(fact: AgentFact) -> bool:
    return (fact.policy_decision or "").lower() in _BLOCKS or fact.event_type == "agent_authorization_denied"


def _troubled(fact: AgentFact) -> bool:
    return (_blocked(fact) or (fact.status or "").lower() in _PROBLEMS or fact.event_type == "agent_tool_switched"
            or fact.event_type.endswith(("_failed", "_aborted")))


def _problem_with(fact: AgentFact, wanted: Dependency) -> bool:
    """Whether the fact itself ties its problem to this: a rule by its block, a tool before the model beside it."""
    kind, name, version = wanted
    if not _troubled(fact) or fact.event_type == "agent_tool_switched":
        return False
    if _blocked(fact):
        return kind == "rule" and (fact.policy_id, code_of(fact.policy_version)) == (name, version)
    if fact.tool_name:
        return kind == "provider" and fact.tool_name == name and code_of(fact.attr(*_VERSION)) in (None, version)
    return kind == "model" and fact.model_id == name


def _left_for(task: _Task, wanted: Dependency, named: dict[str, list[Dependency]]) -> Optional[AgentFact]:
    """The switch away from this version, while it was the one in use."""
    kind, name, version = wanted
    using: Optional[str] = None
    for f in task.facts:
        if kind == "provider" and f.event_type == "agent_tool_switched" and f.previous_tool_name == name and using == version and wanted in task.met \
                and _at(f.occurred_at) >= _at(task.met[wanted]):
            return f
        for each, called, other in named[f.event_id]:
            if (each, called) == (kind, name):
                using = other
    return None


def _ended(task: _Task, asked: Any) -> str:
    """How the task ended. ``recovered``: it had any problem before its end, and still finished.

    One rule for exposed and not exposed tasks, or the two could not be compared."""
    if task.end is None:
        return "stalled" if asked - _at(task.last) >= _QUIET else "open"
    if task.end.event_type == "agent_task_failed":
        return "failed"
    before = task.facts[:task.facts.index(task.end)]
    return "recovered" if any(map(_troubled, before)) else "finished"


def _counted(ends: Iterable[str]) -> dict[str, int]:
    count = Counter(ends)
    return {end: count[end] for end in ENDS}


def _users(tasks: list[_Task], end: str) -> dict[Dependency, list[_Task]]:
    users: dict[Dependency, list[_Task]] = defaultdict(list)
    for task in tasks:
        for dependency, met in task.met.items():
            if _at(met) <= _at(end):
                users[dependency].append(task)
    return users


@dataclass(frozen=True)
class _Window:
    start: str
    end: str
    truncated: bool
    asked: Any                          # the moment from which a silence is measured
    earlier: frozenset                  # work whose start was not read

    def before(self, first: str) -> str:
        """Whether something first seen at ``first`` was in use before: near a cut nobody can say."""
        if _at(first) < _at(self.start):
            return "yes"
        margin = min(_QUIET, (_at(self.end) - _at(self.start)) / 10)
        return "unknown" if self.truncated and _at(first) < _at(self.start) + margin else "no"

    def unread(self, task: _Task) -> bool:
        return bool(self.earlier) and any(
            (task.agent, run, ref) in self.earlier for f in task.facts for run in {task.run, f.run_id} for ref in (f.decision_ref, task.ref) if ref)


def _front(tasks: list[_Task], wanted: Dependency, seen: dict[Dependency, list[str]], window: _Window,
           named: dict[str, list[Dependency]]) -> dict[str, Any]:
    if wanted not in seen or _at(seen[wanted][-1]) < _at(window.start):
        return {"state": "unknown" if window.truncated else "not_observed"}
    kind, name, version = wanted
    since = max(seen[wanted][0], window.start, key=_at)
    nexts = [times[0] for (each, called, other), times in seen.items()
             if (each, called) == (kind, name) and other not in (None, version) and _at(times[0]) > _at(seen[wanted][0])]
    nexts = [at for at in nexts if _at(at) > _at(since)]
    until = min([*nexts, window.end], key=_at)
    exposed, compared, beside, unknown = [], [], [], Counter()

    def in_time(at: str) -> bool:
        return _at(at) < _at(until) if nexts else _at(at) <= _at(until)

    for task in tasks:
        met = task.met.get(wanted)
        if met is not None:
            if _at(met) <= _at(window.end):
                exposed.append(task)
                if in_time(met) and max(_at(task.last), _at(met)) >= _at(since):
                    compared.append(task)
        elif _at(task.last) < _at(since) or not in_time(task.facts[0].occurred_at):
            continue                    # not at the same time
        elif window.unread(task):
            unknown["start_not_read"] += 1
        elif not task.met or kind == "instruction" and all(each != kind for each, _, _ in task.met):
            unknown["nothing_recorded"] += 1
        elif None in task.uses(kind, name):
            unknown["version_not_recorded"] += 1
        else:
            beside.append(task)
    listed = []
    for task in exposed:
        met, left = task.met[wanted], _left_for(task, wanted, named)
        listed.append({"task": task.ref, "agent": task.agent, "run": task.run, "started_at": task.facts[0].occurred_at,
                       "met_at": met, "ended_at": task.end.occurred_at if task.end else None, "last_at": max(task.last, met, key=_at),
                       "end": _ended(task, window.asked),
                       "problem_with_it": left is not None or any(_problem_with(f, wanted) for f in task.facts if _at(f.occurred_at) >= _at(met)),
                       "switched_to": left.tool_name if left else None,
                       "decision_ref": next((f.decision_ref for f in task.facts if f.decision_ref), None)})
    listed.sort(key=lambda task: (_at(task["met_at"]), task["agent"], task["task"] or "", task["run"] or ""))
    return {
        "state": "observed", "kind": kind, "name": name, "version": version, "previous": _previous(seen, wanted),
        "first_seen": seen[wanted][0], "before": window.before(seen[wanted][0]), "compared_from": since, "until": until,
        "exposed": {"tasks": len(exposed), "agents": len({task.agent for task in exposed}), "compared": len(compared),
                    "ends": _counted(_ended(task, window.asked) for task in compared), "list": listed[:MAX_TASKS]},
        "not_exposed": {"tasks": len(beside), "ends": _counted(_ended(task, window.asked) for task in beside)},
        "unknown": {"tasks": unknown.total(), **{why: unknown[why] for why in ("version_not_recorded", "nothing_recorded", "start_not_read")}},
    }


def _previous(seen: dict[Dependency, list[str]], one: Dependency) -> Optional[str]:
    """The version in use just before this one first was."""
    before = [(max(at for at in map(_at, times) if at < _at(seen[one][0])), version) for (kind, name, version), times in seen.items()
              if (kind, name) == one[:2] and version not in (None, one[2]) and _at(times[0]) < _at(seen[one][0])]
    return max(before)[1] if before else None


def _now(facts: list[AgentFact], named: dict[str, list[Dependency]], users: dict[Dependency, list[_Task]],
         seen: dict[Dependency, list[str]]) -> list[dict[str, Any]]:
    """Each agent's latest recorded version of everything that it used."""
    latest: dict[tuple[str, str, str], Optional[str]] = {}
    for f in facts:
        for kind, name, version in named[f.event_id]:
            key = (f.agent_ref or "", kind, name)
            if version is not None or latest.get(key) is None:
                latest[key] = version
    rows: dict[Dependency, set[str]] = defaultdict(set)
    for (agent, kind, name), version in latest.items():
        rows[(kind, name, version)].add(agent)
    newest: dict[tuple[str, str], Any] = {}
    for (kind, name, version), times in seen.items():
        if version is not None:
            newest[(kind, name)] = max(newest.get((kind, name), _at(times[0])), _at(times[0]))
    answer = [{
        "kind": kind, "name": name, "version": version, "agents": sorted(agents)[:MAX_AGENTS], "agents_total": len(agents),
        "tasks": len(users[(kind, name, version)]), "last_seen": seen[(kind, name, version)][-1],
        # Which version is newer is not recorded, only which was first used later.
        "later_version": _at(seen[(kind, name, version)][0]) < newest[(kind, name)] if version is not None else None,
    } for (kind, name, version), agents in rows.items()]
    return sorted(answer, key=lambda row: (-row["agents_total"], KINDS.index(row["kind"]), row["name"], row["version"] or ""))


def weather(facts: list[AgentFact], start: Optional[str], end: Optional[str], *, front: Optional[Dependency] = None,
            truncated: bool = False, as_of: Optional[str] = None, earlier: frozenset = frozenset()) -> dict[str, Any]:
    """The changes in the window, what depends on what at its end, and one change with the tasks that met it.

    ``as_of`` is the moment that was asked about: a task that is silent for a day until then has stalled."""
    if end is None or start is None:
        return {"changes": [], "changes_total": 0, "now": [], "now_total": 0, "front": {"state": "not_observed"} if front else None}
    facts = sorted((f for f in facts if f.agent_ref), key=fact_order)
    named = {f.event_id: _named(f) for f in facts}
    tasks = tasks_of(facts, named)
    until_end = [f for f in facts if _at(f.occurred_at) <= _at(end)]
    seen: dict[Dependency, list[str]] = defaultdict(list)
    for f in until_end:
        for dependency in named[f.event_id]:
            seen[dependency].append(f.occurred_at)
    newest = _at(facts[-1].occurred_at) if facts else _at(end)
    window = _Window(start, end, truncated, max(newest, _at(as_of)), earlier)
    users = _users(tasks, end)
    versions: dict[tuple[str, str], dict[Dependency, list[str]]] = defaultdict(dict)
    for dependency, times in seen.items():
        versions[dependency[:2]][dependency] = times
    changes = [{"kind": kind, "name": name, "version": version, "first_seen": times[0], "last_seen": times[-1],
                "tasks": len(users[(kind, name, version)]), "agents": len({task.agent for task in users[(kind, name, version)]})}
               for (kind, name, version), times in seen.items()
               if window.before(times[0]) == "no" and (version is not None or kind == "model")]
    changes.sort(key=lambda change: (_at(change["first_seen"]), change["name"], change["version"] or ""), reverse=True)
    now = _now(until_end, named, users, seen)
    return {
        "changes": [{**change, "previous": _previous(versions[(change["kind"], change["name"])], (change["kind"], change["name"], change["version"]))}
                    for change in changes[:MAX_CHANGES]], "changes_total": len(changes), "now": now[:MAX_NOW], "now_total": len(now),
        "front": _front(tasks, front, seen, window, named) if front else None,
    }


def session_weather(summaries: Iterable[dict[str, Any]], *, more: bool = False) -> dict[str, Any]:
    """The same question for a person's own imported sessions, by program version, by model and by instruction file."""
    rows: dict[Dependency, dict[str, Any]] = {}
    gaps, sessions, silent = Counter(), 0, 0
    for summary in summaries:
        sessions += 1
        told = summary.get("instructions")
        silent += not told         # none in its folder does not say that it had none
        for gap in summary["gaps"]:
            gaps[gap["kind"]] += gap["count"]
        used: list[Dependency] = [("program", summary["agent_product"], summary["agent_version"]),
                                  *(("model", model, None) for model in summary["models"]),
                                  *(("instruction", one["name"], one["digest"]) for one in told or ())]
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
    return {"sessions": sessions, "more": more, "dependencies": ordered, "instructions_not_recorded": silent,
            "gaps": [{"kind": kind, "count": count} for kind, count in sorted(gaps.items())]}
