"""Action trail: agent → run → actions → spawned child → child's runs (C4).

The lineage engine answers *who descends from whom*. The trail answers *what
each agent did and what it caused*: the runs an agent executed, the tool calls
and actions inside each run, the agents a run spawned, and the runs those
children executed. Every hop between two runs carries an evidence strength:

* ``verified``: an explicit parent run reference (``parent_run_id``) carried
  by a fact whose execution verification is ``deployment_verified``,
  ``attested`` or ``reconciled``, naming a run that was observed.
* ``inferred``: no explicit reference, but the runs share a ``trace_id`` or
  ``causation_id`` and the parent run belongs to the agent's lineage parent
  (or to the run that spawned the agent), and started no later than the child.
* ``unresolved``: a bare claim, i.e. an explicit reference without
  verification, or one naming a run that was never observed.

A path through the trail is as strong as its weakest hop.

The fold is commutative, like the engine's: runs are keyed by their source run
id, per-run samples keep a deterministic newest-K, and arrival order is moot.
It lives on the engine so the persisted fold checkpoint covers it.
"""

from __future__ import annotations

from bisect import insort
from collections import defaultdict
from typing import Any, Callable, Iterable, Optional

from ._common import iso, ref

#: Verification states that make an explicit run link ``verified``.
LINK_PROOF_STATES = frozenset({"deployment_verified", "attested", "reconciled"})
STRENGTHS = ("verified", "inferred", "unresolved")
_RANK = {name: index for index, name in enumerate(STRENGTHS)}

#: Bounds on what one run record carries (what is known is counted, not capped).
ACTION_SAMPLE = 20
TOOL_CAP = 50
ID_SAMPLE = 8
#: A trace shared by more runs than this is too broad to infer parentage from.
TRACE_INFERENCE_CAP = 500


def weakest(*strengths: Optional[str]) -> Optional[str]:
    """The weakest of the given hop strengths (``None`` hops are ignored)."""
    present = [s for s in strengths if s]
    return max(present, key=lambda s: _RANK.get(s, len(STRENGTHS))) if present else None


class _Run:
    """Fold of every fact carrying one run id."""

    __slots__ = (
        "run_id", "agents", "first", "last", "events", "actions", "tools", "tools_other",
        "sample", "parents", "traces", "causations", "spawned", "states",
    )

    def __init__(self, run_id: str) -> None:
        self.run_id = run_id
        self.agents: set[str] = set()
        self.first: Optional[float] = None
        self.last: Optional[float] = None
        self.events = 0
        self.actions = 0
        self.tools: dict[str, int] = {}
        self.tools_other = 0
        # (-occurred, event_id, tool, action_ref, span_id, state): smallest K = newest K.
        self.sample: list[tuple] = []
        # parent run id -> True when any fact claiming it carried link proof.
        self.parents: dict[str, bool] = {}
        self.traces: set[str] = set()
        self.causations: set[str] = set()
        # child agent -> True when any spawn fact naming it carried link proof.
        self.spawned: dict[str, bool] = {}
        self.states: set[str] = set()


def run_id_of(row: dict[str, Any]) -> Optional[str]:
    """A source-reported run id; a trace is not a run (same rule as the engine)."""
    run = ref(row.get("source_run_id")) or ref(row.get("canonical_run_id"))
    if run is None and row.get("run_correlation_source") == "run_id":
        run = ref(row.get("run_id"))
    return run


class RunTrail:
    """One tenant's run fold. Owned and driven by :class:`LineageEngine`."""

    def __init__(self) -> None:
        self.runs: dict[str, _Run] = {}
        self.by_agent: dict[str, set[str]] = defaultdict(set)
        self.by_trace: dict[str, set[str]] = defaultdict(set)
        self.by_causation: dict[str, set[str]] = defaultdict(set)
        # parent run id -> runs naming it explicitly (the parent may arrive later).
        self.children_of: dict[str, set[str]] = defaultdict(set)
        self.dirty: set[str] = set()
        self.persisted: set[str] = set()

    # ── intake ──────────────────────────────────────────────────────────────

    def observe(self, row: dict[str, Any], event_id: str, agent: Optional[str],
                occurred: Optional[float], state: Optional[str], spawn_child: Optional[str]) -> None:
        run_id = run_id_of(row)
        if run_id is None or agent is None:
            return
        run = self.runs.get(run_id)
        if run is None:
            run = self.runs[run_id] = _Run(run_id)
            # Runs that named this one as parent before it arrived resolve now.
            self.dirty.update(self.children_of.get(run_id, ()))
        self.dirty.add(run_id)
        if agent not in run.agents:
            run.agents.add(agent)
            self.by_agent[agent].add(run_id)
        run.events += 1
        if occurred is not None:
            run.first = occurred if run.first is None or occurred < run.first else run.first
            run.last = occurred if run.last is None or occurred > run.last else run.last
        proof = state in LINK_PROOF_STATES
        if state:
            run.states.add(state)
        tool = ref(row.get("tool_name"))
        action = ref(row.get("action_ref"))
        if tool or action:
            run.actions += 1
            if tool:
                if tool in run.tools:
                    run.tools[tool] += 1
                elif len(run.tools) < TOOL_CAP:
                    run.tools[tool] = 1
                else:
                    run.tools_other += 1
            entry = (-(occurred or 0.0), event_id, tool, action, ref(row.get("span_id")), state)
            if len(run.sample) < ACTION_SAMPLE:
                insort(run.sample, entry)
            elif entry < run.sample[-1]:
                insort(run.sample, entry)
                run.sample.pop()
        parent_run = ref(row.get("parent_run_id"))
        if parent_run and parent_run != run_id:
            run.parents[parent_run] = run.parents.get(parent_run, False) or proof
            self.children_of[parent_run].add(run_id)
        for value, held, index in (
            (ref(row.get("trace_id")), run.traces, self.by_trace),
            (ref(row.get("causation_id")), run.causations, self.by_causation),
        ):
            if value and value not in held:
                held.add(value)
                peers = index[value]
                peers.add(run_id)
                # A new member can become another run's inferred parent.
                if len(peers) <= TRACE_INFERENCE_CAP:
                    self.dirty.update(peers)
        if spawn_child and spawn_child != agent:
            if spawn_child not in run.spawned:
                # This run may now be the inferred parent of the child's runs.
                self.dirty.update(self.by_agent.get(spawn_child, ()))
            run.spawned[spawn_child] = run.spawned.get(spawn_child, False) or proof

    def mark_agents(self, agents: Iterable[str]) -> None:
        """An agent's lineage parent changed: its runs' inferred links may too."""
        for agent in agents:
            self.dirty.update(self.by_agent.get(agent, ()))

    # ── resolve ─────────────────────────────────────────────────────────────

    def resolve(self, tenant_id: str, lineage_parent: Callable[[str], Optional[str]],
                projection_version: str) -> tuple[list[dict[str, Any]], list[str]]:
        dirty, self.dirty = self.dirty, set()
        records = [self._record(tenant_id, self.runs[r], lineage_parent, projection_version)
                   for r in sorted(dirty) if r in self.runs]
        removed = sorted(r for r in dirty if r not in self.runs and r in self.persisted)
        self.persisted.update(rec["run_id"] for rec in records)
        self.persisted.difference_update(removed)
        return records, removed

    def _agent(self, run: _Run) -> str:
        return min(run.agents)

    def _parent_link(self, run: _Run, lineage_parent: Callable[[str], Optional[str]]
                     ) -> tuple[Optional[str], Optional[str], Optional[str], Optional[str], bool]:
        """(parent_run_id, parent_agent_id, strength, basis, parent_run_observed)."""
        if run.parents:
            verified = sorted(p for p, proof in run.parents.items() if proof)
            parent_id = verified[0] if verified else sorted(run.parents)[0]
            parent = self.runs.get(parent_id)
            if parent is None:
                return parent_id, None, "unresolved", "explicit_parent_run", False
            strength = "verified" if verified else "unresolved"
            return parent_id, self._agent(parent), strength, "explicit_parent_run", True
        agent = self._agent(run)
        expected = lineage_parent(agent)
        best: Optional[tuple] = None
        for basis, ids, index in (("shared_trace", run.traces, self.by_trace),
                                  ("shared_causation", run.causations, self.by_causation)):
            for value in sorted(ids):
                peers = index.get(value, ())
                if len(peers) > TRACE_INFERENCE_CAP:
                    continue
                for peer_id in peers:
                    peer = self.runs.get(peer_id)
                    if peer is None or peer_id == run.run_id or agent in peer.agents:
                        continue
                    if not (agent in peer.spawned or (expected and expected in peer.agents)):
                        continue
                    if run.first is not None and peer.first is not None and peer.first > run.first:
                        continue
                    # Closest preceding run wins; ties break on run id.
                    key = (-(peer.first or 0.0), peer_id, basis)
                    if best is None or key < best:
                        best = key
        if best is None:
            return None, None, None, None, False
        _, peer_id, basis = best
        return peer_id, self._agent(self.runs[peer_id]), "inferred", basis, True

    def _record(self, tenant_id: str, run: _Run, lineage_parent: Callable[[str], Optional[str]],
                projection_version: str) -> dict[str, Any]:
        parent_id, parent_agent, strength, basis, observed = self._parent_link(run, lineage_parent)
        agents = sorted(run.agents)
        tools = sorted(run.tools.items(), key=lambda kv: (-kv[1], kv[0]))
        return {
            "tenant_id": tenant_id,
            "run_id": run.run_id,
            "agent_entity_id": agents[0],
            "conflicting_agent_ids": agents[1:ID_SAMPLE + 1],
            "first_seen": iso(run.first),
            "last_seen": iso(run.last),
            "event_count": run.events,
            "action_count": run.actions,
            "tools": [{"tool_name": name, "count": count} for name, count in tools],
            "tools_truncated": run.tools_other > 0,
            "actions_sample": [
                {"occurred_at": iso(-neg) if neg else None, "event_id": event_id, "tool_name": tool,
                 "action_ref": action, "span_id": span, "execution_verification_state": state}
                for neg, event_id, tool, action, span, state in run.sample
            ],
            "actions_truncated": run.actions > len(run.sample),
            "parent_run_id": parent_id,
            "parent_agent_id": parent_agent,
            "parent_run_observed": observed,
            "parent_link_strength": strength,
            "parent_link_basis": basis,
            "spawned_agents": [
                {"agent_entity_id": child, "strength": "verified" if proof else "unresolved"}
                for child, proof in sorted(run.spawned.items())
            ],
            "trace_ids": sorted(run.traces)[:ID_SAMPLE],
            "execution_verification_states": sorted(run.states),
            "projection_version": projection_version,
        }


__all__ = [
    "LINK_PROOF_STATES",
    "RunTrail",
    "STRENGTHS",
    "run_id_of",
    "weakest",
]
