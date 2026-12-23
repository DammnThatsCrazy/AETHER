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
    paths.update({"scripts/compliance/readiness.py", "scripts/compliance/assurance.py",
                  "scripts/compliance/record_evidence.py"})
    for engine in (reg.get("sensitive_operations") or {}).values():
        paths.add(engine["source"])
    paths.update(p["path"] for p in reg.get("policies") or [])
    # Evidence and validator paths referenced by catalog controls.
    catalog = yaml.safe_load((ROOT / "config/control_catalog.yaml").read_text())
    for control in catalog["controls"]:
        paths.update(control.get("required_evidence") or [])
        paths.update(control.get("evidence_refs") or [])
        paths.update(t for t in str(control.get("validator") or "").split() if "/" in t)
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


def _control(data: dict, cid: str) -> dict:
    return next(c for c in data["controls"] if c["control_id"] == cid)


def test_folded_legacy_control_must_stay_in_the_catalog(sandbox: Path) -> None:
    _edit(sandbox, "config/control_catalog.yaml",
          lambda d: d["controls"].remove(_control(d, "AC-rbac")))
    assert any("folded control AC-rbac is not in" in e for e in vgd.validate(sandbox))


def test_folded_legacy_control_keeps_its_domains(sandbox: Path) -> None:
    _edit(sandbox, "config/control_catalog.yaml",
          lambda d: _control(d, "DM-retention").update(governance_domains=["GOV-01"]))
    assert any("DM-retention: governance_domains differ" in e for e in vgd.validate(sandbox))


def test_folded_legacy_file_may_not_hold_controls_again(sandbox: Path) -> None:
    path = sandbox / "scripts/compliance/readiness.py"
    path.write_text(path.read_text() + '\nCONTROLS = [("AC-rbac", "x", "y", "implemented")]\n')
    assert any("still defines CONTROLS" in e for e in vgd.validate(sandbox))


# --- assurance dimensions ---------------------------------------------------

def test_control_without_assurance_fails(sandbox: Path) -> None:
    _edit(sandbox, "config/control_catalog.yaml",
          lambda d: _control(d, "AC-rbac").pop("assurance"))
    assert any("AC-rbac: no assurance block" in e for e in vgd.validate(sandbox))


def test_assurance_value_outside_the_vocabulary_fails(sandbox: Path) -> None:
    _edit(sandbox, "config/control_catalog.yaml",
          lambda d: _control(d, "AC-rbac")["assurance"].update(enforcement="mostly"))
    assert any("assurance.enforcement 'mostly'" in e for e in vgd.validate(sandbox))


def test_external_assessment_cannot_be_claimed(sandbox: Path) -> None:
    _edit(sandbox, "config/control_catalog.yaml",
          lambda d: _control(d, "AC-rbac")["assurance"].update(assessment="externally_assessed"))
    assert any("externally_assessed can never be set" in e for e in vgd.validate(sandbox))


def test_implemented_status_needs_implemented_assurance(sandbox: Path) -> None:
    _edit(sandbox, "config/control_catalog.yaml",
          lambda d: _control(d, "AC-rbac")["assurance"].update(implementation="partial"))
    assert any("status implemented needs assurance.implementation implemented" in e
               for e in vgd.validate(sandbox))


def test_designed_control_cannot_claim_implementation(sandbox: Path) -> None:
    _edit(sandbox, "config/control_catalog.yaml",
          lambda d: _control(d, "PT-pentest")["assurance"].update(implementation="implemented"))
    assert any("PT-pentest: status designed cannot claim" in e for e in vgd.validate(sandbox))


def test_ci_verification_needs_an_existing_validator(sandbox: Path) -> None:
    _edit(sandbox, "config/control_catalog.yaml",
          lambda d: _control(d, "PT-pentest")["assurance"].update(verification="ci"))
    assert any("PT-pentest: verification ci needs a validator" in e for e in vgd.validate(sandbox))
    (sandbox / "services/api/tests/test_secret_scan.py").unlink()
    assert any("VM-secret-scan: validator path missing" in e for e in vgd.validate(sandbox))


def test_current_evidence_needs_references(sandbox: Path) -> None:
    _edit(sandbox, "config/control_catalog.yaml",
          lambda d: _control(d, "AC-rbac").update(evidence_refs=[]))
    assert any("AC-rbac: evidence current needs evidence_refs" in e for e in vgd.validate(sandbox))


def test_gdpr_article_mapping_is_required_and_well_formed(sandbox: Path) -> None:
    _edit(sandbox, "config/control_catalog.yaml",
          lambda d: _control(d, "DM-retention").update(gdpr_article_mapping=["Article seventeen"]))
    assert any("'Article seventeen' is not 'Art. N' form" in e for e in vgd.validate(sandbox))
    _edit(sandbox, "config/control_catalog.yaml",
          lambda d: _control(d, "DM-retention").pop("gdpr_article_mapping"))
    assert any("DM-retention: gdpr_article_mapping must be a list" in e for e in vgd.validate(sandbox))


def _assurance():
    spec = importlib.util.spec_from_file_location("_assurance", ROOT / "scripts/compliance/assurance.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize(("overrides", "level"), [
    ({"design": "missing"}, "A0"),
    ({"implementation": "partial"}, "A1"),
    ({"integration": "unwired"}, "A1"),
    ({"enforcement": "shadow"}, "A2"),
    ({"verification": "local"}, "A2"),
    ({}, "A3"),
    ({"evidence": "invalid"}, "A2"),
    ({"design": "reviewed", "evidence": "current", "assessment": "internally_reviewed"}, "A4"),
    # A5 is never derived, whatever the dimensions say.
    ({"design": "reviewed", "evidence": "current", "assessment": "externally_assessed"}, "A3"),
])
def test_assurance_level_derivation(overrides: dict, level: str) -> None:
    base = {"design": "defined", "implementation": "implemented", "integration": "integrated",
            "enforcement": "enforced", "verification": "ci", "evidence": "missing",
            "assessment": "unassessed"}
    assert _assurance().assurance_level({"assurance": {**base, **overrides}}) == level


def test_p0_without_current_evidence_blocks_any_aggregate() -> None:
    mod = _assurance()
    assert mod.blocks_aggregate({"failure_severity": "P0", "assurance": {"evidence": "missing"}})
    assert not mod.blocks_aggregate({"failure_severity": "P0", "assurance": {"evidence": "current"}})
    assert not mod.blocks_aggregate({"failure_severity": "P1", "assurance": {"evidence": "missing"}})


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


# --- evidence freshness (PC-13) -------------------------------------------------

def _record_current(d: dict, cid: str, at: str, ref: str = "config/control_catalog.yaml") -> None:
    c = _control(d, cid)
    c["assurance"]["evidence"] = "current"
    c["evidence_refs"] = [ref]
    c["last_evidence_at"] = at


def test_fresh_current_evidence_passes(sandbox: Path) -> None:
    from datetime import datetime, timezone

    _edit(sandbox, "config/control_catalog.yaml",
          lambda d: _record_current(d, "AC-rbac", "2026-12-20T00:00:00+00:00"))
    assert vgd.validate(sandbox, now=datetime(2026, 12, 30, tzinfo=timezone.utc)) == []


def test_old_current_evidence_fails_as_stale(sandbox: Path) -> None:
    from datetime import datetime, timezone

    _edit(sandbox, "config/control_catalog.yaml",
          lambda d: _record_current(d, "AC-rbac", "2026-10-01T00:00:00+00:00"))
    errors = vgd.validate(sandbox, now=datetime(2026, 12, 20, tzinfo=timezone.utc))
    assert any("AC-rbac: evidence is 80 days old (limit 30" in e for e in errors)


def test_future_or_naive_evidence_time_fails(sandbox: Path) -> None:
    from datetime import datetime, timezone

    _edit(sandbox, "config/control_catalog.yaml",
          lambda d: _record_current(d, "AC-rbac", "2027-01-01T00:00:00+00:00"))
    assert any("in the future" in e
               for e in vgd.validate(sandbox, now=datetime(2026, 12, 20, tzinfo=timezone.utc)))
    _edit(sandbox, "config/control_catalog.yaml",
          lambda d: _record_current(d, "AC-rbac", "2026-12-01T00:00:00"))
    assert any("not a timezone-qualified" in e for e in vgd.validate(sandbox))


def test_missing_evidence_ref_fails(sandbox: Path) -> None:
    _edit(sandbox, "config/control_catalog.yaml",
          lambda d: _record_current(d, "AC-rbac", "2026-12-01T00:00:00+00:00", ref="nope.json"))
    assert any("evidence_ref missing: nope.json" in e for e in vgd.validate(sandbox))


def test_frequency_without_a_max_age_fails(sandbox: Path) -> None:
    _edit(sandbox, "config/control_catalog.yaml",
          lambda d: _control(d, "AC-rbac").update(frequency="yearly"))
    assert any("frequency 'yearly' has no evidence max age" in e for e in vgd.validate(sandbox))


# --- sensitive operations (PC-13) ----------------------------------------------

def test_sensitive_operations_match_the_engines() -> None:
    reg = yaml.safe_load((ROOT / vgd.REGISTRY).read_text())
    for engine in reg["sensitive_operations"].values():
        assert vgd._code_set(ROOT, engine["source"], engine["code_set"]) == set(engine["operations"])


def test_a_sensitive_operation_added_in_code_must_be_listed(sandbox: Path) -> None:
    src = sandbox / "services/api/governance/policy/engine.py"
    src.write_text(src.read_text().replace('"generate_feature",', '"generate_feature", "sell_data",'))
    assert any("sell_data is sensitive in code but not listed" in e for e in vgd.validate(sandbox))


def test_a_listed_operation_dropped_from_code_fails(sandbox: Path) -> None:
    def _f(d):
        d["sensitive_operations"]["access"]["operations"].append("ghost.op")
    _edit(sandbox, vgd.REGISTRY, _f)
    assert any("ghost.op is listed but no longer sensitive" in e for e in vgd.validate(sandbox))


# --- evidence recorder (PC-13) -------------------------------------------------

def _recorder():
    spec = importlib.util.spec_from_file_location("_record_evidence", ROOT / "scripts/compliance/record_evidence.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_recorder_marks_a_passing_control_current(sandbox: Path, monkeypatch) -> None:
    rec = _recorder()
    monkeypatch.setattr(rec, "run_validator", lambda root, cmd, timeout=1800: (0, "1 passed"))
    ev = rec.record(sandbox, "AC-rbac")
    assert ev["passed"] and ev["environment"] in {"local", "ci"}
    control = _control(yaml.safe_load((sandbox / "config/control_catalog.yaml").read_text()), "AC-rbac")
    assert control["assurance"]["evidence"] == "current"
    assert control["evidence_refs"] == ["config/release/evidence/controls/AC-rbac.json"]
    assert vgd.validate(sandbox) == []
    # Other controls are untouched.
    other = _control(yaml.safe_load((sandbox / "config/control_catalog.yaml").read_text()), "VM-dependency-audit")
    assert other["assurance"]["evidence"] == "missing"


def test_recorder_marks_a_failing_control_invalid(sandbox: Path, monkeypatch) -> None:
    rec = _recorder()
    monkeypatch.setattr(rec, "run_validator", lambda root, cmd, timeout=1800: (1, "1 failed"))
    assert rec.record(sandbox, "AC-rbac")["passed"] is False
    control = _control(yaml.safe_load((sandbox / "config/control_catalog.yaml").read_text()), "AC-rbac")
    assert control["assurance"]["evidence"] == "invalid"
    assert (sandbox / "config/release/evidence/controls/AC-rbac.json").exists()


def test_recorder_refuses_a_control_without_a_validator(sandbox: Path) -> None:
    with pytest.raises(SystemExit, match="no validator"):
        _recorder().record(sandbox, "PT-pentest")


def test_posture_note_split_by_a_comma_fails(sandbox: Path) -> None:
    def _f(d):
        d["compliance_posture"][0]["purpose-bound consent"] = None
    _edit(sandbox, vgd.REGISTRY, _f)
    assert any("unexpected keys ['purpose-bound consent']" in e for e in vgd.validate(sandbox))



# --- policies and operational records (G12) ------------------------------------

def _policy_path(root: Path) -> Path:
    reg = yaml.safe_load((root / vgd.REGISTRY).read_text())
    return root / reg["policies"][0]["path"]


def test_adopting_a_policy_needs_who_and_when_and_no_draft_banner(sandbox: Path) -> None:
    _edit(sandbox, vgd.REGISTRY, lambda d: d["policies"][0].update(status="adopted"))
    errors = vgd.validate(sandbox)
    assert any("needs adopted_by and adopted_at" in e for e in errors)
    assert any("still says DRAFT" in e for e in errors)


def test_a_draft_policy_keeps_its_banner(sandbox: Path) -> None:
    path = _policy_path(sandbox)
    path.write_text(path.read_text().replace("**DRAFT. Not adopted.**", "Adopted."))
    assert any("must keep its DRAFT banner" in e for e in vgd.validate(sandbox))


def test_a_performed_record_needs_evidence_and_a_past_date(sandbox: Path) -> None:
    _edit(sandbox, vgd.REGISTRY, lambda d: d["operational_records"][0].update(last_performed="2026-12-01"))
    assert any("no evidence location" in e for e in vgd.validate(sandbox))
    _edit(sandbox, vgd.REGISTRY, lambda d: d["operational_records"][0].update(
        last_performed="2999-01-01", evidence="drive://reviews/q4"))
    assert any("in the future" in e for e in vgd.validate(sandbox))


def test_record_state_is_never_current_or_overdue() -> None:
    from datetime import datetime, timezone

    now = datetime(2026, 12, 23, tzinfo=timezone.utc)
    assert vgd.operational_record_state({"last_performed": None, "cadence_days": 90}, now) == "never"
    assert vgd.operational_record_state({"last_performed": "2026-11-01", "cadence_days": 90}, now) == "current"
    assert vgd.operational_record_state({"last_performed": "2026-01-01", "cadence_days": 90}, now) == "overdue"
