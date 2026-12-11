"""The WO-13 agent timeline as its own 360 projection section.

Profile 360 (for a person, across their agents) and Agent 360 (for one
canonical agent) both emit an ``agent_timeline`` section built here. The
section's state is the timeline's own state, so an Experience360 frame shows it
whenever the timeline is readable, whatever the state of its sibling sections.

The section carries an evidence reference for each proven row (a task
registered with a signed token, or a record linked to it by an exact reference,
correlation token or signed request) and one observed claim routed to the slot
that binds the section. Reported, candidate and near-in-time rows are shown but
are never evidence.
"""

from __future__ import annotations

from typing import Any

AGENT_TIMELINE_SECTION = "agent_timeline"
EVIDENCE_SOURCE = "agent_correlation"
CLAIM_KIND = "agent_attribution_timeline"
_SECTION_STATES = {"available", "degraded", "empty", "not_applicable", "suppressed", "unknown"}
_CLAIMABLE_STATES = {"available", "degraded"}


def _evidence(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    refs: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("link") != "proven":
            continue
        ref = row.get("observation_id") or row.get("task_ref")
        if not isinstance(ref, str) or not ref:
            continue
        evidence = {"id": f"{EVIDENCE_SOURCE}:{ref}", "type": "event", "source": EVIDENCE_SOURCE}
        if isinstance(row.get("occurred_at"), str):
            evidence["observedAt"] = row["occurred_at"]
        refs.setdefault(evidence["id"], evidence)
    return list(refs.values())


def agent_timeline_section(content: dict[str, Any], subject: Any, slot_id: str) -> tuple[Any, list[Any]]:
    """``(ProjectionSection, claims)`` for timeline content or a gate result.

    ``content`` is what :func:`read_attribution_timeline` returns, or a gate
    result such as ``{"state": "suppressed", "reason": ...}``.
    """
    from graph.operational_intelligence.models import EvidenceRef
    from shared.contracts_models.epistemic import EpistemicStatus
    from shared.intelligence_projections.contracts import ClaimEnvelope, ProjectionSection

    state = content.get("state") if isinstance(content, dict) else None
    if state not in _SECTION_STATES:
        state = "unknown"
    evidence = _evidence(content.get("rows") or []) if state in _CLAIMABLE_STATES else []
    body = {**content, "state": state, "evidence": evidence}
    claims = []
    if evidence:
        claims.append(ClaimEnvelope(
            id=f"agent_timeline.{subject.kind}.{subject.id}",
            kind=CLAIM_KIND,
            subject=subject,
            evidenceRefs=[EvidenceRef.model_validate(ref) for ref in evidence],
            claims=["Records linked by an exact reference, correlation token or signed request to "
                    "tasks of agents bound to this subject."],
            claimState=EpistemicStatus.OBSERVED,
            domainSlotIds=[slot_id],
        ))
    section = ProjectionSection(
        id=AGENT_TIMELINE_SECTION,
        state=state,  # type: ignore[arg-type]
        title="Agent timeline: proven links, candidates and gaps",
        content=body,
    )
    return section, claims


__all__ = ["AGENT_TIMELINE_SECTION", "agent_timeline_section"]
