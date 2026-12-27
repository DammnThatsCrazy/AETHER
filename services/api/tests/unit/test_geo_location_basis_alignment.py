"""Every geography surface declares its location basis; cluster geography counts one place per member."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

import graph.cluster.routes as cluster_routes
from graph.geo.location_basis import (
    ROLE_PRIORITY,
    SELECTION_ALL_ASSOCIATIONS,
    SELECTION_AS_STORED,
    SELECTION_PRIMARY,
    SELECTION_ROLE_FILTER,
    SOURCE_GRAPH_NODE_PROPERTY,
    SOURCE_LOCATION_FACTS,
    location_basis,
    primary_fact,
)
from graph.geo.location_policy import TenantLocationPolicy
from graph.geographic360 import provider as geo360
from journeys.exploration.adapters.geo import GeoSurfaceAdapter
from shared.common.common import BadRequestError


def _fact(subject, country, role, observed="2026-12-01T00:00:00+00:00"):
    return {"tenant_id": "t1", "subject_id": subject, "role": role, "observed_at": observed,
            "region": {"region_id": f"geo:country:{country}", "region_type": "country",
                       "country_code": country}}


def test_primary_fact_uses_geographic360_role_priority_then_time():
    assert geo360._ROLE_PRIORITY is ROLE_PRIORITY
    rows = [_fact("p", "DE", "network_egress", "2026-12-09T00:00:00+00:00"),
            _fact("p", "US", "shipping_address", "2026-01-01T00:00:00+00:00")]
    assert primary_fact(rows)["region"]["country_code"] == "US"
    newer = rows + [_fact("p", "CA", "shipping_address", "2026-06-01T00:00:00+00:00")]
    assert primary_fact(newer)["region"]["country_code"] == "CA"
    assert primary_fact([]) is None


def test_basis_says_whether_roles_are_known():
    prop = location_basis(SOURCE_GRAPH_NODE_PROPERTY, selection=SELECTION_AS_STORED)
    assert prop["roles"] is None and prop["roles_known"] is False and prop["roles_mixed"] is False
    facts = location_basis(SOURCE_LOCATION_FACTS, selection=SELECTION_PRIMARY,
                           roles=["network_egress", "shipping_address", ""])
    assert facts["roles"] == ["network_egress", "shipping_address"]
    assert facts["roles_mixed"] is True and facts["current_presence_asserted"] is False


# ── Cluster geography ───────────────────────────────────────────────────────


class _Repo:
    def __init__(self, rows):
        self.rows = rows

    async def active_facts_for_subject(self, tenant_id, subject_type, subject_id):
        return [r for r in self.rows if r["subject_id"] == subject_id]


class _Policies:
    async def for_tenant(self, tenant_id):
        return TenantLocationPolicy(tenant_id=tenant_id)


def _cluster(monkeypatch, rows, members):
    import graph.geo.location_facts as facts_module
    import graph.geo.location_policy as policy_module

    monkeypatch.setattr(facts_module, "location_fact_repo", _Repo(rows))
    monkeypatch.setattr(policy_module, "TenantLocationPolicyRepository", _Policies)
    monkeypatch.setattr(policy_module, "suppression_threshold", lambda role, n, policy: 1)
    monkeypatch.setattr(cluster_routes, "_require", lambda request, tenant_id: None)

    async def _vertex(*a, **k):
        return SimpleNamespace(vertex_id="c1")

    async def _members(*a, **k):
        return [SimpleNamespace(vertex_id=m) for m in members]

    monkeypatch.setattr(cluster_routes, "_get_cluster_vertex", _vertex)
    monkeypatch.setattr(cluster_routes, "_get_cluster_member_vertices", _members)


def _geography(role=None):
    return asyncio.run(cluster_routes.get_cluster_geography(
        "c1", request=None, tenant_id="t1", role=role, perspective=None, graph=None))["data"]


def test_cluster_counts_each_member_once_at_its_primary_place(monkeypatch):
    # p1 ships to the US but browses from Germany; p2 only has a German network place.
    rows = [_fact("p1", "US", "shipping_address"), _fact("p1", "DE", "network_egress"),
            _fact("p2", "DE", "network_egress")]
    _cluster(monkeypatch, rows, ["p1", "p2"])
    out = _geography()
    assert out["country_distribution"] == {"US": 1, "DE": 1}
    assert sum(out["country_distribution"].values()) == out["located_members"] == 2
    assert out["location_basis"]["selection"] == SELECTION_PRIMARY
    assert out["location_basis"]["roles"] == ["network_egress", "shipping_address"]
    assert out["location_basis"]["source"] == SOURCE_LOCATION_FACTS


def test_cluster_role_filter_counts_only_that_role(monkeypatch):
    rows = [_fact("p1", "US", "shipping_address"), _fact("p1", "DE", "network_egress"),
            _fact("p2", "DE", "network_egress")]
    _cluster(monkeypatch, rows, ["p1", "p2"])
    out = _geography(role="network_egress")
    assert out["country_distribution"] == {"DE": 2}
    assert out["location_basis"]["selection"] == SELECTION_ROLE_FILTER
    assert out["location_basis"]["roles"] == ["network_egress"]
    with pytest.raises(BadRequestError):
        _geography(role="home")


# ── Place dashboard and property-based surfaces ─────────────────────────────


class _Store:
    def __init__(self, rows):
        self.rows = rows

    async def find_many(self, filters=None, limit=100):
        return [r for r in self.rows if all(r.get(k) == v for k, v in (filters or {}).items())][:limit]


def test_place_dashboard_declares_every_association_or_role_filter():
    from graph.geo.location_summary import place_summary
    from shared.common.common import utc_now

    rows = [{**_fact(f"s{i}", "US", "observed_presence"), "lifecycle_state": "active",
             "last_recorded_at": utc_now().isoformat()} for i in range(3)]
    out = asyncio.run(place_summary("t1", store=_Store(rows), policies=_Policies()))
    assert out["location_basis"]["selection"] == SELECTION_ALL_ASSOCIATIONS
    filtered = asyncio.run(place_summary("t1", store=_Store(rows), policies=_Policies(),
                                         role="observed_presence"))
    assert filtered["location_basis"]["selection"] == SELECTION_ROLE_FILTER


def test_exploration_geo_says_its_countries_are_untyped_properties():
    node = SimpleNamespace(model_dump=lambda mode="json": {"properties": {"country": "US"}})
    out = GeoSurfaceAdapter.__new__(GeoSurfaceAdapter)._reshape(SimpleNamespace(nodes=[node]))
    assert out["countries"] == [{"country": "US", "count": 1}]
    assert out["location_basis"]["source"] == SOURCE_GRAPH_NODE_PROPERTY
    assert out["location_basis"]["roles_known"] is False


# ── Perspectives: what kind of "where" ──────────────────────────────────────


def test_every_location_role_has_one_perspective():
    from graph.geo.location_basis import PERSPECTIVES, ROLE_PERSPECTIVE, perspective_roles
    from shared.geo.generated_taxonomy import LOCATION_ROLES

    assert set(ROLE_PERSPECTIVE) == set(LOCATION_ROLES)
    assert set(ROLE_PERSPECTIVE.values()) == set(PERSPECTIVES)
    assert perspective_roles("network") == {"network_egress"}
    assert "agent_execution_region" not in perspective_roles("observed_presence")
    with pytest.raises(ValueError):
        perspective_roles("home")


def _summary_rows():
    from shared.common.common import utc_now

    now = utc_now().isoformat()
    rows = []
    for i in range(12):  # twelve people (above the k floor): each browses from DE and ships to the US
        rows.append({**_fact(f"s{i}", "DE", "network_egress"), "lifecycle_state": "active", "last_recorded_at": now})
        rows.append({**_fact(f"s{i}", "US", "shipping_address"), "lifecycle_state": "active", "last_recorded_at": now})
    return rows


def test_place_dashboard_counts_each_perspective_and_can_filter_to_one():
    from graph.geo.location_summary import place_summary

    out = asyncio.run(place_summary("t1", store=_Store(_summary_rows()), policies=_Policies()))
    assert out["location_basis"]["perspectives"] == ["commercial", "network"]
    assert out["perspective_subject_counts"] == {"commercial": 12, "network": 12}
    network = asyncio.run(place_summary("t1", store=_Store(_summary_rows()), policies=_Policies(),
                                        perspective="network"))
    assert network["perspective"] == "network"
    assert network["roles"] == ["network_egress"]
    assert [c["geo_id"] for c in network["children"]] == ["geo:country:DE"]
    with pytest.raises(ValueError):
        asyncio.run(place_summary("t1", store=_Store(_summary_rows()), policies=_Policies(),
                                  perspective="network", role="shipping_address"))


def test_cluster_perspective_filter(monkeypatch):
    rows = [_fact("p1", "US", "shipping_address"), _fact("p1", "DE", "network_egress")]
    _cluster(monkeypatch, rows, ["p1"])
    out = asyncio.run(cluster_routes.get_cluster_geography(
        "c1", request=None, tenant_id="t1", role=None, perspective="network", graph=None))["data"]
    assert out["country_distribution"] == {"DE": 1}
    assert out["location_basis"]["perspectives"] == ["network"]
    with pytest.raises(BadRequestError):
        asyncio.run(cluster_routes.get_cluster_geography(
            "c1", request=None, tenant_id="t1", role=None, perspective="home", graph=None))


def test_geo_evidence_separates_execution_and_travel_and_suppresses_small_cells():
    from graph.geo.location_summary import place_summary

    rows = _summary_rows()
    for i in range(12):
        for country, role, hour in [("CA", "agent_execution_region", 1), ("US", "observed_presence", 1),
                                    ("FR", "observed_presence", 2), ("UK", "observed_presence", 3),
                                    ("DE", "observed_presence", 3)]:
            rows.append({**_fact(f"s{i}", country, role, f"2026-11-01T0{hour}:00:00Z"),
                         "jurisdiction": {"jurisdiction_id": "j1"}, "lifecycle_state": "active"})
    rows.append({**_fact("small", "AU", "agent_execution_region"), "lifecycle_state": "active"})
    out = asyncio.run(place_summary("t1", store=_Store(rows), policies=_Policies(), basis="observed_in_window"))
    evidence = out["association_evidence"]
    assert evidence["jurisdictions"] == [{"jurisdiction_id": "j1", "subjects": 12}]
    assert evidence["simultaneous_role_conflicts"] == 12
    assert evidence["observed_presence_transitions"] == [
        {"from": "geo:country:US", "to": "geo:country:FR", "subjects": 12}]
    assert [r["country"] for r in evidence["infrastructure"]] == ["geo:country:CA", "geo:country:DE"]
    assert out["regional_baseline"]["shares"]["geo:country:DE"] == 12 / 13


def test_hierarchy_uses_explicit_parent_only():
    from graph.geo.location_summary import _child_key, _region_chain

    region = {"country_code": "CA", "region_type": "city", "region_id": "geo:city:a",
              "parent_region_id": "geo:admin_subregion:b"}
    chain = _region_chain(region)
    assert chain["continent"] is None and chain["metro"] is None
    assert _child_key(chain, "admin_subregion", region["parent_region_id"]) == ("geo:city:a", "city")
