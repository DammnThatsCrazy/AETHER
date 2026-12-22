"""WO-18: the trading reads are named on their real routes, are plain
queries, stay off the delegated OAuth allowlist, and every trading write
(observation intake, tenant registry, Dune label feed) stays unnamed so a
CLI- or MCP-marked call to it is refused."""
from __future__ import annotations

from types import SimpleNamespace

import middleware.middleware as mw
from connectors.external_account_observability import trading_routes

TRADING_READS = {
    ("GET", "/v1/profile/{entity_id}/trading-activity"): "trading.activity.read",
    ("GET", "/v1/profile/{entity_id}/agent/trading"): "trading.agent.read",
    ("GET", "/v1/profile/{entity_id}/trading-reconciliation"): "trading.reconciliation.read",
    ("GET", "/v1/observability/external-accounts/trading-observations/coverage"): "trading.coverage.read",
    ("GET", "/v1/web3/trading-platforms"): "trading.platforms.read",
    ("POST", "/v1/web3/classify/trading-platform"): "trading.classify.read",
}


def _served() -> set[tuple[str, str]]:
    return {(m, r.path) for r in trading_routes.router.routes for m in getattr(r, "methods", set()) or set()}


def test_trading_reads_are_named_query_capabilities_off_delegated_sessions():
    for key, capability in TRADING_READS.items():
        assert mw._ACCESS_KIT_CAPABILITIES[key] == capability
        assert mw._access_kit_class(capability) == "query"
        assert capability in mw._NOT_DELEGATED_CAPABILITIES
        assert key[1] not in mw._MCP_OAUTH_READ_ROUTES


def test_trading_reads_are_served():
    served = _served()
    for key in TRADING_READS:
        assert key in served, key


def test_classify_is_read_semantic_for_route_policy():
    assert ("POST", "/v1/web3/classify/trading-platform") in mw._READ_SEMANTIC_POST_ROUTES


def test_every_trading_write_is_refused_from_the_access_kit():
    writes = {key for key in _served() if key[0] != "GET"} - set(TRADING_READS)
    assert ("POST", "/v1/observability/external-accounts/trading-observations/batch") in writes
    for method, path in writes:
        assert (method, path) not in mw._ACCESS_KIT_CAPABILITIES
        assert (method, path) not in mw._ACCESS_KIT_UNCAPPED_ROUTES
        assert (method, path) not in mw._READ_SEMANTIC_POST_ROUTES
        request = SimpleNamespace(method=method, headers={"x-aether-access-surface": "cli"})
        assert mw._access_kit_refusal(request, path) is not None, (method, path)
