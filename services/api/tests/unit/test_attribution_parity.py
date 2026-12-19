"""T35: one conversion, the same numbers on every surface.

A seeded conversion is read through the shared reader, the explain and list
HTTP routes, and the graph view. Every surface must carry the same credit IDs,
amounts, gap codes, timestamps and snapshot. The expected values live in
``tests/fixtures/attribution/explain-v1.json``, which the Access Kit and the
web tests also read, so a change to the reader's shape fails all three.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("AETHER_ENV", "local")

import pytest
from fastapi.testclient import TestClient

from journeys.campaign import routes as campaign_routes
from journeys.campaign.attribution_reader import AttributionReader
from tests.integration.test_campaign_registry_api import _build_app, _create_campaign
from tests.unit.test_attribution_graph import ChainProof, FakeGraph
from tests.unit.test_attribution_reader import FakeConversions, FakeRuns, _conversion, _credit

FIXTURE = Path(__file__).resolve().parents[4] / "tests" / "fixtures" / "attribution" / "explain-v1.json"
EXPECTED = json.loads(FIXTURE.read_text())
OCCURRED = "2026-10-01T00:00:00Z"


def _seed(tenant: str, campaign: str) -> AttributionReader:
    credits = [
        _credit("cr-1", "conv-1", campaign, "0.600000", gross="72.00", net="60.00", occurred=OCCURRED),
        _credit("cr-2", "conv-1", "camp-2", "0.300000", gross="36.00", net="30.00", occurred=OCCURRED),
    ]
    for c in credits:
        c["tenant_id"] = tenant
    graph = FakeGraph({"tp-cr-1": "Touchpoint", "tp-cr-2": "Touchpoint"}, [])
    for v in graph.vertices.values():
        v.properties["tenant_id"] = tenant
    return AttributionReader(
        run_repo=FakeRuns(credits),
        conversion_repo=FakeConversions(_conversion("conv-1", tenant_id=tenant, occurred_at=OCCURRED)),
        proof=ChainProof(),
        graph_client=graph,
    )


def _as_fixture_campaign(payload: dict, campaign: str) -> dict:
    """Route campaigns get a generated ID; map it back to the fixture's."""
    return json.loads(json.dumps(payload).replace(campaign, "camp-1"))


@pytest.mark.asyncio
async def test_reader_matches_the_shared_fixture() -> None:
    out = await _seed("tenant-a", "camp-1").explain_conversion("tenant-a", "camp-1", "conv-1")
    assert out == EXPECTED


@pytest.fixture()
def route_campaign(monkeypatch):
    client = TestClient(_build_app())
    campaign = _create_campaign(client, "Parity")["campaign_id"]
    reader = _seed("test-tenant", campaign)
    monkeypatch.setattr(campaign_routes, "_attribution_reader", lambda: reader)
    return client, campaign


def test_routes_and_graph_carry_the_same_numbers(route_campaign) -> None:
    client, campaign = route_campaign
    base = f"/v1/campaigns/{campaign}"

    explained = client.get(f"{base}/attribution/conversions/conv-1")
    assert explained.status_code == 200, explained.text
    assert _as_fixture_campaign(explained.json()["data"], campaign) == EXPECTED

    listed = client.get(f"{base}/attribution/conversions").json()["data"]
    row = next(r for r in listed["conversions"] if r["conversion_id"] == "conv-1")
    assert row["occurred_at"] == EXPECTED["conversion"]["occurred_at"]
    share = EXPECTED["campaign_share"]
    assert (row["campaign_weight"], row["attributed_gross"], row["attributed_net"]) == (
        share["weight"], share["gross"], share["net"])
    assert row["attribution_run_id"] == EXPECTED["run"]["attribution_run_id"]

    graph = client.post(f"{base}/graph", json={"view": "attribution_v1", "conversion_id": "conv-1"})
    assert graph.status_code == 200, graph.text
    data = _as_fixture_campaign(graph.json()["data"], campaign)
    assert data["credits"] == EXPECTED["credits"]
    assert [g["code"] for g in data["gaps"] if g["code"] in {g2["code"] for g2 in EXPECTED["gaps"]}] == [
        g["code"] for g in EXPECTED["gaps"]]
    credit_edges = sorted((e["evidence"][0], e["weight"], e["campaign_id"])
                          for e in data["edges"] if e["type"] == "ATTRIBUTION_CREDIT")
    assert credit_edges == sorted((c["credit_id"], c["weight"], c["campaign_id"]) for c in EXPECTED["credits"])
