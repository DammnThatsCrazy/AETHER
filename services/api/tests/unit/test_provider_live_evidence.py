"""Sandbox and live readiness claims need committed live evidence."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from shared.certification.readiness import CredentialReadiness
from shared.integration_contracts import live_evidence
from shared.integration_contracts.live_evidence import REQUIRED_CHECKS, evidence_problem

NOW = datetime(2026, 11, 22, tzinfo=timezone.utc)
IDENTITY = "stripe.api.charges_read"


def _doc(**overrides) -> dict:
    record = {
        "identity": IDENTITY,
        "plugin_version": "1.0.0",
        "recorded_at": (NOW - timedelta(days=1)).isoformat(),
        "source_account_realm": "test",
        "checks": [{"name": n, "passed": True} for n in REQUIRED_CHECKS],
        "passed": True,
    }
    record.update(overrides)
    return {"schema_version": 1, "records": {IDENTITY: record}}


def _problem(document, state=CredentialReadiness.SANDBOX_VALIDATED, version="1.0.0"):
    return evidence_problem(IDENTITY, version, state, now=NOW, document=document)


def test_a_fresh_passing_matching_record_supports_sandbox():
    assert _problem(_doc()) is None


def test_states_below_sandbox_need_no_evidence():
    assert _problem({"records": {}}, CredentialReadiness.REPLAY_VALIDATED) is None


@pytest.mark.parametrize(
    ("document", "version", "needle"),
    [
        ({"records": {}}, "1.0.0", "no live-certification record"),
        (_doc(passed=False), "1.0.0", "did not pass"),
        (_doc(), "1.1.0", "plugin version"),
        (_doc(source_account_realm="live"), "1.0.0", "test realm"),
        (_doc(checks=[{"name": "connection_test", "passed": True}]), "1.0.0", "lacks passing checks"),
        (_doc(recorded_at=(NOW - timedelta(days=91)).isoformat()), "1.0.0", "days old"),
    ],
)
def test_unsupported_claims_are_refused(document, version, needle):
    assert needle in _problem(document, version=version)


def test_partner_live_needs_a_live_realm_record():
    assert "live realm" in _problem(_doc(), CredentialReadiness.PARTNER_LIVE)


def test_certification_fails_a_sandbox_claim_without_evidence(tmp_path, monkeypatch):
    from connectors.provider_runtime.certification import certify_provider
    from connectors.providers.stripe_payments.plugin import StripeChargesPlugin

    empty = tmp_path / "evidence.json"
    empty.write_text(json.dumps({"schema_version": 1, "records": {}}))
    monkeypatch.setattr(live_evidence, "EVIDENCE_PATH", empty)
    report = certify_provider(StripeChargesPlugin())
    failing = {c.name for c in report.checks if not c.passed}
    assert report.passed is False and failing == {"live_evidence_supports_claim"}


def test_committed_evidence_supports_every_registered_claim():
    from connectors.provider_runtime.registry import ProviderRegistry

    registry = ProviderRegistry()
    registry.load_all()
    problems = {
        plugin.identity().key: evidence_problem(
            plugin.identity().key,
            str(getattr(plugin, "version", "")),
            plugin.manifest().readiness.state,
        )
        for plugin in registry.list()
    }
    assert {k: v for k, v in problems.items() if v} == {}
    assert "stripe.api.charges_read" in problems
