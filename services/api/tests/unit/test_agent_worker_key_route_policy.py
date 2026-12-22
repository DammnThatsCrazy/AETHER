"""An agent worker's key can ask about a stop and report on runs, and nothing else."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from starlette.requests import Request

import middleware.middleware as mw
from actions.agent.worker_routes import worker_router
from config.settings import settings
from shared.auth.auth import Role, TenantContext

WORKER = ["agent:run_update"]
WORKER_ROUTES = {
    ("GET", "/v1/agent/runs/{run_id}/stop-check"),
    ("POST", "/v1/agent/runs/{run_id}/status"),
}
OTHER_ROUTES = [
    ("GET", "/v1/agent/runs/{run_id}"),
    ("GET", "/v1/agent/runs/stuck"),
    ("GET", "/v1/agent/objectives"),
    ("GET", "/v1/profile/{user_id}"),
    ("GET", "/v1/me/api-keys"),
    ("POST", "/v1/agent/dispatch"),
    ("POST", "/v1/agent/kill-switch"),
    ("POST", "/v1/profile/resolve"),
    ("POST", "/v1/batch"),
    ("GET", "/v1/not-in-the-registry"),
    # Right path, wrong method.
    ("POST", "/v1/agent/runs/{run_id}/stop-check"),
    ("GET", "/v1/agent/runs/{run_id}/status"),
]
CLASSES = ["legacy", "service_credential"]


@pytest.fixture(autouse=True)
def registry(monkeypatch):
    rr = SimpleNamespace(policy_enforcement_enabled=True, route_registry_enforced=True)
    monkeypatch.setattr(settings, "route_registry", rr, raising=False)
    return rr


def _decide(method, path, permissions, *, role=Role.EDITOR, credential_class="legacy"):
    request = Request({
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method,
        "scheme": "https", "path": path, "raw_path": path.encode(), "query_string": b"",
        "headers": [], "server": ("api.example.test", 443), "client": ("192.0.2.10", 1234),
    })
    context = TenantContext(tenant_id="tenant-a", role=role, permissions=permissions,
                            credential_class=credential_class)
    return mw._evaluate_route_policy(request, path, context)


@pytest.mark.parametrize("credential_class", CLASSES)
@pytest.mark.parametrize("method,path", sorted(WORKER_ROUTES))
def test_a_worker_key_reaches_its_own_routes(method, path, credential_class):
    assert _decide(method, path, WORKER, credential_class=credential_class) is None


@pytest.mark.parametrize("credential_class", CLASSES)
@pytest.mark.parametrize("method,path", OTHER_ROUTES)
def test_a_worker_key_reaches_nothing_else(method, path, credential_class):
    assert _decide(method, path, WORKER, credential_class=credential_class) is not None


def test_a_worker_key_is_confined_even_where_unknown_routes_are_only_logged(registry):
    registry.route_registry_enforced = False
    assert _decide("GET", "/v1/not-in-the-registry", WORKER) is not None


@pytest.mark.parametrize("method,path", sorted(WORKER_ROUTES))
def test_the_exception_is_only_for_the_worker_permission(method, path):
    if method == "POST":
        assert _decide(method, path, ["read"]) is not None
        assert _decide(method, path, ["agent:manage"]) is not None


def test_keys_with_wider_permissions_work_as_before():
    wide = ["read", "write", *WORKER]
    for method, path in [*WORKER_ROUTES, ("GET", "/v1/agent/objectives"), ("POST", "/v1/agent/dispatch")]:
        assert _decide(method, path, wide) is None
    assert _decide("GET", "/v1/agent/objectives", WORKER, role=Role.ADMIN) is None


def test_the_named_routes_are_the_real_ones():
    real = {(m, r.path) for r in worker_router.routes for m in r.methods}
    assert mw._AGENT_WORKER_ROUTES == WORKER_ROUTES and WORKER_ROUTES <= real
