"""Who was in a cluster at a moment: pages, direct lookup and the replayed ledger give one answer (WO-77)."""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from graph.cluster import routes
from repositories.graph_mutation_ledger import GraphMutationLedgerRepository
from shared.common.common import BadRequestError
from shared.graph.graph import Edge, GraphClient, Vertex
from shared.graph.mutation_gateway import EdgeRevocation, GraphMutationGateway, MutationIntent, replay_state

pytestmark = pytest.mark.asyncio
T, C = "tenant-then", "the-cluster"
REQUEST = SimpleNamespace(state=SimpleNamespace(tenant=SimpleNamespace(tenant_id=T, require_permission=lambda _: None)))


async def _graph(cluster_type="IdentityCluster"):
    graph = GraphClient()
    await graph.add_vertex(Vertex(vertex_id=C, vertex_type=cluster_type, properties={"tenantId": T}))
    return graph


async def _join(graph, ref, *, at="2026-11-01T00:00:00+00:00", predicate="MEMBER_OF_CLUSTER", outward=True, tenant=T, **said):
    await graph.add_vertex(Vertex(vertex_id=ref, vertex_type="Entity", properties={"tenantId": tenant}))
    a, b = (ref, C) if outward else (C, ref)
    await graph.add_edge(Edge(predicate, a, b, {"tenant_id": T, **said}, created_at=at))


async def _page(graph, **asked):
    asked = {"limit": 50, "cursor": None, "as_of": None, **asked}
    return (await routes.get_cluster_members(C, REQUEST, tenant_id=T, graph=graph, **asked))["data"]


async def _all(graph, limit=50, **asked):
    page = await _page(graph, limit=limit, **asked)
    ids = [m["entity_id"] for m in page["members"]]
    while page["meta"]["cursor"]:
        page = await _page(graph, limit=limit, cursor=page["meta"]["cursor"])
        ids += [m["entity_id"] for m in page["members"]]
    return ids


def _now():
    return datetime.now(timezone.utc).isoformat()


async def test_pages_and_direct_lookup_agree_with_the_replayed_ledger_at_the_same_moment():
    graph = await _graph()
    gateway, ledger = GraphMutationGateway(graph), GraphMutationLedgerRepository()
    moments = []

    async def put(ref):
        await gateway.apply(MutationIntent(tenant_id=T, operation="node_created", vertex=Vertex("Entity", ref, {"tenantId": T})), mode_override="enforce")
        await gateway.apply(MutationIntent(tenant_id=T, operation="edge_created", source_event_id=f"{ref}-{len(moments)}",
                                            edge=Edge("MEMBER_OF_CLUSTER", ref, C, {"tenant_id": T})), mode_override="enforce")
        moments.append(_now())

    async def leave(ref):
        await gateway.apply(MutationIntent(tenant_id=T, operation="edge_tombstoned", source_event_id=f"{ref}-{len(moments)}",
                                            revocation=EdgeRevocation(ref, C, "MEMBER_OF_CLUSTER", "left")), mode_override="enforce")
        moments.append(_now())

    for step in (put("a"), put("b"), leave("a"), put("c"), put("a"), leave("b")):
        await step
    answers = []
    for moment in moments:
        state = replay_state(await ledger.list_records_known_as_of(T, moment))
        replayed = sorted({e.from_vertex_id for e in state.edges if e.to_vertex_id == C and not e.properties.get("revoked")})
        assert await _all(graph, limit=1, as_of=moment) == replayed
        record = (await routes.get_cluster(C, REQUEST, tenant_id=T, as_of=moment, graph=graph))["data"]
        assert record["member_count"] == len(replayed)
        answers.append(replayed)
    assert answers == [["a"], ["a", "b"], ["b"], ["b", "c"], ["a", "b", "c"], ["a", "c"]]


async def test_a_change_between_pages_neither_repeats_nor_drops_a_member():
    graph = await _graph()
    for ref in ("b", "d", "f"):
        await _join(graph, ref)
    first = await _page(graph, limit=1)
    await _join(graph, "a", at=_now())                       # before the page break
    await _join(graph, "e", at=_now())                       # after it
    await graph.revoke_edge("d", C, "MEMBER_OF_CLUSTER", "left", tenant_id=T)
    second = await _page(graph, limit=1, cursor=first["meta"]["cursor"])
    third = await _page(graph, limit=1, cursor=second["meta"]["cursor"])
    assert [m["entity_id"] for p in (first, second, third) for m in p["members"]] == ["b", "d", "f"]
    assert third["meta"]["cursor"] is None and {p["meta"]["total"] for p in (first, second, third)} == {3}
    assert await _all(graph) == ["a", "b", "e", "f"]


async def test_the_last_of_many_members_is_reached_and_ids_are_read_in_batches(monkeypatch):
    graph = await _graph()
    for i in range(5_001):
        await _join(graph, f"m-{i:05d}")
    reads, read = [], graph.get_vertices_by_ids

    async def counted(tenant_id, ids):
        reads.append(len(ids))
        return await read(tenant_id, ids)

    async def single(*_):
        raise AssertionError("one read per member")

    monkeypatch.setattr(graph, "get_vertices_by_ids", counted)
    monkeypatch.setattr(graph, "get_vertex_for_tenant", single)
    members = (await _page(graph, limit=500))
    assert members["meta"]["total"] == 5_001 and len(reads) == 6
    assert (await _all(graph, limit=500))[-1] == "m-05000"


async def test_another_tenants_vertex_is_neither_listed_nor_counted():
    graph = await _graph()
    await _join(graph, "mine")
    await _join(graph, "theirs", tenant="someone-else")
    page = await _page(graph)
    assert [m["entity_id"] for m in page["members"]] == ["mine"] and page["meta"]["total"] == 1
    # Said, not hidden: a link led to something that may not be shown or no longer exists.
    assert page["meta"]["partial"] is True


@pytest.mark.parametrize("cluster_type", sorted(routes.CLUSTER_VERTEX_TYPES))
async def test_every_cluster_type_and_both_links_count(cluster_type):
    graph = await _graph(cluster_type)
    await _join(graph, "a", predicate="MEMBER_OF")
    await _join(graph, "b", predicate="MEMBER_OF_CLUSTER", outward=False)
    await _join(graph, "b", predicate="MEMBER_OF")
    await _join(graph, "c", predicate="CONNECTED_TO")
    page = await _page(graph)
    assert [(m["entity_id"], m["links"][0]["predicate"], len(m["links"])) for m in page["members"]] == [
        ("a", "MEMBER_OF", 1), ("b", "MEMBER_OF", 2)]


async def test_a_member_says_where_the_link_came_from():
    graph = await _graph()
    await _join(graph, "a", source_event_id="e-9", definition_version="7", model_version="m-3", membership_basis="ml_model",
                consent_purpose="analytics", confidence=0.4, valid_from="2026-10-01T00:00:00Z", source_namespace="crm")
    await _join(graph, "b")
    known, bare = (await _page(graph))["members"]
    assert known["links"] == [{
        "predicate": "MEMBER_OF_CLUSTER", "source": "crm", "basis": "ml_model", "definition_version": "7", "model_version": "m-3",
        "purpose": "analytics", "source_event_id": "e-9", "confidence": 0.4,
        "valid_from": "2026-10-01T00:00:00Z", "valid_to": None, "recorded_at": "2026-11-01T00:00:00+00:00"}]
    assert known["membership_confidence"] == 0.4 and known["joined_at"] == "2026-10-01T00:00:00Z"
    # What nobody recorded is not made up.
    assert bare["links"][0]["source_event_id"] is None and bare["membership_confidence"] is None


async def test_a_membership_that_ended_in_the_world_is_over():
    graph = await _graph()
    await _join(graph, "ended", valid_to="2026-11-10T00:00:00Z")
    await _join(graph, "left", membership_state="left")
    await _join(graph, "in")
    assert await _all(graph) == ["in"]
    assert await _all(graph, as_of="2026-11-05T00:00:00Z") == ["ended", "in"]


@pytest.mark.parametrize("asked", [{"cursor": "not-a-cursor"}, {"as_of": "yesterday"}, {"cursor": "eyJvZmZzZXQiOiA1MH0="}])
async def test_an_unreadable_position_is_refused_instead_of_starting_over(asked):
    with pytest.raises(BadRequestError):
        await _page(await _graph(), **asked)


async def test_a_position_in_another_cluster_is_refused():
    graph = await _graph()
    for ref in ("a", "b"):
        await _join(graph, ref)
    cursor = (await _page(graph, limit=1))["meta"]["cursor"]
    await graph.add_vertex(Vertex(vertex_id="other", vertex_type="IdentityCluster", properties={"tenantId": T}))
    with pytest.raises(BadRequestError):
        await routes.get_cluster_members("other", REQUEST, tenant_id=T, graph=graph, limit=1, cursor=cursor, as_of=None)
