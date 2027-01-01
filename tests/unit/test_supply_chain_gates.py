"""PC-11: actions stay pinned and critical npm advisories fail unless accepted."""
from __future__ import annotations

import importlib.util
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


pins = _load("check_action_pins", "scripts/security/check_action_pins.py")
audit = _load("check_npm_audit", "scripts/security/check_npm_audit.py")


def test_repository_actions_are_pinned():
    assert pins.violations(ROOT) == []


@pytest.mark.parametrize("ref,ok", [
    ("actions/checkout@11d5960a326750d5838078e36cf38b85af677262 # v4", True),
    ("./.github/actions/setup", True),
    ("actions/checkout@v4", False),
    ("actions/checkout@main", False),
    ("docker://alpine:3.20", False),
])
def test_pin_rule(tmp_path, ref, ok):
    wf = tmp_path / ".github" / "workflows" / "w.yml"
    wf.parent.mkdir(parents=True)
    wf.write_text(f"jobs:\n  a:\n    steps:\n      - uses: {ref}\n")
    assert (pins.violations(tmp_path) == []) is ok


def _vuln(name, severity, ghsa):
    return {name: {"severity": severity, "via": [{"url": f"https://github.com/advisories/{ghsa}"}]}}


def test_an_uncovered_critical_fails():
    errors, _ = audit.evaluate({"vulnerabilities": _vuln("left-pad", "critical", "GHSA-x")}, [], date(2026, 12, 23))
    assert errors and "left-pad" in errors[0]


def test_an_accepted_critical_passes_until_it_expires():
    report = {"vulnerabilities": _vuln("cross-spawn", "critical", "GHSA-a")}
    exc = [{"package": "cross-spawn", "advisories": ["GHSA-a"], "expires": "2027-01-31"}]
    assert audit.evaluate(report, exc, date(2026, 12, 23))[0] == []
    errors, _ = audit.evaluate(report, exc, date(2027, 2, 1))
    assert any("expired" in e for e in errors) and any("not covered" in e for e in errors)


def test_a_new_advisory_on_an_accepted_package_still_fails():
    report = {"vulnerabilities": _vuln("cross-spawn", "critical", "GHSA-new")}
    exc = [{"package": "cross-spawn", "advisories": ["GHSA-a"], "expires": "2027-01-31"}]
    assert audit.evaluate(report, exc, date(2026, 12, 23))[0]


def test_a_new_high_advisory_fails():
    errors, notes = audit.evaluate({"vulnerabilities": _vuln("x", "high", "GHSA-h")}, [], date(2026, 12, 23))
    assert errors and "high: x ['GHSA-h']" in errors[0] and notes == ["high: x"]


def test_a_recorded_high_advisory_passes_until_its_review_date():
    report = {"vulnerabilities": _vuln("tar", "high", "GHSA-t")}
    known = [{"package": "tar", "advisories": ["GHSA-t"], "review_by": "2027-04-01"}]
    assert audit.evaluate(report, [], date(2027, 1, 1), known)[0] == []
    errors, _ = audit.evaluate(report, [], date(2027, 4, 2), known)
    assert any("due for triage" in e for e in errors) and any("not covered" in e for e in errors)


def test_a_new_high_advisory_on_a_recorded_package_fails():
    report = {"vulnerabilities": _vuln("tar", "high", "GHSA-new")}
    known = [{"package": "tar", "advisories": ["GHSA-t"], "review_by": "2027-04-01"}]
    errors, notes = audit.evaluate(report, [], date(2027, 1, 1), known)
    assert errors and "GHSA-new" in errors[0]
    assert "no longer reported, remove from known_high: tar ['GHSA-t']" in notes


def test_an_accepted_exception_also_covers_a_high_advisory():
    report = {"vulnerabilities": _vuln("tar", "high", "GHSA-t")}
    exc = [{"package": "tar", "advisories": ["GHSA-t"], "expires": "2027-06-01"}]
    assert audit.evaluate(report, exc, date(2027, 1, 1), [])[0] == []


def test_the_committed_known_high_list_is_well_formed():
    import yaml

    config = yaml.safe_load((ROOT / "config/dependency_audit_exceptions.yaml").read_text())
    for entry in config.get("known_high") or []:
        assert entry["package"] and entry["advisories"] and entry["owner"]
        date.fromisoformat(str(entry["review_by"]))


def test_a_failed_audit_response_is_not_a_clean_report():
    """Codex review: npm prints its own errors as JSON; that must not pass."""
    today = date(2026, 12, 23)
    failed = {"error": {"code": "ENOAUDIT", "summary": "audit endpoint returned an error"}}
    errors, _ = audit.evaluate(failed, [], today)
    assert errors and "no report" in errors[0] and "ENOAUDIT" not in errors[0]
    assert audit.evaluate({"auditReportVersion": 2}, [], today)[0]
    assert audit.evaluate({"vulnerabilities": {}}, [], today)[0] == []
