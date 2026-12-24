"""PC-06: every erasure has a copy outside the primary database, and a restore
can replay it (docs/operations/BACKUP-RESTORE.md)."""
from __future__ import annotations

import json
import os
import sys
from unittest.mock import MagicMock

os.environ.setdefault("AETHER_ENV", "local")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import pytest  # noqa: E402

from governance.consent import erasure_journal  # noqa: E402
from governance.consent.erasure_fence import ErasureMarkerRepository, erasure_marker_id, tenant_fence_id  # noqa: E402
from governance.consent.routes import DataSubjectRequest, submit_dsr  # noqa: E402
from governance.policy.revocation_epoch import revocation_epochs  # noqa: E402
from repositories.repos import ConsentRepository, reset_in_memory_stores  # noqa: E402
from shared.storage.object_store import InMemoryObjectStore  # noqa: E402

TENANT = "tenant-journal"


@pytest.fixture()
def store(monkeypatch):
    reset_in_memory_stores()
    backend = InMemoryObjectStore()
    monkeypatch.setattr(erasure_journal, "_store", lambda store=None: store or backend)
    yield backend
    reset_in_memory_stores()


class _Producer:
    async def publish(self, event) -> None:
        return None


def _request() -> MagicMock:
    req = MagicMock()
    req.state.tenant.tenant_id = TENANT
    req.state.tenant.user_id = "op-1"
    req.state.tenant.require_permission = MagicMock()
    return req


async def _erase(user_id: str = "subject-1") -> dict:
    body = DataSubjectRequest(user_id=user_id, anonymous_id="anon-1", request_type="erasure")
    return (await submit_dsr(body, _request(), producer=_Producer()))["data"]


async def test_an_erasure_request_writes_its_journal_entry(store):
    dsr = await _erase()
    keys = store.list(f"{erasure_journal.PREFIX}/subjects/{TENANT}/")
    assert len(keys) == 1
    entry = json.loads(store.get(keys[0]))
    assert entry == {"kind": "subject", "tenant_id": TENANT, "dsr_id": dsr["dsr_id"],
                     "user_id": "subject-1", "anonymous_id": "anon-1",
                     "submitted_at": dsr["submitted_at"]}


async def test_a_failed_journal_write_stops_the_request_before_it_is_stored(store, monkeypatch):
    def broken(key, data):
        raise OSError("bucket unreachable")

    monkeypatch.setattr(store, "put", broken)
    with pytest.raises(OSError):
        await _erase()
    assert await ConsentRepository().find_many(filters={"tenant_id": TENANT}) == []


async def test_access_requests_are_not_journaled(store):
    body = DataSubjectRequest(user_id="subject-1", request_type="access")
    await submit_dsr(body, _request(), producer=_Producer())
    assert store.list(f"{erasure_journal.PREFIX}/") == []


async def test_replay_after_a_restore_recreates_lost_requests_markers_and_epoch(store):
    dsr = await _erase()
    # Simulate restoring the database to before the request.
    reset_in_memory_stores()
    assert await ConsentRepository().find_by_id(f"dsr_{dsr['dsr_id']}") is None

    report = await erasure_journal.replay("2000-01-01T00:00:00Z")

    assert report["subjects"] == 1 and report["requests_recreated"] == 1
    restored = await ConsentRepository().find_by_id(f"dsr_{dsr['dsr_id']}")
    assert restored["status"] == "queued" and restored["erasure_job_id"]
    marker = await ErasureMarkerRepository().lookup([erasure_marker_id(TENANT, "user_id", "subject-1")])
    assert marker, "the erasure marker is back"
    assert await revocation_epochs.current(TENANT) > 0

    # Replaying again changes nothing it should not.
    again = await erasure_journal.replay("2000-01-01T00:00:00Z")
    assert again["requests_recreated"] == 0


async def test_a_replay_that_stopped_before_the_enqueue_is_resumed(store, monkeypatch):
    """Codex review: a recreated request without its job is finished on the next replay."""
    from workers.jobs import service as jobs_service

    dsr = await _erase()
    reset_in_memory_stores()
    real = jobs_service.get_jobs_service()

    class _Down:
        async def enqueue(self, *a, **k):
            raise RuntimeError("queue down")

    monkeypatch.setattr(jobs_service, "get_jobs_service", lambda: _Down())
    with pytest.raises(RuntimeError):
        await erasure_journal.replay("2000-01-01T00:00:00Z")
    stuck = await ConsentRepository().find_by_id(f"dsr_{dsr['dsr_id']}")
    assert stuck["status"] == "pending" and not stuck.get("erasure_job_id")

    monkeypatch.setattr(jobs_service, "get_jobs_service", lambda: real)
    report = await erasure_journal.replay("2000-01-01T00:00:00Z")
    assert (report["requests_recreated"], report.get("requests_resumed")) == (0, 1)
    resumed = await ConsentRepository().find_by_id(f"dsr_{dsr['dsr_id']}")
    assert resumed["status"] == "queued" and resumed["erasure_job_id"]


async def test_replay_skips_erasures_before_the_restore_point(store):
    await _erase()
    report = await erasure_journal.replay("2999-01-01T00:00:00Z")
    assert report == {"subjects": 0, "requests_recreated": 0, "tenants_to_delete": []}


async def test_a_tenant_deletion_is_journaled_and_replayed(store):
    erasure_journal.journal_tenant_deletion(TENANT, deleted_at="2026-12-01T00:00:00+00:00")
    reset_in_memory_stores()
    report = await erasure_journal.replay("2026-11-30T00:00:00Z")
    assert report["tenants_to_delete"] == [TENANT]
    assert await ErasureMarkerRepository().find_by_id(tenant_fence_id(TENANT)) is not None
    assert await revocation_epochs.current(TENANT) > 0


async def test_without_an_object_store_the_erasure_proceeds_and_the_gap_is_reported(monkeypatch):
    reset_in_memory_stores()
    monkeypatch.setattr(erasure_journal, "_store", lambda store=None: None)
    dsr = await _erase()
    assert dsr["status"] == "queued"
    assert erasure_journal.configured() is False
    with pytest.raises(RuntimeError, match="no object store is configured"):
        await erasure_journal.replay("2000-01-01T00:00:00Z")
