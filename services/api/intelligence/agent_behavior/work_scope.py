"""When two agent facts belong to the same piece of work.

Decision, action, task and authorization references are local to whoever
reported them: another run, deployment or person can reuse the same id. A
reference therefore joins two facts only inside one agent, deployment and run,
or across an explicit link: a child run that names its parent run, or a
delegated, handed-off or returned task. Time orders linked facts; it never
links them.
"""
from __future__ import annotations

from typing import Any, Iterable, Optional

from intelligence.agent_behavior.facts import AgentFact

Scope = tuple[Optional[str], Optional[str], Optional[str]]  # agent, deployment, run

_TASK_TARGET = {
    "agent_delegated_task": lambda f: f.delegated_to_ref,
    "agent_handoff": lambda f: f.delegated_to_ref,
    "agent_task_returned": lambda f: f.delegated_to_ref or f.parent_agent_ref,
    "agent_subagent_spawned": lambda f: f.child_agent_ref,
}


def scope_of(f: AgentFact) -> Scope:
    return (f.agent_ref, f.deployment_id, f.run_id)


def scope_dict(facts: Iterable[AgentFact]) -> dict[str, Any]:
    """The scope a group opened in: its first fact's, blanks filled by later ones."""
    out: dict[str, Any] = {"agent_ref": None, "deployment_id": None, "run_id": None}
    for f in facts:
        if out["agent_ref"] in (None, f.agent_ref):
            for key, value in zip(out, scope_of(f)):
                out[key] = out[key] or value
    return out


def economic_key(f: AgentFact) -> Optional[tuple[str, str]]:
    """Explicit source correlation for one economic action across its phases,
    inside one deployment. Use :func:`action_keys` to compare facts.

    A reported action id correlates phases on its own. An object reference names a
    target (a product can be bought twice), so it correlates only together with
    the same decision or task. Nothing is inferred from amount or timing, so
    uncorrelated events stay distinct.
    """
    if f.action_ref:
        return (f.agent_ref or "", f"action:{f.action_ref}")
    scope = f.decision_ref or (f"task:{f.task_ref}" if f.task_ref else None)
    if f.object_type and f.object_id and scope:
        return (f.agent_ref or "", f"object:{f.object_type}:{f.object_id}|{scope}")
    return None


def action_keys(facts: Iterable[AgentFact]) -> dict[str, Optional[tuple]]:
    """Event id -> the one economic action the fact reports, or None when nothing correlates it.

    The last part of a key is where the action happened. It is None when several places used the
    reference and the fact does not say which it means; such a fact stays apart from them all.
    """
    facts = list(facts)
    groups: dict[tuple, list[AgentFact]] = {}
    for f in facts:
        if key := economic_key(f):
            groups.setdefault(key, []).append(f)
    out: dict[str, Optional[tuple]] = {f.event_id: None for f in facts}
    for key, group in groups.items():
        places = _places(group)
        out.update({f.event_id: (*key, places[f.event_id]) for f in group})
    return out


def _places(group: list[AgentFact]) -> dict[str, Optional[tuple]]:
    """Which of the actions that share one reference each fact reports.

    Two deployments can use the same reference for different actions, and so can two runs of one
    deployment. Two different objects are two actions. Two runs are two actions too, unless both name
    the same object or one run started the other.
    """
    named = {f.deployment_id for f in group if f.deployment_id}
    only = next(iter(named)) if len(named) == 1 else None
    parts: dict[Optional[str], list[AgentFact]] = {}
    for f in group:
        parts.setdefault(f.deployment_id or only, []).append(f)
    out: dict[str, Optional[tuple]] = {}
    for deployment, part in parts.items():
        if deployment is None and named:
            out.update({f.event_id: None for f in part})
            continue
        run_of = _first_runs(part)
        object_of = {f.event_id: f"{f.object_type}:{f.object_id}" for f in part if f.object_type and f.object_id}
        objects: dict[Optional[str], set[str]] = {}
        for f in part:
            objects.setdefault(run_of.get(f.run_id), set()).update({object_of.get(f.event_id)} - {None})
        actions: dict[str, Optional[tuple]] = {}
        for f in part:
            if f.event_id in object_of:
                actions[f.event_id] = ("object", object_of[f.event_id])
            elif f.run_id and len(objects[run_of[f.run_id]]) < 2:
                [found] = objects[run_of[f.run_id]] or [None]
                actions[f.event_id] = ("object", found) if found else ("run", run_of[f.run_id])
        known = set(actions.values())
        for f in part:
            if f.event_id in actions:
                place = actions[f.event_id]
            elif not f.run_id and len(known) < 2:
                place = next(iter(known), ("run", None))
            else:
                place = None
            out[f.event_id] = (deployment, *place) if place else None
    return out


def _first_runs(facts: list[AgentFact]) -> dict[Optional[str], str]:
    """Each run -> the first run of the chain it was started in, as far as these facts tell."""
    parent = {f.run_id: f.parent_run_id for f in facts if f.run_id and f.parent_run_id}
    out = {}
    for run in {f.run_id for f in facts if f.run_id}:
        top, seen = run, {run}
        while (above := parent.get(top)) and above not in seen:
            seen.add(above)
            top = above
        out[run] = top
    return out


def _agrees(a: Optional[str], b: Optional[str]) -> bool:
    return a is None or b is None or a == b


class WorkLinks:
    """The explicit cross-run links present in one set of facts."""

    def __init__(self, facts: Iterable[AgentFact]) -> None:
        self._tasks: list[tuple[Scope, str, str]] = []
        self._pairs: set[frozenset[str]] = set()
        for f in facts:
            target = _TASK_TARGET[f.event_type](f) if f.event_type in _TASK_TARGET else None
            if not target or not f.agent_ref:
                continue
            self._pairs.add(frozenset((f.agent_ref, target)))
            if f.task_ref:
                self._tasks.append((scope_of(f), target, f.task_ref))

    def linked(self, a: AgentFact, b: AgentFact) -> bool:
        """An explicit link between two facts of different agents or runs."""
        return self._directed(a, b) or self._directed(b, a)

    def _directed(self, a: AgentFact, b: AgentFact) -> bool:
        """``b`` was reached from ``a``'s run, or does the task ``a`` handed over."""
        if b.parent_run_id and b.parent_run_id == a.run_id and _agrees(b.parent_agent_ref, a.agent_ref):
            return True
        return any(
            b.agent_ref == target and b.task_ref == task and _agrees(a.task_ref, task)
            and a.agent_ref == source[0] and _agrees(a.deployment_id, source[1]) and _agrees(a.run_id, source[2])
            for source, target, task in self._tasks
        )

    def same_work(self, a: AgentFact, b: AgentFact) -> bool:
        """Whether a reference both facts carry names the same thing."""
        if _agrees(a.deployment_id, b.deployment_id) and _agrees(a.run_id, b.run_id):
            if _agrees(a.agent_ref, b.agent_ref) or (a.run_id and a.run_id == b.run_id):
                return True
            # No run on either side to tell them apart: a recorded spawn or
            # delegation between the two agents is the only remaining link, and
            # it does not join work the two sides name as different tasks.
            if not (a.run_id and b.run_id) and _agrees(a.task_ref, b.task_ref) and frozenset((a.agent_ref, b.agent_ref)) in self._pairs:
                return True
        return self.linked(a, b)

    def split(self, facts: Iterable[AgentFact]) -> list[list[AgentFact]]:
        """Facts that share a reference, separated into distinct pieces of work.

        A fact that could belong to several (it omits its run, and two runs use
        the reference) joins none of them and stays on its own.
        """
        facts = list(facts)
        groups: list[list[AgentFact]] = []
        # Fully scoped facts first, so an unscoped one is placed against them all.
        for f in sorted(facts, key=lambda f: sum(part is None for part in scope_of(f))):
            matches = [g for g in groups if any(self.same_work(f, other) for other in g)]
            if len(matches) == 1:
                matches[0].append(f)
            elif matches and all(any(self.linked(f, other) for other in g) for g in matches):
                merged = [x for g in matches for x in g] + [f]
                groups = [g for g in groups if g not in matches] + [merged]
            else:
                groups.append([f])
        order = {id(f): i for i, f in enumerate(facts)}
        for g in groups:
            g.sort(key=lambda f: order[id(f)])
        return sorted(groups, key=lambda g: order[id(g[0])])
