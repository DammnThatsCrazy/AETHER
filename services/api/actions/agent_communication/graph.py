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

The single edge per triple does not depend on the gateway's rollout mode or on
the backend upserting by key (none of them do): before persisting, the
projector claims each edge's idempotency key in
``agent_communication_graph_edges`` with an atomic insert-if-absent. Only a
won claim, or a pending claim abandoned for longer than
``CLAIM_STALE_SECONDS``, is persisted. A failed write releases its claims so
the next observation of the triple projects it. Claim rows hold only the
tenant, the hashed key and the claim state, never an agent id.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional

from repositories.repos import BaseRepository

from shared.graph.edge_properties import (
    build_edge_properties,
    build_lineage_edge_properties,
    make_edge_idempotency_key,
)
from shared.graph.graph import Edge, EdgeType, Vertex, VertexType

Persist = Callable[..., Awaitable[Any]]

_MESSAGE_CHANNELS = frozenset({"direct_message", "queue", "inbound_surface", "discovery"})
# A claim still pending after this long belongs to a write that never finished.
CLAIM_STALE_SECONDS = 300


class CommunicationEdgeClaimRepository(BaseRepository):
    """One row per (tenant, edge type, sender, target): the edge is persisted once."""

    def __init__(self) -> None:
        super().__init__("agent_communication_graph_edges")

    @staticmethod
    def row_id(idempotency_key: str) -> str:
        return "ace_" + idempotency_key

    async def claim(self, tenant_id: str, idempotency_key: str) -> bool:
        """True when this caller should persist the edge."""
        now = datetime.now(timezone.utc)
        row_id = self.row_id(idempotency_key)
        if await self.insert_if_absent(row_id, {"tenant_id": tenant_id, "state": "pending",
                                                "claimed_at": now.isoformat()}, tenant_id):
            return True
        existing = await self.find_by_id(row_id)
        if not existing or existing.get("tenant_id") != tenant_id:
            return False
        if existing.get("state") == "projected":
            return False
        try:
            claimed = datetime.fromisoformat(str(existing.get("claimed_at")))
        except ValueError:
            claimed = now
        if (now - claimed).total_seconds() < CLAIM_STALE_SECONDS:
            return False
        # Take over only the exact stale claim read above: of two workers that
        # both saw it, one conditional replace wins and the other persists nothing.
        return await self.replace_if_matches(
            row_id, {"tenant_id": tenant_id, "state": "pending", "claimed_at": now.isoformat()}, tenant_id,
            {"state": "pending", "claimed_at": existing.get("claimed_at")})

    async def settle(self, idempotency_keys: list[str], *, projected: bool) -> None:
        for key in idempotency_keys:
            if projected:
                await self.update(self.row_id(key), {"state": "projected"})
            else:
                await self.delete(self.row_id(key))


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
    def __init__(self, persist: Optional[Persist] = None,
                 claims: Optional[CommunicationEdgeClaimRepository] = None) -> None:
        self._persist = persist
        self._claims = claims

    async def project(self, row: dict[str, Any]) -> dict[str, Any]:
        mutations, summary = build_mutations(row)
        if not mutations:
            return summary
        tenant_id = row["tenant_id"]
        claims = self._claims or CommunicationEdgeClaimRepository()
        won: list[str] = []
        kept: list[Any] = []
        for mutation in mutations:
            if isinstance(mutation, Edge):
                key = mutation.properties["idempotency_key"]
                if key in won or not await claims.claim(tenant_id, key):
                    continue
                won.append(key)
            kept.append(mutation)
        summary["edges_existing"] = summary["edges"] - len(won)
        summary["edges"] = len(won)
        if not won:
            summary["status"] = "already_projected"
            return summary
        persist = self._persist
        if persist is None:
            from actions.agentic_observability.foundation import persist_mutations as persist
        try:
            result = await persist(kept, tenant_id=tenant_id, trace_id=row["observation_id"])
        except Exception:
            await claims.settle(won, projected=False)
            raise
        status = getattr(result, "graph_projection_status", "unknown")
        await claims.settle(won, projected=status == "persisted")
        summary["status"] = status
        return summary


__all__ = ["CLAIM_STALE_SECONDS", "CommunicationEdgeClaimRepository", "CommunicationGraphProjector", "build_mutations", "shared_resource_vertex_id", "tool_vertex_id"]
