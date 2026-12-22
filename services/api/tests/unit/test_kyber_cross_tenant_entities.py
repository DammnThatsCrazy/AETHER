"""Kyber cross-tenant entity search: every tenant, no stated reason, every view in History."""

from __future__ import annotations

import pytest

from governance.kyber.access.capabilities import CAPABILITIES
from governance.kyber.access.roles import ROLE_TEMPLATES
from governance.kyber.graph import cross_tenant
from shared.graph.graph import Vertex


class _Graph:
    def __init__(self, vertices):
        self.vertices = vertices

    async def get_vertices_for_tenant(self, tenant_id, limit=1000):
        return [v for v in self.vertices if v.properties.get("tenant_id") == tenant_id][:limit]

    async def get_vertex_for_tenant(self, tenant_id, vertex_id):
        return next((v for v in self.vertices if v.vertex_id == vertex_id
                     and v.properties.get("tenant_id") == tenant_id), None)

    async def get_neighbors(self, vertex_id, **_):
        return [v for v in self.vertices if v.vertex_id != vertex_id]


def _v(vid, tenant, **props):
    return Vertex(vertex_type="Person", vertex_id=vid, properties={"tenant_id": tenant, **props} if tenant else props)


GRAPH = _Graph([
    _v("p1", "tenant-a", email="ada@example.com", display_name="Ada"),
    _v("p2", "tenant-b", email="ada.b@example.com"),
    _v("p3", "tenant-b", display_name="Bob"),
    _v("svc", None, name="ada-service"),  # platform topology carries no tenant
])


@pytest.mark.asyncio
async def test_search_spans_tenants_and_skips_platform_topology():
    found = await cross_tenant.search_entities(GRAPH, "ada", tenant_ids=["tenant-a", "tenant-b"])
    assert {(r["tenant_id"], r["vertex_id"]) for r in found["results"]} == {("tenant-a", "p1"), ("tenant-b", "p2")}
    assert found["tenant_count"] == 2 and found["truncated"] is False


@pytest.mark.asyncio
async def test_entities_in_the_canonical_spelling_are_found_too():
    from shared.graph.graph import tenant_of

    class Graph(_Graph):
        async def get_vertices_for_tenant(self, tenant_id, limit=1000):
            return [v for v in self.vertices if tenant_of(v.properties) == tenant_id][:limit]

        async def get_vertex_for_tenant(self, tenant_id, vertex_id):
            return next((v for v in await self.get_vertices_for_tenant(tenant_id) if v.vertex_id == vertex_id), None)

    graph = Graph([_v("c1", None, tenantId="tenant-a", name="Ada"), _v("c2", None, tenantId="tenant-a"),
                   _v("c3", None, tenantId="tenant-b")])
    found = await cross_tenant.search_entities(graph, "ada", tenant_ids=["tenant-a"])
    assert [(r["tenant_id"], r["vertex_id"]) for r in found["results"]] == [("tenant-a", "c1")]
    view = await cross_tenant.entity_view(graph, "tenant-a", "c1")
    assert view["tenant_id"] == "tenant-a" and [n["vertex_id"] for n in view["neighbors"]] == ["c2"]


@pytest.mark.asyncio
async def test_a_cut_scan_is_reported_not_read_as_no_match():
    found = await cross_tenant.search_entities(GRAPH, "zzz", tenant_ids=["tenant-a", "tenant-b"], scan_limit=2)
    assert found["results"] == [] and found["truncated"] is True and found["scanned"] == 2


@pytest.mark.asyncio
async def test_entity_view_keeps_to_the_entitys_own_tenant():
    view = await cross_tenant.entity_view(GRAPH, "tenant-b", "p2")
    assert view["found"] and view["tenant_id"] == "tenant-b"
    assert {n["vertex_id"] for n in view["neighbors"]} == {"p3"}
    assert (await cross_tenant.entity_view(GRAPH, "tenant-a", "p2"))["found"] is False


@pytest.mark.asyncio
async def test_every_search_and_view_is_written_to_history(monkeypatch):
    from governance.security import audit_ledger as ledger_module

    recorded = []

    async def record(**kwargs):
        recorded.append(kwargs)

    monkeypatch.setattr(ledger_module.audit_ledger, "record", record)
    monkeypatch.setattr("governance.kyber.access.dependencies.current_kyber_context",
                        lambda request: type("C", (), {"operator_id": "op-1"})())
    request = type("R", (), {"state": type("S", (), {})()})()
    await cross_tenant.record_history(request, action="view", tenant_id="tenant-b", resource_id="p2",
                                      metadata={"found": True})
    assert recorded[0]["event_type"] == "kyber.cross_tenant_entity.view"
    assert (recorded[0]["actor_id"], recorded[0]["tenant_id"], recorded[0]["resource_id"]) == ("op-1", "tenant-b", "p2")


def test_capability_is_d3_fleet_wide_and_granted_with_tenant_reads():
    cap = CAPABILITIES[cross_tenant.CROSS_TENANT_CAPABILITY]
    assert int(cap.max_disclosure) == 3 and cap.tenant_scoped is False
    for template in ROLE_TEMPLATES.values():
        if template.grants("kyber.graph.tenant.read"):
            assert template.grants(cross_tenant.CROSS_TENANT_CAPABILITY), template.template_id


@pytest.mark.asyncio
async def test_every_read_is_scoped_to_one_tenant():
    class _ScopedOnly(_Graph):
        async def get_all_vertices(self, limit=1000):  # pragma: no cover - must not be called
            raise AssertionError("cross-tenant search must not scan the whole graph")

    found = await cross_tenant.search_entities(_ScopedOnly(GRAPH.vertices), "b", tenant_ids=["tenant-b"])
    assert {r["vertex_id"] for r in found["results"]} == {"p2", "p3"} and found["tenants_searched"] == 1
