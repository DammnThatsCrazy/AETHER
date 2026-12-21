"""Attribution read routes and the opt-in graph view, through the framework.

The reader behind them is the one Campaign 360, MCP and the CLI share; here it
is built from fakes so the routes' own contract is what is tested: tenant
scope, 404 for a conversion not credited to the campaign, cursor errors as
409/403 with stable codes, and an unchanged legacy graph response.
"""

from __future__ import annotations

import os

os.environ.setdefault("AETHER_ENV", "local")

import pytest
from fastapi.testclient import TestClient

from journeys.campaign import routes as campaign_routes
from journeys.campaign.attribution_reader import AttributionReader
from tests.integration.test_campaign_registry_api import _build_app, _create_campaign
from tests.unit.test_attribution_graph import EDGES, VERTICES, ChainProof, FakeGraph
from tests.unit.test_attribution_reader import FakeConversions, FakeRuns, _conversion, _credit


@pytest.fixture()
def client():
    return TestClient(_build_app())


@pytest.fixture()
def wired(client, monkeypatch):
    campaign_id = _create_campaign(client, "Attribution reads")["campaign_id"]
    runs = FakeRuns([
        _credit("cr-1", "conv-1", campaign_id, "0.600000", gross="72.00", net="60.00", occurred="2026-10-01T00:00:00Z"),
        _credit("cr-2", "conv-2", campaign_id, "1.000000", run="run-2", occurred="2026-10-02T00:00:00Z"),
        _credit("cr-3", "conv-3", campaign_id, "1.000000", run="run-3", occurred="2026-10-03T00:00:00Z"),
    ])
    for c in runs.credits:
        c["tenant_id"] = "test-tenant"
    conversions = FakeConversions(*(_conversion(cid, tenant_id="test-tenant") for cid in ("conv-1", "conv-2", "conv-3")))
    graph = FakeGraph({**VERTICES, "tp-cr-1": "Touchpoint"}, [(t, a.replace("tp-1", "tp-cr-1"), b.replace("tp-1", "tp-cr-1"), w) for t, a, b, w in EDGES])
    for v in graph.vertices.values():
        v.properties["tenant_id"] = "test-tenant"
    for e in graph.edges:
        e.properties["tenant_id"] = "test-tenant"
    reader = AttributionReader(run_repo=runs, conversion_repo=conversions, proof=ChainProof(), graph_client=graph)
    monkeypatch.setattr(campaign_routes, "_attribution_reader", lambda: reader)
    return campaign_id, runs


def test_explain_route_returns_the_shared_reader_shape(client, wired) -> None:
    campaign_id, _ = wired
    resp = client.get(f"/v1/campaigns/{campaign_id}/attribution/conversions/conv-1")
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["state"] == "available" and data["credits"][0]["credit_id"] == "cr-1"


def test_explain_route_404_when_not_credited(client, wired) -> None:
    campaign_id, _ = wired
    resp = client.get(f"/v1/campaigns/{campaign_id}/attribution/conversions/conv-unknown")
    assert resp.status_code == 404
    assert resp.json()["error"]["details"]["reason"] == "not_attributed_to_campaign"


def test_unknown_campaign_is_404(client, wired) -> None:
    resp = client.get("/v1/campaigns/00000000-0000-0000-0000-000000000000/attribution/coverage")
    assert resp.status_code == 404


def test_list_route_pages_and_stale_cursor_is_409(client, wired) -> None:
    campaign_id, runs = wired
    first = client.get(f"/v1/campaigns/{campaign_id}/attribution/conversions", params={"limit": 2}).json()["data"]
    assert [c["conversion_id"] for c in first["conversions"]] == ["conv-1", "conv-2"]
    runs.credits.append({**runs.credits[0], "credit_id": "cr-9", "conversion_id": "conv-9"})
    resp = client.get(f"/v1/campaigns/{campaign_id}/attribution/conversions",
                      params={"limit": 2, "cursor": first["next_cursor"]})
    assert resp.status_code == 409
    assert resp.json()["error"]["details"]["code"] == "ATTRIBUTION_CURSOR_STALE"


def test_list_cursor_with_other_filters_is_403(client, wired) -> None:
    campaign_id, _ = wired
    first = client.get(f"/v1/campaigns/{campaign_id}/attribution/conversions", params={"limit": 1}).json()["data"]
    resp = client.get(f"/v1/campaigns/{campaign_id}/attribution/conversions",
                      params={"limit": 1, "model": "linear", "cursor": first["next_cursor"]})
    assert resp.status_code == 403
    assert resp.json()["error"]["details"]["code"] == "ATTRIBUTION_CURSOR_DENIED"


def test_bad_date_is_400(client, wired) -> None:
    campaign_id, _ = wired
    resp = client.get(f"/v1/campaigns/{campaign_id}/attribution/coverage", params={"start_date": "yesterday"})
    assert resp.status_code == 400


def test_graph_view_is_opt_in(client, wired) -> None:
    campaign_id, _ = wired
    resp = client.post(f"/v1/campaigns/{campaign_id}/graph",
                       json={"view": "attribution_v1", "conversion_id": "conv-1"})
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["view"] == "attribution_v1"
    assert data["layer_counts"]["H2A"] == 1


def test_legacy_graph_response_unchanged(client, wired) -> None:
    campaign_id, _ = wired
    resp = client.post(f"/v1/campaigns/{campaign_id}/graph", json={})
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert "view" not in data
    assert {"nodes", "edges", "truncated", "continuation_token"} <= set(data)


def test_graph_view_rejects_unknown_view(client, wired) -> None:
    campaign_id, _ = wired
    resp = client.post(f"/v1/campaigns/{campaign_id}/graph", json={"view": "other"})
    assert resp.status_code == 422
