"""One event of a conversion, read from the same saved view as the graph, the table and the timeline (WO-26, WO-54)."""
from __future__ import annotations

import pytest

from shared.graph.graph import Edge, Vertex
from tests.unit.test_attribution_graph import EDGES, T, TENANT, VERTICES, FakeGraph, _dangling, _graph, _reader, _types
from tests.unit.test_attribution_reader import CAMPAIGN_ID, _credit

LATER = "2026-10-06T10:00:00+00:00"


def view():
    """A post that leads to a person, an overlapping campaign and a transfer, two of whose senders could be the source."""
    graph = FakeGraph({**VERTICES, "tp-cr-2": "Touchpoint", "wallet-1": "Wallet", "user-3": "User"},
                      [*EDGES, ("VIEWED_PAGE", "user-1", "tp-cr-2", T), ("INTERACTS_WITH", "user-3", "user-2", LATER)])
    graph.edges.append(Edge(edge_type="TRANSFERRED", from_vertex_id="user-1", to_vertex_id="user-2", created_at=LATER,
                            properties={"tenant_id": TENANT, "payment_state": "refunded", "confidence": 0.9,
                                        "channel": "wallet", "evidence_refs": ["tx-1"]}))
    credits = [_credit("cr-1", "conv-1", CAMPAIGN_ID, "0.600000", gross="72.00", net="60.00"),
               _credit("cr-2", "conv-1", "camp-2", "0.400000", gross="48.00", net="40.00")]
    return _reader(graph, credits), graph


def edge(out, kind):
    return next(e for e in out["edges"] if e["type"] == kind)


@pytest.mark.asyncio
async def test_a_post_a_campaign_and_a_transfer_tell_the_same_story() -> None:
    reader, _ = view()
    whole = await _graph(reader)
    transfer = edge(whole, "TRANSFERRED")
    seen = [await _graph(reader, focus=one) for one in ("tp-cr-1", "campaign:camp-2", transfer["id"], "user-2")]
    for out in seen:
        assert {k: out[k] for k in ("snapshot", "edges", "nodes", "actor_counts", "layer_counts", "credits", "conversion")} \
            == {k: whole[k] for k in ("snapshot", "edges", "nodes", "actor_counts", "layer_counts", "credits", "conversion")}
    post, campaign, money, person = (out["focus"] for out in seen)
    assert whole["conversion"]["money"]["net"] and whole["focus"] is None
    assert (post["kind"], campaign["kind"], money["kind"], person["kind"]) == ("node", "campaign", "edge", "node")
    assert campaign["share"] == {"weight": "0.400000", "gross": "48.00", "net": "40.00", "currency": campaign["share"]["currency"]}
    assert money["edge"] == transfer and money["evidence"] == ["tx-1"]
    known = {e["id"] for e in whole["edges"]}
    for focus in (post, campaign, money, person):
        assert {i for path in focus["paths"] for i in path} | set(focus["timeline"]) <= known


@pytest.mark.asyncio
async def test_every_path_and_every_other_possible_source_is_shown() -> None:
    reader, _ = view()
    out = await _graph(reader, focus="user-2")
    focus, by_id = out["focus"], {e["id"]: e for e in out["edges"]}
    assert focus["owner"] == "profile360"
    assert {(p["from"], by_id[p["edge_id"]]["type"], p["on_path"]) for p in focus["parents"]} \
        == {("agent-1", "NOTIFIES", False), ("user-1", "TRANSFERRED", True), ("user-3", "INTERACTS_WITH", False)}
    paths = [[by_id[i]["type"] for i in path] for path in focus["paths"]]
    assert len(paths) == 4 and all(p[0] == "ATTRIBUTION_CREDIT" and p[1] == "VIEWED_PAGE" and len(p) == 3 for p in paths)
    moments = [by_id[i]["valid_from"] for i in focus["timeline"]]
    assert moments == sorted(moments) and len(moments) == 4


@pytest.mark.asyncio
async def test_a_gap_ends_the_way_and_says_why() -> None:
    reader, _ = view()
    shallow = await _graph(reader, depth=1, focus="user-1")
    [stop] = [s for s in shallow["focus"]["stops"] if s["node"] == "user-1"]
    assert stop["reason"] == "depth" and "not read" in stop["detail"]
    assert next(n for n in shallow["nodes"] if n["id"] == "user-1")["stopped"] == "depth"
    unknown = await _graph(reader, focus="user-99")
    assert unknown["focus"] == {"id": "user-99", "kind": "missing", "reason": "not_in_view",
                                "detail": unknown["focus"]["detail"]} and unknown["state"] == "available"


@pytest.mark.asyncio
@pytest.mark.parametrize("asked, there, gone", [
    ({"actor_roles": ["human"]}, {"TRANSFERRED", "REFERRED_BY", "ATTRIBUTION_CREDIT"}, {"NOTIFIES", "CALLED", "INTERACTS_WITH-H2A"}),
    ({"payment_states": ["refunded"]}, {"TRANSFERRED"}, {"REFERRED_BY", "NOTIFIES"}),
    ({"channels": ["wallet"]}, {"TRANSFERRED"}, {"NOTIFIES", "ATTRIBUTION_CREDIT"}),
    ({"min_confidence": 0.8}, {"TRANSFERRED", "ATTRIBUTION_CREDIT"}, {"REFERRED_BY"}),
])
async def test_filters_hide_links_and_never_change_the_snapshot(asked, there, gone) -> None:
    reader, _ = view()
    whole, out = await _graph(reader), await _graph(reader, **asked)
    assert there <= _types(out) and not gone & _types(out)
    assert out["snapshot"] == whole["snapshot"] and out["conversion"] == whole["conversion"] and _dangling(out) == set()
    assert sum(out["layer_counts"].values()) == sum(e["counted"] for e in out["edges"])


@pytest.mark.asyncio
async def test_links_that_do_not_say_what_was_asked_are_counted_not_dropped_in_silence() -> None:
    reader, _ = view()
    out = await _graph(reader, min_confidence=0.8)
    [gap] = [g for g in out["gaps"] if g["code"] == "filter_not_stated"]
    stated = await _graph(reader)
    unsaid = [e for e in stated["edges"] if e["confidence"] is None and e["type"] != "ATTRIBUTION_CREDIT"]
    assert gap["detail"].startswith(str(len(unsaid)))


@pytest.mark.asyncio
async def test_a_cursor_belongs_to_its_filters_but_not_to_the_event_looked_at() -> None:
    from journeys.campaign.attribution_cursor import AttributionCursorDenied

    reader, _ = view()
    page = await _graph(reader, max_edges=2)
    again = await _graph(reader, max_edges=2, focus="user-2", continuation_token=page["continuation_token"])
    assert again["focus"]["kind"] == "node"            # also when the event is not on this page
    with pytest.raises(AttributionCursorDenied):
        await _graph(reader, max_edges=2, channels=["wallet"], continuation_token=page["continuation_token"])


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [{"actor_roles": ["robot"]}, {"min_confidence": 1.5}])
async def test_a_filter_that_means_nothing_is_refused(bad) -> None:
    with pytest.raises(ValueError):
        await _graph(view()[0], **bad)


@pytest.mark.asyncio
async def test_somebody_elses_vertex_is_not_a_source() -> None:
    reader, graph = view()
    graph.vertices["spy"] = Vertex(vertex_type="User", vertex_id="spy", properties={"tenant_id": "tenant-b"})
    graph.edges.append(Edge(edge_type="NOTIFIES", from_vertex_id="spy", to_vertex_id="user-2", created_at=T,
                            properties={"tenant_id": TENANT}))
    assert "spy" not in str(await _graph(reader, focus="user-2"))


@pytest.mark.asyncio
async def test_a_hundred_equal_ways_are_cut_and_said() -> None:
    reader, graph = view()
    graph.edges += [Edge(edge_type="NOTIFIES", from_vertex_id="user-1", to_vertex_id="user-2", properties={"tenant_id": TENANT},
                         created_at=f"2026-10-07T10:{n:02}:00+00:00") for n in range(60)]
    focus = (await _graph(reader, focus="user-2"))["focus"]
    assert len(focus["paths"]) == 25 and focus["more_paths"] is True


@pytest.mark.asyncio
async def test_a_cursor_ends_when_a_link_on_another_page_stops_matching() -> None:
    from journeys.campaign.attribution_cursor import AttributionCursorStale

    reader, graph = view()
    for link in graph.edges:
        link.properties.setdefault("confidence", 0.9)
    page = await _graph(reader, max_edges=4, min_confidence=0.8)
    changed = next(e for e in graph.edges if any(s["type"] == e.edge_type and s["source"] == e.from_vertex_id for s in page["edges"]))
    assert page["continuation_token"]
    changed.properties["confidence"] = 0.1
    with pytest.raises(AttributionCursorStale):
        await _graph(reader, max_edges=4, min_confidence=0.8, continuation_token=page["continuation_token"])
