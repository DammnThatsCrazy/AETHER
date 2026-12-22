"""Tenant data-boundary fence overrides: raise-only, enforced in the consent
policy engine, isolated per tenant, fail closed, exposed through /v1/policy/fences.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = ROOT / "services" / "api"

for _mod in ("jwt", "cryptography", "cryptography.hazmat"):
    if _mod not in sys.modules:
        sys.modules[_mod] = MagicMock()
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

os.environ.setdefault("AETHER_ENV", "local")
os.environ.setdefault("JWT_SECRET", "test-secret")

from repositories.repos import reset_in_memory_stores  # noqa: E402
import governance.security.audit_ledger as audit_mod  # noqa: E402
from governance.policy import fences  # noqa: E402
from governance.policy.engine import ConsentPolicyEngine  # noqa: E402
from governance.policy.fences import FenceError, FenceResolver  # noqa: E402
from shared.auth.auth import Role, TenantContext  # noqa: E402
from shared.common.common import BadRequestError, ForbiddenError  # noqa: E402


@pytest.fixture(autouse=True)
def _reset():
    reset_in_memory_stores()
    audit_mod._TENANT_TAIL.clear()
    audit_mod._TENANT_SEQ.clear()
    fences.fence_resolver.clear_cache()
    yield
    fences.fence_resolver.clear_cache()
    reset_in_memory_stores()


def _engine() -> tuple[ConsentPolicyEngine, FenceResolver]:
    resolver = FenceResolver()
    return ConsentPolicyEngine(fences=resolver), resolver


async def _credit_view(engine: ConsentPolicyEngine, tenant: str = "t1"):
    return await engine.decide(
        tenant_id=tenant, actor_id="u1", action="render_profile360",
        resource_type="profile360.web2", purpose="credit", granted_purposes=["credit"],
    )


# --- floors ----------------------------------------------------------------

def test_floors_come_from_the_signal_use_matrix():
    assert fences.category_floor("security") == "vault"
    assert fences.category_floor("precise_location") == "electric"
    assert fences.category_floor("wallet") == "wrought_iron"
    assert fences.category_floor("pii_hash") == "picket"
    assert fences.category_floor("no_such_category") is None


def test_only_single_category_purposes_are_fenced():
    assert fences.purpose_category("credit") == "credit"
    assert fences.purpose_category("location") == "precise_location"
    assert fences.purpose_category("analytics") is None  # spans many categories
    assert fences.purpose_category(None) is None


# --- raise-only overrides ---------------------------------------------------

async def test_a_tenant_can_raise_a_fence():
    _, resolver = _engine()
    await resolver.set_override(tenant_id="t1", data_category="credit", fence="vault", actor_id="u1")
    assert await resolver.effective_fence("t1", "credit") == ("vault", "wrought_iron")


async def test_a_tenant_cannot_lower_a_fence_below_its_floor():
    _, resolver = _engine()
    with pytest.raises(FenceError, match="floor is wrought_iron"):
        await resolver.set_override(tenant_id="t1", data_category="wallet", fence="picket", actor_id="u1")
    with pytest.raises(FenceError, match="unknown data category"):
        await resolver.set_override(tenant_id="t1", data_category="health", fence="vault", actor_id="u1")
    with pytest.raises(FenceError, match="unknown fence"):
        await resolver.set_override(tenant_id="t1", data_category="wallet", fence="moat", actor_id="u1")


async def test_clearing_a_raise_returns_to_the_floor_not_below():
    _, resolver = _engine()
    await resolver.set_override(tenant_id="t1", data_category="credit", fence="vault", actor_id="u1")
    assert await resolver.clear_override(tenant_id="t1", data_category="credit") is True
    assert await resolver.effective_fence("t1", "credit") == ("wrought_iron", "wrought_iron")


async def test_a_surface_raise_applies_only_to_that_surface():
    _, resolver = _engine()
    await resolver.set_override(tenant_id="t1", data_category="credit", fence="vault",
                                actor_id="u1", tenant_surface_id="ts_mobile_app")
    assert (await resolver.effective_fence("t1", "credit", "ts_mobile_app"))[0] == "vault"
    assert (await resolver.effective_fence("t1", "credit", "ts_web_store"))[0] == "wrought_iron"
    assert (await resolver.effective_fence("t1", "credit"))[0] == "wrought_iron"


# --- enforcement in the consent policy engine -------------------------------

async def test_credit_view_is_allowed_at_the_floor():
    engine, _ = _engine()
    d = await _credit_view(engine)
    assert d.allowed is True
    assert (d.use, d.fence, d.fence_floor) == ("view", "wrought_iron", "wrought_iron")


async def test_raising_credit_to_vault_blocks_profile_view():
    engine, resolver = _engine()
    await resolver.set_override(tenant_id="t1", data_category="credit", fence="vault", actor_id="u1")
    d = await _credit_view(engine)
    assert d.allowed is False
    assert d.denied_reason == "fence_blocked:vault:view"
    assert d.fence == "vault"


async def test_missing_consent_is_still_reported_as_consent():
    engine, resolver = _engine()
    await resolver.set_override(tenant_id="t1", data_category="credit", fence="vault", actor_id="u1")
    d = await engine.decide(
        tenant_id="t1", actor_id="u1", action="render_profile360",
        resource_type="profile360.web2", purpose="credit", granted_purposes=[],
    )
    assert d.denied_reason == "missing_consent:credit"


async def test_one_tenants_raise_never_affects_another_tenant():
    engine, resolver = _engine()
    await resolver.set_override(tenant_id="t1", data_category="credit", fence="vault", actor_id="u1")
    assert (await _credit_view(engine, tenant="t2")).allowed is True


async def test_signal_flags_are_enforced_even_without_a_raise():
    engine, _ = _engine()
    # A bare wallet address is never linked to a person.
    d = await engine.decide(
        tenant_id="t1", actor_id="u1", action="link_identity", resource_type="identity",
        signal_type="wallet_address", granted_purposes=["web3"],
    )
    assert d.allowed is False and d.denied_reason == "signal_use_denied:identity_link"
    # A verified signature opens that gate.
    d = await engine.decide(
        tenant_id="t1", actor_id="u1", action="link_identity", resource_type="identity",
        signal_type="wallet_signature_verified", granted_purposes=["web3"],
    )
    assert d.allowed is True and d.fence == "wrought_iron"


async def test_raising_wallet_to_electric_blocks_graph_projection():
    engine, resolver = _engine()
    await resolver.set_override(tenant_id="t1", data_category="wallet", fence="electric", actor_id="u1")
    d = await engine.decide(
        tenant_id="t1", actor_id="u1", action="project_graph", resource_type="graph",
        signal_type="wallet_address", granted_purposes=["web3"],
    )
    assert d.allowed is False and d.denied_reason == "fence_blocked:electric:graph_projection"


async def test_unfenced_decisions_are_unchanged():
    engine, _ = _engine()
    d = await engine.decide(
        tenant_id="t1", actor_id="u1", action="collect_event", resource_type="connector",
        purpose="analytics", granted_purposes=["analytics"],
    )
    assert d.allowed is True and d.use is None and d.fence is None


async def test_an_unreadable_override_store_fails_closed():
    class _Broken(fences.TenantFenceOverrideRepository):
        async def list_for_tenant(self, *a, **k):  # noqa: ANN002, ANN003
            raise RuntimeError("db down")

    engine = ConsentPolicyEngine(fences=FenceResolver(repo=_Broken()))
    d = await _credit_view(engine)
    assert d.allowed is False and d.denied_reason == "fence_unavailable"


# --- routes ------------------------------------------------------------------

def _request(tenant: str = "t1", role: Role = Role.ADMIN, permissions: list[str] | None = None):
    ctx = TenantContext(tenant_id=tenant, user_id="u1", role=role, permissions=permissions or [])
    return SimpleNamespace(state=SimpleNamespace(tenant=ctx), client=None, headers={})


async def test_routes_raise_list_and_clear(monkeypatch):
    from governance.policy import routes

    resolver = FenceResolver()
    monkeypatch.setattr(routes, "fence_resolver", resolver)
    req = _request()

    body = routes.FenceOverrideBody(fence="vault", reason="board decision")
    out = await routes.raise_fence("credit", body, req)
    assert out["override"]["fence"] == "vault"

    listed = {r["data_category"]: r for r in (await routes.list_fences(req))["fences"]}
    assert listed["credit"]["effective_fence"] == "vault"
    assert listed["credit"]["permitted_uses"] == []
    assert listed["wallet"]["effective_fence"] == "wrought_iron"

    cleared = await routes.clear_fence("credit", req, tenant_surface_id=None)
    assert cleared == {"cleared": True, "floor": "wrought_iron"}


async def test_route_refuses_lowering_and_requires_permission(monkeypatch):
    from governance.policy import routes

    monkeypatch.setattr(routes, "fence_resolver", FenceResolver())
    with pytest.raises(BadRequestError):
        await routes.raise_fence("wallet", routes.FenceOverrideBody(fence="picket"), _request())
    viewer = _request(role=Role.VIEWER, permissions=["read"])
    with pytest.raises(ForbiddenError):
        await routes.raise_fence("credit", routes.FenceOverrideBody(fence="vault"), viewer)
    # Reading fences needs only read.
    assert (await routes.list_fences(viewer))["count"] > 0


# --- raised_block: the gate runtime paths use ------------------------------

async def test_raised_block_ignores_unraised_categories():
    resolver = FenceResolver()
    assert await resolver.raised_block(
        tenant_id="t1", use="identity_link", data_category="wallet") is None


async def test_raised_block_denies_only_what_the_raise_forbids():
    resolver = FenceResolver()
    await resolver.set_override(tenant_id="t1", data_category="pii_hash",
                                fence="wrought_iron", actor_id="a")
    assert await resolver.raised_block(
        tenant_id="t1", use="identity_link", data_category="pii_hash") is None
    denied = await resolver.raised_block(
        tenant_id="t1", use="model_training", data_category="pii_hash")
    assert denied.reason == "fence_blocked:wrought_iron:model_training"


async def test_raise_is_seen_at_once_by_the_same_resolver():
    resolver = FenceResolver()
    assert await resolver.raised_block(
        tenant_id="t1", use="view", data_category="credit") is None  # primes cache
    await resolver.set_override(tenant_id="t1", data_category="credit",
                                fence="vault", actor_id="a")
    denied = await resolver.raised_block(tenant_id="t1", use="view", data_category="credit")
    assert denied.reason == "fence_blocked:vault:view"
    await resolver.clear_override(tenant_id="t1", data_category="credit")
    assert await resolver.raised_block(
        tenant_id="t1", use="view", data_category="credit") is None


# --- training data gate ------------------------------------------------------

async def test_training_gate_quarantines_records_of_a_fenced_category():
    from intelligence.model_governance.training_gate import TrainingDataGate

    await fences.fence_resolver.set_override(
        tenant_id="t1", data_category="pii_hash", fence="wrought_iron", actor_id="a")
    records = [
        {"id": "r-email", "source_purposes": ["analytics"], "signal_type": "email_hash"},
        {"id": "r-plain", "source_purposes": ["analytics"]},
    ]
    result = await TrainingDataGate().partition(
        records, model_id="m-test", tenant_id="t1", model_allowed_purposes=[], persist=False)

    assert [d.record_ref for d in result.admitted] == ["r-plain"]
    assert result.quarantined[0].quarantine_reasons == [
        "fence_blocked:wrought_iron:model_training:pii_hash"]


async def test_training_gate_fence_is_per_tenant():
    from intelligence.model_governance.training_gate import TrainingDataGate

    await fences.fence_resolver.set_override(
        tenant_id="t1", data_category="pii_hash", fence="vault", actor_id="a")
    records = [{"id": "r-email", "source_purposes": ["analytics"], "signal_type": "email_hash"}]
    result = await TrainingDataGate().partition(
        records, model_id="m-test", tenant_id="t2", model_allowed_purposes=[], persist=False)
    assert len(result.admitted) == 1


async def test_training_gate_quarantines_everything_when_fences_unreadable(monkeypatch):
    from intelligence.model_governance.training_gate import TrainingDataGate

    async def _broken(*_a, **_k):
        raise RuntimeError("down")

    monkeypatch.setattr(fences.fence_resolver, "list_overrides", _broken)
    records = [{"id": "r-email", "source_purposes": ["analytics"], "signal_type": "email_hash"}]
    result = await TrainingDataGate().partition(
        records, model_id="m-test", tenant_id="t1", model_allowed_purposes=[], persist=False)
    assert not result.admitted
    assert "fence_unavailable" in result.quarantined[0].quarantine_reasons


# --- Profile360 sections -----------------------------------------------------

class _Rows:
    def __init__(self, rows):
        self._rows = rows

    async def get_metrics(self, *_a, **_k):
        return self._rows


def _aggregator():
    from identity.profile.intelligence import IntelligenceAggregator

    row = {"tenant_id": "t1", "materialized_at": "2999-01-01T00:00:00+00:00",
           "dimensions": {"city": "Lisbon", "classification": "primary"}}
    return IntelligenceAggregator(location_history_repo=_Rows([row]))


async def test_profile_location_section_shown_until_tenant_raises_it():
    agg = _aggregator()
    shown = await agg.location_history("e1", "t1")
    assert shown["items"] and not shown["summary"].get("withheld")

    await fences.fence_resolver.set_override(
        tenant_id="t1", data_category="precise_location", fence="vault", actor_id="a")
    withheld = await agg.location_history("e1", "t1", "30d", 5)
    assert withheld["items"] == []
    assert withheld["kind"] == "location_history"
    assert withheld["summary"] == {
        "withheld": True, "denied_reason": "fence_blocked:vault:view",
        "fence": "vault", "data_category": "precise_location"}

    other = await agg.location_history("e1", "t2")
    assert not other["summary"].get("withheld")
