"""Risk Overlay — async graph overlay builders.

Assembles Cytoscape-ready payloads from fraud network or flow trace repo data,
mapping entity members/nodes to risk-scored graph objects.
"""

from __future__ import annotations

import math
import uuid
from datetime import datetime, timezone
from typing import Optional

from repositories.repos import (
    FlowTracePathRepository,
    FlowTraceRepository,
    FraudNetworkEdgeRepository,
    FraudNetworkMemberRepository,
    FraudNetworkRepository,
)
from graph.risk_overlay.models import RiskGraphEdge, RiskGraphNode, RiskOverlayGraph
from shared.logger.logger import get_logger

logger = get_logger("aether.service.risk_overlay")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class RiskOverlaySourceNotFound(LookupError):
    """The fraud network or flow trace does not exist for this tenant.

    An overlay is never built for a missing source: an empty graph scored zero
    would read as "no risk" when nothing was known.
    """


def _score(value: object, upper: float = 100.0) -> Optional[float]:
    """A recorded numeric score in ``[0, upper]``, or None when the source holds none.

    A non-finite or out-of-range value is not a score this overlay can show;
    it is reported unscored, never clamped or turned into a failed build.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    score = float(value)
    return score if math.isfinite(score) and 0.0 <= score <= upper else None


def _overlay(nodes: list, edges: list, risk: Optional[float]) -> RiskOverlayGraph:
    return RiskOverlayGraph(
        nodes=nodes,
        edges=edges,
        node_count=len(nodes),
        edge_count=len(edges),
        overlay_risk_score=risk,
        score_state="scored" if risk is not None else "unscored",
        computed_at=_utc_now(),
    )


async def build_fraud_overlay(
    tenant_id: str,
    network_id: str,
) -> RiskOverlayGraph:
    """Build a risk overlay graph from a fraud network.

    Fetches members and edges from the fraud network repos and
    constructs RiskGraphNode/RiskGraphEdge objects suitable for
    Cytoscape rendering with risk score heat-mapping.
    """
    network_repo = FraudNetworkRepository()
    member_repo = FraudNetworkMemberRepository()
    edge_repo = FraudNetworkEdgeRepository()

    network = await network_repo.get(network_id)
    if not network or network.get("tenant_id") != tenant_id:
        logger.warning("fraud_overlay_network_not_found", extra={"network_id": network_id})
        raise RiskOverlaySourceNotFound(f"fraud network {network_id!r} not found")

    member_rows = await member_repo.list_by_network(network_id)
    edge_rows = await edge_repo.list_by_network(network_id)
    anchor_ids = set(network.get("anchor_entity_ids", []))
    sink_ids: set[str] = set()
    source_ids: set[str] = set()

    # Infer sources/sinks from edge direction patterns
    out_entities = {e.get("from_entity_id", "") for e in edge_rows}
    in_entities = {e.get("to_entity_id", "") for e in edge_rows}
    for eid in in_entities - out_entities:
        sink_ids.add(eid)
    for eid in out_entities - in_entities:
        source_ids.add(eid)

    nodes: list[RiskGraphNode] = []
    for m in member_rows:
        eid = m.get("entity_id", "")
        nodes.append(RiskGraphNode(
            id=eid,
            entity_id=eid,
            entity_type=m.get("entity_type", "user"),
            label=f"{m.get('entity_type', 'user')}:{eid[:8]}",
            risk_score=_score(m.get("risk_score")),
            confidence=_score(m.get("confidence"), upper=1.0),
            role=m.get("role", "unknown"),
            is_source=eid in source_ids,
            is_sink=eid in sink_ids,
            metadata={"is_anchor": eid in anchor_ids},
        ))

    edges: list[RiskGraphEdge] = []
    for e in edge_rows:
        edges.append(RiskGraphEdge(
            id=e.get("id", str(uuid.uuid4())),
            source=e.get("from_entity_id", ""),
            target=e.get("to_entity_id", ""),
            edge_type=e.get("edge_type", "TRANSFERRED"),
            risk_score=_score(e.get("risk_score")),
            transfer_count=e.get("transfer_count", 0),
            metadata=e.get("metadata", {}),
        ))

    return _overlay(nodes, edges, _score(network.get("risk_score")))


async def build_flow_overlay(
    tenant_id: str,
    trace_id: str,
) -> RiskOverlayGraph:
    """Build a risk overlay graph from a flow trace.

    Reconstructs the traversal graph from persisted path data,
    scoring each node by its participation in high-risk paths.
    """
    trace_repo = FlowTraceRepository()
    path_repo = FlowTracePathRepository()

    trace = await trace_repo.get(trace_id)
    if not trace or trace.get("tenant_id") != tenant_id:
        logger.warning("flow_overlay_trace_not_found", extra={"trace_id": trace_id})
        raise RiskOverlaySourceNotFound(f"flow trace {trace_id!r} not found")

    path_rows = await path_repo.list_by_trace(trace_id)

    # Aggregate risk across all paths per node
    node_risk: dict[str, list[Optional[float]]] = {}
    edges_seen: dict[tuple[str, str], RiskGraphEdge] = {}
    edge_transfers: dict[tuple[str, str], set[str]] = {}

    source_ids = set(trace.get("source_nodes", []))
    sink_ids = set(trace.get("sink_nodes", []))
    anchor_id = trace.get("anchor_entity_id", "")

    for path in path_rows:
        path_nodes = path.get("path_nodes", [])
        path_risk = _score(path.get("risk_score"))
        # Paths stored before transfers were listed by ID count one per path.
        path_edges = path.get("path_edges") or []
        for node_id in path_nodes:
            node_risk.setdefault(node_id, []).append(path_risk)
        for i in range(len(path_nodes) - 1):
            src, dst = path_nodes[i], path_nodes[i + 1]
            edge_key = (src, dst)
            transfers = edge_transfers.setdefault(edge_key, set())
            transfers.add(path_edges[i] if i < len(path_edges) else str(uuid.uuid4()))
            if edge_key not in edges_seen:
                edges_seen[edge_key] = RiskGraphEdge(
                    id=str(uuid.uuid4()),
                    source=src,
                    target=dst,
                    edge_type="PART_OF_FLOW_TRACE",
                    risk_score=path_risk,
                    transfer_count=1,
                )
            else:
                existing = edges_seen[edge_key]
                existing.transfer_count = len(transfers)
                if path_risk is not None:
                    existing.risk_score = (
                        path_risk if existing.risk_score is None
                        else max(existing.risk_score, path_risk)
                    )

    nodes: list[RiskGraphNode] = []
    for node_id, risks in node_risk.items():
        # Averaged over the paths that carry a score; unscored paths are not
        # counted as zero, and a node on only unscored paths stays unscored.
        scored = [r for r in risks if r is not None]
        avg_risk = round(sum(scored) / len(scored), 4) if scored else None
        nodes.append(RiskGraphNode(
            id=node_id,
            entity_id=node_id,
            entity_type="user",
            label=f"entity:{node_id[:8]}",
            risk_score=avg_risk,
            confidence=1.0 if scored else None,
            is_source=node_id in source_ids,
            is_sink=node_id in sink_ids,
            metadata={"is_anchor": node_id == anchor_id},
        ))

    return _overlay(nodes, list(edges_seen.values()), _score(trace.get("risk_score")))
