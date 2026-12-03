"""A view-only member manages their own two-step verification and sessions from a signed-in session."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from starlette.requests import Request

import middleware.middleware as mw
from config.settings import settings

SELF_ROUTES = (
    ("POST", "/v1/me/mfa/enroll"),
    ("POST", "/v1/me/mfa/enroll/confirm"),
    ("POST", "/v1/me/mfa/disable"),
    ("POST", "/v1/me/mfa/recovery-codes"),
    ("DELETE", "/v1/me/sessions/{session_id}"),
    ("POST", "/v1/me/sessions/revoke-others"),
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


def _policy(method, path, ctx):
    return mw._evaluate_route_policy(_request(path, method), path, ctx)


@pytest.mark.parametrize("method,path", SELF_ROUTES)
def test_a_viewer_session_can_manage_its_own_account_security(method, path):
    assert _policy(method, path, _Ctx(["read"])) is None


@pytest.mark.parametrize("method,path", SELF_ROUTES)
def test_a_session_without_read_is_still_refused(method, path):
    assert _policy(method, path, _Ctx([])) is not None


@pytest.mark.parametrize("method,path", SELF_ROUTES)
@pytest.mark.parametrize("credential_class", ["api_key", "service_credential", "legacy"])
def test_non_session_credentials_still_need_write(method, path, credential_class):
    assert _policy(method, path, _Ctx(["read"], credential_class=credential_class)) is not None


@pytest.mark.parametrize("method,path", SELF_ROUTES)
def test_a_session_without_a_user_still_needs_write(method, path):
    assert _policy(method, path, _Ctx(["read"], user_id=None)) is not None


def test_other_me_writes_still_need_write():
    for method, path in (("POST", "/v1/me/api-keys"), ("DELETE", "/v1/me/api-keys/{key_id}"), ("POST", "/v1/continuations")):
        assert _policy(method, path, _Ctx(["read"])) is not None


def test_the_self_security_set_is_exact_and_never_a_delegated_read():
    assert mw._SELF_SECURITY_ROUTES == set(SELF_ROUTES)
    for method, path in SELF_ROUTES:
        assert path not in mw._MCP_OAUTH_READ_ROUTES
        assert (method, path) not in mw._READ_SEMANTIC_POST_ROUTES
