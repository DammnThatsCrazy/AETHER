"""Every kind of edge has one meaning, and only contact between people and agents counts as an interaction."""
from __future__ import annotations

import pytest

from shared.graph.edge_meaning import MEANINGS, counts_as, meaning_of, problems
from shared.graph.graph import EdgeType
from shared.relationship_spine.generated_relationship_predicate_registry import RELATIONSHIP_PREDICATES
from tests.unit.test_attribution_graph import EDGES, VERTICES, FakeGraph, T, _graph, _reader

EVERY_EDGE = sorted({v for k, v in vars(EdgeType).items() if not k.startswith("_") and isinstance(v, str)})


def test_every_edge_kind_and_every_predicate_has_exactly_one_meaning():
    assert problems() == []
    assert sum(len(kinds) for kinds in MEANINGS.values()) == len(EVERY_EDGE)
    assert all(meaning_of(p["graphEdgeType"]) for p in RELATIONSHIP_PREDICATES)


def test_a_new_edge_kind_without_a_meaning_and_a_retired_one_are_named(monkeypatch):
    monkeypatch.setattr(EdgeType, "WAVES_AT", "WAVES_AT", raising=False)
    monkeypatch.delattr(EdgeType, "MESSAGED")
    said = problems()
    assert any("WAVES_AT" in line for line in said) and any("MESSAGED" in line for line in said)


def test_an_unknown_kind_never_counts():
    assert meaning_of("NOBODY_KNOWS") is None
    assert counts_as("NOBODY_KNOWS", "human", "human") is None


@pytest.mark.parametrize("kind", [k for name, kinds in MEANINGS.items() if name != "contact" for k in sorted(kinds)])
def test_nothing_but_contact_is_ever_an_interaction(kind):
    assert counts_as(kind, "human", "human") is None


@pytest.mark.parametrize("source, target, layer", [
    ("human", "human", "H2H"), ("human", "agent", "H2A"), ("agent", "human", "A2H"), ("agent", "agent", "A2A"),
    ("human", None, None), (None, "agent", None)])
def test_who_was_in_contact_decides_the_layer(source, target, layer):
    assert counts_as("MESSAGED", source, target) == layer


@pytest.mark.asyncio
async def test_devices_and_pages_are_context_and_adding_them_changes_no_count():
    contact = [("INTERACTS_WITH", "user-1", "agent-1", T), ("MESSAGED", "agent-1", "agent-2", T)]
    vertices = {**VERTICES, "model-1": "AIModel", "session-1": "Session"}
    context = [("VIEWED_PAGE", "user-1", "tp-cr-1", T), ("USED_DEVICE", "user-1", "device-1", T),
               ("HAS_SESSION", "user-1", "session-1", T), ("SIMILAR_TO", "user-1", "user-2", T), ("OWNS_AGENT", "user-1", "agent-1", T)]
    seed = [("VIEWED_PAGE", "user-1", "tp-cr-1", T)]
    before = await _graph(_reader(FakeGraph(vertices, seed + contact)))
    after = await _graph(_reader(FakeGraph(vertices, context + contact)))
    assert before["layer_counts"] == after["layer_counts"] == {"H2A": 1, "A2A": 1}
    assert before["counting"] == "contact_v2"
    assert len(after["edges"]) > len(before["edges"])
    assert EDGES                                    # the shared fixture still walks


@pytest.mark.asyncio
@pytest.mark.parametrize("layer, shown", [("A2H", True), ("A2A", False)])
async def test_a_layer_filter_follows_who_was_in_contact(layer, shown):
    edges = [("INTERACTS_WITH", "user-1", "agent-1", T), ("MESSAGED", "agent-1", "user-2", T), ("VIEWED_PAGE", "user-1", "tp-cr-1", T)]
    out = await _graph(_reader(FakeGraph(VERTICES, edges)), relationship_layers=["H2H", "H2A", layer])
    assert any(e["type"] == "MESSAGED" for e in out["edges"]) is shown
    assert out["layer_counts"].get(layer, 0) == int(shown)
    assert out["actor_counts"]["human"] == (2 if shown else 1)
