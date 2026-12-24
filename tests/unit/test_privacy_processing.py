"""The privacy processing register stays honest and complete."""
from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "validate_privacy_processing", ROOT / "scripts" / "validate_privacy_processing.py"
)
assert _spec and _spec.loader
vpp = importlib.util.module_from_spec(_spec)
sys.modules["validate_privacy_processing"] = vpp
_spec.loader.exec_module(vpp)


def test_repository_register_is_valid() -> None:
    assert vpp.validate(ROOT) == []


@pytest.fixture()
def sandbox(tmp_path: Path) -> Path:
    reg = yaml.safe_load((ROOT / vpp.REGISTER).read_text())
    paths = {vpp.REGISTER, reg["processor_activities_source"]}
    for group in ("subprocessors", "tenant_configured_connectors", "controller_activities",
                  "automated_decisions"):
        for entry in reg.get(group) or []:
            paths.update(entry.get("evidence") or [])
    for assessment in reg.get("impact_assessments") or []:
        paths.update(m["evidence"] for m in assessment["mitigations"])
    paths.update({"SECURITY.md", reg["breach_notification"]["runbook"], *vpp.SECURITY_TXT,
                  "scripts/compliance/subprocessor_page.py",
                  "packages/ui/marketing/content/shared/subprocessors.md"})
    for rel in paths:
        src, dst = ROOT / rel, tmp_path / rel
        if src.is_dir():
            dst.mkdir(parents=True, exist_ok=True)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
    (tmp_path / vpp.BACKEND).mkdir(parents=True, exist_ok=True)
    return tmp_path


def _edit(root: Path, fn) -> None:
    path = root / vpp.REGISTER
    data = yaml.safe_load(path.read_text())
    fn(data)
    path.write_text(yaml.safe_dump(data, sort_keys=False))


def _sub(data: dict, sid: str) -> dict:
    return next(s for s in data["subprocessors"] if s["id"] == sid)


def test_sandbox_is_valid(sandbox: Path) -> None:
    assert vpp.validate(sandbox) == []


def test_undeclared_vendor_sdk_import_fails(sandbox: Path) -> None:
    (sandbox / vpp.BACKEND / "new_feature.py").write_text("import openai\n")
    assert any("backend imports openai" in e for e in vpp.validate(sandbox))


def test_vendor_sdk_import_in_tests_is_ignored(sandbox: Path) -> None:
    tests = sandbox / vpp.BACKEND / "tests"
    tests.mkdir()
    (tests / "test_x.py").write_text("import openai\n")
    assert vpp.validate(sandbox) == []


def test_region_cannot_be_claimed_without_owner_confirmation(sandbox: Path) -> None:
    _edit(sandbox, lambda d: _sub(d, "aws").update(region="eu-west-1"))
    assert any("stay 'unconfirmed' until owner_confirmed" in e for e in vpp.validate(sandbox))


def test_owner_confirmation_needs_a_date_and_a_person(sandbox: Path) -> None:
    _edit(sandbox, lambda d: _sub(d, "aws").update(owner_confirmed=True))
    assert any("needs confirmed_at and confirmed_by" in e for e in vpp.validate(sandbox))


def test_conditional_activation_setting_must_exist_in_evidence(sandbox: Path) -> None:
    _edit(sandbox, lambda d: _sub(d, "stripe").update(activation_setting="NOT_A_REAL_SETTING"))
    assert any("NOT_A_REAL_SETTING not found" in e for e in vpp.validate(sandbox))


def test_missing_evidence_path_fails(sandbox: Path) -> None:
    (sandbox / "services/api/intelligence/semantic_intelligence/providers.py").unlink()
    assert any("subprocessor anthropic: evidence path missing" in e for e in vpp.validate(sandbox))


def test_sdk_module_claimed_twice_fails(sandbox: Path) -> None:
    _edit(sandbox, lambda d: _sub(d, "auth0").update(sdk_modules=["stripe"]))
    assert any("sdk module stripe already claimed" in e for e in vpp.validate(sandbox))


def test_register_may_not_claim_compliance(sandbox: Path) -> None:
    _edit(sandbox, lambda d: d.update(disclaimer="Aether is GDPR-compliant."))
    assert any("claims 'GDPR-compliant'" in e for e in vpp.validate(sandbox))


def test_open_item_parsed_as_a_mapping_fails(sandbox: Path) -> None:
    _edit(sandbox, lambda d: d["open_items"].append({"Breach runbook": "designed"}))
    assert any("open item is not plain text" in e for e in vpp.validate(sandbox))



# --- change log, contact, Art. 22, Art. 35, breach (PC-12, PC-09) ---------------

def test_a_subprocessor_without_a_dated_entry_fails(sandbox: Path) -> None:
    def _f(d):
        d["subprocessors"].append({**_sub(d, "sendgrid"), "id": "mailgun", "sdk_modules": []})
    _edit(sandbox, _f)
    errors = vpp.validate(sandbox)
    assert any("mailgun has no dated 'added' entry" in e for e in errors)
    # The generated page is stale too, so it cannot silently miss the newcomer.
    assert any("subprocessors.md is stale" in e for e in errors)


def test_removing_a_subprocessor_needs_a_removed_entry(sandbox: Path) -> None:
    def _f(d):
        d["subprocessors"] = [s for s in d["subprocessors"] if s["id"] != "sendgrid"]
    _edit(sandbox, _f)
    assert any("sendgrid was removed from the list without a 'removed' entry" in e
               for e in vpp.validate(sandbox))


def test_security_contact_must_match_security_txt(sandbox: Path) -> None:
    _edit(sandbox, lambda d: d["security_contact"].update(email="someone@example.org"))
    errors = vpp.validate(sandbox)
    assert any("SECURITY.md does not name" in e for e in errors)
    assert any("Contact must be mailto:someone@example.org" in e for e in errors)


def test_privacy_contact_is_required(sandbox: Path) -> None:
    _edit(sandbox, lambda d: d.pop("privacy_contact"))
    assert any("privacy_contact.email is required" in e for e in vpp.validate(sandbox))


def test_a_page_naming_an_unknown_privacy_mailbox_fails(sandbox: Path) -> None:
    page = sandbox / "apps/aether-web/src/pages/legal/retention.tsx"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text('<a href="mailto:privacy@example.org">privacy@example.org</a>')
    assert any("retention.tsx: names privacy@example.org" in e for e in vpp.validate(sandbox))
    page.write_text('<a href="mailto:team@olympuslabsml.com">write to us</a>')
    assert not any("retention.tsx" in e for e in vpp.validate(sandbox))


def test_expired_security_txt_fails(sandbox: Path) -> None:
    for rel in vpp.SECURITY_TXT:
        path = sandbox / rel
        path.write_text(path.read_text().replace("Expires: 2027-12-23T00:00:00Z", "Expires: 2020-01-01T00:00:00Z"))
    assert any("Expires has passed" in e for e in vpp.validate(sandbox))


def test_decision_purpose_without_an_art22_entry_fails(sandbox: Path) -> None:
    _edit(sandbox, lambda d: d.update(automated_decisions=[a for a in d["automated_decisions"]
                                                           if a["purpose"] != "fraud_prevention"]))
    assert any("purpose fraud_prevention: its data can feed an automated decision" in e
               for e in vpp.validate(sandbox))


def test_explicit_opt_in_purpose_without_an_assessment_fails(sandbox: Path) -> None:
    _edit(sandbox, lambda d: d.update(impact_assessments=[a for a in d["impact_assessments"]
                                                          if a["purpose"] != "location"]))
    assert any("purpose location: explicit opt-in purpose without an impact assessment" in e
               for e in vpp.validate(sandbox))


def test_a_reviewed_assessment_needs_a_reviewer(sandbox: Path) -> None:
    _edit(sandbox, lambda d: d["impact_assessments"][0].update(status="reviewed"))
    assert any("needs reviewed_by and reviewed_at" in e for e in vpp.validate(sandbox))


def test_breach_deadline_is_72_hours(sandbox: Path) -> None:
    _edit(sandbox, lambda d: d["breach_notification"].update(controller_deadline_hours=96))
    assert any("must be 72" in e for e in vpp.validate(sandbox))
