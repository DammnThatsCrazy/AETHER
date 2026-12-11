"""WO-13 decision 4: a model the customer brings reads the agent attribution graph, never writes it."""
from __future__ import annotations

import pytest

import middleware.middleware as mw
from actions.agent_correlation import routes as correlation_routes
from tests.unit.test_access_kit_interaction_accounting import _request

P = correlation_routes.PREFIX
READS = {
    ("GET", f"{P}/timeline"): "attribution.timeline.read",
    ("GET", f"{P}/tasks/{{task_ref}}/chain"): "attribution.task_chain.read",
    ("GET", f"{P}/findings"): "attribution.findings.list",
    ("GET", f"{P}/findings/{{finding_id}}"): "attribution.finding.read",
}


def test_the_attribution_reads_are_named_query_capabilities_on_real_routes():
    served = {(method, route.path) for route in correlation_routes.router.routes
              for method in getattr(route, "methods", set())}
    for key, capability in READS.items():
        assert mw._ACCESS_KIT_CAPABILITIES[key] == capability
        assert mw._access_kit_class(capability) == "query"
        assert key in served, key
        # Plain reads, so the read-only delegated MCP OAuth token may call them.
        assert key[1] in mw._MCP_OAUTH_READ_ROUTES


@pytest.mark.parametrize("method,route", sorted(READS))
def test_cli_and_mcp_may_call_each_read(method, route):
    for surface in ("cli", "mcp_stdio", "mcp_http"):
        assert mw._access_kit_refusal(_request(surface=surface, route=route, method=method), route) is None


@pytest.mark.parametrize("method,route", [
    ("POST", f"{P}/findings"),
    ("POST", f"{P}/findings/{{finding_id}}/review"),
    ("POST", f"{P}/tasks"),
    ("POST", f"{P}/observations/{{provider}}/{{kind}}"),
    ("PUT", f"{P}/account-bindings/{{family}}"),
    ("POST", f"{P}/mcp"),
])
def test_no_attribution_write_is_offered_to_the_cli_or_mcp(method, route):
    refusal = mw._access_kit_refusal(_request(surface="mcp_http", route=route, method=method), route)
    assert refusal is not None and "ACCESS_KIT_CAPABILITY_UNAVAILABLE" in str(refusal.to_dict())


def test_every_correlation_capability_is_a_get():
    for (method, path), _capability in {**mw._ACCESS_KIT_CAPABILITIES, **mw._ACCESS_KIT_UNCAPPED_ROUTES}.items():
        if path.startswith(P):
            assert method == "GET", path
