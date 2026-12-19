"""The CLI and MCP may read origin explain and coverage; nothing that writes origin data."""
from __future__ import annotations

import pytest

import middleware.middleware as mw
from actions.origin import routes as origin_routes
from tests.unit.test_access_kit_interaction_accounting import _request

P = origin_routes.PREFIX
READS = {
    ("GET", f"{P}/requests/{{request_ref:path}}/explain"): "origins.explain.read",
    ("GET", f"{P}/coverage"): "origins.coverage.read",
}


def test_origin_reads_are_named_query_capabilities_on_real_routes():
    served = {(method, route.path) for route in origin_routes.router.routes
              for method in getattr(route, "methods", set())}
    for key, capability in READS.items():
        assert mw._ACCESS_KIT_CAPABILITIES[key] == capability
        assert mw._access_kit_class(capability) == "query"
        assert key in served, key
        assert key[1] in mw._MCP_OAUTH_READ_ROUTES


@pytest.mark.parametrize("method,route", sorted(READS))
def test_cli_and_mcp_may_call_each_origin_read(method, route):
    for surface in ("cli", "mcp_stdio", "mcp_http"):
        assert mw._access_kit_refusal(_request(surface=surface, route=route, method=method), route) is None


@pytest.mark.parametrize("method,route", [
    ("POST", f"{P}/records"),
    ("PUT", f"{P}/account-mappings/{{mapping_ref}}"),
    ("GET", f"{P}/account-mappings"),
])
def test_no_origin_write_or_admin_read_is_offered(method, route):
    refusal = mw._access_kit_refusal(_request(surface="mcp_http", route=route, method=method), route)
    assert refusal is not None and "ACCESS_KIT_CAPABILITY_UNAVAILABLE" in str(refusal.to_dict())
