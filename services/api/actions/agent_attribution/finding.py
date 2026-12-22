"""WO-13 suspicious-activity finding: evidence and competing hypotheses, no verdict.

Decision 7 of the v4 plan: a finding about a person's agents shows lineage,
shared infrastructure, actions, evidence and competing hypotheses, labelled
only ``unusual`` or ``unexplained``. Aether never concludes that activity is
malicious from unusualness; only a reviewer records a conclusion, and that
conclusion never edits what was observed.

The finding is composed from reads that already exist, each owning its own
meaning:

* the agent lineage investigation read (clusters, shared tools, providers and
  wallets, authority-boundary crossings, unresolved agents, fan-out signals);
* the shared WO-13 timeline (proven actions, reported-but-unverified rows,
  records near in time but not linked);
* the Risk360 signals recorded for each agent in the timeline;
* the latest WO-15 agent communication analysis (when that intake is on):
  dark channels (every message between two agents undecodable) and contacts
  outside the run's declared tree, for the agents above.

Every observation cites its evidence. When nothing unusual or unexplained is
observed, the result is ``nothing_observed``: it is returned, never stored, and
says it is not a clearance (an absence in bounded reads proves nothing).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Iterable, Optional

from repositories.repos import BaseRepository

FINDING_CONTRACT_VERSION = "agent_suspicious_activity_finding/1"
LABELS = ("unusual", "unexplained")
CONCLUSIONS = ("malicious", "benign", "needs_more_evidence", "dismissed")
#: Conclusions a reviewer may record only with at least one evidence reference.
EVIDENCED_CONCLUSIONS = frozenset({"malicious", "benign"})
MAX_AGENTS = 25
MAX_ITEMS = 50

# Competing hypotheses per observation kind. All stay ``open``: Aether lists
# them and never picks one.
_HYPOTHESES: dict[str, tuple[tuple[str, str], ...]] = {
    "risk_signal": (
        ("independent_failure", "The agent's tools or the counterparty failed independently of the task."),
        ("misconfigured_agent", "The agent is misconfigured or acting outside the task it was given."),
        ("deliberate_misuse", "The agent is being used deliberately against the person's interest."),
    ),
    "authority_boundary_crossing": (
        ("grant_record_incomplete", "The recorded grant is incomplete or stale; the action was allowed."),
        ("acted_beyond_authority", "The agent acted beyond the authority the person granted."),
    ),
    "shared_infrastructure": (
        ("independent_shared_provider", "Independent agents happen to share a provider, tool or wallet."),
        ("common_control", "The agents are under common control."),
    ),
    "fanout_indicator": (
        ("legitimate_scaled_automation", "The person runs legitimate automation at this scale."),
        ("uncontrolled_fleet", "The agent fleet has grown beyond the person's control."),
    ),
    "unresolved_agent": (
        ("other_principal", "The agent belongs to another principal."),
        ("unbound_own_agent", "The agent is the person's but has no exact binding yet."),
    ),
    "reported_unverified": (
        ("record_pending", "The action happened; the independent record has not arrived yet."),
        ("inaccurate_report", "The agent's report does not match what happened."),
    ),
    "near_in_time_not_linked": (
        ("coincidental_timing", "An unrelated transaction happened close in time."),
        ("unreferenced_effect", "The task caused it but carried no reference or correlation token."),
    ),
    "unexplained_opaque_exchange": (
        ("encrypted_by_design", "The agents encrypt or compress their messages by design."),
        ("hidden_coordination", "The agents exchange instructions nobody reviewing them can read."),
    ),
    "contact_outside_recorded_roster": (
        ("undeclared_legitimate_peer", "The peer is legitimate but was never declared in the run."),
        ("contact_beyond_task", "The agent contacted a peer outside the work it was given."),
    ),
}
_UNEXPLAINED_KINDS = frozenset({"unresolved_agent", "reported_unverified", "near_in_time_not_linked",
                                "unexplained_opaque_exchange"})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ref(ref_id: Any, ref_type: str, source: str) -> Optional[dict[str, Any]]:
    if not isinstance(ref_id, str) or not ref_id.strip():
        return None
    return {"id": ref_id, "type": ref_type, "source": source}


def _items(page: Any) -> list[dict[str, Any]]:
    items = page.get("items") if isinstance(page, dict) else None
    return [item for item in items or [] if isinstance(item, dict)][:MAX_ITEMS]


def _observation(kind: str, statement: str, *, agents: Iterable[str] = (),
                 evidence: Iterable[Optional[dict[str, Any]]] = (), basis: Optional[dict[str, Any]] = None,
                 ) -> Optional[dict[str, Any]]:
    refs = [ref for ref in evidence if ref][:MAX_ITEMS]
    if not refs:
        return None  # an observation without evidence is not shown
    return {
        "kind": kind,
        "label": "unexplained" if kind in _UNEXPLAINED_KINDS else "unusual",
        "statement": statement,
        "agents": sorted({a for a in agents if isinstance(a, str) and a}),
        "evidence_refs": refs,
        "basis": basis or {},
    }


def _lineage_observations(lineage: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[Optional[dict[str, Any]]] = []
    for agent in _items(lineage.get("authority_boundary_crossings")):
        agent_id = agent.get("agent_entity_id")
        out.append(_observation(
            "authority_boundary_crossing",
            "The lineage engine recorded an action outside this agent's recorded authority.",
            agents=[agent_id], evidence=[_ref(agent_id, "entity", "agent_lineage_nodes")],
            basis={"authority_status": agent.get("authority_status"),
                   "attribution_class": agent.get("attribution_class")}))
    for agent in _items(lineage.get("revoked_agents")):
        if agent.get("active_state") != "active":
            continue  # a revocation that took effect is the grant working, not unusual
        agent_id = agent.get("agent_entity_id")
        out.append(_observation(
            "authority_boundary_crossing",
            "This agent's authority was revoked, yet the lineage engine still records it as active.",
            agents=[agent_id], evidence=[_ref(agent_id, "entity", "agent_lineage_nodes")],
            basis={"authority_status": agent.get("authority_status"), "active_state": agent.get("active_state")}))
    for cluster in _items(lineage.get("clusters")):
        members = cluster.get("member_count")
        if not isinstance(members, int) or members < 2:
            continue
        out.append(_observation(
            "shared_infrastructure",
            f"{members} agents share infrastructure ({', '.join(map(str, cluster.get('bases') or [])) or 'shared basis'}). "
            "Sharing infrastructure alone does not show common control.",
            agents=cluster.get("sample_agent_ids") or [],
            evidence=[_ref(cluster.get("cluster_id"), "relationship", "principal_agent_lineage_clusters")],
            basis={k: cluster.get(k) for k in ("kind", "label", "member_count", "bases",
                                                "attribution_class", "implies_common_control")}))
    risk = lineage.get("risk") if isinstance(lineage.get("risk"), dict) else {}
    principal = lineage.get("principal_entity_id")
    for signal in risk.get("triggered_signals") or []:
        out.append(_observation(
            "fanout_indicator",
            f"The principal's agent population triggered the {signal} fan-out indicator. "
            "Scale alone is context, not a finding.",
            evidence=[_ref(f"{principal}:{signal}", "model_output", "agent_lineage_fanout")],
            basis={"signal": signal, "value": (risk.get("signals") or {}).get(signal),
                   "assessment_level": risk.get("assessment_level")}))
    for agent in _items(lineage.get("unresolved_agents")):
        agent_id = agent.get("agent_entity_id")
        out.append(_observation(
            "unresolved_agent",
            "An agent active in this lineage has no resolved attribution to the person.",
            agents=[agent_id], evidence=[_ref(agent_id, "entity", "agent_lineage_nodes")],
            basis={"attribution_class": agent.get("attribution_class")}))
    return [o for o in out if o]


def _surface_basis(row: dict[str, Any]) -> dict[str, Any]:
    """The cited record's WO-15 tenant surface, when the timeline row carries one."""
    return {"tenant_surface_id": row.get("tenant_surface_id")} if "tenant_surface_status" in row else {}


def _timeline_observations(timeline: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[Optional[dict[str, Any]]] = []
    for row in (timeline.get("rows") or [])[: MAX_ITEMS * 4]:
        if not isinstance(row, dict):
            continue
        agent = row.get("agent_entity_id")
        if row.get("link") == "reported_unverified":
            out.append(_observation(
                "reported_unverified",
                "The agent reported this action; no independent record confirms it.",
                agents=[agent], evidence=[_ref(row.get("observation_id"), "event", "agent_correlation")],
                basis={"task_ref": row.get("task_ref"), "kind": row.get("kind"), **_surface_basis(row)}))
        elif row.get("link") == "near_in_time_not_linked":
            out.append(_observation(
                "near_in_time_not_linked",
                "A record happened close in time to the agent's task with no exact reference or token.",
                agents=[agent],
                evidence=[_ref(row.get("related_observation_id"), "event", "agent_correlation"),
                          _ref(row.get("observation_id"), "event", "agent_correlation")],
                basis={"task_ref": row.get("task_ref"), "gap": row.get("gap"), **_surface_basis(row)}))
    return [o for o in out if o][:MAX_ITEMS]


def _risk_observations(signals_by_agent: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    out: list[Optional[dict[str, Any]]] = []
    for agent, signals in sorted(signals_by_agent.items()):
        for signal in signals[:MAX_ITEMS]:
            refs = [_ref(signal.get("signal_id"), "model_output", "risk_signals")]
            refs += [_ref(r.get("id"), str(r.get("type") or "event"), str(r.get("source") or "risk_signals"))
                     for r in signal.get("evidence_refs") or [] if isinstance(r, dict)]
            out.append(_observation(
                "risk_signal",
                f"Risk360 recorded {signal.get('source')} on the {signal.get('risk_dimension')} dimension "
                f"for this agent ({signal.get('claim_state')}). A signal is input to an assessment, not a finding.",
                agents=[agent], evidence=refs,
                basis={"source": signal.get("source"), "risk_dimension": signal.get("risk_dimension"),
                       "claim_state": signal.get("claim_state"), "value": signal.get("value")}))
    return [o for o in out if o]


def _communication_observations(analysis: Optional[dict[str, Any]], agents: Iterable[str]) -> list[dict[str, Any]]:
    """Dark channels and off-roster contacts involving the finding's agents (WO-15)."""
    if not analysis:
        return []
    wanted = set(agents)
    out: list[Optional[dict[str, Any]]] = []
    for channel in (analysis.get("dark_channels") or [])[:MAX_ITEMS]:
        involved = [a for a in (channel.get("sender_agent_entity_id"), channel.get("recipient_agent_entity_id")) if a]
        if not wanted & set(involved):
            continue
        out.append(_observation(
            "unexplained_opaque_exchange",
            f"{channel.get('messages')} messages between these agents could not be decoded "
            f"({', '.join(sorted(channel.get('opaque_reasons') or {})) or 'reason unknown'}). "
            "What they said is unknown; that it was unreadable is what is observed.",
            agents=involved,
            evidence=[_ref(o, "event", "agent_communication_observations")
                      for o in channel.get("observation_ids") or []],
            basis={"sender": channel.get("sender"), "recipient": channel.get("recipient"),
                   "messages": channel.get("messages"), "opaque_reasons": channel.get("opaque_reasons")}))
    for contact in (analysis.get("contacts") or []):
        if not contact.get("off_roster") or contact.get("sender_agent_entity_id") not in wanted:
            continue
        out.append(_observation(
            "contact_outside_recorded_roster",
            "This agent messaged a peer that is not part of its run's declared tree (the roster in force).",
            agents=[a for a in (contact.get("sender_agent_entity_id"), contact.get("recipient_agent_entity_id")) if a],
            evidence=[_ref(contact.get("initiation_evidence_ref"), "event", "agent_communication_observations"),
                      _ref(contact.get("roster_evidence_ref"), "relationship", "agent_communication_run_tree")],
            basis={k: contact.get(k) for k in ("sender", "recipient", "authority", "coverage", "messages",
                                                "root_run_id")}))
        if len(out) >= 2 * MAX_ITEMS:
            break
    return [o for o in out if o]


COMMUNICATION_OBSERVATION_KINDS = frozenset({"unexplained_opaque_exchange", "contact_outside_recorded_roster"})


def redact_communication(finding: dict[str, Any]) -> dict[str, Any]:
    """The finding as a caller without ``agent_behavior`` may see it.

    Observations drawn from agent communication metadata (and the hypotheses
    they alone support) are removed, and the gap is named in
    ``source_completeness``; everything else is returned unchanged.
    """
    observations = finding.get("observations")
    if not isinstance(observations, list):
        return finding
    hidden = {o.get("observation_id") for o in observations
              if isinstance(o, dict) and o.get("kind") in COMMUNICATION_OBSERVATION_KINDS}
    out = dict(finding)
    completeness = dict(out.get("source_completeness") or {})
    if "agent_communication" in completeness and completeness["agent_communication"] != "disabled":
        completeness["agent_communication"] = "not_authorized"
    out["source_completeness"] = completeness
    if not hidden:
        return out
    out.update(_without_observations(out, hidden))
    out["communication_redacted"] = True
    return out


def _without_observations(finding: dict[str, Any], hidden: set[Any]) -> dict[str, Any]:
    """The finding's observations and hypotheses without the hidden observations."""
    hypotheses = []
    for hypothesis in finding.get("competing_hypotheses") or []:
        supporting = [i for i in hypothesis.get("supporting_observations") or [] if i not in hidden]
        if supporting:
            hypotheses.append({**hypothesis, "supporting_observations": supporting})
    return {"observations": [o for o in finding.get("observations") or [] if o.get("observation_id") not in hidden],
            "competing_hypotheses": hypotheses}


#: Observations drawn from the person's task timeline.
TASK_OBSERVATION_KINDS = frozenset({"reported_unverified", "near_in_time_not_linked"})


def _without_unchecked_task_records(finding: dict[str, Any]) -> dict[str, Any]:
    """The finding without task records saved before timelines checked whose task it was.

    Those may be another person's work on a shared agent, and nothing saved with
    them says whose. The stored record is unchanged; opening a new finding reads
    the checked timeline.
    """
    if finding.get("task_ownership_checked") is True:
        return finding
    observations = [o for o in finding.get("observations") or [] if o.get("kind") in TASK_OBSERVATION_KINDS]
    named = {str(ref.get("id")) for o in observations for ref in o.get("evidence_refs") or []}
    named |= {str(row[key]) for row in [*(finding.get("actions") or []), *(finding.get("gaps") or []),
                                        *(o.get("basis") or {} for o in observations)] if isinstance(row, dict)
              for key in ("row_id", "task_ref", "observation_id", "related_observation_id") if row.get(key)}

    def reviewed(review: Any) -> Any:
        if not isinstance(review, dict):
            return review
        return {**review, "evidence_refs": [r for r in review.get("evidence_refs") or [] if r not in named]}

    return {
        **finding,
        **_without_observations(finding, {o.get("observation_id") for o in observations}),
        "actions": [], "gaps": [],
        "review": reviewed(finding.get("review")),
        "reviews": [reviewed(r) for r in finding.get("reviews") or []],
        "source_completeness": {**(finding.get("source_completeness") or {}),
                                "timeline": "withheld:saved_before_ownership_check"},
        "task_records_withheld": True,
    }


def build_finding(*, tenant_id: str, principal_entity_id: str, timeline: dict[str, Any],
                  lineage: Optional[dict[str, Any]], signals_by_agent: dict[str, list[dict[str, Any]]],
                  completeness: dict[str, str], communication: Optional[dict[str, Any]] = None,
                  ) -> dict[str, Any]:
    """Compose one finding (or a ``nothing_observed`` result) from the reads."""
    observations = (_risk_observations(signals_by_agent) + _lineage_observations(lineage or {})
                    + _timeline_observations(timeline)
                    + _communication_observations(communication, signals_by_agent.keys()
                                                  or _signal_agents(timeline, lineage)[0]))
    for index, observation in enumerate(observations):
        observation["observation_id"] = f"obs-{index + 1}"
    unassigned = int(timeline.get("unassigned_tasks") or 0)
    if unassigned and completeness.get("timeline") == "available":
        completeness = {**completeness, "timeline": "partial:unassigned_tasks"}
    base = {
        "contract_version": FINDING_CONTRACT_VERSION,
        "tenant_id": tenant_id,
        "principal_entity_id": principal_entity_id,
        "source_completeness": dict(sorted(completeness.items())),
        # Tasks on the person's agents that no grant ties to one person.
        "unassigned_tasks": unassigned,
        "verdict": None,
    }
    if not observations:
        return {**base, "state": "nothing_observed", "stored": False,
                "note": ("No unusual or unexplained activity was observed in these bounded reads. "
                         "This is not a clearance: an absence proves nothing, and incomplete reads are "
                         "listed in source_completeness."
                         + (f" {unassigned} {'task' if unassigned == 1 else 'tasks'} on this person's agents could not "
                            "be tied to one person and are not included." if unassigned else ""))}
    hypotheses = []
    for kind in sorted({o["kind"] for o in observations}):
        supporting = [o["observation_id"] for o in observations if o["kind"] == kind]
        for key, statement in _HYPOTHESES[kind]:
            hypotheses.append({"hypothesis_id": f"{kind}:{key}", "observation_kind": kind,
                               "statement": statement, "supporting_observations": supporting,
                               "state": "open"})
    label = "unusual" if any(o["label"] == "unusual" for o in observations) else "unexplained"
    lineage = lineage or {}
    risk = lineage.get("risk") if isinstance(lineage.get("risk"), dict) else {}
    return {
        **base,
        "state": "open",
        "label": label,
        "label_basis": ("At least one observation is unusual." if label == "unusual"
                        else "Every observation is unexplained; none is unusual."),
        "observations": observations,
        "competing_hypotheses": hypotheses,
        "lineage": {"summary": lineage.get("summary"), "linkage": lineage.get("linkage"),
                    "assessment_level": risk.get("assessment_level"), "segments": risk.get("segments")},
        "shared_infrastructure": {"common_tools": lineage.get("common_tools"),
                                  "common_providers": lineage.get("common_providers"),
                                  "wallets": lineage.get("wallets")},
        "actions": [r for r in timeline.get("rows") or [] if isinstance(r, dict)
                    and r.get("link") == "proven"][:MAX_ITEMS],
        "gaps": list(timeline.get("gaps") or [])[:MAX_ITEMS],
        "review": None,
        "reviews": [],
        "task_ownership_checked": True,
    }


def _signal_agents(timeline: dict[str, Any], lineage: Optional[dict[str, Any]]) -> tuple[list[str], bool]:
    """The bounded agent set whose Risk360 signals the finding reads.

    Timeline agents come first, then lineage agents (authority crossings, revoked,
    unresolved and active agents, then cluster samples), so an agent known only to
    the lineage engine is still read. The second value is True when the set was
    cut at ``MAX_AGENTS``; the finding then lists ``risk_signals`` as partial.
    """
    ordered: list[str] = []

    def add(agent: Any) -> None:
        if isinstance(agent, str) and agent.strip() and agent not in ordered:
            ordered.append(agent)

    for row in sorted((r for r in timeline.get("rows") or [] if isinstance(r, dict)),
                      key=lambda r: str(r.get("agent_entity_id") or "")):
        add(row.get("agent_entity_id"))
    lineage = lineage or {}
    for key in ("authority_boundary_crossings", "revoked_agents", "unresolved_agents", "active_agents"):
        for item in _items(lineage.get(key)):
            add(item.get("agent_entity_id"))
    for cluster in _items(lineage.get("clusters")):
        for agent in cluster.get("sample_agent_ids") or []:
            add(agent)
    return ordered[:MAX_AGENTS], len(ordered) > MAX_AGENTS


_REVIEW_ATTEMPTS = 5
_ERASE_PAGE = 1_000


class SuspiciousActivityFindingRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("agent_suspicious_activity_findings")


class FindingError(ValueError):
    pass


async def open_finding(tenant_id: str, principal_entity_id: str, *, opened_by: str, timeline_reads: Any,
                       lineage_service: Any = None, signal_repo: Any = None, repo: Any = None,
                       communication_reader: Any = None, communication_allowed: bool = True) -> dict[str, Any]:
    """Read, compose and (when anything was observed) store one finding.

    ``communication_allowed`` is the caller's server-derived right to agent
    communication metadata (``agent_behavior``); without it that source is not
    read and is listed as ``not_authorized``.
    """
    from actions.agent_attribution.timeline import build_agent_timeline, timeline_section_content

    principal = (principal_entity_id or "").strip()
    if not tenant_id or not principal:
        raise FindingError("principal_entity_id is required")
    completeness: dict[str, str] = {}
    timeline = timeline_section_content(await build_agent_timeline(
        tenant_id, timeline_reads, principal_entity_id=principal))
    completeness["timeline"] = timeline["state"]

    lineage: Optional[dict[str, Any]] = None
    try:
        if lineage_service is None:
            from actions.agent_lineage.service import get_service

            lineage_service = await get_service()
        lineage = await lineage_service.investigation(tenant_id, principal)
        completeness["lineage"] = "available"
    except Exception as exc:  # noqa: BLE001 - an unreadable lineage is a listed gap, not empty
        completeness["lineage"] = f"unavailable:{type(exc).__name__}"

    agents, agents_truncated = _signal_agents(timeline, lineage)
    signals_by_agent: dict[str, list[dict[str, Any]]] = {}
    try:
        if signal_repo is None:
            from intelligence.risk360.store import RiskSignalRepository

            signal_repo = RiskSignalRepository()
        for agent in agents:
            rows = await signal_repo.list_by_subject(tenant_id, "agent", agent, limit=MAX_ITEMS)
            signals_by_agent[agent] = [
                r for r in rows or [] if isinstance(r, dict) and r.get("tenant_id") == tenant_id
                and r.get("subject_kind") == "agent" and r.get("subject_id") == agent]
        completeness["risk_signals"] = "partial:agent_cap" if agents_truncated else "available"
    except Exception as exc:  # noqa: BLE001
        completeness["risk_signals"] = f"unavailable:{type(exc).__name__}"

    communication: Optional[dict[str, Any]] = None
    try:
        from config.settings import settings

        if communication_reader is None and not settings.tenant_surface_communication.agent_communications_enabled:
            completeness["agent_communication"] = "disabled"
        elif not communication_allowed:
            completeness["agent_communication"] = "not_authorized"
        else:
            if communication_reader is None:
                from actions.agent_communication.store import AgentCommunicationAnalysisRepository

                communication_reader = AgentCommunicationAnalysisRepository()
            communication = await communication_reader.latest(tenant_id)
            completeness["agent_communication"] = (
                "not_analysed" if communication is None
                else "partial:window" if communication.get("truncated") else "available")
    except Exception as exc:  # noqa: BLE001
        completeness["agent_communication"] = f"unavailable:{type(exc).__name__}"

    finding = build_finding(tenant_id=tenant_id, principal_entity_id=principal, timeline=timeline,
                            lineage=lineage, signals_by_agent=signals_by_agent, completeness=completeness,
                            communication=communication)
    if finding["state"] != "open":
        return finding
    finding_id = f"asaf_{uuid.uuid4().hex[:16]}"
    finding.update({"id": finding_id, "finding_id": finding_id, "opened_by": opened_by,
                    "opened_at": _now(), "stored": True, "review_revision": 0})
    await (repo or SuspiciousActivityFindingRepository()).insert(finding_id, finding)
    return finding


async def get_finding(tenant_id: str, finding_id: str, *, repo: Any = None) -> Optional[dict[str, Any]]:
    finding = await _stored_finding(tenant_id, finding_id, repo=repo)
    return None if finding is None else _without_unchecked_task_records(finding)


async def _stored_finding(tenant_id: str, finding_id: str, *, repo: Any = None) -> Optional[dict[str, Any]]:
    row = await (repo or SuspiciousActivityFindingRepository()).find_by_id(finding_id)
    return row if isinstance(row, dict) and row.get("tenant_id") == tenant_id else None


async def list_findings(tenant_id: str, *, principal_entity_id: Optional[str] = None, repo: Any = None,
                        limit: int = 100) -> list[dict[str, Any]]:
    filters: dict[str, Any] = {"tenant_id": tenant_id}
    if principal_entity_id:
        filters["principal_entity_id"] = principal_entity_id
    rows = await (repo or SuspiciousActivityFindingRepository()).find_many(filters=filters, limit=limit)
    return sorted((_without_unchecked_task_records(r) for r in rows if r.get("tenant_id") == tenant_id
                   and (not principal_entity_id or r.get("principal_entity_id") == principal_entity_id)),
                  key=lambda r: r.get("opened_at") or "", reverse=True)


async def review_finding(tenant_id: str, finding_id: str, *, conclusion: str, reviewer: str,
                         evidence_refs: Optional[list[str]] = None, note: str = "",
                         repo: Any = None) -> dict[str, Any]:
    """Record a reviewer's conclusion. The observations and hypotheses never change."""
    repo = repo or SuspiciousActivityFindingRepository()
    finding = await _stored_finding(tenant_id, finding_id, repo=repo)
    if finding is None:
        raise LookupError("finding not found")
    if conclusion not in CONCLUSIONS:
        raise FindingError(f"conclusion must be one of {list(CONCLUSIONS)}")
    if not reviewer:
        raise FindingError("a conclusion must name its reviewer")
    refs = [str(r).strip() for r in (evidence_refs or []) if str(r).strip()][:25]
    if conclusion in EVIDENCED_CONCLUSIONS and not refs:
        raise FindingError(f"concluding {conclusion} needs at least one evidence reference")
    review = {
        "conclusion": conclusion, "reviewer": reviewer, "reviewed_at": _now(),
        "evidence_refs": refs, "note": note[:2000],
        "claim_state": "reviewer_asserted" if conclusion in EVIDENCED_CONCLUSIONS else "reviewed",
        "observations_changed": False,
    }
    # Append under compare-and-set on ``review_revision``: two reviewers who
    # read the same finding cannot both write, so no conclusion is lost.
    for _ in range(_REVIEW_ATTEMPTS):
        revision = int(finding.get("review_revision") or 0)
        updated = {
            **finding,
            "reviews": [*(finding.get("reviews") or []), review][-MAX_ITEMS:],
            "review": review,
            "state": "open" if conclusion == "needs_more_evidence" else "concluded",
            "review_revision": revision + 1,
        }
        if await repo.replace_if_matches(finding_id, updated, tenant_id,
                                         {"review_revision": revision}):
            return _without_unchecked_task_records(updated)
        finding = await _stored_finding(tenant_id, finding_id, repo=repo)
        if finding is None:
            raise LookupError("finding not found")
    raise FindingError("the finding changed while saving the conclusion; retry")


async def erase_findings(tenant_id: str, refs: Any, *, repo: Any = None) -> int:
    """DSR: delete findings about an erased principal or naming an erased agent."""
    wanted = {str(r) for r in (refs or []) if r}
    if not wanted:
        return 0
    repo = repo or SuspiciousActivityFindingRepository()
    # Read every page first, then delete, so deletions never shift the pages.
    doomed: list[str] = []
    offset = 0
    while True:
        page = await repo.find_many(filters={"tenant_id": tenant_id}, limit=_ERASE_PAGE,
                                    offset=offset, sort_by="id", sort_order="asc")
        for finding in page:
            if finding.get("tenant_id") != tenant_id:
                continue
            named = {finding.get("principal_entity_id")} | {
                agent for o in finding.get("observations") or [] for agent in o.get("agents") or []} | {
                row.get("agent_entity_id") for row in finding.get("actions") or [] if isinstance(row, dict)}
            if named & wanted:
                doomed.append(finding["id"])
        if len(page) < _ERASE_PAGE:
            break
        offset += _ERASE_PAGE
    deleted = 0
    for finding_id in doomed:
        if await repo.delete(finding_id):
            deleted += 1
    return deleted


__all__ = [
    "CONCLUSIONS", "FINDING_CONTRACT_VERSION", "FindingError", "LABELS",
    "SuspiciousActivityFindingRepository", "build_finding", "erase_findings", "get_finding",
    "list_findings", "open_finding", "redact_communication", "review_finding",
]
