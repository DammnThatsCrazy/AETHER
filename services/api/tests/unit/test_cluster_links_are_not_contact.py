"""Belonging to a cluster is a calculated grouping, not contact between two people."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from graph.operational_intelligence import routes
from shared.graph.graph import Edge, GraphClient, Vertex
from shared.graph.graph_contract import EDGES_BY_LAYER
from shared.graph.relationship_layers import RelationshipLayer, classify_edge_type, get_layer_stats, in_layers

T = "tenant-contact"
REQUEST = SimpleNamespace(state=SimpleNamespace(
    tenant=SimpleNamespace(tenant_id=T, require_permission=lambda _: None, permissions=["read"], role="admin")))


class NoCache:
    async def get(self, key):
        return None

    async def set(self, *args, **kwargs):
        return None


def _edge(edge_type, a, b):
    return Edge(edge_type=edge_type, from_vertex_id=a, to_vertex_id=b, properties={"tenant_id": T})


def test_a_cluster_link_is_not_counted_as_human_contact():
    counts = get_layer_stats([_edge("MEMBER_OF_CLUSTER", "p1", "c1"), _edge("SIMILAR_TO", "p1", "p2")])
    assert counts["H2H"] == 1 and counts["EXCLUDED"] == 1
    assert "MEMBER_OF_CLUSTER" not in EDGES_BY_LAYER[RelationshipLayer.H2H]


def test_a_real_human_link_is_still_counted():      # control
    assert classify_edge_type("REFERRED") is RelationshipLayer.H2H


def test_a_human_filter_still_shows_cluster_links_and_the_others_do_not():
    assert in_layers("MEMBER_OF_CLUSTER", {"H2H"})
    assert not in_layers("MEMBER_OF_CLUSTER", {"H2A", "A2H", "A2A"})
    assert in_layers("SIMILAR_TO", {RelationshipLayer.H2H}) and not in_layers("SIMILAR_TO", {"A2A"})


async def _graph():
    graph = GraphClient()
    for vertex_id, kind in (("p1", "User"), ("p2", "User"), ("c1", "IdentityCluster")):
        await graph.add_vertex(Vertex(vertex_id=vertex_id, vertex_type=kind, properties={"tenantId": T, "tenant_id": T}))
    for edge in (_edge("MEMBER_OF_CLUSTER", "p1", "c1"), _edge("SIMILAR_TO", "p1", "p2")):
        await graph.add_edge(edge)
    return graph


@pytest.mark.asyncio
@pytest.mark.parametrize("layers, shown", [
    (None, {"MEMBER_OF_CLUSTER", "SIMILAR_TO"}), (["H2H"], {"MEMBER_OF_CLUSTER", "SIMILAR_TO"}), (["A2A"], set())])
async def test_a_persons_own_graph_still_shows_the_link(layers, shown):
    body = routes.UniversalGraphQueryRequest(tenant_id=T, anchors=["p1"], depth=1, **({"layers": layers} if layers else {}))
    out = await routes.universal_graph_query(body, REQUEST, graph=await _graph(), cache=NoCache())
    assert {e.type for e in out.edges} == shown


def test_a_path_explanation_names_an_uncounted_link_in_words():
    from graph.operational_intelligence.models import PathEdge, PathNode, PathScoreBreakdown, RelationshipPath
    from shared.graph.path_scoring import score_path
    from shared.graph.traversal import _build_path_explanation

    edges = [PathEdge(id=t, type=t, **{"from": "a"}, to="b", layer=layer, hop=i, confidence=1.0)
             for i, (t, layer) in enumerate([("MEMBER_OF_CLUSTER", "EXCLUDED"), ("CORRELATED_ACROSS_SOURCES", "EXCLUDED"),
                                             ("SIMILAR_TO", "H2H")])]
    said = _build_path_explanation(RelationshipPath(
        path_id="p", tenant_id=T, source_id="a", target_id="b", ordered_node_ids=["a", "b"], ordered_edge_ids=["1"],
        nodes=[PathNode(id="a", kind="User", hop=0), PathNode(id="b", kind="User", hop=1)], edges=edges, hop_count=3,
        path_confidence=1.0, evidence_coverage=1.0, classification="observed",
        layer_sequence=[e.layer for e in edges],
        score_breakdown=PathScoreBreakdown(**score_path([_edge("SIMILAR_TO", "a", "b")], max_depth=6)),
        computed_at="2026-01-01T00:00:00Z"))
    assert "via layers: shared group → not counted → H2H." in said["why_connected"]
    assert "EXCLUDED" not in str(said["hop_narrative"])
