"""Policy precedence (PC-04): no flag, entitlement or caller override relaxes a
consent or fence restriction.

The order is recorded in config/governance_domains.yaml (``policy_precedence``):
  1. a tenant fence raise or floor blocks in every mode;
  2. a missing consent is always recorded as a denied decision; a fail-closed
     model always blocks on it, and for other models only a rollout switch that
     can raise enforcement decides whether it also blocks;
  3. access (the security policy engine) and data use (the consent engine)
     must both allow; plans and entitlements can only narrow, never widen.
"""
from __future__ import annotations

import inspect
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml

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
from governance.policy.fences import FenceResolver  # noqa: E402
from intelligence.model_governance import policy  # noqa: E402
from intelligence.model_governance.inference_gate import InferencePolicyGate  # noqa: E402


@pytest.fixture(autouse=True)
def _reset():
    reset_in_memory_stores()
    audit_mod._TENANT_TAIL.clear()
    audit_mod._TENANT_SEQ.clear()
    fences.fence_resolver.clear_cache()
    yield
    fences.fence_resolver.clear_cache()
    reset_in_memory_stores()


@pytest.fixture
def every_production_flag_on(monkeypatch):
    """Turn on every flag production lists, plus the inference switch, off."""
    flags = yaml.safe_load((ROOT / "config/release/feature_flags/production.yaml").read_text())
    for name in flags["runtime"]["flags"]["on"]:
        monkeypatch.setenv(name, "true")
    monkeypatch.setenv("ML_INFERENCE_POLICY_ENFORCE", "false")


# --- 1. fences block in every mode ------------------------------------------

async def test_fence_raise_blocks_with_every_flag_on(every_production_flag_on):
    resolver = FenceResolver()
    await resolver.set_override(tenant_id="t1", data_category="credit", fence="vault", actor_id="u1")
    decision = await ConsentPolicyEngine(fences=resolver).decide(
        tenant_id="t1", actor_id="u1", action="render_profile360",
        resource_type="profile360.web2", purpose="credit", granted_purposes=["credit"],
    )
    assert decision.allowed is False
    assert decision.fence == "vault"


async def test_fence_blocks_inference_even_when_the_caller_lowers_enforcement(monkeypatch):
    monkeypatch.setattr(policy, "inference_data_categories",
                        lambda mid: ("account",) if mid == "churn_prediction" else None)
    await fences.fence_resolver.set_override(
        tenant_id="t1", data_category="account", fence="electric", actor_id="u1")
    res = await InferencePolicyGate().evaluate(
        tenant_id="t1", actor_id="svc", model_id="churn_prediction",
        granted_purposes=["analytics"], required_purposes=["analytics"], enforce=False,
    )
    assert res.blocked is True and res.allowed is False
    assert res.fence_denials


# --- 2. consent -------------------------------------------------------------

async def test_missing_consent_is_denied_with_every_flag_on(every_production_flag_on):
    decision = await ConsentPolicyEngine(fences=FenceResolver()).decide(
        tenant_id="t1", actor_id="u1", action="render_profile360",
        resource_type="profile360.web2", purpose="credit", granted_purposes=[],
    )
    assert decision.allowed is False
    assert decision.denied_reason == "missing_consent:credit"


def test_a_fail_closed_model_cannot_be_lowered(monkeypatch):
    monkeypatch.setenv("ML_INFERENCE_POLICY_ENFORCE", "false")
    assert policy.is_fail_closed("trust_score")
    assert policy.inference_enforcement("trust_score", override=False) is True
    assert policy.inference_enforcement("trust_score") is True


def test_the_rollout_switch_can_only_raise_enforcement(monkeypatch):
    assert not policy.is_fail_closed("churn_prediction")
    monkeypatch.setenv("ML_INFERENCE_POLICY_ENFORCE", "false")
    assert policy.inference_enforcement("churn_prediction") is False
    monkeypatch.setenv("ML_INFERENCE_POLICY_ENFORCE", "true")
    assert policy.inference_enforcement("churn_prediction") is True


async def test_observe_mode_still_records_the_missing_consent_as_denied(monkeypatch):
    monkeypatch.setattr(policy, "inference_data_categories", lambda mid: None)
    res = await InferencePolicyGate().evaluate(
        tenant_id="t1", actor_id="svc", model_id="churn_prediction",
        granted_purposes=[], required_purposes=["analytics"], enforce=False,
    )
    # Not blocked under the rollout setting, but never reported as allowed.
    assert res.blocked is False
    assert res.allowed is False
    assert res.missing_purposes == ["analytics"]
    assert res.decision is not None and res.decision.allowed is False


async def test_fail_closed_model_blocks_missing_consent_whatever_the_caller_says(monkeypatch):
    monkeypatch.setattr(policy, "inference_data_categories", lambda mid: None)
    res = await InferencePolicyGate().evaluate(
        tenant_id="t1", actor_id="svc", model_id="trust_score",
        granted_purposes=[], required_purposes=["analytics"], enforce=False,
    )
    assert res.blocked is True and res.enforced is True


# --- 3. no override input exists -------------------------------------------

_WIDENING = ("flag", "entitle", "plan", "tier", "override", "bypass", "skip", "force")


def test_the_consent_engine_accepts_no_widening_input():
    """decide() takes no flag, plan, entitlement or override argument at all."""
    params = inspect.signature(ConsentPolicyEngine.decide).parameters
    assert not [p for p in params if any(w in p.lower() for w in _WIDENING)]


def test_fence_check_accepts_no_widening_input():
    params = inspect.signature(FenceResolver.check).parameters
    assert not [p for p in params if any(w in p.lower() for w in _WIDENING)]


def test_precedence_is_recorded_in_the_governance_registry():
    reg = yaml.safe_load((ROOT / "config/governance_domains.yaml").read_text())
    order = [step["id"] for step in reg["policy_precedence"]["order"]]
    assert order == ["fence", "consent", "access", "entitlement"]
    assert reg["policy_precedence"]["engines"]["data_use"]["module"].endswith("governance/policy/engine.py")
