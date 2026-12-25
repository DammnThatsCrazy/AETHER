"""The opt-in attribution_v1 graph view: four layers, bounded, resumable.

Seeds are the conversion's credited touchpoints and the action records of its
agent proof. The walk keeps one direction per edge, classifies every edge into
its relationship layer, shows excluded edges without counting them, and pages
in a stable order behind a cursor bound to tenant, rights, filters and data.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from actions.agent_correlation.projection import action_record_id
from journeys.campaign.attribution_cursor import AttributionCursorDenied, AttributionCursorStale
from journeys.campaign.attribution_reader import AttributionReader
from shared.graph.graph import Edge, Vertex
from shared.temporal.clock import FixedClock
from tests.unit.test_attribution_reader import CAMPAIGN_ID, TENANT, FakeConversions, FakeRuns, _conversion, _credit

AR1 = action_record_id(TENANT, "obs-1")
AR2 = action_record_id(TENANT, "obs-2")


class FakeGraph:
    def __init__(self, vertices: dict[str, str], edges: list[tuple[str, str, str, str]]) -> None:
        self.vertices = {vid: Vertex(vertex_type=vtype, vertex_id=vid, properties={"tenant_id": TENANT})
                         for vid, vtype in vertices.items()}
        self.edges = [Edge(edge_type=t, from_vertex_id=a, to_vertex_id=b,
                           properties={"tenant_id": TENANT}, created_at=when)
                      for t, a, b, when in edges]

    async def get_edges(self, vertex_id, edge_type=None, direction="out", include_revoked=False):
        return [e for e in self.edges if vertex_id in (e.from_vertex_id, e.to_vertex_id)]

    async def get_vertex_for_tenant(self, tenant_id, vertex_id):
        v = self.vertices.get(vertex_id)
        return v if v and v.properties.get("tenant_id") == tenant_id else None


class ChainProof:
    async def for_conversion(self, tenant_id, conversion):
        return {"state": "proven", "reason": None, "references": [], "gaps": [],
                "chain": {"observations": [{"observation_id": "obs-1"}, {"observation_id": "obs-2"}],
                          "proven_links": [{"verdict_id": "v-1"}], "unproven_links": [], "task": None, "gaps": []}}


T = "2026-10-05T10:00:00+00:00"
VERTICES = {"tp-cr-1": "Touchpoint", "user-1": "User", "agent-1": "Agent", "user-2": "User",
            "agent-2": "Agent", "device-1": "Device", AR1: "ActionRecord", AR2: "ActionRecord",
            "other-tenant": "User"}
EDGES = [
    ("VIEWED_PAGE", "user-1", "tp-cr-1", T),
    ("REFERRED_BY", "user-2", "user-1", T),
    ("USED_DEVICE", "user-1", "device-1", T),
    ("INTERACTS_WITH", "user-1", "agent-1", T),
    ("NOTIFIES", "agent-1", "user-2", T),
    ("CALLED", "agent-1", "agent-2", "2026-10-20T00:00:00+00:00"),
    ("CORRELATED_ACROSS_SOURCES", AR1, AR2, T),
]


class FakeTouchpoints:
    """The Silver touchpoint ledger: rows keyed by touchpoint_id, never graph vertices."""

    def __init__(self, rows: dict[str, dict]) -> None:
        self.rows = rows

    async def get(self, tenant_id, touchpoint_id):
        row = self.rows.get(touchpoint_id)
        return row if row and row.get("tenant_id") == tenant_id else None


def _reader(graph: FakeGraph, credits=None, touchpoints=None) -> AttributionReader:
    return AttributionReader(
        run_repo=FakeRuns(credits or [_credit("cr-1", "conv-1", CAMPAIGN_ID, "1.000000")]),
        conversion_repo=FakeConversions(_conversion()),
        proof=ChainProof(),
        graph_client=graph,
        touchpoint_repo=touchpoints,
        clock=FixedClock(datetime(2026, 11, 1, tzinfo=timezone.utc)),
    )


async def _graph(reader, rights=("campaign:read",), **request):
    return await reader.campaign_graph(TENANT, CAMPAIGN_ID, {"conversion_id": "conv-1", **request}, rights=rights)


def _types(out) -> set[str]:
    return {e["type"] for e in out["edges"]}


@pytest.mark.asyncio
async def test_t26_four_layers_each_one_direction() -> None:
    out = await _graph(_reader(FakeGraph(VERTICES, EDGES)))

    assert out["view"] == "attribution_v1" and out["state"] == "available"
    assert out["layer_counts"] == {"H2H": 1, "H2A": 1, "A2H": 1, "A2A": 1}
    by_type = {e["type"]: e for e in out["edges"]}
    assert (by_type["NOTIFIES"]["source"], by_type["NOTIFIES"]["target"]) == ("agent-1", "user-2")
    assert by_type["INTERACTS_WITH"]["layer"] == "H2A"
    assert len([e for e in out["edges"] if e["type"] == "NOTIFIES"]) == 1
    # Devices are shown but are not actors.
    assert out["actor_counts"] == {"human": 2, "agent": 2}
    assert out["as_of"] == "2026-11-01T00:00:00+00:00"
    assert out["credits"][0]["credit_id"] == "cr-1"


@pytest.mark.asyncio
async def test_correlated_across_sources_not_counted() -> None:
    out = await _graph(_reader(FakeGraph(VERTICES, EDGES)))

    corr = next(e for e in out["edges"] if e["type"] == "CORRELATED_ACROSS_SOURCES")
    assert corr["counted"] is False and corr["layer"] == "EXCLUDED"
    assert "EXCLUDED" not in out["layer_counts"]
    credit_edge = next(e for e in out["edges"] if e["type"] == "ATTRIBUTION_CREDIT")
    assert credit_edge["counted"] is False and credit_edge["evidence"] == ["cr-1"]


@pytest.mark.asyncio
async def test_t29_cycle_terminates() -> None:
    edges = EDGES + [("CALLED", "agent-2", "agent-1", T), ("CALLED", "agent-1", "agent-2", T)]
    out = await _graph(_reader(FakeGraph(VERTICES, edges)), depth=3)

    ids = [e["id"] for e in out["edges"]]
    assert len(ids) == len(set(ids))
    assert out["layer_counts"]["A2A"] == 3


@pytest.mark.asyncio
async def test_t29_depth_and_layer_filter() -> None:
    reader = _reader(FakeGraph(VERTICES, EDGES))
    shallow = await _graph(reader, depth=1)
    human = await _graph(reader, relationship_layers=["H2H", "H2A"])
    windowed = await _graph(reader, time_range={"start": "2026-10-01T00:00:00Z", "end": "2026-10-10T00:00:00Z"})

    assert _types(shallow) == {"VIEWED_PAGE", "CORRELATED_ACROSS_SOURCES", "ATTRIBUTION_CREDIT"}
    assert {"NOTIFIES", "CALLED"}.isdisjoint(_types(human))
    assert {"VIEWED_PAGE", "USED_DEVICE", "INTERACTS_WITH"} <= _types(human)
    assert "CALLED" not in _types(windowed) and "NOTIFIES" in _types(windowed)


@pytest.mark.asyncio
async def test_t29_truncate_and_resume_is_complete() -> None:
    reader = _reader(FakeGraph(VERTICES, EDGES))
    full = await _graph(reader)
    seen: list[str] = []
    token = None
    pages = 0
    while True:
        page = await _graph(reader, max_edges=2, continuation_token=token)
        seen += [e["id"] for e in page["edges"]]
        pages += 1
        assert len(page["edges"]) <= 2
        if not page["truncated"]:
            assert page["continuation_token"] is None
            break
        assert page["truncation_reason"] == "max_edges"
        token = page["continuation_token"]
    assert pages > 1
    assert len(seen) == len(set(seen))
    assert sorted(seen) == sorted(e["id"] for e in full["edges"])


@pytest.mark.asyncio
async def test_t30_cursor_denied_after_rights_change() -> None:
    reader = _reader(FakeGraph(VERTICES, EDGES))
    page = await _graph(reader, max_edges=2)
    with pytest.raises(AttributionCursorDenied):
        await _graph(reader, rights=("campaign:read", "admin"), max_edges=2, continuation_token=page["continuation_token"])
    with pytest.raises(AttributionCursorDenied):
        await _graph(reader, max_edges=2, depth=1, continuation_token=page["continuation_token"])


@pytest.mark.asyncio
async def test_cursor_stale_after_credit_change() -> None:
    reader = _reader(FakeGraph(VERTICES, EDGES))
    page = await _graph(reader, max_edges=2)
    reader._runs.credits.append(_credit("cr-2", "conv-1", "c-other", "0.100000"))
    with pytest.raises(AttributionCursorStale):
        await _graph(reader, max_edges=2, continuation_token=page["continuation_token"])


@pytest.mark.asyncio
async def test_other_tenant_vertices_never_appear() -> None:
    graph = FakeGraph(VERTICES, EDGES + [("VIEWED_PAGE", "other-tenant", "tp-cr-1", T)])
    graph.vertices["other-tenant"].properties["tenant_id"] = "tenant-b"
    out = await _graph(_reader(graph))
    assert "other-tenant" not in {n["id"] for n in out["nodes"]}


@pytest.mark.asyncio
async def test_limits_are_enforced() -> None:
    reader = _reader(FakeGraph(VERTICES, EDGES))
    for bad in ({"depth": 4}, {"max_edges": 1501}, {"max_nodes": 501}, {"relationship_layers": ["X2Y"]}):
        with pytest.raises(ValueError):
            await _graph(reader, **bad)


class BrokenGraph(FakeGraph):
    async def get_edges(self, vertex_id, edge_type=None, direction="out", include_revoked=False):
        raise TimeoutError("graph store timed out")


@pytest.mark.asyncio
async def test_graph_store_failure_is_unavailable_not_an_error() -> None:
    out = await _graph(_reader(BrokenGraph(VERTICES, EDGES)))
    assert out["state"] == "unavailable" and out["reason"] == "graph_read_failed"
    assert out["edges"] == [] and out["layer_counts"] == {}


@pytest.mark.asyncio
async def test_campaign_level_credit_failure_after_listing_is_unavailable() -> None:
    reader = _reader(FakeGraph(VERTICES, EDGES))
    calls = {"n": 0}
    original = reader._runs.campaign_credit_summary

    async def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] > 1:
            raise RuntimeError("store hiccup")
        return await original(*args, **kwargs)

    reader._runs.campaign_credit_summary = flaky
    out = await reader.campaign_graph(TENANT, CAMPAIGN_ID, {}, rights=("campaign:read",))
    assert out["state"] == "unavailable" and out["reason"] == "attribution_read_failed"


@pytest.mark.asyncio
async def test_date_only_end_includes_that_day_like_list_and_coverage() -> None:
    out = await _graph(_reader(FakeGraph(VERTICES, EDGES)),
                       time_range={"start": "2026-10-05", "end": "2026-10-05"})
    assert "INTERACTS_WITH" in _types(out)


@pytest.mark.asyncio
async def test_unparseable_time_range_is_rejected() -> None:
    with pytest.raises(ValueError):
        await _graph(_reader(FakeGraph(VERTICES, EDGES)), time_range={"end": "yesterday"})


@pytest.mark.asyncio
async def test_campaign_level_seeds_follow_the_requested_model() -> None:
    credits = [_credit("cr-1", "conv-1", CAMPAIGN_ID, "1.000000"),
               _credit("cr-9", "conv-9", CAMPAIGN_ID, "1.000000", model="last_touch", run="run-9")]
    graph = FakeGraph({**VERTICES, "tp-cr-9": "Touchpoint", "user-9": "User"},
                      EDGES + [("VIEWED_PAGE", "user-9", "tp-cr-9", T)])
    out = await _reader(graph, credits).campaign_graph(TENANT, CAMPAIGN_ID, {"model": "linear"},
                                                       rights=("campaign:read",))
    touched = {e["source"] for e in out["edges"]} | {e["target"] for e in out["edges"]}
    assert "tp-cr-1" in touched and "tp-cr-9" not in touched


@pytest.mark.asyncio
async def test_canonical_person_entities_count_as_humans() -> None:
    graph = FakeGraph({"tp-cr-1": "Touchpoint", "person-1": "Entity", "person-2": "Entity",
                       "system-1": "Entity", "agent-1": "Agent"},
                      [("VIEWED_PAGE", "person-1", "tp-cr-1", T), ("INTERACTS_WITH", "person-1", "agent-1", T),
                       ("NOTIFIES", "agent-1", "person-2", T), ("INTERACTS_WITH", "system-1", "agent-1", T)])
    graph.vertices["person-1"].properties["entity_type"] = "human"
    graph.vertices["person-2"].properties["identity_resolved"] = True
    graph.vertices["system-1"].properties["entity_type"] = "system"
    out = await _graph(_reader(graph))
    kinds = {n["id"]: n["actor_kind"] for n in out["nodes"]}
    assert kinds["person-1"] == "human" and kinds["person-2"] == "human" and kinds["system-1"] is None
    assert out["actor_counts"] == {"human": 2, "agent": 1}


@pytest.mark.asyncio
async def test_campaign_seed_limit_is_reported_not_silent(monkeypatch) -> None:
    from journeys.campaign import attribution_graph

    monkeypatch.setattr(attribution_graph, "MAX_CAMPAIGN_SEEDS", 2)
    credits = [_credit(f"cr-{i}", f"conv-{i}", CAMPAIGN_ID, "1.000000", run=f"run-{i}") for i in range(3)]
    out = await _reader(FakeGraph(VERTICES, EDGES), credits).campaign_graph(
        TENANT, CAMPAIGN_ID, {}, rights=("campaign:read",))
    assert "seed_limit" in {g["code"] for g in out["gaps"]}
    assert out["truncated"] is True and out["truncation_reason"] == "seed_limit"


def _dangling(out) -> set[str]:
    ids = {n["id"] for n in out["nodes"]}
    return {end for e in out["edges"] for end in (e["source"], e["target"])} - ids


LEDGER_VERTICES = {k: v for k, v in VERTICES.items() if k != "tp-cr-1"}
LEDGER_EDGES = [e for e in EDGES if e[2] != "tp-cr-1"]


@pytest.mark.asyncio
async def test_ledger_touchpoints_anchor_on_their_person_and_session() -> None:
    touchpoints = FakeTouchpoints({"tp-cr-1": {"tenant_id": TENANT, "touchpoint_id": "tp-cr-1",
                                               "profile_id": "user-1", "session_id": "sess-1", "occurred_at": T}})
    out = await _graph(_reader(FakeGraph(LEDGER_VERTICES, LEDGER_EDGES), touchpoints=touchpoints))

    assert {"INTERACTS_WITH", "USED_DEVICE"} <= _types(out)
    node = next(n for n in out["nodes"] if n["id"] == "tp-cr-1")
    assert node["type"] == "Touchpoint" and node["virtual"] is True
    anchor = next(e for e in out["edges"] if e["type"] == "TOUCHPOINT_SUBJECT")
    assert (anchor["source"], anchor["target"], anchor["counted"]) == ("tp-cr-1", "user-1", False)
    assert _dangling(out) == set()


@pytest.mark.asyncio
async def test_credit_edges_never_dangle_when_the_touchpoint_is_unknown() -> None:
    out = await _graph(_reader(FakeGraph(LEDGER_VERTICES, LEDGER_EDGES), touchpoints=FakeTouchpoints({})))

    assert _dangling(out) == set()
    assert "touchpoint_unresolved" in {g["code"] for g in out["gaps"]}


@pytest.mark.asyncio
async def test_cursor_stale_after_graph_change_between_pages() -> None:
    graph = FakeGraph(VERTICES, EDGES)
    reader = _reader(graph)
    page = await _graph(reader, max_edges=2)
    graph.edges.append(Edge(edge_type="INTERACTS_WITH", from_vertex_id="user-1", to_vertex_id="agent-2",
                            properties={"tenant_id": TENANT}, created_at=T))
    with pytest.raises(AttributionCursorStale):
        await _graph(reader, max_edges=2, continuation_token=page["continuation_token"])


@pytest.mark.asyncio
async def test_a_node_budget_smaller_than_an_edge_still_pages_to_completion() -> None:
    reader = _reader(FakeGraph(VERTICES, EDGES))
    full = await _graph(reader)
    seen: list[str] = []
    token = None
    while True:
        page = await _graph(reader, max_nodes=1, continuation_token=token)
        assert len(page["edges"]) == 1
        seen += [e["id"] for e in page["edges"]]
        if not page["truncated"]:
            break
        assert page["truncation_reason"] == "max_nodes"
        token = page["continuation_token"]
    assert sorted(seen) == sorted(e["id"] for e in full["edges"])


@pytest.mark.asyncio
@pytest.mark.parametrize("properties, evidence", [
    ({"evidence_refs": ["obs-1", "obs-2"]}, ["obs-1", "obs-2"]),            # what the writer stores
    ({"evidence_ids": ["old-1"]}, ["old-1"]),                               # edges written earlier
    ({"evidence_refs": str(["obs-1", "o'2"])}, ["obs-1", "o'2"]),           # Neptune stores every value as text
    ({"evidence_refs": '["obs-1"]'}, ["obs-1"]),
    ({"evidence_refs": "[]", "evidence_ids": "None"}, []),
    ({"evidence_refs": "obs-1"}, ["obs-1"]),
    ({"evidence_refs": "[broken"}, ["[broken"]),
    ({"evidence_refs": ["obs-1"], "evidence_ids": ["obs-1", "old-1"]}, ["obs-1", "old-1"]),
])
async def test_a_linked_edge_keeps_its_evidence(properties, evidence) -> None:
    graph = FakeGraph(VERTICES, EDGES)
    [edge] = [e for e in graph.edges if e.edge_type == "CORRELATED_ACROSS_SOURCES"]
    edge.properties.update(properties)
    out = await _graph(_reader(graph))
    [shown] = [e for e in out["edges"] if e["type"] == "CORRELATED_ACROSS_SOURCES"]
    assert shown["evidence"] == evidence


@pytest.mark.asyncio
async def test_a_shared_cluster_is_shown_but_is_not_human_contact() -> None:
    vertices = {**VERTICES, "cluster-1": "IdentityCluster", "user-3": "User"}
    edges = EDGES + [("MEMBER_OF_CLUSTER", "user-1", "cluster-1", T), ("MEMBER_OF_CLUSTER", "user-3", "cluster-1", T),
                     ("INTERACTS_WITH", "user-1", "tp-cr-1", T)]
    before = await _graph(_reader(FakeGraph(vertices, EDGES)))
    out = await _graph(_reader(FakeGraph(vertices, edges)), depth=2)
    link = next(e for e in out["edges"] if e["type"] == "MEMBER_OF_CLUSTER")
    assert link["counted"] is False
    assert out["layer_counts"]["H2H"] == before["layer_counts"]["H2H"]

    # Leaving out human contact leaves out the group too, so the walk does not reach its other members.
    agents_only = await _graph(_reader(FakeGraph(vertices, edges)), depth=3,
                               relationship_layers=["H2A", "A2H", "A2A"])
    assert "INTERACTS_WITH" in _types(agents_only) and "MEMBER_OF_CLUSTER" not in _types(agents_only)
