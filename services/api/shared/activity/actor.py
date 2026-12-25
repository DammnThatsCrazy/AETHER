"""Who did an activity, for whom, and whether a person or automation did it.

Every behavioural surface used to count "events" without saying who acted.
This is the one actor block they share, derived on the server from what the
server can stand behind:

* ``performer``: the agent when the event carries the server-validated
  deployment marker (``validated_agent_deployment``), otherwise the person's
  SDK identity.
* ``principal``: whom the activity was for. For an agent, the person the
  event is about; for a person acting directly, themselves.
* ``executionIdentity``: the deployment for an agent, the session for a
  person.
* ``delegationRef``, ``initiator``, ``authorizer``, ``beneficiary``: only
  what a server-validated source supplies; a client claim is reported under
  ``sourceReported`` and never promoted.
* ``automation``: ``automated`` (a validated agent), ``human`` (an SDK
  session with no agent claim), ``unknown`` (an agent is claimed but not
  validated, or nothing identifies the actor). ``assisted`` is part of the
  vocabulary but is not derived yet: it needs a human approval joined to the
  agent's execution.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional

AUTOMATION_CLASSES: tuple[str, ...] = ("human", "automated", "assisted", "unknown")
ACTOR_BLOCK_VERSION = "actor.v1"

#: Client-side context keys that claim an agent (never trusted on their own).
_AGENT_CLAIM_KEYS = ("agentDeployment", "agent_deployment", "agent", "agentId", "agent_id")


def _text(value: Any) -> Optional[str]:
    if isinstance(value, str) and value.strip() and len(value) <= 256:
        return value.strip()
    return None


#: The only fields of a client's agent claim that are kept, and only after the
#: analytics safety filter (emails and IPs dropped, URLs stripped of query,
#: fragment and credentials, strings bounded). Anything else in the claim is
#: discarded: the actor block is persisted next to the filtered properties and
#: must not carry back what that filter removed.
_AGENT_CLAIM_FIELDS = (
    "id", "agentId", "agent_id", "deploymentId", "deployment_id", "name",
    "version", "provider", "model", "namespace", "kind",
)


def _safe_claim(claim: Mapping[str, Any]) -> dict[str, Any]:
    from ingestion.ingestion.workers import safe_analytics_properties

    allowed = {k: claim[k] for k in _AGENT_CLAIM_FIELDS if k in claim}
    return safe_analytics_properties(allowed)


def _agent_claim(payload: Mapping[str, Any]) -> tuple[bool, dict[str, Any]]:
    """Whether the client claims an agent, and the claim's safe fields.

    The two are kept apart: the filter decides what may be stored, never
    whether an agent was claimed. A claim whose every field is filtered out
    (an email as its id, say) is still a claim, so the event stays
    ``unknown`` rather than falling through to ``human``.
    """
    for container in (payload.get("context"), payload.get("properties")):
        if not isinstance(container, Mapping):
            continue
        for key in _AGENT_CLAIM_KEYS:
            value = container.get(key)
            if isinstance(value, Mapping) and value:
                return True, _safe_claim(value)
            if _text(value):
                return True, _safe_claim({"id": _text(value)})
    return False, {}


def actor_block(payload: Mapping[str, Any], *, validated_marker: Optional[Mapping[str, Any]] = None) -> dict[str, Any]:
    """The actor block for one validated event payload.

    ``validated_marker`` is the sanitized server marker
    (``ingestion.ingestion.workers._validated_agent_deployment_marker``); pass
    ``None`` when the event has none.
    """
    person = _text(payload.get("user_id")) or _text(payload.get("anonymous_id"))
    person_ref = {"kind": "person", "sdkId": person} if person else None
    session = _text(payload.get("session_id"))
    claimed, claim = _agent_claim(payload)
    block: dict[str, Any] = {
        "version": ACTOR_BLOCK_VERSION,
        "performer": None,
        "principal": None,
        "initiator": None,
        "authorizer": None,
        "beneficiary": None,
        "executionIdentity": None,
        "delegationRef": None,
        "automation": "unknown",
        "basis": None,
        "sourceReported": {"agent": claim} if claimed else {},
    }
    if validated_marker and _text(validated_marker.get("agent_id")):
        deployment = _text(validated_marker.get("deployment_id"))
        block.update({
            "performer": {"kind": "agent", "agentId": _text(validated_marker.get("agent_id")),
                          "deploymentId": deployment},
            "principal": person_ref,
            "beneficiary": person_ref,
            "executionIdentity": {"kind": "agent_deployment", "id": deployment,
                                  "attested": validated_marker.get("attested") is True},
            "automation": "automated",
            "basis": "validated_agent_deployment",
        })
        return block
    if claimed:
        # An agent is claimed but the registry did not validate it: who acted
        # is unknown, and the person is not assumed to have acted.
        block.update({"principal": person_ref, "basis": "unvalidated_agent_claim"})
        return block
    if person_ref:
        block.update({
            "performer": person_ref,
            "principal": person_ref,
            "initiator": person_ref,
            "beneficiary": person_ref,
            "executionIdentity": {"kind": "session", "id": session} if session else None,
            "automation": "human",
            "basis": "sdk_session",
        })
        return block
    block["basis"] = "no_actor_identity"
    return block


def summarize_actors(rows: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Counts by automation class over rows that carry an ``actor`` block.

    Rows written before the block existed count as ``not_recorded``, never as
    human.
    """
    counts = {cls: 0 for cls in AUTOMATION_CLASSES}
    counts["not_recorded"] = 0
    agents: set[str] = set()
    for row in rows:
        actor = row.get("actor") if isinstance(row, Mapping) else None
        if not isinstance(actor, Mapping):
            counts["not_recorded"] += 1
            continue
        cls = actor.get("automation")
        counts[cls if cls in AUTOMATION_CLASSES else "unknown"] += 1
        performer = actor.get("performer")
        if isinstance(performer, Mapping) and performer.get("kind") == "agent" and performer.get("agentId"):
            agents.add(str(performer["agentId"]))
    return {"byAutomation": counts, "distinctAgents": len(agents), "total": len(rows)}


__all__ = ["ACTOR_BLOCK_VERSION", "AUTOMATION_CLASSES", "actor_block", "summarize_actors"]
