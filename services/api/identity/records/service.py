"""Entity Record and Relationship Record (C5).

A Record is one read over everything Aether knows about a subject (or a pair of
subjects): identity, relationships, communications, journeys, delegation,
lineage, value, risk and outcomes, plus the activity attributed to it. It owns no
truth. Each section is a slot set from an already-governed 360 frame (built by
the shared frame runtime, which authorizes every slot), copied with its state,
evidence, freshness, quality and limitations; a section that cannot be read says
why. Nothing is inferred to fill a gap.

Activity keeps the actual actor. For an entity it is split into:

* ``direct``: the entity acted itself (its observed sessions and activity);
* ``delegated``: agents directly attributed to the entity acted (lineage depth 1);
* ``downstream``: agents those agents spawned or delegated to acted (depth >= 2).

For an agent subject the same split runs over its own lineage: its own runs,
its children's, and deeper descendants'. Every activity row names the acting
agent, how it is attributed (verified / inferred / ...) and through whom.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional

FrameBuilder = Callable[[str, str, str, list[str]], Awaitable[Optional[dict[str, Any]]]]

#: (section, surface, slots) for an entity subject.
ENTITY_SECTIONS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("identity", "profile360", ("identity_spine", "known_unknown_resolution")),
    ("relationships", "profile360", ("relationships", "syndicates")),
    ("communications", "profile360", ("communications",)),
    ("journeys", "profile360", ("journey_participation",)),
    ("delegation", "profile360", ("agent_delegations",)),
    ("value", "value360", ("value_summary", "conversion_inventory", "attribution_credits")),
    ("outcomes", "value360", ("measured_outcomes",)),
    ("risk", "risk360", ("risk_summary", "policy_flags")),
)

#: (section, surface, slots) for an agent subject.
AGENT_SECTIONS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("identity", "agent360", ("identity", "owner_delegator")),
    ("delegation", "agent360", ("authority_envelope", "delegation_chain", "policy_boundary")),
    ("lineage", "agent360", ("spawned_agents",)),
    ("communications", "agent360", ("communications",)),
    ("execution", "agent360", ("execution_history", "tool_usage")),
    ("value", "agent360", ("economic_cost_and_settlement",)),
    ("outcomes", "agent360", ("business_outcomes",)),
    ("risk", "agent360", ("risk_summary",)),
)

#: (section, surface, slots) for a relationship pair (subject ``a::b``).
RELATIONSHIP_SECTIONS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("relationship_graph", "social360", ("relationship_map", "multi_hop_paths", "trust_edges")),
    ("influence", "social360", ("influence_paths", "propagation")),
    ("risk", "risk360", ("risk_summary", "propagation_paths")),
)

ACTIVITY_PAGE = 25


#: The Records in the 360 catalog (WO-06): each is a read composed from the
#: listed surfaces' slots, per subject kind. Listed by ``GET /v1/experience360/catalog``.
RECORD_DEFINITIONS: tuple[dict[str, Any], ...] = (
    {"id": "entity_record", "route": "GET /v1/profile/{entity_id}/record",
     "accessCapability": "records.entity.read",
     "subjectKinds": {"entity": ENTITY_SECTIONS, "agent": AGENT_SECTIONS},
     "activity": "direct / delegated / downstream, with actor, through_agent_id and acting_for"},
    {"id": "relationship_record", "route": "GET /v1/relationships/{source_entity_id}/{target_entity_id}/record",
     "accessCapability": "records.relationship.read",
     "subjectKinds": {"relationship": RELATIONSHIP_SECTIONS},
     "activity": "grants both ways and lineage attribution between the pair"},
)


def record_catalog() -> list[dict[str, Any]]:
    """Catalog entries for the Records: route, capability and composed slots per kind."""
    return [
        {
            "id": d["id"],
            "route": d["route"],
            "accessCapability": d["accessCapability"],
            "activity": d["activity"],
            "subjectKinds": {
                kind: [{"section": section, "surfaceId": surface, "slotIds": list(slots)}
                       for section, surface, slots in sections]
                for kind, sections in d["subjectKinds"].items()
            },
        }
        for d in RECORD_DEFINITIONS
    ]



_SLOT_KEYS = ("id", "requirement", "state", "content", "evidenceRefs", "freshness", "quality",
              "policyDisposition", "actorAttribution", "limitations", "reasonCodes")
_READY_STATES = frozenset({"ready", "available", "complete"})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _section_state(slots: list[dict[str, Any]]) -> str:
    states = {str(s.get("state")) for s in slots}
    if not states:
        return "unavailable"
    if states <= _READY_STATES:
        return "ready"
    if states & _READY_STATES or states & {"partial", "truncated"}:
        return "partial"
    return sorted(states)[0]


def _is_rights_denial(exc: BaseException) -> bool:
    """A WO-01 rights refusal (``RightsRestricted`` or its 403 ``rights_restricted``)."""
    from tenancy.rights_authority.projection_shadow import RightsRestricted

    if isinstance(exc, RightsRestricted):
        return True
    detail = getattr(exc, "detail", None)
    return getattr(exc, "status_code", None) == 403 and isinstance(detail, dict) \
        and detail.get("code") == "rights_restricted"


def _unavailable(section: str, surface: str, reason: str) -> dict[str, Any]:
    return {"section": section, "source_surface": surface, "state": "unavailable",
            "slots": [], "reason": reason}


async def compose_sections(
    sections: tuple[tuple[str, str, tuple[str, ...]], ...], subject_kind: str, subject_id: str,
    frame_builder: FrameBuilder,
) -> list[dict[str, Any]]:
    """One frame per surface (only the slots asked for); slots copied, never filled."""
    wanted: dict[str, list[str]] = {}
    for _, surface, slots in sections:
        wanted.setdefault(surface, [])
        wanted[surface].extend(s for s in slots if s not in wanted[surface])
    frames: dict[str, Any] = {}
    for surface, slots in wanted.items():
        try:
            frames[surface] = await frame_builder(surface, subject_kind, subject_id, slots)
        except Exception as exc:  # noqa: BLE001 - one surface failing degrades one section
            if _is_rights_denial(exc):
                raise  # a rights denial refuses the whole Record; never degrade it
            frames[surface] = exc
    out = []
    for section, surface, slot_ids in sections:
        frame = frames.get(surface)
        if isinstance(frame, Exception):
            out.append(_unavailable(section, surface, f"surface_error:{type(frame).__name__}"))
            continue
        if not frame:
            out.append(_unavailable(section, surface, "surface_unavailable_for_subject"))
            continue
        by_id = {slot.get("id"): slot for slot in frame.get("slots") or []}
        slots = [{k: by_id[s].get(k) for k in _SLOT_KEYS if k in by_id[s]}
                 for s in slot_ids if s in by_id]
        missing = [s for s in slot_ids if s not in by_id]
        entry = {"section": section, "source_surface": surface, "state": _section_state(slots),
                 "slots": slots, "frame_state": frame.get("state")}
        if missing:
            entry["missing_slots"] = missing
        out.append(entry)
    return out


def _activity_row(row: dict[str, Any], node: Optional[dict[str, Any]], relationship: str) -> dict[str, Any]:
    node = node or {}
    return {
        "actor_entity_id": row.get("agent_entity_id") or node.get("agent_entity_id"),
        "actor_kind": "agent",
        "relationship": relationship,
        "attribution_class": row.get("attribution_class"),
        "depth": row.get("depth", node.get("depth")),
        "acting_for": row.get("principal_entity_id"),
        "through_agent_id": row.get("parent_agent_id", node.get("parent_agent_id")),
        "lineage_status": row.get("lineage_status", node.get("lineage_status")),
        "evidence_count": node.get("evidence_count"),
        "run_count": node.get("agent_run_count"),
        "first_seen": node.get("first_seen"),
        "last_seen": node.get("last_seen"),
    }


async def entity_activity(lineage: Any, tenant_id: str, entity_id: str) -> dict[str, Any]:
    """Activity attributed to a principal entity, split by how it reached the entity."""
    summary = await lineage.summary(tenant_id, entity_id)
    out: dict[str, Any] = {"subject": entity_id, "split": {}}
    for split, relationship in (("delegated", "direct"), ("downstream", "indirect")):
        page = await lineage.agents(tenant_id, entity_id, filters={"relationship": relationship},
                                    page_size=ACTIVITY_PAGE)
        rows = page.get("items") or []
        nodes = await lineage.repo.nodes(tenant_id, [r["agent_entity_id"] for r in rows])
        out["split"][split] = {
            "agent_count": summary.get(f"{relationship}_agents") if isinstance(summary, dict) else None,
            "items": [_activity_row(r, nodes.get(r["agent_entity_id"]), split) for r in rows],
            "next_cursor": page.get("next_cursor"),
        }
    activity = summary.get("activity") if isinstance(summary, dict) else None
    out["split"]["direct"] = {
        "note": "the entity's own sessions and activity are in the identity and journeys sections",
        "items": [],
    }
    out["verified_activity"] = activity  # counters over proof-class links only
    out["disclosure"] = summary.get("disclosure") if isinstance(summary, dict) else None
    return out


async def agent_activity(lineage: Any, tenant_id: str, agent_id: str) -> dict[str, Any]:
    """An agent's own runs, its children's, and deeper descendants'."""
    node = await lineage.repo.node(tenant_id, agent_id)
    if node is None:
        return {"subject": agent_id, "split": {}, "state": "unavailable",
                "reason": "agent_not_in_lineage_projection"}
    runs = await lineage.repo.runs_for_agent(tenant_id, agent_id, None, ACTIVITY_PAGE)
    children = await lineage.repo.children(tenant_id, agent_id, None, ACTIVITY_PAGE)
    descendants = await lineage.descendants(tenant_id, agent_id, page_size=ACTIVITY_PAGE)
    deeper = [d for d in descendants.get("items") or []
              if d.get("parent_agent_id") not in (None, agent_id)]
    return {
        "subject": agent_id,
        "split": {
            "direct": {"run_count": node.get("agent_run_count"),
                       "items": [{"actor_entity_id": agent_id, "actor_kind": "agent", "relationship": "direct",
                                  "run_id": r.get("run_id"), "action_count": r.get("action_count"),
                                  "last_seen": r.get("last_seen")} for r in runs]},
            "delegated": {"agent_count": node.get("direct_child_count"),
                          "items": [_activity_row({}, child, "delegated") for child in children]},
            "downstream": {"agent_count": _minus(node.get("recursive_descendant_count"),
                                                 node.get("direct_child_count")),
                           "items": [_activity_row({}, d, "downstream") for d in deeper],
                           "next_cursor": descendants.get("next_cursor")},
        },
        "disclosure": descendants.get("disclosure"),
    }


def _minus(a: Optional[int], b: Optional[int]) -> Optional[int]:
    return None if a is None or b is None else max(0, a - b)


async def entity_record(
    tenant_id: str, subject_kind: str, subject_id: str, *, frame_builder: FrameBuilder, lineage: Any,
) -> dict[str, Any]:
    sections = AGENT_SECTIONS if subject_kind == "agent" else ENTITY_SECTIONS
    composed = await compose_sections(sections, subject_kind, subject_id, frame_builder)
    try:
        activity = await (agent_activity if subject_kind == "agent" else entity_activity)(
            lineage, tenant_id, subject_id)
    except Exception as exc:  # noqa: BLE001 - disclosed, never filled
        activity = {"state": "unavailable", "reason": f"lineage_error:{type(exc).__name__}", "split": {}}
    return {
        "record": "entity_record",
        "tenant_id": tenant_id,
        "subject": {"kind": subject_kind, "id": subject_id},
        "generated_at": _now(),
        "owns_canonical_truth": False,
        "sections": composed,
        "activity": activity,
        "state": _record_state(composed),
    }


async def relationship_record(
    tenant_id: str, a: str, b: str, *, frame_builder: FrameBuilder, lineage: Any,
    delegations: Any, basis_reader: Optional[Callable[[str, str, str], Awaitable[dict]]] = None,
) -> dict[str, Any]:
    subject = f"{a}::{b}"
    composed = await compose_sections(RELATIONSHIP_SECTIONS, "relationship", subject, frame_builder)
    grants = []
    for grantor, grantee in ((a, b), (b, a)):
        rows = await delegations.find_many(
            filters={"tenant_id": tenant_id, "grantor_entity_id": grantor, "grantee_entity_id": grantee},
            limit=ACTIVITY_PAGE)
        grants.extend({"delegation_id": r.get("delegation_id") or r.get("id"), "grantor": grantor,
                       "grantee": grantee, "scope": r.get("scope"), "starts_at": r.get("starts_at"),
                       "ends_at": r.get("ends_at"), "revoked_at": r.get("revoked_at"),
                       "verified": bool(r.get("asserted_by_entity_id") == grantor)} for r in rows)
    attribution = []
    for principal, agent in ((a, b), (b, a)):
        for row in await lineage.repo.rows_for_agent(tenant_id, agent):
            if row.get("principal_entity_id") == principal:
                attribution.append(_activity_row(row, await lineage.repo.node(tenant_id, agent),
                                                 "delegated" if row.get("depth", 1) <= 1 else "downstream"))
    basis = None
    if basis_reader is not None:
        try:
            basis = await basis_reader(tenant_id, a, b)
        except Exception as exc:  # noqa: BLE001
            basis = {"state": "unavailable", "reason": type(exc).__name__}
    return {
        "record": "relationship_record",
        "tenant_id": tenant_id,
        "subject": {"kind": "relationship", "id": subject, "source": a, "target": b},
        "generated_at": _now(),
        "owns_canonical_truth": False,
        "sections": composed,
        "delegation": {"grants": grants, "state": "ready" if grants else "empty"},
        "lineage_attribution": {"items": attribution, "state": "ready" if attribution else "empty"},
        "basis": basis,
        "communications": {"state": "not_available",
                           "reason": "no pair-scoped communication projection exists yet"},
        "state": _record_state(composed),
    }


def _record_state(sections: list[dict[str, Any]]) -> str:
    states = {s["state"] for s in sections}
    if states == {"ready"}:
        return "ready"
    if "ready" in states or "partial" in states:
        return "partial"
    return "unavailable"


__all__ = [
    "AGENT_SECTIONS",
    "ENTITY_SECTIONS",
    "RECORD_DEFINITIONS",
    "RELATIONSHIP_SECTIONS",
    "agent_activity",
    "compose_sections",
    "entity_activity",
    "entity_record",
    "record_catalog",
    "relationship_record",
]
