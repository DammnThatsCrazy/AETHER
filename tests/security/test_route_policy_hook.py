"""Route policy middleware hook (PR 2c) — observe vs enforced.

The hook classifies each request against the route registry. Observe-mode
(default) never blocks; enforced mode denies unclassified routes and Kyber
routes reached by non-operators. The per-route canonical Kyber gate is
unconditional regardless — this hook is the belt-and-suspenders runtime layer.
"""

from __future__ import annotations

import dataclasses
import os
import sys
from contextlib import contextmanager
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2] / "services" / "api"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
os.environ.setdefault("AETHER_ENV", "local")
os.environ.setdefault("JWT_SECRET", "test-secret-for-unit-tests")

from shared.auth.auth import (  # noqa: E402
    CREDENTIAL_CLASS_PUBLISHABLE,
    PUBLISHABLE_KEY_PERMISSIONS,
    Role,
    TenantContext,
)


def _is_denial(result) -> bool:
    # Robust to split-brain module generations across the suite: a denial is a
    # returned AetherError-like object (has an HTTP-status .code and .to_dict()).
    return result is not None and hasattr(result, "code") and hasattr(result, "to_dict")


class _Req:
    class _Url:
        path = "/"

    method = "GET"
    headers = {}

    class _State:
        request_id = "corr-test"

    state = _State()


def _req():
    return _Req()


@contextmanager
def _route_flags(**overrides):
    import config.settings as cs
    original = cs.settings.route_registry
    object.__setattr__(cs.settings, "route_registry", dataclasses.replace(original, **overrides))
    try:
        yield
    finally:
        object.__setattr__(cs.settings, "route_registry", original)


def _hook():
    import middleware.middleware as mw
    return mw._evaluate_route_policy


_ADMIN = TenantContext(tenant_id="t", role=Role.ADMIN, permissions=["admin"])
_OPERATOR = TenantContext(tenant_id="t", role=Role.EDITOR, permissions=["kyber:operator"])


def test_observe_mode_never_blocks():
    with _route_flags(policy_enforcement_enabled=True, route_registry_enforced=False):
        hook = _hook()
        assert hook(_req(), "/v1/kyber/x", _ADMIN) is None        # observed, not blocked
        assert hook(_req(), "/v1/unknown-surface/y", _ADMIN) is None


def test_enforced_mode_denies_unclassified_and_kyber_mismatch():
    with _route_flags(policy_enforcement_enabled=True, route_registry_enforced=True):
        hook = _hook()
        assert _is_denial(hook(_req(), "/v1/unknown-surface/y", _ADMIN))
        assert _is_denial(hook(_req(), "/v1/kyber/x", _ADMIN))                  # admin != operator
        assert hook(_req(), "/v1/kyber/x", _OPERATOR) is None                   # operator allowed
        assert hook(_req(), "/v1/profile/x", _ADMIN) is None                    # classified, non-kyber


def test_disabled_hook_is_noop():
    with _route_flags(policy_enforcement_enabled=False, route_registry_enforced=True):
        hook = _hook()
        assert hook(_req(), "/v1/unknown-surface/y", _ADMIN) is None


def test_tenant_organization_membership_and_credential_state_fail_closed():
    with _route_flags(policy_enforcement_enabled=True, route_registry_enforced=True):
        hook = _hook()
        for field in (
            "tenant_status", "organization_status", "membership_status", "credential_status"
        ):
            context = dataclasses.replace(_ADMIN, **{field: "suspended"})
            denial = hook(_req(), "/v1/profile/{entity_id}", context)
            assert _is_denial(denial), field


def test_public_ingest_identifier_cannot_cross_credential_boundary():
    context = TenantContext(
        tenant_id="t", credential_class="public_ingest_identifier", permissions=["ingest"]
    )
    with _route_flags(policy_enforcement_enabled=True, route_registry_enforced=True):
        ingest_request = _req()
        ingest_request.method = "POST"
        assert _hook()(ingest_request, "/v1/batch", context) is None
        assert _is_denial(_hook()(_req(), "/v1/profile/{entity_id}", context))


def test_tenant_header_must_agree_with_authenticated_context():
    request = _req()
    request.headers = {"X-Tenant-ID": "other-tenant"}
    with _route_flags(policy_enforcement_enabled=True, route_registry_enforced=True):
        assert _is_denial(_hook()(request, "/v1/profile/{entity_id}", _ADMIN))


def test_service_credential_requires_explicit_scope():
    context = TenantContext(
        tenant_id="t", credential_class="service_credential", permissions=[]
    )
    with _route_flags(policy_enforcement_enabled=True, route_registry_enforced=True):
        assert _is_denial(_hook()(_req(), "/v1/profile/{entity_id}", context))


def test_enforced_mode_resolves_lazy_included_router_for_public_health():
    """FastAPI's lazy router wrappers must not turn a known route into 403."""
    from fastapi import APIRouter, FastAPI
    from fastapi.testclient import TestClient

    import middleware.middleware as mw

    app = FastAPI()
    mw.register_middleware(app)
    router = APIRouter()

    @router.get("/v1/health")
    async def health():
        return {"status": "healthy"}

    app.include_router(router)

    with _route_flags(policy_enforcement_enabled=True, route_registry_enforced=True):
        response = TestClient(app).get("/v1/health")

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


# ── Publishable keys ─────────────────────────────────────────────────────────
#
# A publishable key ships inside a page's HTML via the CDN loader, so it is
# public the moment it is issued. Two things must therefore hold that do not
# hold for a secret key: it may only reach ingestion, and it may only ever
# write for the sites it was issued for.

_PUBLISHABLE = TenantContext(
    tenant_id="t",
    credential_class=CREDENTIAL_CLASS_PUBLISHABLE,
    permissions=PUBLISHABLE_KEY_PERMISSIONS,
    site_ids=["site_a"],
)


def test_publishable_key_is_confined_to_ingestion():
    ingest_request = _req()
    ingest_request.method = "POST"
    ingest_request.headers = {"X-Aether-Site": "site_a"}
    with _route_flags(policy_enforcement_enabled=True, route_registry_enforced=True):
        assert _hook()(ingest_request, "/v1/batch", _PUBLISHABLE) is None
        # Same key, same permissions, but off the ingestion surface.
        assert _is_denial(_hook()(_req(), "/v1/profile/{entity_id}", _PUBLISHABLE))
        assert _is_denial(_hook()(_req(), "/v1/exports/x", _PUBLISHABLE))


def test_publishable_key_cannot_write_for_another_site():
    """The whole point of the binding: a key copied off one page is inert elsewhere."""
    request = _req()
    request.method = "POST"
    request.headers = {"X-Aether-Site": "site_b"}
    with _route_flags(policy_enforcement_enabled=True, route_registry_enforced=True):
        assert _is_denial(_hook()(request, "/v1/batch", _PUBLISHABLE))


def test_publishable_key_may_write_for_its_own_site():
    request = _req()
    request.method = "POST"
    request.headers = {"X-Aether-Site": "site_a"}
    with _route_flags(policy_enforcement_enabled=True, route_registry_enforced=True):
        assert _hook()(request, "/v1/batch", _PUBLISHABLE) is None


def test_publishable_key_without_a_declared_site_is_rejected():
    """An optional check is not a check.

    The caller decides whether to send X-Aether-Site, so treating its absence
    as "not applicable" would let anyone holding a key copied off one page
    write for every site the tenant owns by simply omitting the header. The
    SDK sends the site on every batch, so legitimate traffic always declares.
    """
    request = _req()
    request.method = "POST"
    with _route_flags(policy_enforcement_enabled=True, route_registry_enforced=True):
        assert _is_denial(_hook()(request, "/v1/batch", _PUBLISHABLE))
        # And declaring a site it *was* issued for still works, so the refusal
        # above is about the missing declaration rather than the request shape.
        request.headers = {"X-Aether-Site": "site_a"}
        assert _hook()(request, "/v1/batch", _PUBLISHABLE) is None


def test_publishable_key_reaches_journey_handoff_posts_for_its_own_site_only():
    """Cross-device handoff is issued and redeemed with the same site-bound key
    the SDKs ingest with; nothing else under the prefix, and no other site."""
    post = _req()
    post.method = "POST"
    post.headers = {"X-Aether-Site": "site_a"}
    other_site = _req()
    other_site.method = "POST"
    other_site.headers = {"X-Aether-Site": "site_b"}
    undeclared = _req()
    undeclared.method = "POST"
    read = _req()
    read.headers = {"X-Aether-Site": "site_a"}
    with _route_flags(policy_enforcement_enabled=True, route_registry_enforced=True):
        assert _hook()(post, "/sdk/journey-handoff", _PUBLISHABLE) is None
        assert _hook()(post, "/sdk/journey-handoff/redeem", _PUBLISHABLE) is None
        assert _is_denial(_hook()(other_site, "/sdk/journey-handoff", _PUBLISHABLE))
        assert _is_denial(_hook()(undeclared, "/sdk/journey-handoff/redeem", _PUBLISHABLE))
        # The tenant read of handoff records is not an SDK surface.
        assert _is_denial(_hook()(read, "/sdk/journey-handoff/journeys/jrn-1", _PUBLISHABLE))


def test_unbound_publishable_credential_fails_closed():
    """The mint path never issues an unbound publishable key, so one reaching
    the edge means the binding was lost. Granting it tenant-wide reach then
    would hand a publicly readable credential everything it was confined from."""
    unbound = TenantContext(
        tenant_id="t",
        credential_class=CREDENTIAL_CLASS_PUBLISHABLE,
        permissions=PUBLISHABLE_KEY_PERMISSIONS,
        site_ids=None,
    )
    request = _req()
    request.method = "POST"
    request.headers = {"X-Aether-Site": "site_a"}
    with _route_flags(policy_enforcement_enabled=True, route_registry_enforced=True):
        assert _is_denial(_hook()(request, "/v1/batch", unbound))


def test_site_binding_does_not_constrain_a_secret_key():
    """A secret key is not public, so the binding does not apply to it."""
    request = _req()
    request.method = "POST"
    request.headers = {"X-Aether-Site": "site_b"}
    secret = TenantContext(tenant_id="t", permissions=["read", "write", "ingest"])
    with _route_flags(policy_enforcement_enabled=True, route_registry_enforced=True):
        assert _hook()(request, "/v1/batch", secret) is None


def test_publishable_key_reaches_native_sdk_posts_for_its_own_site_only():
    """Native apps ship a site-bound publishable key, so the SDK's heartbeat
    and attribution resolves must admit it, and only as POSTs for its site.
    Consent reads and identity lookups stay secret-key surfaces; a consent
    receipt POST is admitted for the key's own site (device scope is enforced by
    the consent route)."""
    post = _req()
    post.method = "POST"
    post.headers = {"X-Aether-Site": "site_a"}
    other_site = _req()
    other_site.method = "POST"
    other_site.headers = {"X-Aether-Site": "site_b"}
    undeclared = _req()
    undeclared.method = "POST"
    read = _req()
    read.headers = {"X-Aether-Site": "site_a"}
    paths = (
        "/v1/diagnostics/sdk/heartbeat",
        "/v1/attribution/deferred/resolve",
        "/v1/attribution/apple-ads/resolve",
    )
    with _route_flags(policy_enforcement_enabled=True, route_registry_enforced=True):
        for path in paths:
            assert _hook()(post, path, _PUBLISHABLE) is None, path
            assert _is_denial(_hook()(other_site, path, _PUBLISHABLE)), path
            assert _is_denial(_hook()(undeclared, path, _PUBLISHABLE)), path
            assert _is_denial(_hook()(read, path, _PUBLISHABLE)), path
        # The visitor's own consent receipt: own site, POST only. The consent
        # route then refuses any receipt naming an identified subject.
        assert _hook()(post, "/v1/consent/records", _PUBLISHABLE) is None
        assert _is_denial(_hook()(other_site, "/v1/consent/records", _PUBLISHABLE))
        assert _is_denial(_hook()(undeclared, "/v1/consent/records", _PUBLISHABLE))
        assert _is_denial(_hook()(read, "/v1/consent/records/user-1", _PUBLISHABLE))
        assert _is_denial(_hook()(post, "/v1/diagnostics/sdk/health", _PUBLISHABLE))
        assert _is_denial(_hook()(post, "/v1/attribution/deferred/handoffs", _PUBLISHABLE))


def test_public_ingest_identifier_does_not_gain_the_native_sdk_posts():
    """The native allowance is for the site-bound class; the unbound public
    ingest identifier keeps its narrower ingestion-only reach."""
    ident = TenantContext(
        tenant_id="t",
        credential_class="public_ingest_identifier",
        permissions=["ingest"],
    )
    post = _req()
    post.method = "POST"
    with _route_flags(policy_enforcement_enabled=True, route_registry_enforced=True):
        assert _is_denial(_hook()(post, "/v1/attribution/deferred/resolve", ident))


def test_publishable_key_can_read_only_the_sdk_manifest():
    """Every SDK reads the public-safe manifest on start. A publishable key
    carries ingest authority only, so the manifest GET is the one read it is
    given; nothing else under /v1/config, and no write to the manifest."""
    get = _req()
    get.method = "GET"
    post = _req()
    post.method = "POST"
    post.headers = {"X-Aether-Site": "site_a"}
    with _route_flags(policy_enforcement_enabled=True, route_registry_enforced=True):
        assert _hook()(get, "/v1/config/sdk/manifest", _PUBLISHABLE) is None
        assert _is_denial(_hook()(post, "/v1/config/sdk/manifest", _PUBLISHABLE))
        assert _is_denial(_hook()(get, "/v1/config/sdk/manifest/requests", _PUBLISHABLE))
        assert _is_denial(_hook()(get, "/v1/config/sdk", _PUBLISHABLE))


def test_publishable_key_reaches_device_integrity_for_its_own_site_only():
    """Native apps attest with the same site-bound publishable key they ingest
    with, so the device-integrity POSTs must declare that key's site."""
    post = _req()
    post.method = "POST"
    post.headers = {"X-Aether-Site": "site_a"}
    other_site = _req()
    other_site.method = "POST"
    other_site.headers = {"X-Aether-Site": "site_b"}
    undeclared = _req()
    undeclared.method = "POST"
    with _route_flags(policy_enforcement_enabled=True, route_registry_enforced=True):
        for path in ("/sdk/device-integrity/challenge", "/sdk/device-integrity/verify"):
            assert _hook()(post, path, _PUBLISHABLE) is None, path
            assert _is_denial(_hook()(other_site, path, _PUBLISHABLE)), path
            assert _is_denial(_hook()(undeclared, path, _PUBLISHABLE)), path
