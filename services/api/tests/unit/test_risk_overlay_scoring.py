"""Risk overlays never read an unknown source or a missing score as zero risk."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, Optional

import pytest

from graph.risk_overlay import builder, routes
from graph.risk_overlay.builder import (
    RiskOverlaySourceNotFound,
    build_flow_overlay,
    build_fraud_overlay,
)
from graph.risk_overlay.models import RiskOverlayBuildRequest
from shared.common.common import NotFoundError

T = "tenant-a"


class _Rows:
    def __init__(self, by_id: Optional[dict[str, dict]] = None, by_parent: Optional[list[dict]] = None):
        self.by_id, self.by_parent = by_id or {}, by_parent or []

    async def get(self, row_id: str) -> Optional[dict]:
        return self.by_id.get(row_id)

    async def list_by_network(self, network_id: str) -> list[dict]:
        return list(self.by_parent)

    async def list_by_trace(self, trace_id: str) -> list[dict]:
        return list(self.by_parent)


def _fraud(monkeypatch, network: Optional[dict], members=(), edges=()) -> None:
    monkeypatch.setattr(builder, "FraudNetworkRepository", lambda: _Rows({"n1": network} if network else {}))
    monkeypatch.setattr(builder, "FraudNetworkMemberRepository", lambda: _Rows(by_parent=list(members)))
    monkeypatch.setattr(builder, "FraudNetworkEdgeRepository", lambda: _Rows(by_parent=list(edges)))


def _flow(monkeypatch, trace: Optional[dict], paths=()) -> None:
    monkeypatch.setattr(builder, "FlowTraceRepository", lambda: _Rows({"t1": trace} if trace else {}))
    monkeypatch.setattr(builder, "FlowTracePathRepository", lambda: _Rows(by_parent=list(paths)))


def test_unknown_or_foreign_fraud_network_is_not_found(monkeypatch) -> None:
    _fraud(monkeypatch, None)
    with pytest.raises(RiskOverlaySourceNotFound):
        asyncio.run(build_fraud_overlay(T, "n1"))
    _fraud(monkeypatch, {"tenant_id": "tenant-b", "risk_score": 80})
    with pytest.raises(RiskOverlaySourceNotFound):
        asyncio.run(build_fraud_overlay(T, "n1"))


def test_unknown_or_foreign_flow_trace_is_not_found(monkeypatch) -> None:
    _flow(monkeypatch, None)
    with pytest.raises(RiskOverlaySourceNotFound):
        asyncio.run(build_flow_overlay(T, "t1"))
    _flow(monkeypatch, {"tenant_id": "tenant-b"})
    with pytest.raises(RiskOverlaySourceNotFound):
        asyncio.run(build_flow_overlay(T, "t1"))


def test_fraud_overlay_without_scores_is_unscored_not_zero(monkeypatch) -> None:
    _fraud(monkeypatch, {"tenant_id": T},
           members=[{"entity_id": "e1"}, {"entity_id": "e2", "risk_score": 40, "confidence": 0.5}],
           edges=[{"id": "x", "from_entity_id": "e1", "to_entity_id": "e2"}])
    overlay = asyncio.run(build_fraud_overlay(T, "n1"))
    assert overlay.overlay_risk_score is None and overlay.score_state == "unscored"
    scores = {n.entity_id: (n.risk_score, n.confidence) for n in overlay.nodes}
    assert scores == {"e1": (None, None), "e2": (40.0, 0.5)}
    assert overlay.edges[0].risk_score is None


def test_scored_fraud_overlay_keeps_its_score_including_a_real_zero(monkeypatch) -> None:
    _fraud(monkeypatch, {"tenant_id": T, "risk_score": 72.5})
    overlay = asyncio.run(build_fraud_overlay(T, "n1"))
    assert (overlay.overlay_risk_score, overlay.score_state) == (72.5, "scored")
    _fraud(monkeypatch, {"tenant_id": T, "risk_score": 0})
    overlay = asyncio.run(build_fraud_overlay(T, "n1"))
    assert (overlay.overlay_risk_score, overlay.score_state) == (0.0, "scored")


def test_unrepresentable_source_scores_are_unscored_not_a_failed_build(monkeypatch) -> None:
    members = [{"entity_id": "m1", "risk_score": float("nan"), "confidence": 1.5},
               {"entity_id": "m2", "risk_score": 250, "confidence": float("inf")}]
    edges = [{"from_entity_id": "m1", "to_entity_id": "m2", "risk_score": -3}]
    _fraud(monkeypatch, {"tenant_id": T, "risk_score": float("inf")}, members, edges)
    overlay = asyncio.run(build_fraud_overlay(T, "n1"))
    assert overlay.score_state == "unscored" and overlay.overlay_risk_score is None
    assert all(n.risk_score is None and n.confidence is None for n in overlay.nodes)
    assert overlay.edges[0].risk_score is None


def test_flow_overlay_averages_only_scored_paths(monkeypatch) -> None:
    _flow(monkeypatch, {"tenant_id": T, "risk_score": 55}, paths=[
        {"path_nodes": ["a", "b"], "risk_score": 60},
        {"path_nodes": ["a", "b"]},
        {"path_nodes": ["c", "d"]},
    ])
    overlay = asyncio.run(build_flow_overlay(T, "t1"))
    assert (overlay.overlay_risk_score, overlay.score_state) == (55.0, "scored")
    nodes = {n.entity_id: (n.risk_score, n.confidence) for n in overlay.nodes}
    assert nodes == {"a": (60.0, 1.0), "b": (60.0, 1.0), "c": (None, None), "d": (None, None)}
    edges = {(e.source, e.target): (e.risk_score, e.transfer_count) for e in overlay.edges}
    assert edges == {("a", "b"): (60.0, 2), ("c", "d"): (None, 1)}


def test_flow_overlay_without_a_trace_score_is_unscored(monkeypatch) -> None:
    _flow(monkeypatch, {"tenant_id": T}, paths=[])
    overlay = asyncio.run(build_flow_overlay(T, "t1"))
    assert overlay.overlay_risk_score is None and overlay.score_state == "unscored"


class _Snapshots:
    def __init__(self) -> None:
        self.created: list[dict] = []

    async def create(self, row: dict) -> dict:
        self.created.append(row)
        return row


class _Producer:
    def __init__(self) -> None:
        self.events: list[Any] = []

    async def publish(self, event: Any) -> None:
        self.events.append(event)


def _request() -> Any:
    tenant = SimpleNamespace(tenant_id=T, require_permission=lambda permission: None)
    return SimpleNamespace(state=SimpleNamespace(tenant=tenant))


@pytest.mark.parametrize("kind", ["fraud", "flow"])
def test_route_answers_404_and_stores_nothing_for_an_unknown_source(monkeypatch, kind) -> None:
    monkeypatch.setattr(routes, "_require_feature", lambda: None)
    snapshots, producer = _Snapshots(), _Producer()
    monkeypatch.setattr(routes, "_snapshots", snapshots)
    if kind == "fraud":
        _fraud(monkeypatch, None)
        call = routes.build_fraud_network_overlay
        body = RiskOverlayBuildRequest(tenant_id=T, source_id="n1", source_type="fraud_network")
    else:
        _flow(monkeypatch, None)
        call = routes.build_flow_trace_overlay
        body = RiskOverlayBuildRequest(tenant_id=T, source_id="t1", source_type="flow_trace")
    with pytest.raises(NotFoundError):
        asyncio.run(call(body, _request(), producer))
    assert snapshots.created == [] and producer.events == []


def test_route_stores_the_score_state_with_the_snapshot(monkeypatch) -> None:
    monkeypatch.setattr(routes, "_require_feature", lambda: None)
    snapshots, producer = _Snapshots(), _Producer()
    monkeypatch.setattr(routes, "_snapshots", snapshots)
    _fraud(monkeypatch, {"tenant_id": T})
    body = RiskOverlayBuildRequest(tenant_id=T, source_id="n1", source_type="fraud_network")
    result = asyncio.run(routes.build_fraud_network_overlay(body, _request(), producer))
    assert result["overlay"]["score_state"] == "unscored"
    assert snapshots.created[0]["overlay_risk_score"] is None
    assert snapshots.created[0]["score_state"] == "unscored"
    assert len(producer.events) == 1


def test_flow_overlay_counts_each_transfer_once(monkeypatch) -> None:
    """Two paths that share a transfer do not turn it into two transfers."""
    _flow(monkeypatch, {"tenant_id": T, "risk_score": 55}, paths=[
        {"path_nodes": ["a", "b", "c"], "path_edges": ["t1", "t2"], "risk_score": 40},
        {"path_nodes": ["a", "b", "c"], "path_edges": ["t1", "t3"], "risk_score": 40},
    ])
    overlay = asyncio.run(build_flow_overlay(T, "t1"))
    assert {(e.source, e.target): e.transfer_count for e in overlay.edges} == {("a", "b"): 1, ("b", "c"): 2}
