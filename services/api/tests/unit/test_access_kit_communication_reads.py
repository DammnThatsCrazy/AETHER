"""WO-15: a model the customer brings reads agent communication metadata, never a body, never a write."""
from __future__ import annotations

import pytest

import middleware.middleware as mw
from actions.agent_communication import routes as communication_routes
from tests.unit.test_access_kit_interaction_accounting import _request

P = communication_routes.PREFIX
READS = {
    ("GET", f"{P}/observations"): "communications.observations.list",
    ("GET", f"{P}/observations/{{observation_id}}"): "communications.observation.read",
    ("GET", f"{P}/observations/{{observation_id}}/detail"): "communications.message.read",
    ("GET", f"{P}/agents/{{agent_entity_id}}/contacts"): "communications.contacts.read",
    ("GET", f"{P}/runs/{{run_id}}"): "communications.run.read",
    ("GET", f"{P}/analysis"): "communications.analysis.read",
    ("GET", f"{P}/interpretations"): "communications.interpretations.list",
}
# Bodies open only through the audited render route in the Aether app; ingest,
# analysis runs, reviews and retention are writes.
REFUSED = [
    ("GET", f"{P}/observations/{{observation_id}}/payload"),
    ("GET", f"{P}/observations/{{observation_id}}/render"),
    ("POST", f"{P}/observations/{{observation_id}}/translate"),
    ("POST", f"{P}/observations"),
    ("POST", f"{P}/otel"),
    ("POST", f"{P}/a2a"),
    ("POST", f"{P}/analysis"),
    ("POST", f"{P}/interpretations/{{interpretation_id}}/review"),
    ("POST", f"{P}/retention/apply"),
]


def _served():
    return {(method, route.path) for route in communication_routes.router.routes
            for method in getattr(route, "methods", set())}


def test_the_communication_reads_are_named_query_capabilities_on_real_routes():
    served = _served()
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


@pytest.mark.parametrize("method,route", REFUSED)
def test_no_body_and_no_write_is_offered_to_the_cli_or_mcp(method, route):
    assert (method, route) in _served(), route  # the refusal list names real routes
    for surface in ("cli", "mcp_http"):
        refusal = mw._access_kit_refusal(_request(surface=surface, route=route, method=method), route)
        assert refusal is not None and "ACCESS_KIT_CAPABILITY_UNAVAILABLE" in str(refusal.to_dict())


def test_every_named_communication_capability_is_a_metadata_get():
    for (method, path), _capability in {**mw._ACCESS_KIT_CAPABILITIES, **mw._ACCESS_KIT_UNCAPPED_ROUTES}.items():
        if path.startswith(P):
            assert method == "GET", path
            assert not path.endswith(("/payload", "/render")), path
