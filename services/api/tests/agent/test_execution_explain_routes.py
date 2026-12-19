"""Workstream E, Task 5: ``executions explain`` and ``devices list`` routes.

Both are reads: they need the ``read`` permission, delegated MCP sessions
reach them through the existing read allowlist, and the CLI and MCP calls are
named query capabilities so the middleware audits them as reads.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

import middleware.middleware as mw
from actions.agent import execution_explain_routes as routes
from actions.agent.execution_explain import ExplainNotFound, ExplainUnavailable
from tests.unit.test_access_kit_interaction_accounting import _request

READS = {
    ("GET", "/v1/executions/{action_id}/explain"): "executions.explain.read",
    ("GET", "/v1/devices"): "devices.list.read",
}


class _Tenant:
    def __init__(self, perms: tuple[str, ...], user_id: str = "user-7") -> None:
        self.tenant_id = "tenant-a"
        self.user_id = user_id
        self._perms = perms

    def has_permission(self, perm: str) -> bool:
        return perm in self._perms


class _Reader:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    async def explain(self, tenant_id, action_id, *, workflow_run_id=None):
        self.calls.append((tenant_id, action_id, workflow_run_id))
        if action_id == "foreign":
            raise ExplainNotFound(action_id)
        if action_id == "down":
            raise ExplainUnavailable(action_id)
        return {"state": "complete", "action": {"action_id": action_id}}


class _Inventory:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    async def list(self, tenant_id, principal_id, *, start, end, cursor=None, limit=50):
        self.calls.append((tenant_id, principal_id, start, end, cursor, limit))
        if cursor == "bad":
            raise ValueError("invalid cursor")
        return {"state": "complete", "devices": [], "next_cursor": None}


def _client(monkeypatch, perms=("read",)) -> tuple[TestClient, _Reader, _Inventory]:
    reader, inventory = _Reader(), _Inventory()
    monkeypatch.setattr(routes, "get_explain_reader", lambda: reader)
    monkeypatch.setattr(routes, "get_device_inventory", lambda: inventory)
    app = FastAPI()

    @app.middleware("http")
    async def _tenant(request: Request, call_next):
        request.state.tenant = _Tenant(perms)
        return await call_next(request)

    app.include_router(routes.router)
    return TestClient(app), reader, inventory


def test_reads_are_named_query_capabilities_on_real_routes():
    served = {(m, r.path) for r in routes.router.routes for m in getattr(r, "methods", set())}
    for key, capability in READS.items():
        assert key in served, key
        assert mw._ACCESS_KIT_CAPABILITIES[key] == capability
        assert mw._access_kit_class(capability) == "query"


def test_delegated_sessions_follow_the_read_allowlist():
    for (_method, path) in READS:
        assert path in mw._MCP_OAUTH_READ_ROUTES


@pytest.mark.parametrize("method,route", sorted(READS))
def test_cli_and_mcp_may_call_each_read(method, route):
    for surface in ("cli", "mcp_stdio", "mcp_http"):
        assert mw._access_kit_refusal(_request(surface=surface, route=route, method=method), route) is None


def test_explain_needs_read_permission(monkeypatch):
    client, reader, _ = _client(monkeypatch, perms=())
    resp = client.get("/v1/executions/exec-1/explain", params={"run": "run-1"})
    assert resp.status_code == 403
    assert reader.calls == []


def test_devices_need_read_permission(monkeypatch):
    client, _, inventory = _client(monkeypatch, perms=())
    resp = client.get("/v1/devices", params={"start": "2026-12-01T00:00:00Z", "end": "2026-12-08T00:00:00Z"})
    assert resp.status_code == 403
    assert inventory.calls == []


def test_explain_passes_tenant_action_and_run(monkeypatch):
    client, reader, _ = _client(monkeypatch)
    resp = client.get("/v1/executions/exec-1/explain", params={"run": "run-1"})
    assert resp.status_code == 200
    assert resp.json()["data"]["action"]["action_id"] == "exec-1"
    assert reader.calls == [("tenant-a", "exec-1", "run-1")]


def test_explain_requires_run(monkeypatch):
    client, reader, _ = _client(monkeypatch)
    resp = client.get("/v1/executions/exec-1/explain")
    assert resp.status_code == 400
    assert reader.calls == []


def test_foreign_action_is_404(monkeypatch):
    client, _, _ = _client(monkeypatch)
    resp = client.get("/v1/executions/foreign/explain", params={"run": "run-1"})
    assert resp.status_code == 404


def test_source_outage_is_503(monkeypatch):
    client, _, _ = _client(monkeypatch)
    resp = client.get("/v1/executions/down/explain", params={"run": "run-1"})
    assert resp.status_code == 503


def test_devices_lists_the_callers_own_installations(monkeypatch):
    client, _, inventory = _client(monkeypatch)
    resp = client.get(
        "/v1/devices",
        params={"start": "2026-12-01T00:00:00Z", "end": "2026-12-08T00:00:00Z", "limit": 10},
    )
    assert resp.status_code == 200
    assert inventory.calls == [
        ("tenant-a", "user-7", "2026-12-01T00:00:00Z", "2026-12-08T00:00:00Z", None, 10)
    ]


def test_devices_bad_cursor_is_400(monkeypatch):
    client, _, _ = _client(monkeypatch)
    resp = client.get(
        "/v1/devices",
        params={"start": "2026-12-01T00:00:00Z", "end": "2026-12-08T00:00:00Z", "cursor": "bad"},
    )
    assert resp.status_code == 400


def test_devices_require_a_window(monkeypatch):
    client, _, inventory = _client(monkeypatch)
    resp = client.get("/v1/devices")
    assert resp.status_code == 400
    assert inventory.calls == []
