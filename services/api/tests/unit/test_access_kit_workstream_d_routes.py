"""Workstream D: the attribution reads are named on their real routes, are
plain queries, and stay off the delegated OAuth allowlist (they need
``campaign:read``, which a delegated token never carries)."""
from __future__ import annotations

import middleware.middleware as mw
from journeys.campaign import routes as campaign_routes

ATTRIBUTION_READS = {
    ("GET", "/v1/campaigns/{campaign_id}/attribution/conversions"): "attribution.conversions.list",
    ("GET", "/v1/campaigns/{campaign_id}/attribution/conversions/{conversion_id}"): "attribution.explain.read",
    ("GET", "/v1/campaigns/{campaign_id}/attribution/coverage"): "attribution.coverage.read",
    ("POST", "/v1/campaigns/{campaign_id}/graph"): "attribution.graph.read",
    ("GET", "/v1/campaigns/{campaign_id}/web3"): "campaigns.web3.read",
    ("GET", "/v1/campaigns/{campaign_id}/web3/finance"): "campaigns.web3_finance.read",
}


def test_attribution_reads_are_named_query_capabilities():
    for key, capability in ATTRIBUTION_READS.items():
        assert mw._ACCESS_KIT_CAPABILITIES[key] == capability
        assert mw._access_kit_class(capability) == "query"
        assert capability in mw._NOT_DELEGATED_CAPABILITIES


def test_attribution_reads_are_not_on_the_delegated_allowlist():
    for (_method, path) in ATTRIBUTION_READS:
        assert path not in mw._MCP_OAUTH_READ_ROUTES, path


def test_attribution_routes_are_served():
    served = {(m, r.path) for r in campaign_routes.router.routes for m in getattr(r, "methods", set()) or set()}
    for key in ATTRIBUTION_READS:
        assert key in served, key


def test_attribution_graph_post_is_a_read_for_route_policy_and_audit():
    """A read-only key must reach the graph view; POST here is a query."""
    key = ("POST", "/v1/campaigns/{campaign_id}/graph")
    assert key in mw._READ_SEMANTIC_POST_ROUTES
    # Still never offered to delegated OAuth sessions.
    assert key[1] not in mw._MCP_OAUTH_READ_ROUTES
