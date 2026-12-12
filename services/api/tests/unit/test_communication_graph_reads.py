"""WO-15: agent communication edges need ``agent_behavior`` on every graph read.

The communication routes require the permission; the ordinary graph routes
require only ``read``. Edges projected from communication (``provenance:
agent_communication``) and shared-resource vertices are therefore filtered
in the graph client itself for any request whose caller lacks it.
"""
from __future__ import annotations

import asyncio

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from actions.agent_communication.graph import build_mutations
from dependencies.providers import get_graph
from graph.operational_intelligence.routes import router
from shared.graph import graph as G
from shared.graph.graph import Edge, EdgeType, GraphClient, Vertex, VertexType

TENANT = "tenant_comm_graph"
A, B, C = "agent-a", "agent-b", "agent-c"


def _row(observation_id, channel="direct_message", **extra):
    row = {
        "tenant_id": TENANT, "observation_id": observation_id, "occurred_at": "2026-12-01T10:00:00+00:00",
        "channel": channel, "transport": "a2a",
        "resolution": {"sender": {"status": "resolved", "canonical_agent_entity_id": A},
                       "recipients": [{"status": "resolved", "canonical_agent_entity_id": B}]},
    }
    row.update(extra)
    return row


async def _seeded() -> GraphClient:
    client = GraphClient()
    await client.connect()
    for vid in (A, B, C):
        await client.add_vertex(Vertex(vertex_type=VertexType.AGENT, vertex_id=vid,
                                       properties={"tenant_id": TENANT, "tenantId": TENANT}))
    # An ordinary (non-communication) relationship: always visible.
    await client.add_edge(Edge(edge_type=EdgeType.SPAWNED_SUBAGENT, from_vertex_id=A, to_vertex_id=C,
                               properties={"tenant_id": TENANT, "tenantId": TENANT}))
    for row in (_row("obs-private-1"),
                _row("obs-private-2", channel="shared_resource", resource_operation="write",
                     resource_ref="board:plan", resource_revision="r1")):
        mutations, _ = build_mutations(row)
        for m in mutations:
            if isinstance(m, Vertex):
                await client.add_vertex(m)
            else:
                await client.add_edge(m)
    return client


def _run(coro):
    return asyncio.run(coro)


def test_without_the_permission_graph_reads_omit_communication():
    async def go():
        client = await _seeded()
        resource = next(v for v in await client.get_vertices_for_tenant(TENANT)
                        if v.vertex_type == VertexType.SHARED_RESOURCE)
        G.set_communication_graph_access(False)
        edges = await client.get_edges(A, direction="both")
        assert [e.edge_type for e in edges] == [EdgeType.SPAWNED_SUBAGENT]
        assert {v.vertex_id for v in await client.get_neighbors(A, direction="both")} == {C}
        assert {v.vertex_id for v in await client.k_hop_neighbors(A, max_depth=2)} == {C}
        page, _ = await client.get_edges_for_tenant(TENANT)
        assert not any(G.is_communication_edge(e) for e in page)
        assert await client.get_vertex(resource.vertex_id) is None
        assert await client.get_vertex_for_tenant(TENANT, resource.vertex_id) is None
        assert all(v.vertex_type != VertexType.SHARED_RESOURCE
                   for v in await client.get_vertices_for_tenant(TENANT))
        assert all(v.vertex_type != VertexType.SHARED_RESOURCE for v in await client.get_all_vertices())

    _run(go())


def test_with_the_permission_or_without_a_request_they_are_returned():
    async def go(access):
        client = await _seeded()
        if access is not None:
            G.set_communication_graph_access(access)
        kinds = {e.edge_type for e in await client.get_edges(A, direction="both")}
        assert {EdgeType.MESSAGED, EdgeType.WROTE_RESOURCE, EdgeType.SPAWNED_SUBAGENT} <= kinds
        assert B in {v.vertex_id for v in await client.get_neighbors(A, direction="both")}

    _run(go(True))
    _run(go(None))  # workers and projectors run with no request


def _app(client: GraphClient, *, communication: bool) -> TestClient:
    class Tenant:
        tenant_id = TENANT

        def require_permission(self, permission):
            assert permission == "read"

    app = FastAPI()

    @app.middleware("http")
    async def auth(request: Request, call_next):
        # What the auth middleware does: deny, then the caller's permission.
        G.set_communication_graph_access(communication)
        request.state.tenant = Tenant()
        return await call_next(request)

    app.include_router(router)
    app.dependency_overrides[get_graph] = lambda: client
    return TestClient(app)


def test_a_read_only_traversal_does_not_return_who_messaged_whom():
    client = _run(_seeded())
    body = {"tenantId": TENANT, "start": {"kind": "agent", "id": A}, "depth": 2}
    denied = _app(client, communication=False).post("/v1/graph/traverse", json=body)
    assert denied.status_code == 200, denied.text
    text = denied.text
    assert "MESSAGED" not in text and "WROTE_RESOURCE" not in text
    assert "obs-private-1" not in text and B not in text and "board:plan" not in text
    assert C in text  # ordinary relationships are unaffected
    allowed = _app(client, communication=True).post("/v1/graph/traverse", json=body)
    assert "MESSAGED" in allowed.text and B in allowed.text


def test_the_auth_middleware_sets_the_access_from_the_callers_permission(monkeypatch):
    from types import SimpleNamespace

    import middleware.middleware as mw
    from shared.auth.auth import PlanTier, TenantContext

    class _Allow:
        async def check(self, tenant_id, plan_tier):
            return SimpleNamespace(allowed=True, limit=100, remaining=99, reset_at=0, retry_after=0)

    class _Quota:
        async def check_and_increment(self, tenant_id, plan_tier, path):
            return SimpleNamespace(quota_limit=100, quota_used=1, remaining=99, reset="2026-12-31",
                                   included=True, overage_service="ingestion")

    registry = SimpleNamespace(jwt_handler=None, api_key_validator=None, rate_limiter=_Allow(),
                               feature_gate=None, quota_engine=_Quota(), quota_notifier=None)
    permissions: list[str] = []

    async def _auth(request, jwt_handler, api_key_validator):
        return TenantContext(tenant_id=TENANT, plan_tier=PlanTier.ALPHA, permissions=list(permissions))

    monkeypatch.setattr(mw, "get_registry", lambda: registry)
    monkeypatch.setattr(mw, "_authenticate_async", _auth)
    monkeypatch.setattr(mw, "_evaluate_route_policy", lambda *a, **k: None)
    app = FastAPI()
    seen: list[bool] = []

    @app.get("/v1/probe")
    async def probe():
        seen.append(G.communication_graph_access())
        return {"ok": True}

    mw.register_middleware(app)
    client = TestClient(app)
    permissions[:] = ["read"]
    assert client.get("/v1/probe").status_code == 200
    permissions[:] = ["read", "agent_behavior"]
    assert client.get("/v1/probe").status_code == 200
    assert seen == [False, True]
