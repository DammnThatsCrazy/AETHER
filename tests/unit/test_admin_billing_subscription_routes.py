"""Tests for /v1/admin/tenants/{tenant_id}/billing/subscription mutations."""

from __future__ import annotations

import importlib
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = ROOT / "services" / "api"
_PREFIXES = ("config", "tenancy", "ingestion", "identity", "graph", "journeys", "intelligence", "value", "actions", "governance", "workers", "connectors", "replay", "billing", "shared", "middleware", "dependencies", "repositories")


@contextmanager
def backend_module_path():
    original = list(sys.path)
    for prefix in _PREFIXES:
        sys.modules.pop(prefix, None)
        for name in list(sys.modules):
            if name == prefix or name.startswith(f"{prefix}."):
                sys.modules.pop(name, None)
    sys.path.insert(0, str(BACKEND_ROOT))
    try:
        yield
    finally:
        sys.path[:] = original
        for prefix in _PREFIXES:
            sys.modules.pop(prefix, None)
            for name in list(sys.modules):
                if name == prefix or name.startswith(f"{prefix}."):
                    sys.modules.pop(name, None)


@pytest.fixture()
def billing_routes(monkeypatch):
    monkeypatch.setenv("AETHER_ENV", "local")
    monkeypatch.setenv("JWT_SECRET", "test-secret")
    with backend_module_path():
        mod = importlib.import_module("governance.admin.billing_subscription_routes")
        importlib.reload(mod)
        from shared.billing import stripe_repository
        stripe_repository._reset_in_memory_for_tests()
        yield mod


def make_request(tenant_id: str = "t-001", role: str = "admin"):
    """Build a request whose tenant_id matches the path tenant by default.

    Pass a different `tenant_id` to simulate a cross-tenant call that
    `_enforce_tenant_scope` rejects unless the caller is a platform operator.
    """
    role_obj = SimpleNamespace(value=role)
    tenant = SimpleNamespace(
        tenant_id=tenant_id,
        role=role_obj,
        require_permission=lambda perm: None,
        has_permission=lambda perm: role == "admin",
    )
    return SimpleNamespace(state=SimpleNamespace(tenant=tenant))


async def seed_account(tenant_id: str = "t-001", **overrides):
    from shared.billing import stripe_repository
    await stripe_repository.upsert_billing_account(
        tenant_id=tenant_id,
        plan_tier=overrides.get("plan_tier", "alpha"),
    )
    await stripe_repository.update_customer_mapping(
        tenant_id=tenant_id,
        stripe_customer_id=overrides.get("stripe_customer_id", "cus_test"),
        stripe_subscription_id=overrides.get("stripe_subscription_id", "sub_test"),
    )
    await stripe_repository.update_subscription_state(
        tenant_id=tenant_id,
        subscription_status=overrides.get("subscription_status", "active"),
    )


@pytest.mark.asyncio
async def test_get_subscription_returns_state(billing_routes):
    await seed_account()
    res = await billing_routes.get_subscription("t-001", make_request())
    assert res["data"]["tenant_id"] == "t-001"
    assert res["data"]["plan_tier"] == "alpha"
    assert res["data"]["subscription_id"] == "sub_test"
    assert res["data"]["status"] == "active"


@pytest.mark.asyncio
async def test_get_subscription_404(billing_routes):
    with pytest.raises(Exception) as exc:
        await billing_routes.get_subscription("ghost", make_request(tenant_id="ghost"))
    assert "not found" in str(exc.value).lower()


@pytest.fixture()
def stripe_calls(billing_routes, monkeypatch):
    calls: list[tuple] = []

    def record(name):
        async def call(*args):
            calls.append((name, *args))
            return {}
        return call

    for name in ("change_subscription_plan", "set_cancel_at_period_end", "cancel_subscription"):
        monkeypatch.setattr(billing_routes.stripe_client, name, record(name))
    return calls


@pytest.mark.asyncio
async def test_a_plan_change_goes_to_stripe_and_waits_for_its_confirmation(billing_routes, stripe_calls):
    await seed_account(plan_tier="alpha")
    body = billing_routes.ChangePlanRequest(plan_tier="beta")
    res = await billing_routes.change_plan("t-001", body, make_request())
    assert [(c[0], c[1], c[2].value) for c in stripe_calls] == [("change_subscription_plan", "sub_test", "beta")]
    assert res["data"]["plan_tier"] == "alpha" and res["data"]["requested_plan_tier"] == "beta"
    assert res["data"]["awaiting_stripe"] is True


@pytest.mark.asyncio
async def test_without_a_stripe_subscription_only_an_operator_changes_the_plan(billing_routes, stripe_calls):
    await seed_account(plan_tier="alpha", subscription_status="canceled")
    body = billing_routes.ChangePlanRequest(plan_tier="beta")
    with pytest.raises(Exception, match="checkout"):
        await billing_routes.change_plan("t-001", body, make_request())
    operator = make_request(tenant_id="t-operator")
    operator.state.platform_operator = True
    res = await billing_routes.change_plan("t-001", body, operator)
    assert res["data"]["plan_tier"] == "beta" and stripe_calls == []


@pytest.mark.asyncio
async def test_nothing_changes_here_when_stripe_refuses(billing_routes):
    await seed_account()
    body = billing_routes.CancelSubscriptionRequest(reason="voluntary", cancel_at_period_end=True)
    with pytest.raises(Exception, match="Stripe"):
        await billing_routes.cancel_subscription("t-001", body, make_request())
    state = await billing_routes.get_subscription("t-001", make_request())
    assert state["data"]["status"] == "active"


@pytest.mark.asyncio
async def test_change_plan_invalid_tier(billing_routes):
    await seed_account()
    body = billing_routes.ChangePlanRequest(plan_tier="bogus")
    with pytest.raises(Exception) as exc:
        await billing_routes.change_plan("t-001", body, make_request())
    assert "Invalid plan_tier" in str(exc.value)


@pytest.mark.asyncio
async def test_change_plan_unknown_tenant_404(billing_routes):
    body = billing_routes.ChangePlanRequest(plan_tier="beta")
    with pytest.raises(Exception) as exc:
        await billing_routes.change_plan("ghost", body, make_request(tenant_id="ghost"))
    assert "not found" in str(exc.value).lower()


@pytest.mark.asyncio
async def test_cancel_at_period_end(billing_routes, stripe_calls):
    await seed_account()
    body = billing_routes.CancelSubscriptionRequest(reason="voluntary", cancel_at_period_end=True)
    res = await billing_routes.cancel_subscription("t-001", body, make_request())
    assert res["data"]["status"] == "canceling"
    assert res["data"]["cancel_at_period_end"] is True
    assert stripe_calls == [("set_cancel_at_period_end", "sub_test", True)]

    state = await billing_routes.get_subscription("t-001", make_request())
    assert state["data"]["status"] == "canceling"


@pytest.mark.asyncio
async def test_cancel_immediate(billing_routes, stripe_calls):
    await seed_account()
    body = billing_routes.CancelSubscriptionRequest(reason="non_payment", cancel_at_period_end=False)
    res = await billing_routes.cancel_subscription("t-001", body, make_request())
    assert res["data"]["status"] == "canceled"
    assert stripe_calls == [("cancel_subscription", "sub_test")]


@pytest.mark.asyncio
async def test_cancel_invalid_reason(billing_routes):
    await seed_account()
    body = billing_routes.CancelSubscriptionRequest(reason="bogus")
    with pytest.raises(Exception) as exc:
        await billing_routes.cancel_subscription("t-001", body, make_request())
    assert "Invalid reason" in str(exc.value)


@pytest.mark.asyncio
async def test_reactivate_canceling_subscription(billing_routes, stripe_calls):
    await seed_account(subscription_status="canceling")
    body = billing_routes.ReactivateSubscriptionRequest(note="user requested")
    res = await billing_routes.reactivate_subscription("t-001", body, make_request())
    assert res["data"]["status"] == "active"
    assert stripe_calls == [("set_cancel_at_period_end", "sub_test", False)]


@pytest.mark.asyncio
async def test_reactivate_active_subscription_is_noop(billing_routes):
    await seed_account(subscription_status="active")
    body = billing_routes.ReactivateSubscriptionRequest()
    res = await billing_routes.reactivate_subscription("t-001", body, make_request())
    assert res["data"]["noop"] is True
    assert res["data"]["status"] == "active"


@pytest.mark.asyncio
async def test_get_subscription_rejects_cross_tenant_call(billing_routes):
    """Non-admin caller from t-002 cannot read t-001's subscription."""
    await seed_account(tenant_id="t-001")
    cross_tenant_req = make_request(tenant_id="t-002", role="member")
    with pytest.raises(Exception) as exc:
        await billing_routes.get_subscription("t-001", cross_tenant_req)
    assert "denied" in str(exc.value).lower()


@pytest.mark.asyncio
async def test_change_plan_rejects_cross_tenant_call(billing_routes):
    await seed_account(tenant_id="t-001")
    cross_tenant_req = make_request(tenant_id="t-002", role="member")
    body = billing_routes.ChangePlanRequest(plan_tier="beta")
    with pytest.raises(Exception) as exc:
        await billing_routes.change_plan("t-001", body, cross_tenant_req)
    assert "denied" in str(exc.value).lower()


@pytest.mark.asyncio
async def test_cancel_rejects_cross_tenant_call(billing_routes):
    await seed_account(tenant_id="t-001")
    cross_tenant_req = make_request(tenant_id="t-002", role="member")
    body = billing_routes.CancelSubscriptionRequest()
    with pytest.raises(Exception) as exc:
        await billing_routes.cancel_subscription("t-001", body, cross_tenant_req)
    assert "denied" in str(exc.value).lower()


@pytest.mark.asyncio
async def test_customer_admin_role_may_not_act_cross_tenant(billing_routes):
    """Every customer owner holds role admin; that never reaches another tenant."""
    await seed_account(tenant_id="t-001")
    admin_req = make_request(tenant_id="t-002", role="admin")
    with pytest.raises(Exception) as exc:
        await billing_routes.get_subscription("t-001", admin_req)
    assert "denied" in str(exc.value).lower()


@pytest.mark.asyncio
async def test_platform_operator_may_act_cross_tenant(billing_routes):
    await seed_account(tenant_id="t-001")
    operator_req = make_request(tenant_id="t-operator", role="admin")
    operator_req.state.platform_operator = True
    res = await billing_routes.get_subscription("t-001", operator_req)
    assert res["data"]["tenant_id"] == "t-001"
