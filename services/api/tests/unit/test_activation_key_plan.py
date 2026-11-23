"""Activation SDK keys carry the billed plan, and auth reads any key record safely."""

from __future__ import annotations

import pytest

from shared.auth.auth import APIKeyTier, PlanTier, _build_context_from_key_data, plan_to_legacy_tier


def _ctx(**fields):
    return _build_context_from_key_data({"tenant_id": "t1", "role": "editor", **fields})


@pytest.mark.parametrize(
    ("fields", "legacy", "plan"),
    [
        ({"tier": "pro"}, APIKeyTier.PRO, PlanTier.BETA),
        ({"tier": "pro", "plan_tier": "gamma"}, APIKeyTier.PRO, PlanTier.GAMMA),
        # A writer stored the plan name in ``tier``: read it as the plan.
        ({"tier": "gamma"}, APIKeyTier.PRO, PlanTier.GAMMA),
        ({"tier": "omega"}, APIKeyTier.ENTERPRISE, PlanTier.OMEGA),
        # Unknown values fall back to the least-privileged tier, never raise.
        ({"tier": "platinum"}, APIKeyTier.FREE, PlanTier.ALPHA),
        ({"tier": "free", "plan_tier": "nonsense"}, APIKeyTier.FREE, PlanTier.ALPHA),
    ],
)
def test_key_records_never_fail_auth_and_resolve_a_plan(fields, legacy, plan):
    context = _ctx(**fields)
    assert (context.api_key_tier, context.plan_tier) == (legacy, plan)


def test_plan_to_legacy_tier_mapping():
    assert plan_to_legacy_tier(PlanTier.ALPHA) == APIKeyTier.FREE
    assert plan_to_legacy_tier(PlanTier.GAMMA) == APIKeyTier.PRO
    assert plan_to_legacy_tier(PlanTier.DELTA) == APIKeyTier.ENTERPRISE


@pytest.mark.asyncio
async def test_activation_keys_carry_the_billed_plan_not_the_selected_one(monkeypatch):
    from repositories.repos import AdminRepository, APIKeyRepository
    from tenancy.activation.service import ActivationService

    tenant = "tenant-activation-plan"
    await AdminRepository().insert(tenant, {"tenant_id": tenant, "plan_tier": "alpha"})
    service = ActivationService()
    await service.select_plan(tenant, "gamma")
    await service.select_sdks(tenant, ["web"])
    created = await service.create_sdk_keys(tenant, 1, "test")
    key_id = created["keys"][0]["id"] if "keys" in created else None
    stored = await APIKeyRepository().find_by_id(key_id) if key_id else None
    if stored is None:  # status view without keys: read the newest key of the tenant
        rows = await APIKeyRepository().find_many(filters={"tenant_id": tenant}, limit=5)
        stored = rows[-1]
    # Selecting gamma is not a paid upgrade: the key carries the billed alpha.
    assert stored["plan_tier"] == "alpha" and stored["tier"] == "free"

    await AdminRepository().update(tenant, {"plan_tier": "gamma"})
    await service.create_sdk_keys(tenant, 1, "after billing")
    rows = await APIKeyRepository().find_many(filters={"tenant_id": tenant}, limit=10)
    assert {(row["plan_tier"], row["tier"]) for row in rows} == {("alpha", "free"), ("gamma", "pro")}
