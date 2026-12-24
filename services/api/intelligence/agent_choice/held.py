"""Pieces of agent work, and what people did with each afterwards.

A piece of work is one task in one run. It *held* when it was accepted and nothing took it back
within seven days after its first acceptance. All of it is what the agents or their tools reported.
Nothing here names a person or how long somebody took, and nothing is stored.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Optional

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
    #: An outcome that could belong to this run or to another of the same task.
    unclear: bool = False
    #: What happened later than this is not known.
    known_until: Any = None

    @property
    def lost(self) -> list[tuple[str, Any]]:
        """What took the work back within the seven days after it was accepted."""
        return [(how, at) for how, at in self.taken_back if self.accepted_at and self.accepted_at <= at <= self.accepted_at + FOLLOW_UP]

    @property
    def state(self) -> str:
        """``held``, ``taken_back``, or why neither can be said."""
        if self.accepted_at is None:
            return "not_accepted"
        if self.unclear:
            return "unclear"
        if self.known_until < self.accepted_at + FOLLOW_UP:
            return "not_over"
        return "taken_back" if self.lost else "held"


def outcome_of(fact: AgentFact) -> Optional[str]:
    return fact.outcome.lower() if fact.event_type == "agent_outcome_recorded" and fact.outcome else None


def works(facts: list[AgentFact], start: Optional[str], end: Optional[str], *, earlier: frozenset = frozenset(),
          as_of: Optional[str] = None) -> list[Work]:
    """Every piece of work that ended, was reviewed or was corrected in the period and whose beginning was read.

    ``as_of`` is the moment until which the record was read: seven quiet days until then are over."""
    first, last = coerce_utc_lenient(start), coerce_utc_lenient(end)
    if first is None or last is None:
        return []
    facts = sorted((f for f in facts if f.agent_ref), key=fact_order)
    at = {f.event_id: coerce_utc_lenient(f.occurred_at) for f in facts}
    known_until = max((moment for moment in (*at.values(), coerce_utc_lenient(as_of)) if moment), default=last)
    tasks = [task for task in tasks_of(facts) if task.ref]
    placed = {f.event_id for task in tasks for f in task.facts}
    adrift = {(f.agent_ref, f.task_ref) for f in facts if f.event_id not in placed and f.task_ref and outcome_of(f)}
    made: list[Work] = []
    for task in tasks:
        if any((task.agent, run, ref) in earlier for f in task.facts for run in {task.run, f.run_id} for ref in (f.decision_ref, task.ref) if ref):
            continue
        work = Work(task.agent, task.run, task.ref, None, _ENDS.get(task.end.event_type) if task.end else None, at[task.facts[0].event_id],
                    unclear=(task.agent, task.ref) in adrift, known_until=known_until)
        touched = [at[task.end.event_id]] if task.end else []
        for f in task.facts:
            work.kind = work.kind or code_of(f.attr(*_KIND))
            outcome = outcome_of(f)
            if outcome == "accepted":
                work.accepted_at = work.accepted_at or at[f.event_id]
            elif outcome in TAKEN_BACK:
                work.taken_back.append((outcome, at[f.event_id]))
            work.reviews += outcome in ("accepted", "rejected")
            corrected = f.event_type == "agent_human_override_observed" or f.human_override
            work.corrections += corrected
            if corrected or outcome == "accepted" or outcome in TAKEN_BACK:
                touched.append(at[f.event_id])
        when = work.accepted_at or min(touched, default=work.began)
        if first <= when <= last:
            made.append(work)
    _ask_again(made)
    return made


def _ask_again(made: list[Work]) -> None:
    """A new run of a task that began after an earlier run of it was taken back."""
    runs: dict[tuple, list[Work]] = defaultdict(list)
    for work in sorted(made, key=lambda work: (work.began, work.run or "")):
        for before in reversed(runs[(work.agent, work.task)]):
            if any(moment <= work.began for _, moment in before.taken_back):
                before.asked_again += 1
                break
        runs[(work.agent, work.task)].append(work)
