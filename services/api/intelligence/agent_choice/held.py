"""Pieces of agent work, and what people did with each afterwards.

A piece of work is one task in one run. It *held* when it was accepted and nothing took it back
within seven days after its first acceptance. All of it is what the agents or their tools reported.
Nothing here names a person or how long somebody took, and nothing is stored.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, NamedTuple, Optional

from intelligence.agent_behavior.facts import AgentFact, fact_order
from intelligence.agent_choice.weather import code_of, tasks_of
from shared.temporal.instant import coerce_utc_lenient

FOLLOW_UP = timedelta(days=7)
TAKEN_BACK = frozenset({"rejected", "reopened", "reversed", "refunded", "charged_back"})
_KIND = ("taskType", "task_type", "objectiveType", "objective_type")
_ENDS = {"agent_task_completed": "finished", "agent_task_failed": "failed"}


@dataclass
class Work:
    agent: str
    run: Optional[str]
    task: Optional[str]
    kind: Optional[str]                     # None: not recorded
    end: Optional[str]
    began: Any
    accepted_at: Any = None                 # the first acceptance
    taken_back: list[tuple[str, Any]] = field(default_factory=list)
    reviews: int = 0
    corrections: int = 0
    asked_again: int = 0
    #: Verdicts that could belong to this work or to other work.
    doubts: set[str] = field(default_factory=set)
    #: What happened later than this is not known.
    known_until: Any = None

    @property
    def lost(self) -> list[tuple[str, Any]]:
        """What took the work back within the seven days after it was accepted."""
        return [(how, at) for how, at in self.taken_back if self.accepted_at and self.accepted_at <= at <= self.accepted_at + FOLLOW_UP]

    @property
    def state(self) -> str:
        """``held``, ``taken_back``, or why neither can be said."""
        if self.doubts if self.accepted_at else "accepted" in self.doubts:
            return "unclear"
        if self.accepted_at is None:
            return "not_accepted"
        if self.known_until < self.accepted_at + FOLLOW_UP:
            return "not_over"
        return "taken_back" if self.lost else "held"


def outcome_of(fact: AgentFact) -> Optional[str]:
    return fact.outcome.lower() if fact.event_type == "agent_outcome_recorded" and fact.outcome else None


class Placed(NamedTuple):
    tasks: list[Any]                        # what was worked on, with the facts of each
    doubts: dict[tuple, set[str]]           # by agent, run and task: verdicts that could belong to it or to others


def place(facts: list[AgentFact]) -> Placed:
    """The pieces of work, and for each the verdicts on record that nothing ties to one piece alone.

    A verdict alone is not work: one under a run or an agent that did none of it is about somebody else's."""
    found = [task for task in tasks_of(facts) if task.ref]
    by_task, by_run, by_decision = defaultdict(set), defaultdict(set), defaultdict(set)
    alone = []
    for task in found:
        key = (task.agent, task.run, task.ref)
        if all(outcome_of(f) for f in task.facts):
            alone.append((key, task))
            continue
        by_task[task.ref].add(key)
        by_run[(task.agent, task.run)].add(key)
        for f in task.facts:
            by_decision[(task.agent, f.decision_ref)].add(key)
    doubts: dict[tuple, set[str]] = defaultdict(set)
    strays = {key for key, task in alone if by_task[task.ref]}
    placed = {f.event_id for task in found for f in task.facts}
    for f in [*(f for key, task in alone if key in strays for f in task.facts), *(f for f in facts if f.agent_ref and f.event_id not in placed)]:
        outcome = outcome_of(f)
        if outcome != "accepted" and outcome not in TAKEN_BACK:
            continue
        could = {key for key in by_task[f.task_ref] if f.run_id or key[0] == f.agent_ref} if f.task_ref else by_run[(f.agent_ref, f.run_id)] if f.run_id else set()
        named = by_decision[(f.agent_ref, f.decision_ref)] if f.decision_ref else set()
        for key in (could & named or could) if could else named:
            doubts[key].add(outcome)
    return Placed([task for task in found if (task.agent, task.run, task.ref) not in strays], doubts)


def works(facts: list[AgentFact], start: Optional[str], end: Optional[str], *, earlier: frozenset = frozenset(),
          begun: frozenset = frozenset(), as_of: Optional[str] = None) -> list[Work]:
    """Every piece of work that was first accepted in the period, or without that ended or was taken back in it, and whose beginning was read.

    ``as_of`` is the moment until which the record was read: seven quiet days until then are over."""
    first, last = coerce_utc_lenient(start), coerce_utc_lenient(end)
    if first is None or last is None:
        return []
    facts = sorted((f for f in facts if f.agent_ref), key=fact_order)
    at = {f.event_id: coerce_utc_lenient(f.occurred_at) for f in facts}
    asked = coerce_utc_lenient(as_of)
    if asked is not None:               # the record as it stood then
        facts = [f for f in facts if (at[f.event_id] or asked) <= asked]
    known_until = asked or max((moment for moment in at.values() if moment), default=last)
    tasks, doubts = place(facts)
    made: list[Work] = []
    for task in tasks:
        if any((task.agent, run, ref) in earlier or (task.agent, run, ref) in begun for f in task.facts for run in {task.run, f.run_id} for ref in (f.decision_ref, task.ref) if ref):
            continue
        work = Work(task.agent, task.run, task.ref, None, _ENDS.get(task.end.event_type) if task.end else None, at[task.facts[0].event_id],
                    doubts=doubts.get((task.agent, task.run, task.ref), set()), known_until=known_until)
        fixed: dict[tuple, int] = defaultdict(int)  # by decision: corrections reported, and steps marked as corrected
        touched = [at[task.end.event_id]] if task.end else []
        for f in task.facts:
            work.kind = work.kind or code_of(f.attr(*_KIND))
            outcome = outcome_of(f)
            if outcome == "accepted":
                work.accepted_at = work.accepted_at or at[f.event_id]
            elif outcome in TAKEN_BACK:
                work.taken_back.append((outcome, at[f.event_id]))
            work.reviews += outcome in ("accepted", "rejected")
            corrected = _corrects(f)
            if corrected:
                fixed[(f.decision_ref, f.event_type == "agent_human_override_observed")] += 1
            if corrected or outcome == "accepted" or outcome in TAKEN_BACK:
                touched.append(at[f.event_id])
        # A step marked as corrected is the same correction as the report of it.
        work.corrections = sum(max(fixed[(ref, True)], fixed[(ref, False)]) for ref in {ref for ref, _ in list(fixed)})
        when = work.accepted_at or min(touched, default=work.began)
        if first <= when <= last:
            made.append(work)
    _ask_again(made)
    return made


def left_out(facts: list[AgentFact], start: Optional[str], end: Optional[str], made: list[Work]) -> int:
    """How many pieces of work ended, or were judged or corrected, in the period and are not in ``made``.

    They began, or were accepted, too long before it for all of their record to have been read."""
    first, last = coerce_utc_lenient(start), coerce_utc_lenient(end)
    if first is None or last is None:
        return 0
    counted, missed = {(work.agent, work.run, work.task) for work in made}, set()
    for task in place(sorted((f for f in facts if f.agent_ref), key=fact_order)).tasks:
        key = (task.agent, task.run, task.ref)
        if key not in counted and any(first <= at <= last for f in task.facts if _touches(f) and (at := coerce_utc_lenient(f.occurred_at))):
            missed.add(key)
    return len(missed)


def _touches(fact: AgentFact) -> bool:
    outcome = outcome_of(fact)
    return fact.event_type in _ENDS or outcome == "accepted" or outcome in TAKEN_BACK or _corrects(fact)


def _corrects(fact: AgentFact) -> bool:
    return fact.event_type == "agent_human_override_observed" or bool(fact.human_override)


def _ask_again(made: list[Work]) -> None:
    """A new run of a task that began after the run just before it was taken back."""
    latest: dict[tuple, Work] = {}
    for work in sorted(made, key=lambda work: (work.began, work.run or "")):
        before = latest.get((work.agent, work.task))
        if before and any(moment <= work.began for _, moment in before.taken_back):
            before.asked_again += 1
        latest[(work.agent, work.task)] = work
