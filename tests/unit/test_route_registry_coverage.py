"""Route policy registry coverage (PR 2b) — default-deny at CI.

Enumerates every mounted route (via the same app-import + APIRoute descent used by
tests/unit/test_route_conflicts.py) and asserts:
  1. every route classifies in config/route_registry.yaml — an unclassified prefix
     fails here (the default-deny ratchet: a new route prefix must be classified);
  2. every `/kyber` route is kyber_operator_required + audit_required + high risk;
  3. every sensitive route is audit_required;
  4. every public path (feature-gate allowlist) that is mounted classifies as public,
     and no route is both public and Kyber- or platform-operator-required;
  5. an unknown prefix classifies to None (the ratchet actually denies);
  6. (schema v3) every declared Kyber capability resolves to a real entry in
     ALL_CAPABILITY_IDS, an unknown declared capability raises at load, and an
     UNdeclared Kyber route still falls back to operator-required.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2] / "services" / "api"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
os.environ.setdefault("AETHER_ENV", "local")
os.environ.setdefault("JWT_SECRET", "test-secret-for-unit-tests")

from fastapi.routing import APIRoute  # noqa: E402


def _iter_api_routes(app):
    for route in app.routes:
        if isinstance(route, APIRoute):
            yield route
        original = getattr(route, "original_router", None)
        if original is not None:
            for inner in original.routes:
                if isinstance(inner, APIRoute):
                    yield inner


def _routes():
    import main
    seen = {}
    for route in _iter_api_routes(main.app):
        seen[route.path] = route
    return sorted(seen)


def test_every_mounted_route_is_classified():
    from governance.security.route_registry import classify
    unclassified = [p for p in _routes() if classify(p) is None]
    assert not unclassified, (
        "Unclassified route prefixes (add them to config/route_registry.yaml "
        f"known_prefixes — default-deny): {sorted({__import__('governance.security.route_registry', fromlist=['prefix_of']).prefix_of(p) for p in unclassified})}"
    )


def test_runtime_inventory_uses_route_templates_and_has_no_unknowns():
    import main
    from governance.security.route_registry import validate_mounted_routes

    inventory = validate_mounted_routes(main.app.routes)
    assert inventory
    assert all(item["policy"] is not None for item in inventory)
    assert all("literal-tenant" not in item["route_template"] for item in inventory)


def test_kyber_routes_require_operator_and_audit():
    from governance.security.route_registry import classify
    offenders = []
    for path in _routes():
        if "/kyber" in path:
            pol = classify(path)
            if pol is None or not (pol.kyber_operator_required and pol.audit_required and pol.risk_class == "high"):
                offenders.append(path)
    assert not offenders, f"/kyber routes must be operator-required + audited + high risk: {offenders}"


def test_sensitive_routes_are_audited():
    from governance.security.route_registry import classify
    offenders = [p for p in _routes() if (c := classify(p)) and c.sensitive and not c.audit_required]
    assert not offenders, f"sensitive routes must be audit_required: {offenders}"


def test_public_paths_classify_public_and_not_kyber():
    from governance.security.route_registry import classify, is_public_path
    mounted = set(_routes())
    for path in mounted:
        pol = classify(path)
        if pol is None:
            continue
        if is_public_path(path):
            assert pol.public is True, f"{path} is a public path but not classified public"
            assert pol.kyber_operator_required is False, f"{path} cannot be both public and Kyber-operator"
            assert pol.platform_operator_required is False, f"{path} cannot be both public and platform-operator"


def test_mounted_admin_and_diagnostics_routes_require_a_platform_operator():
    from governance.security.route_registry import _catalog, classify, is_public_path

    exempt = set(_catalog()["platform_operator_exempt_routes"])
    offenders = [
        p for p in _routes()
        if ("/admin/" in p or p.startswith("/v1/diagnostics/"))
        and "/kyber" not in p and not is_public_path(p) and p not in exempt
        and not classify(p).platform_operator_required
    ]
    assert not offenders, f"platform routes must be platform-operator-required: {offenders}"


def test_platform_operator_exemptions_are_single_method_tenant_routes():
    """Exemptions are path templates, so each must mount exactly one method."""
    import main
    from governance.security.route_registry import _catalog, classify

    methods: dict[str, set[str]] = {}
    for route in _iter_api_routes(main.app):
        methods.setdefault(route.path, set()).update(route.methods or ())
    expected = {
        "/v1/diagnostics/sdk/heartbeat": {"POST"},
        "/v1/diagnostics/sdk/health": {"GET"},
        "/v1/diagnostics/sdk/health/{sdk_id}": {"GET"},
        "/v1/diagnostics/sdk/silent": {"GET"},
    }
    assert set(_catalog()["platform_operator_exempt_routes"]) == set(expected)
    for path, verbs in expected.items():
        assert methods.get(path) == verbs, path
        assert classify(path).platform_operator_required is False, path


def test_unknown_prefix_denies():
    from governance.security.route_registry import classify
    assert classify("/v1/totally-new-surface/thing") is None
    assert classify("/v1/kyber/anything") is not None  # kyber prefix is known


# ── schema v3: declared Kyber capabilities ───────────────────────────────────


def test_declared_capabilities_resolve_to_real_capability_ids():
    """Every kyber_routes declaration names a capability that actually exists."""
    from governance.kyber.access.capabilities import ALL_CAPABILITY_IDS
    from governance.security.route_registry import _declarations

    declarations = _declarations()
    assert declarations, "kyber_routes block is empty — no route is capability-classified"
    unknown = [d.route_id if hasattr(d, "route_id") else d.template
               for d in declarations if d.capability not in ALL_CAPABILITY_IDS]
    assert not unknown, f"declared capabilities missing from ALL_CAPABILITY_IDS: {unknown}"


def test_declared_disclosure_and_action_class_are_in_range():
    from governance.kyber.access.capabilities import MAX_ACTION_CLASS
    from governance.kyber.access.disclosure import DisclosureLevel
    from governance.security.route_registry import _declarations

    for decl in _declarations():
        assert 0 <= decl.action_class <= MAX_ACTION_CLASS, decl.template
        if decl.disclosure is not None:
            DisclosureLevel.parse(decl.disclosure)  # raises if unparseable


def test_unknown_declared_capability_raises_at_load(tmp_path, monkeypatch):
    """A typo in a declaration is a startup failure, not a silently open route."""
    import pytest
    import yaml

    from governance.security import route_registry as rr

    catalog = dict(rr._catalog())
    catalog["kyber_routes"] = [{
        "route": "GET /v1/kyber/typo",
        "capability": "kyber.tenant.mirror.raed",  # deliberate typo
        "disclosure": "D3",
        "action_class": 0,
    }]
    bad = tmp_path / "route_registry.yaml"
    bad.write_text(yaml.safe_dump(catalog), encoding="utf-8")

    rr._catalog.cache_clear()
    rr._declarations.cache_clear()
    rr._declaration_index.cache_clear()
    monkeypatch.setattr(rr, "_find_catalog", lambda: bad)
    try:
        with pytest.raises(RuntimeError) as exc:
            rr._declarations()
        assert "ROUTE_REGISTRY_UNKNOWN_CAPABILITY" in str(exc.value)
    finally:
        monkeypatch.undo()
        rr._catalog.cache_clear()
        rr._declarations.cache_clear()
        rr._declaration_index.cache_clear()


def test_declared_kyber_route_carries_its_capability():
    from governance.security.route_registry import classify

    policy = classify("/v1/kyber/tenants/{tenant_id}/operational-envelope", "GET")

    assert policy is not None
    assert policy.required_capability == "kyber.tenant.mirror.read"
    assert policy.minimum_disclosure == "D3"
    assert policy.action_class == 0
    assert policy.kyber_operator_required is True


def test_undeclared_kyber_route_falls_back_to_operator_required():
    """No declaration must never mean no gate."""
    from governance.security.route_registry import classify

    policy = classify("/v1/kyber/a-surface-nobody-declared", "GET")

    assert policy is not None
    assert policy.kyber_operator_required is True
    assert policy.audit_required is True
    assert policy.risk_class == "high"
    assert policy.required_capability is None
    assert policy.minimum_disclosure is None
    assert policy.action_class == 0


def test_non_kyber_route_is_unchanged_by_schema_v3():
    """v2 behaviour is preserved exactly for every non-Kyber route."""
    from governance.security.route_registry import classify

    policy = classify("/v1/profile/{entity_id}", "GET")

    assert policy is not None
    assert policy.required_capability is None
    assert policy.minimum_disclosure is None
    assert policy.action_class == 0
    assert policy.kyber_operator_required is False
    assert policy.platform_operator_required is False


def test_classify_keeps_the_single_argument_signature():
    """158 existing call sites pass only a path — that must keep working."""
    from governance.security.route_registry import classify

    assert classify("/v1/kyber/jobs/timeline") is not None
    assert classify("/v1/kyber/jobs/timeline").kyber_operator_required is True


def test_declared_routes_are_still_operator_required_and_audited():
    """A declaration adds authority requirements; it never relaxes the gate."""
    from governance.security.route_registry import _declarations, classify

    for decl in _declarations():
        policy = classify(decl.template, None if decl.method == "*" else decl.method)
        assert policy is not None, decl.template
        assert policy.kyber_operator_required is True, decl.template
        assert policy.audit_required is True, decl.template
        assert policy.risk_class == "high", decl.template
        assert policy.required_capability == decl.capability, decl.template


def test_referral_link_routes_are_tenant_scoped_sensitive_and_audited():
    from governance.security.route_registry import classify

    policy = classify("/v1/referral-links/{verified_referral_link_id}/revoke")

    assert policy is not None
    assert policy.requires_auth is True
    assert policy.tenant_scoped is True
    assert policy.sensitive is True
    assert policy.audit_required is True
    assert policy.risk_class == "medium"



def _credential_gated_provider_routers():
    """Provider runtime routers main.py mounts only behind credential-gated flags.

    The default app import never mounts them, so test_every_mounted_route_is_
    classified cannot see them. Staging and production list
    AETHER_PROVIDER_RUNTIME_ENABLED as credential_gated; once credentials exist
    and it is switched on, an unclassified route fails startup.
    """
    from connectors.integrations.connectors.catalog_endpoints import catalog_router
    from connectors.provider_runtime import router as provider_router
    from connectors.provider_runtime import webhook_public_router as provider_webhooks

    return [provider_router, provider_webhooks, catalog_router]


def test_credential_gated_provider_routes_are_classified():
    from fastapi import FastAPI

    from governance.security.route_registry import validate_mounted_routes

    app = FastAPI()
    for router in _credential_gated_provider_routers():
        app.include_router(router)
    validate_mounted_routes(app.routes)  # raises ROUTE_POLICY_UNCLASSIFIED


def test_provider_credential_and_connection_routes_are_audited_tenant_routes():
    from governance.security.route_registry import classify

    for path, method in (
        ("/v1/provider-connections", "POST"),
        ("/v1/provider-connections/{connection_id}/credentials", "POST"),
        ("/v1/provider-connections/{connection_id}/accounts/select", "POST"),
        ("/v1/tenant-integrations", "GET"),
    ):
        policy = classify(path, method=method)
        assert policy is not None, path
        assert policy.audit_required is True, path
        assert policy.kyber_operator_required is False, path
        assert policy.public is False, path
    policy = classify("/v1/provider-webhooks/{identity_key}", method="POST")
    assert policy is not None and policy.public is True


def test_integrations_prefix_stays_unclassified_while_payment_rails_are_audited():
    """/v1/integrations is the payments domain's gated prefix: the 2-segment
    prefix and unlisted sub-paths stay unclassified. Payment-rail provider
    controls are classified as audited tenant routes and their signed webhooks
    as public routes; they are mounted only when AETHER_PAYMENT_RAILS_ENABLED
    is on (staging), which production keeps required-off."""
    from governance.security.route_registry import classify
    from shared.certification.capability_records import FINANCIAL_DOMAIN_SURFACES

    assert "/v1/integrations" in FINANCIAL_DOMAIN_SURFACES["payments"].gated_route_prefixes
    assert classify("/v1/integrations", method="GET") is None
    assert classify("/v1/integrations/unlisted-surface", method="GET") is None
    for path, method in (
        ("/v1/integrations/providers/{provider}/webhook-endpoints", "POST"),
        ("/v1/integrations/providers/payment-rails/sessions", "GET"),
    ):
        policy = classify(path, method=method)
        assert policy is not None and policy.audit_required is True and policy.public is False, path
    webhook = classify("/v1/integrations/webhooks/payment-rails/{provider}/{endpoint_id}", method="POST")
    assert webhook is not None and webhook.public is True


def test_connector_sub_prefixes_classify_without_ungating_payments():
    from governance.security.route_registry import classify

    for path in (
        "/v1/integrations/connectors",
        "/v1/integrations/connectors/hubspot/sync",
        "/v1/integrations/data-rights/grants",
        "/v1/integrations/slack-notify/test",
    ):
        policy = classify(path, method="POST")
        assert policy is not None, path
        assert policy.sensitive is True and policy.audit_required is True, path
        assert policy.public is False, path
    webhook = classify("/v1/integrations/webhooks/hubspot", method="POST")
    assert webhook is not None and webhook.public is True
    # A sub-prefix must sit on a segment boundary.
    assert classify("/v1/integrations/connectorsx", method="GET") is None


def test_registry_rejects_a_sub_prefix_that_covers_a_gated_path():
    from governance.security.route_registry import validate_sub_prefixes

    assert validate_sub_prefixes(
        ["/v1/integrations/connectors", "/v1/integrations/webhooks"],
        ["/v1/integrations/webhooks/payment-rails"],
    ) == []
    errors = validate_sub_prefixes(["/v1/integrations/providers"], ["/v1/integrations/providers"])
    assert errors and "gated" in errors[0]
    errors = validate_sub_prefixes(["/v1/integrations"], ["/v1/integrations/providers"])
    assert errors



def test_connector_routes_mounted_behind_their_flags_are_classified():
    """AETHER_CONNECTORS_ENABLED and AETHER_CONNECTOR_DATA_RIGHTS_ENABLED mount
    /v1/integrations sub-routes; under route enforcement they must classify
    through the connector sub-prefixes, never through payment rails."""
    from fastapi import FastAPI

    from connectors.integrations.connectors import router as connectors_router
    from connectors.integrations.connectors.routes import slack_notify_router, webhook_public_router
    from connectors.integrations.data_rights.routes import router as data_rights_router
    from governance.security.route_registry import validate_mounted_routes

    app = FastAPI()
    for router in (connectors_router, webhook_public_router, slack_notify_router, data_rights_router):
        app.include_router(router)
    validate_mounted_routes(app.routes)  # raises ROUTE_POLICY_UNCLASSIFIED


def test_commerce_routes_mounted_behind_ig_commerce_layer_are_classified():
    """IG_COMMERCE_LAYER mounts /v1/commerce (on in staging); every route must
    classify under route enforcement instead of failing ROUTE_POLICY_UNCLASSIFIED."""
    from fastapi import FastAPI

    from governance.security.route_registry import validate_mounted_routes
    from value.commerce.routes import router as commerce_router

    app = FastAPI()
    app.include_router(commerce_router)
    validate_mounted_routes(app.routes)
