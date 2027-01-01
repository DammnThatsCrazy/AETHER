"""Agent ↔ agent communication in the 360 frames (WO-15 3.8 projections).

One bounded, tenant-scoped read module that three providers attach, under the
key ``agentToAgent``, to the sections their surfaces' slots bind (see
:func:`attach`):

* **Agent 360** and **Communication 360** (agent subject): the agent's peer
  contacts — who it messaged and who messaged it, per channel and decode
  state — plus the swarms and contact assessments from the latest structural
  analysis. Rows join only through the canonical Agent id the crosswalk
  resolved; an unresolved runtime ref never joins.
* **Execution 360** (execution or workflow-run subject): the run's sequence of
  messages and tool calls, in time order, as observed.
* **Communication 360** (message subject, the observation id): the message
  detail — source evidence metadata, whether a body and cached translations
  exist, and labelled interpretations. The original and translated text are
  never in a projection; they open through the audited ``agent_payload``
  render route.

Everything is metadata only. When ``FEATURE_AGENT_COMMUNICATIONS`` is off the
view says ``disabled`` and reads nothing; a failed read says ``unavailable``,
never empty.
"""
from __future__ import annotations

import logging
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any, Optional
from shared.common.all_rows import ALL_ROWS

logger = logging.getLogger("aether.agent_communication.projection")

MAX_ROWS = 500
#: Newest observations scanned to find messages *received* by an agent.
RECEIVED_SCAN = 2_000
MAX_EVIDENCE = 5
CONTENT_POLICY = "metadata_only; bodies and translations open through the audited agent_payload render route"
RENDER_ROUTE = "/v1/agent-communications/observations/{observation_id}/render"


def _enabled() -> bool:
    from config.settings import settings

    return bool(settings.tenant_surface_communication.agent_communications_enabled)


def _disabled() -> dict[str, Any]:
    return {"state": "disabled", "reason": "FEATURE_AGENT_COMMUNICATIONS is off; nothing was read",
            "contentPolicy": CONTENT_POLICY}


def _unavailable(exc: Exception) -> dict[str, Any]:
    logger.warning("agent_communication_projection_read_failed: %s", type(exc).__name__)
    return {"state": "unavailable", "reason": f"read_failed:{type(exc).__name__}", "contentPolicy": CONTENT_POLICY}


def _evidence(row: dict[str, Any]) -> dict[str, Any]:
    return {"id": row["observation_id"], "type": "event", "source": "agent_communication_observations",
            "observedAt": row.get("occurred_at")}


def _repos(observations: Any, analyses: Any) -> tuple[Any, Any]:
    from actions.agent_communication.store import (
        AgentCommunicationAnalysisRepository,
        AgentCommunicationObservationRepository,
    )

    return (observations or AgentCommunicationObservationRepository(),
            analyses or AgentCommunicationAnalysisRepository())


def _peer_of(row: dict[str, Any], agent_id: str, *, sent: bool) -> list[tuple[str, Optional[str]]]:
    """``[(peer display ref, peer canonical id or None)]`` for one row."""
    res = row.get("resolution") or {}
    if sent:
        out = []
        for r in res.get("recipients") or []:
            if r.get("status") == "not_agent":
                continue
            canonical = r.get("canonical_agent_entity_id") if r.get("status") == "resolved" else None
            out.append((canonical or r.get("ref"), canonical))
        return out
    sender = res.get("sender") or {}
    canonical = sender.get("canonical_agent_entity_id") if sender.get("status") == "resolved" else None
    return [(canonical or row.get("sender"), canonical)]


async def agent_view(tenant_id: str, agent_entity_id: Optional[str], *, limit: int = 200,
                     historical: bool = False, observations: Any = None, analyses: Any = None) -> dict[str, Any]:
    """Peer contacts, channels and decode states for one canonical Agent."""
    if not _enabled():
        return _disabled()
    if historical:
        return {"state": "unknown", "reason": "agent communication projects the current bounded read only; "
                "a historical time range was requested, so it was not read", "contentPolicy": CONTENT_POLICY}
    if not agent_entity_id:
        return {"state": "unknown", "reason": "agent identity unresolved; agent communication was not read",
                "contentPolicy": CONTENT_POLICY}
    limit = min(max(limit, 1), MAX_ROWS)
    observations, analyses = _repos(observations, analyses)
    try:
        sent_rows = await observations.list_for_tenant(
            tenant_id, filters={"sender_agent_entity_id": agent_entity_id}, limit=limit + 1)
        scanned = await observations.list_for_tenant(tenant_id, limit=RECEIVED_SCAN)
        analysis = await analyses.latest(tenant_id)
    except Exception as exc:  # noqa: BLE001 - a failed read is reported, never empty
        return _unavailable(exc)
    sent = [r for r in sent_rows if r.get("tenant_id") == tenant_id
            and r.get("sender_agent_entity_id") == agent_entity_id][:limit]
    received = [r for r in scanned if r.get("tenant_id") == tenant_id
                and agent_entity_id in (r.get("recipient_agent_entity_ids") or [])][:limit]
    truncated = len(sent_rows) > limit or len(scanned) >= RECEIVED_SCAN or len(received) >= limit

    peers: dict[str, dict[str, Any]] = {}
    candidates: dict[str, list[dict[str, Any]]] = {}  # every row per peer, both directions
    channels: Counter = Counter()
    decode: Counter = Counter()
    languages: Counter = Counter()
    tools: Counter = Counter()
    for rows, is_sent in ((sent, True), (received, False)):
        for row in rows:
            channels[row.get("channel") or "unknown"] += 1
            decode[row.get("decode_state") or "unknown"] += 1
            if row.get("language"):
                languages[row["language"]] += 1
            if is_sent and row.get("channel") == "tool_call":
                for rec in row.get("recipients") or []:
                    if str(rec).startswith("tool:"):
                        tools[rec[5:]] += 1
            for peer, canonical in _peer_of(row, agent_entity_id, sent=is_sent):
                if not peer or peer == agent_entity_id:
                    continue
                entry = peers.setdefault(peer, {
                    "peer": peer, "peerAgentEntityId": canonical, "peerResolved": canonical is not None,
                    "sent": 0, "received": 0, "channels": Counter(), "decodeStates": Counter(),
                    "firstAt": None, "lastAt": None, "evidenceRefs": []})
                entry["sent" if is_sent else "received"] += 1
                entry["channels"][row.get("channel") or "unknown"] += 1
                entry["decodeStates"][row.get("decode_state") or "unknown"] += 1
                at = row.get("occurred_at")
                if at and (entry["firstAt"] is None or at < entry["firstAt"]):
                    entry["firstAt"] = at
                if at and (entry["lastAt"] is None or at > entry["lastAt"]):
                    entry["lastAt"] = at
                candidates.setdefault(peer, []).append(row)

    # Newest first across both directions, then capped: evidenceRefs[0] is the
    # message behind lastAt whichever way it went.
    for peer, entry in peers.items():
        newest = sorted(candidates.get(peer, []),
                        key=lambda r: (r.get("occurred_at") or "", r.get("observation_id") or ""), reverse=True)
        seen: set[str] = set()
        for row in newest:
            oid = str(row.get("observation_id") or "")
            if oid in seen:
                continue
            seen.add(oid)
            entry["evidenceRefs"].append(_evidence(row))
            if len(entry["evidenceRefs"]) >= MAX_EVIDENCE:
                break
    contacts = {(c.get("sender_agent_entity_id"), c.get("recipient_agent_entity_id") or c.get("recipient")): c
                for c in (analysis or {}).get("contacts") or []}
    peer_list = []
    for entry in sorted(peers.values(), key=lambda e: (-(e["sent"] + e["received"]), e["peer"])):
        assessment = contacts.get((agent_entity_id, entry["peer"]))
        peer_list.append({
            **entry, "channels": dict(sorted(entry["channels"].items())),
            "decodeStates": dict(sorted(entry["decodeStates"].items())),
            "contactAssessment": None if assessment is None else {
                k: assessment.get(k) for k in ("authority", "coverage", "off_roster", "roster_evidence_ref",
                                               "initiation_evidence_ref", "root_run_id")},
        })
    # Swarm members are runtime refs: match them against this Agent's own refs.
    own_refs = {r.get("sender") for r in sent} | {
        e.get("ref") for r in received for e in (r.get("resolution") or {}).get("recipients") or []
        if e.get("canonical_agent_entity_id") == agent_entity_id}
    swarms = [{k: s.get(k) for k in ("swarm_id", "basis", "members", "signals", "root_run_id")}
              for s in (analysis or {}).get("swarms") or [] if own_refs & set(s.get("members") or [])]
    rows = sent + received
    state = "missing" if not rows else "degraded" if truncated else "available"
    return {
        "state": state,
        "agentEntityId": agent_entity_id,
        "binding": "exact_crosswalk_canonical_agent",
        "counts": {"sent": len(sent), "received": len(received), "peers": len(peer_list)},
        "peers": peer_list[:limit],
        "channels": dict(sorted(channels.items())),
        "decodeStates": dict(sorted(decode.items())),
        "languages": dict(sorted(languages.items())),
        "toolCalls": dict(sorted(tools.items())),
        "swarms": swarms,
        "analysisRunId": (analysis or {}).get("analysis_run_id"),
        "truncated": truncated,
        "contentPolicy": CONTENT_POLICY,
        "reason": (
            "no agent communication joins this canonical Agent" if not rows
            else "bounded read: newest messages sent, and messages received within the newest "
                 f"{RECEIVED_SCAN} observations" if truncated
            else "messages joined through the exact crosswalk canonical Agent id"),
    }


async def run_view(tenant_id: str, run_id: Optional[str], *, limit: int = 200,
                   observations: Any = None, start: Optional[datetime] = None,
                   end: Optional[datetime] = None) -> dict[str, Any]:
    """The run's messages and tool calls in time order (Execution 360).

    With ``start`` / ``end`` only messages whose event time lies inside the
    window are shown; an undated message is left out and marks the view
    degraded, as is a window read that hit the row bound.
    """
    if not _enabled():
        return _disabled()
    if not run_id:
        return {"state": "unknown", "reason": "no run id", "contentPolicy": CONTENT_POLICY}
    limit = min(max(limit, 1), MAX_ROWS)
    windowed = start is not None or end is not None
    observations, _ = _repos(observations, None)
    try:
        rows = await observations.list_for_tenant(tenant_id, filters={"run_id": run_id},
                                                  limit=(MAX_ROWS if windowed else limit) + 1, sort_order="asc")
    except Exception as exc:  # noqa: BLE001
        return _unavailable(exc)
    rows = [r for r in rows if r.get("tenant_id") == tenant_id and r.get("run_id") == run_id]
    undated = read_capped = False
    if windowed:
        from shared.temporal.instant import coerce_utc_lenient

        read_capped = len(rows) > MAX_ROWS
        inside = []
        for r in rows:
            at = coerce_utc_lenient(r.get("occurred_at"))
            if at is None:
                undated = True
            elif (start is None or at >= start) and (end is None or at <= end):
                inside.append(r)
        rows = inside
    truncated = len(rows) > limit or read_capped or undated
    rows = sorted(rows, key=lambda r: (str(r.get("occurred_at")), r["observation_id"]))[:limit]
    steps = [{
        "observationId": r["observation_id"], "occurredAt": r.get("occurred_at"), "channel": r.get("channel"),
        "transport": r.get("transport"), "sender": r.get("sender"),
        "senderAgentEntityId": r.get("sender_agent_entity_id"), "recipients": list(r.get("recipients") or []),
        "tool": next((x[5:] for x in r.get("recipients") or [] if str(x).startswith("tool:")), None),
        "delegationId": r.get("delegation_id"), "taskId": r.get("task_id"),
        "payloadKind": r.get("payload_kind"), "decodeState": r.get("decode_state"),
        "opaqueReason": r.get("opaque_reason"), "language": r.get("language"),
        "resourceRef": r.get("resource_ref"), "resourceOperation": r.get("resource_operation"),
        "evidenceRef": _evidence(r),
    } for r in rows]
    return {
        "state": ("missing" if not steps and not truncated else "degraded" if truncated else "available"),
        "runId": run_id, "count": len(steps), "steps": steps, "truncated": truncated,
        "contentPolicy": CONTENT_POLICY,
        "window": ({"from": start.isoformat() if start else None, "to": end.isoformat() if end else None,
                    "undated_excluded": undated} if windowed else None),
        "reason": ("no agent communication carries this run id" + (" inside the window" if windowed else "")
                   if not steps else "observations carrying this exact run id, in event-time order"),
    }


async def message_view(tenant_id: str, observation_id: str, *, observations: Any = None,
                       interpretations: Any = None, translations: Any = None) -> dict[str, Any]:
    """One message's detail without its body (Communication 360, message subject)."""
    if not _enabled():
        return _disabled()
    from actions.agent_communication.store import AgentCommunicationInterpretationRepository
    from actions.agent_communication.translation import TranslationCacheRepository

    observations, _ = _repos(observations, None)
    try:
        row = await observations.find_by_id(observations.row_id(tenant_id, observation_id))
        if not row or row.get("tenant_id") != tenant_id:
            return {"state": "missing", "reason": "no agent communication observation with this id",
                    "contentPolicy": CONTENT_POLICY}
        interps = await (interpretations or AgentCommunicationInterpretationRepository()).for_observation(
            tenant_id, observation_id)
        cache = translations or TranslationCacheRepository()
        cached = await cache.find_many(filters={"tenant_id": tenant_id, "payload_digest": row.get("payload_digest")},
                                       limit=ALL_ROWS) if row.get("payload_digest") else []
    except Exception as exc:  # noqa: BLE001
        return _unavailable(exc)
    return {
        "state": "available",
        "observationId": observation_id,
        "sourceEvidence": {k: row.get(k) for k in (
            "occurred_at", "sender", "recipients", "channel", "transport", "recipient_scope", "run_id",
            "parent_run_id", "delegation_id", "task_id", "payload_kind", "decode_state", "opaque_reason",
            "payload_digest", "fingerprint", "declared_runtime", "declared_model", "declared_source",
            "declaration_claim_state", "language", "language_confidence", "resource_ref", "resource_operation",
            "tenant_surface_id")},
        "resolution": row.get("resolution"),
        "bodyStored": bool(row.get("payload_stored")),
        "bodyRetention": row.get("payload_retention"),
        "translationsCached": sorted({t.get("target_language") for t in cached if t.get("tenant_id") == tenant_id
                                      and t.get("target_language")}),
        "interpretations": [{k: i.get(k) for k in ("interpretation_id", "method", "method_version", "statement",
                                                   "confidence", "evidence_refs", "evidence_count", "layer",
                                                   "review_state")} for i in interps],
        "layers": {"source_evidence": "sourceEvidence", "decoded_content": RENDER_ROUTE.format(
            observation_id=observation_id), "interpretation": "interpretations"},
        "evidenceRef": _evidence(row),
        "contentPolicy": CONTENT_POLICY,
    }


#: Section states an evidenced agent-to-agent view may lift: the provider read
#: nothing of its own there, so the view is the section's only content.
_LIFTABLE = frozenset({"empty", "missing", "unknown"})
_SHOWN = frozenset({"available", "degraded"})


def _view_evidence(view: dict[str, Any]) -> bool:
    if isinstance(view.get("evidenceRef"), dict):
        return True
    if any(isinstance(s.get("evidenceRef"), dict) for s in view.get("steps") or []):
        return True
    return any(p.get("evidenceRefs") for p in view.get("peers") or [])


COMMUNICATION_CAPABILITY = "agent_communication"


def communication_authorized(context: Any, tenant_id: str, projection_id: str, subject: Any) -> bool:
    """True when the frame carries a server-derived ``agent_communication`` read
    decision for exactly this tenant, projection and subject."""
    return any(
        auth.capabilityKey == COMMUNICATION_CAPABILITY
        and auth.policyState == "allowed"
        and auth.tenantId == tenant_id
        and auth.targetProjectionId == projection_id
        and auth.sourceSubject.kind == subject.kind
        and auth.sourceSubject.id == subject.id
        for auth in getattr(context, "experience360ReadAuthorizations", None) or ()
    )


def not_authorized() -> dict[str, Any]:
    """The view an unauthorized frame carries (the disabled view while the intake is off)."""
    if not _enabled():
        return _disabled()
    return {"state": "suppressed", "reason": "agent communication requires the agent communication read "
            "permission; it was not read", "contentPolicy": CONTENT_POLICY}


def attach(sections: list[Any], view: dict[str, Any], *,
           section_ids: tuple[str, ...] = ("interactions",)) -> None:
    """Add ``view`` under ``agentToAgent`` to each named section the result carries.

    A frame shows a section's content only when the section is ``available``,
    so a section the provider left ``empty``, ``missing`` or ``unknown`` takes
    the view's state when the view is ``available`` or ``degraded`` and cites
    evidence. A section the provider read itself keeps its own state. When the
    result carries none of the named sections and the view has something to
    show, the first named section is added holding only the view. A disabled,
    unknown or missing view is attached where a section exists and never adds
    or lifts one.
    """
    from shared.intelligence_projections.contracts import ProjectionSection

    shown = view.get("state") in _SHOWN and _view_evidence(view)
    found = False
    for section in sections:
        if getattr(section, "id", None) not in section_ids:
            continue
        found = True
        if section.content is None:
            section.content = {}
        if not isinstance(section.content, dict):
            continue
        section.content["agentToAgent"] = view
        if shown and section.state in _LIFTABLE:
            section.state = view["state"]
    if not found and shown:
        sections.append(ProjectionSection(
            id=section_ids[0], state=view["state"], title="Agent-to-agent communication",
            content={"agentToAgent": view},
            warnings=[view["reason"]] if view.get("reason") and view["state"] == "degraded" else []))


#: Most observations one slot claim cites.
MAX_CLAIM_REFS = 25


def _view_refs(view: dict[str, Any], channels: Optional[frozenset[str]]) -> list[dict[str, Any]]:
    refs: list[dict[str, Any]] = []
    if isinstance(view.get("evidenceRef"), dict):
        channel = (view.get("sourceEvidence") or {}).get("channel")
        if channels is None or channel in channels:
            refs.append(view["evidenceRef"])
    for step in view.get("steps") or []:
        if isinstance(step.get("evidenceRef"), dict) and (channels is None or step.get("channel") in channels):
            refs.append(step["evidenceRef"])
    if channels is None:
        for peer in view.get("peers") or []:
            refs.extend(e for e in peer.get("evidenceRefs") or [] if isinstance(e, dict))
    seen: set[str] = set()
    out = []
    for ref in refs:
        if ref["id"] not in seen:
            seen.add(ref["id"])
            out.append(ref)
    return out[:MAX_CLAIM_REFS]


def slot_claims(view: dict[str, Any], subject: Any, slot_ids: tuple[str, ...], *,
                channels: Optional[frozenset[str]] = None) -> list[Any]:
    """One ``observed`` claim, routed to ``slot_ids``, citing the view's observations.

    Required slots on a source-aligned surface show a section only with a
    provider claim routed to them. The claim states only what was observed
    (observations exist and join this subject); it never states what a message
    meant, that a contact was authorised, or who wrote a payload. ``channels``
    narrows the cited observations (a tool-call slot cites tool calls only).
    Nothing is claimed for a view that is not ``available`` or ``degraded``.
    """
    if view.get("state") not in _SHOWN or not slot_ids:
        return []
    refs = _view_refs(view, channels)
    if not refs:
        return []
    from shared.contracts_models.epistemic import EpistemicStatus
    from shared.intelligence_projections.contracts import ClaimEnvelope, EvidenceRef

    what = "tool-call" if channels == frozenset({"tool_call"}) else "agent communication"
    return [ClaimEnvelope(
        id=f"agent-communication.{subject.kind}.{subject.id}.{'-'.join(slot_ids)}"[:256],
        kind="agent_communication_observed",
        subject=subject,
        evidenceRefs=[EvidenceRef.model_validate(ref) for ref in refs],
        claims=[
            f"{len(refs)} {what} observation(s) are recorded for this exact subject"
            + (" (the newest cited)" if len(refs) >= MAX_CLAIM_REFS else "") + ".",
            "Observation only: what a message meant, whether a contact was authorised and who wrote a "
            "payload are not established by this claim.",
        ],
        claimState=EpistemicStatus.OBSERVED,
        domainSlotIds=list(slot_ids),
    )]


__all__ = ["COMMUNICATION_CAPABILITY", "agent_view", "attach", "communication_authorized", "message_view",
           "not_authorized", "run_view", "slot_claims"]
