"""Clusters and their members are found however large the tenant is (G05)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from graph.cluster import routes
from shared.graph.graph import Edge, GraphClient, Vertex

pytestmark = pytest.mark.asyncio
T = "tenant-cl"
REQUEST = SimpleNamespace(state=SimpleNamespace(tenant=SimpleNamespace(tenant_id=T, require_permission=lambda _: None)))


async def _graph(others=0):
    graph = GraphClient()
    for i in range(others):
        await graph.add_vertex(Vertex(vertex_id=f"other-{i:05d}", vertex_type="Entity", properties={"tenantId": T}))
    await graph.add_vertex(Vertex(vertex_id="z-cluster", vertex_type="IdentityCluster", properties={"tenantId": T}))
    return graph


async def _member(graph, ref, *, tenant=T, outward=True):
    await graph.add_vertex(Vertex(vertex_id=ref, vertex_type="Entity", properties={"tenantId": tenant}))
    a, b = (ref, "z-cluster") if outward else ("z-cluster", ref)
    await graph.add_edge(Edge(edge_type="MEMBER_OF_CLUSTER", from_vertex_id=a, to_vertex_id=b,
                              properties={"tenant_id": T}))


async def _members(graph):
    out = await routes.get_cluster_members("z-cluster", REQUEST, tenant_id=T, limit=50, cursor=None, graph=graph)
    return [m["entity_id"] for m in out["data"]["members"]]


async def test_a_cluster_and_member_past_vertex_5000_are_found():
    graph = await _graph(others=5001)
    await _member(graph, "z-member")
    assert await _members(graph) == ["z-member"]
    listed = (await routes.list_clusters(REQUEST, tenant_id=T, cluster_type=None, limit=50, cursor=None,
                                         graph=graph))["data"]
    assert [c["cluster_id"] for c in listed["clusters"]] == ["z-cluster"] and listed["meta"]["partial"] is False


async def test_reading_members_makes_one_edge_read_not_one_per_vertex(monkeypatch):
    graph = await _graph(others=20)
    await _member(graph, "z-member")
    reads, get_edges = [], graph.get_edges

    async def counted(vertex_id, *args, **kwargs):
        reads.append(vertex_id)
        return await get_edges(vertex_id, *args, **kwargs)

    monkeypatch.setattr(graph, "get_edges", counted)
    assert await _members(graph) == ["z-member"]
    assert reads == ["z-cluster"]


async def test_members_linked_in_either_direction_are_returned_in_a_fixed_order():
    graph = await _graph()
    await _member(graph, "b-in", outward=False)
    await _member(graph, "a-out")
    assert await _members(graph) == ["a-out", "b-in"]


async def test_a_member_of_another_tenant_is_never_returned():
    graph = await _graph()
    await _member(graph, "mine")
    await _member(graph, "theirs", tenant="someone-else")
    assert await _members(graph) == ["mine"]


async def test_a_list_cut_at_the_read_limit_says_it_is_partial(monkeypatch):
    monkeypatch.setattr(routes, "CLUSTER_READ_LIMIT", 1)
    listed = (await routes.list_clusters(REQUEST, tenant_id=T, cluster_type=None, limit=50, cursor=None,
                                         graph=await _graph()))["data"]
    assert listed["meta"]["partial"] is True
