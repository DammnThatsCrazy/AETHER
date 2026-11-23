"""Routes the web app calls must work for a signed-in user, and fail honestly.

``require_permission`` once accepted only an ``X-API-Key`` header, so a session
user's readiness page got a 422; it now uses the tenant the auth middleware
already resolved. An unconfigured Slack connect and a stopped provider gateway
once crashed with 500s; they now answer a 503 with a stable reason.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from starlette.requests import Request

from shared.auth.auth import TenantContext
from shared.common.common import AetherError
from shared.decorators import require_permission


def _request(tenant=None) -> Request:
    request = Request({"type": "http", "headers": [], "method": "GET", "path": "/"})
    if tenant is not None:
        request.state.tenant = tenant
    return request


def _tenant(role: str, permissions: tuple[str, ...] = ("read",)) -> TenantContext:
    from shared.auth.auth import _build_context_from_key_data

    return _build_context_from_key_data({"tenant_id": "t1", "role": role, "permissions": list(permissions)})


@pytest.mark.asyncio
async def test_require_permission_uses_the_middleware_resolved_tenant():
    tenant = _tenant("editor")
    assert await require_permission("read")(_request(tenant), None) is tenant


@pytest.mark.asyncio
async def test_require_permission_still_checks_the_scope_of_a_resolved_tenant():
    with pytest.raises(HTTPException) as denied:
        await require_permission("admin")(_request(_tenant("viewer")), None)
    assert denied.value.status_code == 403


@pytest.mark.asyncio
async def test_require_permission_without_a_resolved_tenant_needs_the_key():
    with pytest.raises(HTTPException) as missing:
        await require_permission("read")(_request(), None)
    assert missing.value.status_code == 401


def test_provider_routes_answer_503_when_the_gateway_is_not_running():
    from connectors.providers.routes import _get_gateway

    app = FastAPI()
    request = Request({"type": "http", "headers": [], "method": "GET", "path": "/", "app": app})
    with pytest.raises(AetherError) as unavailable:
        _get_gateway(request)
    assert unavailable.value.code.value == 503
    assert unavailable.value.details["reason"] == "provider_gateway_not_initialised"


@pytest.mark.asyncio
async def test_slack_connect_without_a_client_id_is_503_not_a_crash(monkeypatch):
    from journeys.notification_intelligence import routes

    monkeypatch.delenv("SLACK_CLIENT_ID", raising=False)
    request = _request(_tenant("admin"))
    with pytest.raises(AetherError) as unavailable:
        await routes.slack_oauth_connect(request)
    assert unavailable.value.code.value == 503
    assert unavailable.value.details["reason"] == "slack_client_id_not_configured"
