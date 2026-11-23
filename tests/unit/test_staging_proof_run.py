"""U7 proof runner: gates report pass/fail/skip honestly, without a live API."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _module():
    spec = importlib.util.spec_from_file_location("staging_proof_run", ROOT / "scripts/staging_proof_run.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["staging_proof_run"] = module
    spec.loader.exec_module(module)
    return module


class _Api:
    def __init__(self, responses):
        self.base = "http://proof.invalid"
        self.headers = {}
        self.responses = responses
        self.calls = []

    def request(self, method, path, body=None, **_kwargs):
        self.calls.append((method, path))
        result = self.responses[(method, path)]
        if isinstance(result, Exception):
            raise result
        return result


def test_missing_staging_credential_is_a_failure_not_a_pass(monkeypatch):
    mod = _module()
    monkeypatch.delenv("AETHER_PROOF_API_KEY", raising=False)
    monkeypatch.delenv("AETHER_PROOF_SESSION_TOKEN", raising=False)
    run = mod.ProofRun(_Api({}), "r1")
    assert run.authenticate(dev_session=False) is False
    assert run.gates[-1].status == "fail" and run.gates[-1].owner == "operator"


def test_unnamed_provider_connection_skips_provider_and_webhook():
    mod = _module()
    run = mod.ProofRun(_Api({}), "r2")
    run.provider()
    assert [(g.entry_point, g.status) for g in run.gates] == [("provider", "skip"), ("webhook", "skip")]


def test_plan_entitlement_is_a_skip_locally_and_a_failure_on_staging():
    mod = _module()
    denied = mod.ApiError(403, {"code": "SERVICE_NOT_AVAILABLE", "detail": "needs Beta"})
    responses = {
        ("GET", "/v1/activation/first-value"): {"data": {"ready": True}},
        ("POST", "/v1/profile/resolve"): denied,
    }
    local = mod.ProofRun(_Api(responses), "r3", local=True)
    local.read_back()
    remote = mod.ProofRun(_Api(responses), "r4", local=False)
    remote.read_back()
    assert local.gates[-1].status == "skip"
    assert remote.gates[-1].status == "fail" and "entitlements" in remote.gates[-1].owner


def test_cli_without_a_publishable_key_is_skipped_with_a_reason():
    mod = _module()
    run = mod.ProofRun(_Api({}), "r5")
    run.cli()
    assert run.gates[-1].status == "skip" and "publishable key" in run.gates[-1].detail


def test_a_silent_mcp_server_fails_the_gate_within_the_deadline(tmp_path, monkeypatch):
    import time

    mod = _module()
    (tmp_path / "aether-mcp.js").write_text("process.stdin.resume(); setInterval(() => {}, 1000);\n")
    monkeypatch.setattr(mod, "ACCESS_KIT", tmp_path)
    monkeypatch.setattr(mod, "MCP_TIMEOUT_SECONDS", 1)
    run = mod.ProofRun(_Api({}), "r6")
    started = time.monotonic()
    run.mcp()
    assert time.monotonic() - started < 15
    assert run.gates[-1].status == "fail" and run.gates[-1].entry_point == "mcp"


def test_profile_frame_counts_available_and_degraded_slots_as_data():
    mod = _module()
    responses = {
        ("GET", "/v1/activation/first-value"): {"data": {"ready": True}},
        ("POST", "/v1/profile/resolve"): {"data": {"canonical_entity_id": "ent-1"}},
        ("POST", "/v1/experience360/frames"): {"data": {"slots": [
            {"id": "identity", "state": "available"},
            {"id": "journeys", "state": "degraded"},
            {"id": "risk", "state": "empty"},
        ]}},
    }
    run = mod.ProofRun(_Api(responses), "r7")
    run.read_back()
    frame = run.gates[-1]
    assert frame.status == "pass" and frame.evidence["slots"] == ["identity", "journeys"]
