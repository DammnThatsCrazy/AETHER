"""A view-only member manages their own two-step verification from a signed-in session."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from starlette.requests import Request

import middleware.middleware as mw
from config.settings import settings

SELF_ROUTES = (
    "/v1/me/mfa/enroll",
    "/v1/me/mfa/enroll/confirm",
    "/v1/me/mfa/disable",
    "/v1/me/mfa/recovery-codes",
)


def _request(path, method="POST"):
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": method, "scheme": "https", "path": path, "raw_path": path.encode(),
        "query_string": b"", "headers": [], "server": ("api.example.test", 443),
        "client": ("192.0.2.10", 1234),
    }
    return Request(scope)


class _Ctx:
    tenant_id = "tenant-a"

    def __init__(self, perms, *, credential_class="human_session", user_id="user-a"):
        self.permissions = perms
        self.credential_class = credential_class
        self.user_id = user_id

    def has_permission(self, name):
        return name in self.permissions


@pytest.fixture(autouse=True)
def _enforced(monkeypatch):
    rr = SimpleNamespace(policy_enforcement_enabled=True, route_registry_enforced=True)
    monkeypatch.setattr(settings, "route_registry", rr, raising=False)


@pytest.mark.parametrize("path", SELF_ROUTES)
def test_a_viewer_session_can_manage_its_own_two_step(path):
    assert mw._evaluate_route_policy(_request(path), path, _Ctx(["read"])) is None


@pytest.mark.parametrize("path", SELF_ROUTES)
def test_a_session_without_read_is_still_refused(path):
    assert mw._evaluate_route_policy(_request(path), path, _Ctx([])) is not None


@pytest.mark.parametrize("path", SELF_ROUTES)
@pytest.mark.parametrize("credential_class", ["api_key", "service_credential", "legacy"])
def test_non_session_credentials_still_need_write(path, credential_class):
    ctx = _Ctx(["read"], credential_class=credential_class)
    assert mw._evaluate_route_policy(_request(path), path, ctx) is not None


@pytest.mark.parametrize("path", SELF_ROUTES)
def test_a_session_without_a_user_still_needs_write(path):
    assert mw._evaluate_route_policy(_request(path), path, _Ctx(["read"], user_id=None)) is not None


def test_other_me_writes_still_need_write():
    for path in ("/v1/me/sessions/revoke-others", "/v1/continuations"):
        assert mw._evaluate_route_policy(_request(path), path, _Ctx(["read"])) is not None


def test_the_self_security_set_is_exact_and_never_a_delegated_read():
    assert mw._SELF_SECURITY_POST_ROUTES == {("POST", path) for path in SELF_ROUTES}
    for path in SELF_ROUTES:
        assert path not in mw._MCP_OAUTH_READ_ROUTES
        assert ("POST", path) not in mw._READ_SEMANTIC_POST_ROUTES
