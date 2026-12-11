"""A2A graph relationships from agent communication (WO-15 3.3).

Messages are never graphed one by one: they stay in
``agent_communication_observations``. The graph gets one durable edge per
(sender, target, edge type), keyed by an idempotency key over that triple, and
the first observation that supported it travels as ``source_event_id``.

* direct / group messages between two **resolved** canonical Agents →
  ``MESSAGED``, or ``DELEGATED_TO`` when the observation carries a delegation id;
* tool calls → ``AGENT_USED_TOOL_OBS`` to the same per-tenant tool vertex the
  Silver projector writes, so both paths converge;
* shared-resource writes and reads → ``WROTE_RESOURCE`` / ``READ_RESOURCE`` to
  a ``SharedResource`` vertex.

An unresolved sender or recipient is never given a vertex or an edge: the
graph holds canonical Agents only. Writes go through the graph mutation gateway.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Awaitable, Callable, Optional

from shared.graph.edge_properties import (
    build_edge_properties,
    build_lineage_edge_properties,
    make_edge_idempotency_key,
)
from shared.graph.graph import Edge, EdgeType, Vertex, VertexType

Persist = Callable[..., Awaitable[Any]]

_MESSAGE_CHANNELS = frozenset({"direct_message", "queue", "inbound_surface", "discovery"})


def shared_resource_vertex_id(tenant_id: str, resource_ref: str) -> str:
    material = json.dumps([tenant_id, resource_ref], ensure_ascii=False, separators=(",", ":"))
    return "shared_resource_" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:40]


def tool_vertex_id(tenant_id: str, tool_name: str) -> str:
    """Same id as the Silver projector's tool vertex."""
    return f"tool:{tenant_id}:{tool_name}"


def _edge(row: dict[str, Any], edge_type: str, from_id: str, to_id: str) -> Edge:
    tenant_id = row["tenant_id"]
    observed_at = row["occurred_at"]
    props = build_edge_properties(
        tenant_id=tenant_id,
        edge_type=edge_type,
        from_vertex_id=from_id,
        to_vertex_id=to_id,
        actor_kind="system",
        actor_id="agent_communication",
        provenance="agent_communication",
        provenance_class="silver",
        valid_from=observed_at,
        source_event_id=row["observation_id"],
        confidence=0.9,
        channel=row["channel"],
        transport=row["transport"],
        **build_lineage_edge_properties(
            evidence_refs=[row["observation_id"]],
            resolution_method="source_reported",
            relationship_status="unknown",
            observed_at=observed_at,
        ),
    )
    props["idempotency_key"] = make_edge_idempotency_key(tenant_id, edge_type, from_id, to_id)
    return Edge(edge_type=edge_type, from_vertex_id=from_id, to_vertex_id=to_id, properties=props)


def build_mutations(row: dict[str, Any]) -> tuple[list[Any], dict[str, Any]]:
    """``(mutations, summary)`` for one stored observation row."""
    resolution = row.get("resolution") or {}
    sender = resolution.get("sender") or {}
    summary: dict[str, Any] = {"edges": 0, "skipped_recipients": 0}
    if sender.get("status") != "resolved" or not sender.get("canonical_agent_entity_id"):
        summary["status"] = "skipped_unresolved_sender"
        return [], summary
    tenant_id = row["tenant_id"]
    from_id = sender["canonical_agent_entity_id"]
    mutations: list[Any] = []
    channel = row.get("channel")
    if channel in _MESSAGE_CHANNELS:
        edge_type = EdgeType.DELEGATED_TO if row.get("delegation_id") else EdgeType.MESSAGED
        for recipient in resolution.get("recipients") or []:
            target = recipient.get("canonical_agent_entity_id")
            if recipient.get("status") != "resolved" or not target or target == from_id:
                summary["skipped_recipients"] += 1
                continue
            mutations.append(_edge(row, edge_type, from_id, target))
    elif channel == "tool_call":
        for recipient in resolution.get("recipients") or []:
            ref = recipient.get("ref") or ""
            if recipient.get("status") != "not_agent" or not ref.startswith("tool:") or len(ref) <= 5:
                summary["skipped_recipients"] += 1
                continue
            name = ref[len("tool:"):]
            vertex_id = tool_vertex_id(tenant_id, name)
            mutations.append(Vertex(vertex_type=VertexType.AGENT_TOOL_OBS, vertex_id=vertex_id, properties={
                "tool_name": name, "tenant_id": tenant_id, "tenantId": tenant_id}))
            mutations.append(_edge(row, EdgeType.AGENT_USED_TOOL_OBS, from_id, vertex_id))
    elif channel == "shared_resource" and row.get("resource_operation") in ("write", "read"):
        vertex_id = shared_resource_vertex_id(tenant_id, row["resource_ref"])
        mutations.append(Vertex(vertex_type=VertexType.SHARED_RESOURCE, vertex_id=vertex_id, properties={
            "resource_ref": row["resource_ref"], "tenant_id": tenant_id, "tenantId": tenant_id}))
        edge_type = EdgeType.WROTE_RESOURCE if row["resource_operation"] == "write" else EdgeType.READ_RESOURCE
        edge = _edge(row, edge_type, from_id, vertex_id)
        edge.properties["first_resource_revision"] = row.get("resource_revision")
        mutations.append(edge)
    summary["edges"] = sum(1 for m in mutations if isinstance(m, Edge))
    summary["status"] = "built" if mutations else "not_applicable"
    return mutations, summary


class CommunicationGraphProjector:
    def __init__(self, persist: Optional[Persist] = None) -> None:
        self._persist = persist

    async def project(self, row: dict[str, Any]) -> dict[str, Any]:
        mutations, summary = build_mutations(row)
        if not mutations:
            return summary
        persist = self._persist
        if persist is None:
            from actions.agentic_observability.foundation import persist_mutations as persist
        result = await persist(mutations, tenant_id=row["tenant_id"], trace_id=row["observation_id"])
        summary["status"] = getattr(result, "graph_projection_status", "unknown")
        return summary


__all__ = ["CommunicationGraphProjector", "build_mutations", "shared_resource_vertex_id", "tool_vertex_id"]
