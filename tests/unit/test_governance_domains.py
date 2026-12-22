"""Tests for the Universal Governance & Assurance registry validator."""
from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "validate_governance_domains", ROOT / "scripts" / "validate_governance_domains.py"
)
assert _spec and _spec.loader
vgd = importlib.util.module_from_spec(_spec)
sys.modules["validate_governance_domains"] = vgd
_spec.loader.exec_module(vgd)


def test_repository_registry_is_valid() -> None:
    assert vgd.validate(ROOT) == []


def test_every_catalog_control_is_domain_tagged() -> None:
    catalog = yaml.safe_load((ROOT / "config/control_catalog.yaml").read_text())
    for control in catalog["controls"]:
        assert control.get("governance_domains"), control["control_id"]


def test_legacy_inventory_reports_no_implemented_claim_without_evidence() -> None:
    spec = importlib.util.spec_from_file_location(
        "_compliance_readiness", ROOT / "scripts/compliance/readiness.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.build()["summary"]["implemented_without_evidence"] == 0


@pytest.fixture()
def sandbox(tmp_path: Path) -> Path:
    """A minimal copy of the inputs the validator reads."""
    reg = yaml.safe_load((ROOT / vgd.REGISTRY).read_text())
    paths = {"config/governance_domains.yaml", "config/control_catalog.yaml"}
    for dom in reg["domains"]:
        paths.update(dom["existing_authorities"])
    for src in reg["inventory_sources"]:
        paths.update(src["sources"])
    for legacy in reg["legacy_inventories"]:
        paths.add(legacy["path"])
    paths.update({"scripts/compliance/readiness.py"})
    # Evidence paths referenced by the legacy inventory.
    spec = importlib.util.spec_from_file_location("_r", ROOT / "scripts/compliance/readiness.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    paths.update(c[2] for c in mod.CONTROLS)
    for rel in paths:
        src, dst = ROOT / rel, tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            dst.mkdir(exist_ok=True)
        else:
            shutil.copyfile(src, dst)
    return tmp_path


def _edit(root: Path, rel: str, fn) -> None:
    path = root / rel
    data = yaml.safe_load(path.read_text())
    fn(data)
    path.write_text(yaml.safe_dump(data, sort_keys=False))


def test_sandbox_is_valid(sandbox: Path) -> None:
    assert vgd.validate(sandbox) == []


def test_missing_domain_fails(sandbox: Path) -> None:
    _edit(sandbox, vgd.REGISTRY, lambda d: d["domains"].pop())
    assert any("GOV-01..GOV-20" in e for e in vgd.validate(sandbox))


def test_unknown_domain_reference_fails(sandbox: Path) -> None:
    _edit(sandbox, vgd.REGISTRY, lambda d: d["invariants"][0].update(domains=["GOV-99"]))
    assert any("unknown domain GOV-99" in e for e in vgd.validate(sandbox))


def test_a5_must_not_be_repo_settable(sandbox: Path) -> None:
    def _f(d):
        d["assurance_levels"][-1]["repo_settable"] = True
    _edit(sandbox, vgd.REGISTRY, _f)
    assert any("A5" in e for e in vgd.validate(sandbox))


def test_moved_authority_path_fails(sandbox: Path) -> None:
    (sandbox / "config/storage_policies.yaml").unlink()
    assert any("config/storage_policies.yaml" in e for e in vgd.validate(sandbox))


def test_untagged_catalog_control_fails(sandbox: Path) -> None:
    _edit(sandbox, "config/control_catalog.yaml",
          lambda d: d["controls"][0].pop("governance_domains"))
    assert any("no domains" in e for e in vgd.validate(sandbox))


def test_unmapped_legacy_control_fails(sandbox: Path) -> None:
    _edit(sandbox, vgd.REGISTRY,
          lambda d: d["legacy_inventories"][0]["control_domains"].pop("AC-rbac"))
    assert any("AC-rbac has no domain mapping" in e for e in vgd.validate(sandbox))


def test_missing_legacy_evidence_fails(sandbox: Path) -> None:
    (sandbox / "services/api/governance/security/retention.py").unlink()
    assert any("DM-retention evidence path missing" in e for e in vgd.validate(sandbox))


# --- data boundaries ("fences") and posture ------------------------------

def _edit_json(root: Path, rel: str, fn) -> None:
    import json
    path = root / rel
    data = json.loads(path.read_text())
    fn(data)
    path.write_text(json.dumps(data))


MATRIX = "packages/shared/contracts/signal-use-matrix.json"


def _signal(data: dict, signal_type: str) -> dict:
    return next(s for s in data["signals"] if s["signal_type"] == signal_type)


@pytest.mark.parametrize(
    ("flags", "fence"),
    [
        ({"allow_profile360": False, "allow_model_training": True}, "vault"),
        ({"allow_profile360": True}, "electric"),
        ({"allow_profile360": True, "allow_graph_projection": True}, "wrought_iron"),
        ({"allow_profile360": True, "allow_identity_linking": True}, "wrought_iron"),
        ({"allow_profile360": True, "allow_model_training": True}, "picket"),
    ],
)
def test_fence_derivation(flags: dict, fence: str) -> None:
    assert vgd.derive_fence(flags) == fence


def test_allowing_training_on_wallet_data_fails(sandbox: Path) -> None:
    _edit_json(sandbox, MATRIX, lambda d: _signal(d, "wallet_address").update(allow_model_training=True))
    assert any("wallet_address" in e and "looser than its wrought_iron floor" in e
               for e in vgd.validate(sandbox))


def test_exposing_precise_location_to_the_graph_fails(sandbox: Path) -> None:
    _edit_json(sandbox, MATRIX, lambda d: _signal(d, "location").update(allow_graph_projection=True))
    assert any("looser than its electric floor" in e for e in vgd.validate(sandbox))


def test_raising_a_fence_is_always_allowed(sandbox: Path) -> None:
    _edit_json(sandbox, MATRIX, lambda d: _signal(d, "email_hash").update(allow_model_training=False))
    assert vgd.validate(sandbox) == []


def test_new_data_category_without_a_floor_fails(sandbox: Path) -> None:
    def _add(d):
        d["signals"].append({"signal_type": "heart_rate", "data_category": "health",
                             "allow_profile360": True})
    _edit_json(sandbox, MATRIX, _add)
    assert any("'health'" in e and "no fence floor" in e for e in vgd.validate(sandbox))


def test_posture_may_not_claim_compliance(sandbox: Path) -> None:
    def _f(d):
        d["posture_states"].append("soc2_compliant")
        d["compliance_posture"][0]["state"] = "soc2_compliant"
    _edit(sandbox, vgd.REGISTRY, _f)
    assert any("may not claim compliance" in e for e in vgd.validate(sandbox))
