"""Plan-entitlement and rate-limit errors point at a real upgrade route.

They once returned ``upgrade_url: /v1/admin/billing/upgrade``, which no router
mounts. The link is now ``POST /v1/billing/checkout`` with the tier to buy, and
only self-serve tiers get one: contract tiers offer no link rather than a
broken one.
"""

from __future__ import annotations

from middleware.middleware import (
    PLAN_UPGRADE_URL,
    PlanTier,
    next_self_serve_plan,
    plan_upgrade_extensions,
)


def test_upgrade_link_targets_a_post_route_the_billing_router_serves():
    from billing.billing.routes import router

    served = {(method, route.path) for route in router.routes for method in route.methods}
    assert ("POST", PLAN_UPGRADE_URL) in served


def test_the_api_mounts_the_upgrade_route():
    import main

    paths = main.app.openapi()["paths"]
    assert "post" in paths.get(PLAN_UPGRADE_URL, {})


def test_plan_gate_lets_every_self_serve_tier_reach_the_upgrade_route():
    from shared.rate_limit.feature_gate import FeatureGate

    gate = FeatureGate()
    for tier in (PlanTier.ALPHA, PlanTier.BETA, PlanTier.GAMMA, PlanTier.DELTA):
        assert gate.check_access(tier, PLAN_UPGRADE_URL).allowed


def test_only_self_serve_targets_get_an_upgrade_link():
    assert plan_upgrade_extensions(PlanTier.GAMMA) == {
        "upgrade_url": "/v1/billing/checkout", "upgrade_method": "POST", "upgrade_plan_tier": "gamma",
    }
    assert plan_upgrade_extensions(PlanTier.ALPHA) == {}
    assert plan_upgrade_extensions(PlanTier.EPSILON) == {}
    assert plan_upgrade_extensions(None) == {}
    assert next_self_serve_plan(PlanTier.ALPHA) is PlanTier.BETA
    assert next_self_serve_plan(PlanTier.DELTA) is None
    assert next_self_serve_plan(PlanTier.OMEGA) is None
