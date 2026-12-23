"""PC-05: exports and long-running export jobs are re-checked after a revocation.

A fence raise or an erasure request advances the tenant's revocation epoch.
An export built under an older epoch is refused at download, and a job whose
epoch moves while it runs fails instead of writing an artifact.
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
from repositories import artifacts as artifacts_mod  # noqa: E402
import governance.security.audit_ledger as audit_mod  # noqa: E402
from governance.policy import fences  # noqa: E402
from governance.policy import revocation_epoch as rev  # noqa: E402
from governance.policy.fences import FenceResolver  # noqa: E402
from ingestion.export import routes as export_routes  # noqa: E402
from ingestion.export import service as export_service  # noqa: E402
from shared.common.common import ConflictError, ServiceUnavailableError  # noqa: E402
from workers.jobs.handlers import JobContext  # noqa: E402

TENANT = "tenant-rev"


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    reset_in_memory_stores()
    audit_mod._TENANT_TAIL.clear()
    audit_mod._TENANT_SEQ.clear()
    fences.fence_resolver.clear_cache()
    monkeypatch.setattr(artifacts_mod, "_repo", artifacts_mod.ArtifactRepository())
    yield
    reset_in_memory_stores()


def _ctx():
    async def heartbeat():
        return True

    async def emit_event(event_type, payload):
        return None

    return JobContext(job_id="job-rev", tenant_id=TENANT, correlation_id="c", worker_id="w",
                      heartbeat=heartbeat, emit_event=emit_event)


def _request():
    tenant = SimpleNamespace(
        tenant_id=TENANT, user_id="u1",
        require_permission=lambda p: None, has_permission=lambda p: True,
    )
    return SimpleNamespace(state=SimpleNamespace(tenant=tenant, request_id="r"), client=None, headers={})


async def _build_export() -> str:
    outcome = await export_service.generate_export_artifact(
        {"export_type": "audit_log", "params": {"format": "json"}}, _ctx())
    assert outcome.status == "succeeded", outcome.error
    return outcome.result["artifact_id"]


# --- the epoch ----------------------------------------------------------------

async def test_epoch_starts_at_zero_and_only_moves_forward():
    epochs = rev.RevocationEpochs()
    assert await epochs.current(TENANT) == 0
    first = await epochs.advance(TENANT, reason="fence_raised")
    second = await epochs.advance(TENANT, reason="erasure_requested")
    assert 0 < first < second == await epochs.current(TENANT)


async def test_unknown_reason_is_refused():
    with pytest.raises(ValueError, match="unknown revocation reason"):
        await rev.RevocationEpochs().advance(TENANT, reason="because_i_said_so")


async def test_epochs_are_per_tenant():
    epochs = rev.RevocationEpochs()
    await epochs.advance("other-tenant", reason="fence_raised")
    assert await epochs.current(TENANT) == 0


async def test_a_fence_raise_advances_the_epoch():
    await FenceResolver().set_override(
        tenant_id=TENANT, data_category="credit", fence="vault", actor_id="u1")
    assert await rev.revocation_epochs.current(TENANT) > 0


async def test_an_unreadable_epoch_refuses_the_fence_raise(monkeypatch):
    async def broken(*a, **k):
        raise RuntimeError("store down")
    monkeypatch.setattr(rev.revocation_epochs._repo, "list_for_tenant", broken)
    with pytest.raises(rev.RevocationEpochError):
        await FenceResolver().set_override(
            tenant_id=TENANT, data_category="credit", fence="vault", actor_id="u1")
    monkeypatch.undo()
    assert await FenceResolver().list_overrides(TENANT) == []


def test_an_erasure_request_advances_the_epoch():
    """submit_dsr advances the epoch for erasure, beside its erasure markers."""
    src = (BACKEND_ROOT / "governance/consent/routes.py").read_text()
    body = src[src.index("async def submit_dsr"):]
    body = body[: body.index("\n@router")] if "\n@router" in body else body
    markers = body.index("await record_erasure_markers(")
    advance = body.index('reason="erasure_requested"')
    persist = body.index('await _repo.insert(f"dsr_{dsr_id}"')
    assert markers < advance < persist


# --- exports --------------------------------------------------------------------

async def test_a_fresh_export_downloads():
    artifact_id = await _build_export()
    resp = await export_routes.download_artifact(artifact_id, _request())
    assert resp.status_code == 200


async def test_an_export_built_before_a_fence_raise_is_refused():
    artifact_id = await _build_export()
    await FenceResolver().set_override(
        tenant_id=TENANT, data_category="credit", fence="vault", actor_id="u1")
    with pytest.raises(ConflictError, match="Generate it again"):
        await export_routes.download_artifact(artifact_id, _request())
    # A regenerated export, built under the new epoch, downloads again.
    fresh = await _build_export()
    assert (await export_routes.download_artifact(fresh, _request())).status_code == 200


async def test_an_export_built_before_an_erasure_request_is_refused():
    artifact_id = await _build_export()
    await rev.revocation_epochs.advance(TENANT, reason="erasure_requested")
    with pytest.raises(ConflictError):
        await export_routes.download_artifact(artifact_id, _request())


async def test_another_tenants_revocation_does_not_touch_this_export():
    artifact_id = await _build_export()
    await rev.revocation_epochs.advance("other-tenant", reason="erasure_requested")
    assert (await export_routes.download_artifact(artifact_id, _request())).status_code == 200


async def test_download_fails_closed_when_the_epoch_is_unreadable(monkeypatch):
    artifact_id = await _build_export()

    async def broken(*a, **k):
        raise RuntimeError("store down")
    monkeypatch.setattr(rev.revocation_epochs._repo, "list_for_tenant", broken)
    with pytest.raises(ServiceUnavailableError):
        await export_routes.download_artifact(artifact_id, _request())


async def test_a_job_whose_epoch_moves_mid_run_writes_nothing(monkeypatch):
    original = export_service.EXPORTERS["audit_log"]

    async def exporter_with_revocation(tenant_id, params):
        payload = await original(tenant_id, params)
        await rev.revocation_epochs.advance(tenant_id, reason="fence_raised")
        return payload

    monkeypatch.setitem(export_service.EXPORTERS, "audit_log", exporter_with_revocation)
    outcome = await export_service.generate_export_artifact(
        {"export_type": "audit_log", "params": {"format": "json"}}, _ctx())
    assert outcome.status == "failed"
    assert outcome.error.startswith("revoked_during_generation")
    assert await artifacts_mod.get_artifact_repository().list_for_tenant(TENANT) == []


# --- consent withdrawal and tenant deletion -----------------------------------

class _Producer:
    async def publish(self, event):
        return None


async def _record_consent(granted: bool):
    from governance.consent import routes as consent_routes

    body = consent_routes.ConsentRecord(user_id="subject-1", purposes=["analytics"], granted=granted,
                                        idempotency_key=f"k-{granted}")
    return await consent_routes.record_consent(body, _request(), producer=_Producer())


async def test_a_consent_grant_leaves_the_epoch_alone():
    await _record_consent(True)
    assert await rev.revocation_epochs.current(TENANT) == 0


async def test_a_consent_withdrawal_advances_the_epoch_and_refuses_older_exports():
    artifact_id = await _build_export()
    await _record_consent(False)
    row = await rev.revocation_epochs._row(TENANT)
    assert row["last_reason"] == "consent_withdrawn"
    with pytest.raises(ConflictError):
        await export_routes.download_artifact(artifact_id, _request())


def test_tenant_deletion_advances_the_epoch_after_closing_sources():
    src = (BACKEND_ROOT / "tenancy/auth/routes.py").read_text()
    sources = src.index("await close_tenant_sources(tenant_id")
    advance = src.index('reason="tenant_offboarded"')
    erase = src.index("await _erase_tenant_scoped_rehearsal_data(tenant_id)")
    assert sources < advance < erase


# --- PC-07: every export says what it is for ---------------------------------

def _known_purposes() -> set[str]:
    import json

    import yaml

    registry = json.loads((ROOT / "packages/shared/contracts/consent-registry.json").read_text())
    register = yaml.safe_load((ROOT / "config/privacy_processing.yaml").read_text())
    return ({p["key"] for p in registry["purposes"]}
            | {a["id"] for a in register["controller_activities"]}
            | {"tenant-instruction"})


def test_every_exporter_declares_a_known_purpose():
    from ingestion.data_exchange.exporters import register_data_exchange_exporters
    import actions.agent_access_intelligence.alerts  # noqa: F401 - registers its exporter

    register_data_exchange_exporters()
    assert set(export_service.EXPORTERS) == set(export_service.EXPORT_PURPOSES)
    assert set(export_service.EXPORT_PURPOSES.values()) <= _known_purposes()


def test_an_exporter_without_a_purpose_is_refused():
    with pytest.raises(ValueError, match="must declare a purpose"):
        export_service.register_exporter("no_purpose", purpose="")


async def test_the_manifest_carries_purpose_and_data_use():
    from repositories.artifacts import get_artifact_repository

    artifact_id = await _build_export()
    artifact = await get_artifact_repository().get_meta(TENANT, artifact_id)
    manifest = artifact["manifest"]
    assert manifest["purpose"] == "security-logging"
    assert manifest["data_use"]["use"] == "export"
    assert manifest["data_use"]["rights_rollout"] in {"off", "shadow", "enforce"}
