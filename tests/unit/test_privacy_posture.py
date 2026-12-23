"""PC-15: the tenant privacy posture read and the generated trust pack.

Both come from the governing registries and must never claim compliance or
certification, and must keep unconfirmed subprocessor facts unconfirmed.
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path
from types import SimpleNamespace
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
from governance.policy import fences, posture  # noqa: E402
from governance.policy.fences import FenceResolver  # noqa: E402
from governance.policy.revocation_epoch import revocation_epochs  # noqa: E402
from shared.auth.auth import Role, TenantContext  # noqa: E402
from shared.common.common import ForbiddenError  # noqa: E402


@pytest.fixture(autouse=True)
def _reset():
    reset_in_memory_stores()
    fences.fence_resolver.clear_cache()
    yield
    fences.fence_resolver.clear_cache()
    reset_in_memory_stores()


def _trust_pack():
    spec = importlib.util.spec_from_file_location("_trust_pack", ROOT / "scripts/compliance/trust_pack.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _request(tenant: str = "t1", role: Role = Role.VIEWER, permissions: list[str] | None = None):
    ctx = TenantContext(tenant_id=tenant, user_id="u1", role=role, permissions=permissions or ["read"])
    return SimpleNamespace(state=SimpleNamespace(tenant=ctx), client=None, headers={})


# --- static posture ------------------------------------------------------------

def test_framework_states_come_from_the_registry_and_soc2_is_not_claimed():
    rows = {r["framework"]: r for r in posture.frameworks()}
    assert rows["SOC 2"]["state"] == "pre_positioning"
    assert rows["GDPR"]["state"] == "mechanisms_in_place_not_assessed"
    assert rows["HIPAA"]["state"] == "not_pursued"
    assert all(r["label"] for r in rows.values())


def test_an_unknown_posture_state_is_refused(tmp_path):
    for rel in (posture.GOVERNANCE,):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        d = yaml.safe_load((ROOT / rel).read_text())
        d["compliance_posture"][0]["state"] = "certified"
        (tmp_path / rel).write_text(yaml.safe_dump(d))
    with pytest.raises(ValueError, match="unknown posture state 'certified'"):
        posture.frameworks(tmp_path)


def test_subprocessor_regions_stay_unconfirmed_until_the_owner_confirms():
    for sp in posture.subprocessors():
        if not sp["owner_confirmed"]:
            assert sp["region"] == "unconfirmed"
            assert sp["transfer_mechanism"] == "unconfirmed"


def test_purposes_mirror_the_consent_registry():
    import json

    registry = json.loads((ROOT / "packages/shared/contracts/consent-registry.json").read_text())
    keys = [p["key"] for p in registry["purposes"]]
    assert [p["purpose"] for p in posture.purposes()] == keys


# --- tenant read ---------------------------------------------------------------

async def test_tenant_posture_shows_its_fences_and_revocation(monkeypatch):
    from governance.policy import routes

    resolver = FenceResolver()
    monkeypatch.setattr(routes, "fence_resolver", resolver)
    out = await routes.privacy_posture(_request())
    assert out["tenant_id"] == "t1"
    assert out["revocation"] == {"readable": True, "any_revocation": False}
    assert {r["data_category"] for r in out["data_boundaries"]} >= {"credit", "wallet"}
    assert out["frameworks"] and out["subprocessors"] and out["purposes"]

    await revocation_epochs.advance("t1", reason="erasure_requested")
    out = await routes.privacy_posture(_request())
    assert out["revocation"]["any_revocation"] is True
    # Another tenant's revocation is not visible.
    assert (await routes.privacy_posture(_request("t2")))["revocation"]["any_revocation"] is False


async def test_tenant_posture_needs_read_permission():
    from governance.policy import routes

    with pytest.raises(ForbiddenError):
        await routes.privacy_posture(_request(permissions=["ingest"]))


async def test_unreadable_revocation_state_is_reported_not_guessed(monkeypatch):
    from governance.policy import revocation_epoch

    async def _boom(tenant_id):
        raise revocation_epoch.RevocationEpochError("down")

    monkeypatch.setattr(revocation_epoch.revocation_epochs, "current", _boom)
    out = await posture.tenant_posture("t1")
    assert out["revocation"] == {"readable": False, "any_revocation": None}


# --- trust pack ----------------------------------------------------------------

def test_trust_pack_renders_honestly():
    tp = _trust_pack()
    text = tp.render_markdown(tp.build())
    assert tp.check_honest(text) == []
    assert "Preparing; not ready for assessment" in text
    assert "unconfirmed" in text
    assert "A5 (external assessment) is never claimed" in text
    for heading in ("Where Aether stands", "Subprocessors", "Purposes and retention", "Controls", "Open items"):
        assert f"## {heading}" in text


@pytest.mark.parametrize("claim", ["Aether is SOC 2 compliant.", "We are certified.", "GDPR-certified platform"])
def test_trust_pack_guard_catches_claims(claim):
    assert _trust_pack().check_honest(claim)


@pytest.mark.parametrize("ok", ["We are not SOC 2 compliant.", "Not certified, not legal advice.",
                                "Dependencies are audited for known vulnerabilities"])
def test_trust_pack_guard_allows_negations_and_ordinary_words(ok):
    assert _trust_pack().check_honest(ok) == []
