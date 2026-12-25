"""One timeline of what a person's agents did, shared by Profile 360 and Agent 360.

The persistent subject is the human and the authority they granted; the model
or vendor only describes how work was performed. This builder joins, for one
principal (Profile 360) or one canonical agent (Agent 360):

    principal → agent (lineage) → task (exact source binding) → correlation
    chain (observations and verdicts) → accounts and wallets used → effects

and returns proven links, candidates and gaps side by side. The rules are the
WO-13 design decisions (2026-12-10):

* **Exact agent bindings only.** A task joins a canonical agent only when its
  ``(agent_platform, agent_ref)`` matches an explicit tenant-admin binding's
  ``(source_namespace, source_agent_ref)`` exactly (or its ``agent_ref`` is the
  canonical agent id itself). Two platforms may reuse one source-local ref for
  different agents, so a bare ref never joins. An agent with no such binding is
  a gap, never a guess.
* **Wallet control needs a signed proof.** A wallet is "controlled" by the
  person only when an active wallet-signature link binds it to that person.
  Otherwise it is "used in this task" and key control is never implied.
* **Self-reports are candidates.** An agent-runtime record is a claim. It is
  "reported, unverified" until an independent record (system of record, tool
  bridge, authority issuer) links to it by exact object reference, correlation
  token or signed request.
* **A shared agent's tasks stay with their person.** A person's timeline holds
  only tasks a recorded grant ties to them (see ``principal_tie``). The rest
  are dropped before any detail is read: tasks that point at someone else
  silently, and tasks tied to nobody as a count.
* **Near in time is not linked.** A record joined only by time is listed
  beside the task as "near in time, not linked", with the gap reason.

The builder reads only; it writes nothing and never invents a link.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Optional, Protocol

from actions.agent_attribution.principal_tie import task_tie, tie_basis

TIMELINE_CONTRACT_VERSION = "1"
MAX_AGENTS = 50
MAX_TASKS = 200
#: Tasks of one agent searched for a person's own. Other people's work on a shared
#: agent must not use up the person's ``MAX_TASKS``.
MAX_TASKS_SEARCHED = 5_000
#: Weakly linked records whose owner is looked up for one personal timeline.
MAX_RECORD_CHECKS = 500

# Evidence classes that prove a link (mirrors PRINCIPAL_PROOF_EVIDENCE_CLASSES
# for the classes the correlation join rules emit).
_PROVEN_CLASSES = frozenset({"DETERMINISTIC_BINDING", "CRYPTOGRAPHICALLY_ATTESTED"})
_INDEPENDENT_ROLES = frozenset({"system_of_record", "tool_bridge", "authority_issuer", "network_observer"})
_WALLET_PREFIX = "wallet:"
TASK_OBSERVATION_PREFIX = "aether_mcp:task:"

NEAR_IN_TIME_GAP = "joined only by time: no exact object reference or correlation token links it to the task"
UNBOUND_AGENT_GAP = "agent has no exact source binding: tasks it reported cannot be attributed to it"


class TimelineReads(Protocol):
    """Read surface the builder needs; every method is tenant-scoped."""

    async def agents_for_principal(
        self, tenant_id: str, principal_entity_id: str, limit: int
    ) -> tuple[list[dict[str, Any]], bool]:
        """Lineage rows (``agent_entity_id``, ``attribution_class``) and truncation."""

    async def source_refs_for_agent(
        self, tenant_id: str, agent_entity_id: str
    ) -> Optional[set[tuple[str, str]]]:
        """``(source_namespace, source_agent_ref)`` pairs bound to the agent; None if unreadable."""

    async def tasks_for_agent_refs(
        self, tenant_id: str, agent_refs: set[str], limit: int, *,
        mine: Optional[set[str]] = None, others: Iterable[str] = (),
    ) -> tuple[list[dict[str, Any]], bool]:
        """Registered correlation tasks whose ``agent_ref`` is in ``agent_refs``, newest first.

        For one person, ``mine`` and ``others`` are the grants to these agents that the person and that
        somebody else made. Tasks citing ``others`` are left out before the limit is counted.
        """

    async def grants_for_agent(self, tenant_id: str, agent_refs: set[str]) -> Optional[list[dict[str, Any]]]:
        """Every grant recorded to the agent, past ones included; None if they cannot all be read.

        ``made_by_grantor`` says whether the grantor made it themselves.
        """

    async def chains_for_tasks(self, tenant_id: str, task_refs: list[str]) -> dict[str, Optional[dict[str, Any]]]:
        """Each task's correlation chain, read together (see CorrelationService.chains_for_tasks)."""

    async def tasks_proving_records(self, tenant_id: str, observation_ids: list[str]) -> dict[str, Optional[set[str]]]:
        """For each record, the tasks an exact link ties it to; None where they cannot all be read."""

    async def proven_wallets(self, tenant_id: str, principal_entity_id: str) -> Optional[set[str]]:
        """``wallet:<address>`` refs with an active signature proof for the person; None if unreadable."""


@dataclass
class AgentTimeline:
    tenant_id: str
    principal_entity_id: Optional[str]
    agent_entity_id: Optional[str]
    rows: list[dict[str, Any]] = field(default_factory=list)
    gaps: list[dict[str, Any]] = field(default_factory=list)
    truncated: bool = False
    #: Tasks left off a person's timeline because no grant ties them to one
    #: person. Never includes tasks that point at someone else.
    unassigned_tasks: int = 0

    def to_dict(self) -> dict[str, Any]:
        counts: dict[str, int] = {}
        for row in self.rows:
            counts[row["link"]] = counts.get(row["link"], 0) + 1
        return {
            "contract_version": TIMELINE_CONTRACT_VERSION,
            "tenant_id": self.tenant_id,
            "principal_entity_id": self.principal_entity_id,
            "agent_entity_id": self.agent_entity_id,
            "rows": self.rows,
            "gaps": self.gaps,
            "counts": dict(sorted(counts.items())),
            "truncated": self.truncated,
            "unassigned_tasks": self.unassigned_tasks,
        }


# Gaps that mean a read failed, so the timeline is incomplete. Other gaps (an
# unbound agent, a chain role missing) are part of a complete answer.
INCOMPLETE_GAP_KINDS = frozenset({
    "wallet_proofs_unreadable",
    "agent_binding_unreadable",
    "agent_grants_unreadable",
    "task_chain_unavailable",
})


def timeline_section_content(timeline: AgentTimeline) -> dict[str, Any]:
    """The timeline as 360 section content, with a state Profile and Agent 360 share.

    ``degraded`` when a read failed or a cap truncated it; ``available`` when it
    has rows or gaps to show; ``empty`` only when every read succeeded and found
    nothing.
    """
    incomplete = timeline.truncated or any(
        gap.get("kind") in INCOMPLETE_GAP_KINDS for gap in timeline.gaps
    )
    state = "degraded" if incomplete else "available" if (timeline.rows or timeline.gaps) else "empty"
    return {"state": state, **timeline.to_dict()}


def wallet_ref(address: str) -> str:
    """Canonical wallet actor ref; EVM-style hex addresses compare case-insensitively."""
    value = address.strip()
    if value.startswith(_WALLET_PREFIX):
        value = value[len(_WALLET_PREFIX):]
    return _WALLET_PREFIX + (value.lower() if value.lower().startswith("0x") else value)


async def build_agent_timeline(
    tenant_id: str,
    reads: TimelineReads,
    *,
    principal_entity_id: Optional[str] = None,
    agent_entity_id: Optional[str] = None,
    max_agents: int = MAX_AGENTS,
    max_tasks: int = MAX_TASKS,
) -> AgentTimeline:
    """Build the timeline for a person (all their agents) or for one agent."""
    if not tenant_id or not (principal_entity_id or agent_entity_id):
        raise ValueError("tenant_id and a principal or agent subject are required")
    timeline = AgentTimeline(tenant_id, principal_entity_id, agent_entity_id)

    agents: list[dict[str, Any]]
    if principal_entity_id:
        agents, truncated = await reads.agents_for_principal(tenant_id, principal_entity_id, max_agents)
        timeline.truncated |= truncated
        agent_ids = {a.get("agent_entity_id") for a in agents}
        if agent_entity_id:
            agents = [a for a in agents if a.get("agent_entity_id") == agent_entity_id]
            if not agents:
                timeline.gaps.append({"kind": "agent_not_in_principal_lineage", "agent_entity_id": agent_entity_id})
                return timeline
    else:
        agents = [{"agent_entity_id": agent_entity_id, "attribution_class": None}]

    wallets: Optional[set[str]] = set()
    if principal_entity_id:
        wallets = await reads.proven_wallets(tenant_id, principal_entity_id)
        if wallets is None:
            timeline.gaps.append({"kind": "wallet_proofs_unreadable",
                                  "reason": "wallet control cannot be shown; wallets are listed as used only"})
        else:
            wallets = {wallet_ref(w) for w in wallets}

    owned: list[tuple[dict[str, Any], dict[str, Any], Optional[str]]] = []
    for agent in agents[:max_agents]:
        canonical = agent.get("agent_entity_id")
        if not isinstance(canonical, str) or not canonical:
            continue
        bound = await reads.source_refs_for_agent(tenant_id, canonical)
        if bound is None:
            timeline.gaps.append({"kind": "agent_binding_unreadable", "agent_entity_id": canonical})
            continue
        pairs = {
            (ns.strip().lower(), ref) for ns, ref in bound
            if isinstance(ns, str) and ns.strip() and isinstance(ref, str) and ref.strip()
        }
        refs = {ref for _, ref in pairs} | {canonical}
        search = max(max_tasks, MAX_TASKS_SEARCHED) if principal_entity_id else max_tasks
        grants: Optional[list[dict[str, Any]]] = None
        by: dict[str, set[str]] = {}
        if principal_entity_id:
            grants = await reads.grants_for_agent(tenant_id, refs)
            if grants is None:
                timeline.gaps.append({"kind": "agent_grants_unreadable", "agent_entity_id": canonical})
            else:
                # A grant made by one of this person's agents hands work on. That
                # agent may work for others too, so the person behind it is unknown.
                grants = [{**g, "grantor_entity_id": None} if g.get("grantor_entity_id") in agent_ids else g
                          for g in grants]
                known = [g for g in grants if g.get("delegation_id") and g.get("grantor_entity_id")]
                by = {"mine": {g["delegation_id"] for g in known if g["grantor_entity_id"] == principal_entity_id},
                      "others": {g["delegation_id"] for g in known if g["grantor_entity_id"] != principal_entity_id}}
        tasks, truncated = await reads.tasks_for_agent_refs(tenant_id, refs, search, **by)
        timeline.truncated |= truncated
        tasks = [t for t in tasks if _task_bound(t, canonical, pairs)]
        unassigned = 0
        bases: dict[str, str] = {}
        if principal_entity_id:
            verified = agent.get("attribution_class") == "verified"
            ties = [(t, task_tie(t, principal_entity_id, grants, verified=verified)) for t in tasks]
            tasks = [t for t, tie in ties if tie == "mine"]
            if len(tasks) > max_tasks:
                timeline.truncated = True
                tasks = sorted(tasks, key=_newest_last)[-max_tasks:]
            bases = {t["task_ref"]: tie_basis(t, grants or []) for t in tasks}
            unassigned = sum(tie == "unassigned" for _, tie in ties)
        if unassigned:
            timeline.unassigned_tasks += unassigned
            timeline.gaps.append({"kind": "tasks_not_tied_to_one_person", "agent_entity_id": canonical,
                                  "count": unassigned})
        if not tasks and not unassigned and not pairs:
            timeline.gaps.append({"kind": "agent_unbound", "agent_entity_id": canonical,
                                  "reason": UNBOUND_AGENT_GAP})
            continue
        for task in sorted(tasks, key=_newest_last):
            owned.append((agent, task, bases.get(task["task_ref"])))

    shown = {str(task["task_ref"]) for _, task, _ in owned}
    chains = await reads.chains_for_tasks(tenant_id, sorted(shown)) if shown else {}
    if principal_entity_id:
        chains = {ref: chain and _without_others_work(chain, ref, shown) for ref, chain in chains.items()}
        await _drop_others_records(timeline, reads, [c for c in chains.values() if c], shown)
    for agent, task, basis in owned:
        _append_task_rows(timeline, agent, task, chains.get(str(task["task_ref"])), wallets, basis)

    timeline.rows.sort(key=lambda r: (str(r.get("occurred_at") or ""), r["agent_entity_id"], r["row_id"]))
    return timeline


def _newest_last(task: dict[str, Any]) -> tuple[str, str]:
    return str(task.get("issued_at") or ""), str(task.get("task_ref"))


def _task_of(observation_id: Any) -> Optional[str]:
    """The task a registration record is for."""
    text = str(observation_id)
    return text[len(TASK_OBSERVATION_PREFIX):] if text.startswith(TASK_OBSERVATION_PREFIX) else None


def _without_others_work(chain: dict[str, Any], task_ref: str, shown: set[str]) -> dict[str, Any]:
    """The chain without records that belong to a task this person is not shown.

    A chain follows every exact link, so a record two people's tasks both
    touched leads on to the other person's work.
    """
    nodes = {n["observation_id"]: n for n in chain.get("observations") or []}
    links = list(chain.get("proven_links") or [])
    near: dict[str, set[str]] = {}
    for link in links:
        near.setdefault(link["from"], set()).add(link["to"])
        near.setdefault(link["to"], set()).add(link["from"])

    def tasks_of(obs_id: str) -> set[str]:
        return {ref for ref in (_task_of(o) for o in {obs_id, *near.get(obs_id, ())}) if ref}

    if any((_task_of(o) or task_ref) not in shown for o in {*nodes, *near}):
        theirs = {o for o in {*nodes, *near} if tasks_of(o) and not tasks_of(o) & shown}
        # Then keep what is still connected to this task without them.
        kept, queue = set(), [o for o in nodes if task_ref in tasks_of(o)]
        while queue:
            obs_id = queue.pop()
            if obs_id not in kept and obs_id not in theirs:
                kept.add(obs_id)
                queue.extend(near.get(obs_id, ()))
        nodes = {o: n for o, n in nodes.items() if o in kept}
        links = [l for l in links if l["from"] in nodes and l["to"] in nodes]

    weak = [link for link in chain.get("unproven_links") or [] if link["from"] in nodes or link["to"] in nodes]
    return {**chain, "observations": list(nodes.values()), "proven_links": links, "unproven_links": weak}


async def _drop_others_records(timeline: AgentTimeline, reads: TimelineReads, chains: list[dict[str, Any]], shown: set[str]) -> None:
    """Weak links reach other people's records directly: ask whose those records are, all at once."""
    outside: dict[str, None] = {}
    for chain in chains:
        nodes = {n["observation_id"] for n in chain["observations"]}
        outside.update({end: None for link in chain["unproven_links"] for end in (link["from"], link["to"]) if end not in nodes})
    asked = list(outside)[:MAX_RECORD_CHECKS]
    owners = await reads.tasks_proving_records(timeline.tenant_id, asked) if asked else {}
    # Whose record it is could not be told: leave it out and say so.
    timeline.truncated |= any(owners.get(end) is None for end in outside)
    foreign = {end for end in outside if owners.get(end) is None or not owners[end] <= shown}
    for chain in chains:
        chain["unproven_links"] = [link for link in chain["unproven_links"] if not {link["from"], link["to"]} & foreign]


def _task_bound(task: dict[str, Any], canonical: str, pairs: set[tuple[str, str]]) -> bool:
    """A task joins only by the canonical id or an exact (namespace, ref) binding."""
    ref = task.get("agent_ref")
    if ref == canonical:
        return True
    platform = task.get("agent_platform")
    return isinstance(platform, str) and (platform.strip().lower(), ref) in pairs


def _append_task_rows(
    timeline: AgentTimeline,
    agent: dict[str, Any],
    task: dict[str, Any],
    chain: Optional[dict[str, Any]],
    wallets: Optional[set[str]],
    principal_basis: Optional[str] = None,
) -> None:
    canonical = agent["agent_entity_id"]
    task_ref = str(task["task_ref"])
    base = {
        "agent_entity_id": canonical,
        "attribution_class": agent.get("attribution_class"),
        "task_ref": task_ref,
        "agent_platform": task.get("agent_platform"),
    }
    if principal_basis:
        base["principal_basis"] = principal_basis
    timeline.rows.append({
        **base,
        "row_id": f"task:{task_ref}",
        "kind": "task",
        "link": "proven",
        "occurred_at": task.get("issued_at"),
        "basis": "task registered through Aether with a signed correlation token",
        # A principal the agent names is a declaration, never proof.
        "declared_principal_ref": task.get("declared_principal_ref"),
        # Only that the work was passed on. Whose the other task is stays with that task.
        "handed_off": (task.get("handed_off_from") or {}).get("kind"),
    })
    if chain is None:
        timeline.gaps.append({"kind": "task_chain_unavailable", "task_ref": task_ref})
        return
    timeline.truncated |= bool(chain.get("truncated"))

    proven = [link for link in chain.get("proven_links") or [] if link.get("evidence_class") in _PROVEN_CLASSES]
    proven_ids = {link["from"] for link in proven} | {link["to"] for link in proven}
    nodes = {n["observation_id"]: n for n in chain.get("observations") or []}
    linked_roles: dict[str, set[str]] = {}
    for link in proven:
        for a, b in ((link["from"], link["to"]), (link["to"], link["from"])):
            if b in nodes:
                linked_roles.setdefault(a, set()).add(nodes[b]["source_role"])

    for obs_id, node in nodes.items():
        if node.get("kind") == "task_registered":
            continue
        role = node.get("source_role")
        if role == "agent_runtime":
            corroborated = bool(linked_roles.get(obs_id, set()) & _INDEPENDENT_ROLES)
            link_state = "reported_corroborated" if corroborated else "reported_unverified"
            kind = "agent_report"
        elif obs_id in proven_ids:
            link_state, kind = "proven", _kind_for_role(role)
        else:
            continue
        timeline.rows.append({
            **base,
            "row_id": f"obs:{obs_id}",
            "kind": kind,
            "link": link_state,
            "occurred_at": node.get("occurred_at"),
            "observation_id": obs_id,
            "source_role": role,
            "provider_family": node.get("provider_family"),
            "wallets": _wallet_usage(node.get("actor_refs") or [], wallets),
            **_surface_fields(node),
        })

    # One row per outside record, from its strongest link: an object-reference
    # candidate outranks a time-only match to another record of the chain.
    strongest: dict[str, tuple[dict[str, Any], str, bool]] = {}
    for link in chain.get("unproven_links") or []:
        # A rejected verdict decided the two records are not related (for
        # example, they carry different tasks' tokens): it is no candidate.
        if link.get("status") == "rejected":
            continue
        inside, outside = (link["from"], link["to"]) if link["from"] in nodes else (link["to"], link["from"])
        # Another task's registration is not a record of this one, and on a
        # person's timeline it could name a task that was withheld.
        if timeline.principal_entity_id and str(outside).startswith(TASK_OBSERVATION_PREFIX):
            continue
        # A record already proven in this chain is shown once, as proven.
        if outside in proven_ids:
            continue
        near = link.get("key_kind") == "time_window" or link.get("evidence_class") == "TEMPORALLY_CORRELATED"
        held = strongest.get(outside)
        if held is None or (held[2] and not near):
            strongest[outside] = (link, inside, near)
    for outside, (link, inside, near) in strongest.items():
        node = nodes.get(outside) or {}
        timeline.rows.append({
            **base,
            "row_id": f"verdict:{link['verdict_id']}",
            "kind": "nearby_record" if near else "candidate_record",
            "link": "near_in_time_not_linked" if near else link.get("status") or "candidate",
            "occurred_at": node.get("occurred_at"),
            "observation_id": outside,
            "related_observation_id": inside,
            "evidence_class": link.get("evidence_class"),
            "reason": link.get("reason"),
            "gap": NEAR_IN_TIME_GAP if near else "candidate only: evidence is weaker than an exact reference",
            **_surface_fields(node),
        })

    for message in chain.get("gaps") or []:
        timeline.gaps.append({"kind": "chain_role_missing", "task_ref": task_ref, "reason": message})


def _surface_fields(node: dict[str, Any]) -> dict[str, Any]:
    """The WO-15 tenant surface a row's observation was assigned, when it was stamped."""
    if "tenant_surface_status" not in node:
        return {}
    return {"tenant_surface_id": node.get("tenant_surface_id"),
            "tenant_surface_status": node.get("tenant_surface_status")}


def _kind_for_role(role: Optional[str]) -> str:
    return {
        "system_of_record": "effect",
        "tool_bridge": "tool_call",
        "authority_issuer": "authorization",
        "network_observer": "network_observation",
    }.get(role or "", "observation")


def _wallet_usage(actor_refs: Iterable[str], wallets: Optional[set[str]]) -> list[dict[str, Any]]:
    usage = []
    for ref in actor_refs:
        if not isinstance(ref, str) or not ref.startswith(_WALLET_PREFIX):
            continue
        canonical = wallet_ref(ref)
        if wallets is not None and canonical in wallets:
            usage.append({"wallet": canonical, "relationship": "controlled_by_person",
                          "basis": "active wallet-signature proof bound to the person"})
        else:
            usage.append({"wallet": canonical, "relationship": "used_in_task",
                          "basis": "provider-reported actor; key control not shown"})
    return usage


__all__ = [
    "AgentTimeline",
    "NEAR_IN_TIME_GAP",
    "TIMELINE_CONTRACT_VERSION",
    "TimelineReads",
    "UNBOUND_AGENT_GAP",
    "build_agent_timeline",
    "wallet_ref",
]
