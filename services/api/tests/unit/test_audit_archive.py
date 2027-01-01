"""The write-once copy of the security audit ledger (PC-03)."""
from __future__ import annotations

import json
from datetime import timedelta

import pytest

from repositories.repos import reset_in_memory_stores
from shared.common.common import utc_now

from governance.security import audit_archive
from governance.security import audit_ledger as audit_mod
from governance.security.audit_archive import SegmentExistsError, WriteOnceMemoryStore, WriteOnceS3Store
from governance.security.audit_ledger import AuditLedger
from governance.security.repositories import SecurityAuditEventRepository

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def reset_stores():
    reset_in_memory_stores()
    audit_mod._TENANT_TAIL.clear()
    audit_mod._TENANT_SEQ.clear()


async def _record(ledger: AuditLedger, tenant_id: str | None, action: str):
    return await ledger.record(
        actor_id="user_1", actor_type="tenant_user", event_type="access", resource_type="report",
        action=action, outcome="allowed", tenant_id=tenant_id,
    )


def _later():
    return utc_now() + timedelta(minutes=10)


async def _setup():
    repo = SecurityAuditEventRepository()
    ledger = AuditLedger(repo)
    store = WriteOnceMemoryStore()
    return repo, ledger, store


async def test_archive_copies_each_tenant_into_its_own_segment():
    repo, ledger, store = await _setup()
    await _record(ledger, "t1", "read")
    await _record(ledger, "t1", "export")
    await _record(ledger, "t2", "read")
    await _record(ledger, None, "login")

    report = await audit_archive.archive(store=store, repo=repo, now=_later())

    assert report == {"segments": 3, "events": 4}
    keys = store.list("audit-archive/")
    assert {key.split("/")[1] for key in keys} == {"t1", "t2", "_global"}
    t1 = json.loads(store.get(next(k for k in keys if "/t1/" in k)))
    assert [e["action"] for e in t1["events"]] == ["read", "export"]
    assert t1["previous_segment_sha256"] is None


async def test_a_second_pass_copies_only_new_events_and_links_segments():
    repo, ledger, store = await _setup()
    await _record(ledger, "t1", "read")
    first_now = _later()
    await audit_archive.archive(store=store, repo=repo, now=first_now)

    assert await audit_archive.archive(store=store, repo=repo, now=first_now + timedelta(minutes=1)) == {
        "segments": 0, "events": 0}

    # An event written after the first window closed lands in the next segment.
    event = await _record(ledger, "t1", "export")
    # insert() stamps created_at itself, so move the stored row's time directly.
    repo._store[event.audit_event_id]["created_at"] = (first_now + timedelta(minutes=2)).isoformat()
    await audit_archive.archive(store=store, repo=repo, now=first_now + timedelta(minutes=20))

    keys = sorted(store.list("audit-archive/t1/"))
    assert len(keys) == 2
    second = json.loads(store.get(keys[1]))
    assert [e["action"] for e in second["events"]] == ["export"]
    assert second["previous_segment_sha256"] == audit_archive._sha256(store.get(keys[0]))
    assert (await audit_archive.verify("t1", store=store, repo=repo))[0]["intact"] is True


async def test_events_still_settling_wait_for_the_next_pass():
    repo, ledger, store = await _setup()
    await _record(ledger, "t1", "read")
    assert await audit_archive.archive(store=store, repo=repo, now=utc_now()) == {"segments": 0, "events": 0}


async def test_the_archive_never_replaces_or_deletes_a_segment():
    store = WriteOnceMemoryStore()
    store.put("audit-archive/t1/a.json", b"one")
    with pytest.raises(SegmentExistsError):
        store.put("audit-archive/t1/a.json", b"two")
    with pytest.raises(PermissionError):
        store.delete("audit-archive/t1/a.json")
    assert store.get("audit-archive/t1/a.json") == b"one"


async def test_verify_finds_a_deleted_row_and_an_edited_row():
    repo, ledger, store = await _setup()
    kept = await _record(ledger, "t1", "read")
    edited = await _record(ledger, "t1", "export")
    deleted = await _record(ledger, "t1", "delete")
    await audit_archive.archive(store=store, repo=repo, now=_later())

    row = await repo.find_by_id(edited.audit_event_id)
    row["outcome"] = "blocked"
    await repo.insert(edited.audit_event_id, row)
    await repo.delete(deleted.audit_event_id)

    [result] = await audit_archive.verify("t1", store=store, repo=repo)
    assert result["intact"] is False
    assert result["missing"] == [deleted.audit_event_id]
    assert result["altered"] == [edited.audit_event_id]
    assert kept.audit_event_id not in result["missing"] + result["altered"]


async def test_verify_finds_a_row_backdated_into_a_sealed_window():
    """QA: a forged historical event written after its window was archived."""
    repo, ledger, store = await _setup()
    first = await _record(ledger, "t1", "read")
    await audit_archive.archive(store=store, repo=repo, now=_later())

    forged = await _record(ledger, "t1", "export")
    # Dated like the archived event, inside the window already sealed.
    repo._store[forged.audit_event_id]["created_at"] = repo._store[first.audit_event_id]["created_at"]

    [result] = await audit_archive.verify("t1", store=store, repo=repo)
    assert result["intact"] is False
    assert result["inserted"] == [forged.audit_event_id]
    assert result["missing"] == [] and result["altered"] == []


async def test_verify_finds_a_rewritten_hash_even_when_the_fields_match():
    repo, ledger, store = await _setup()
    event = await _record(ledger, "t1", "read")
    await audit_archive.archive(store=store, repo=repo, now=_later())
    row = await repo.find_by_id(event.audit_event_id)
    row["integrity_hash"] = "0" * 64
    await repo.insert(event.audit_event_id, row)

    [result] = await audit_archive.verify("t1", store=store, repo=repo)
    assert result["altered"] == [event.audit_event_id]


async def test_verify_finds_a_segment_that_does_not_link_to_the_one_before():
    repo, ledger, store = await _setup()
    await _record(ledger, "t1", "read")
    now = _later()
    await audit_archive.archive(store=store, repo=repo, now=now)
    start = now - audit_archive._SETTLE
    forged = {"version": 1, "tenant_id": "t1", "previous_segment_sha256": "f" * 64, "events": []}
    store.put(audit_archive._segment_key("t1", start, start + timedelta(hours=1)),
              json.dumps(forged).encode())

    [result] = await audit_archive.verify("t1", store=store, repo=repo)
    assert len(result["broken_links"]) == 1
    assert result["intact"] is False


async def test_run_pass_raises_an_operator_alert_on_a_mismatch(monkeypatch):
    repo, ledger, store = await _setup()
    event = await _record(ledger, "t1", "read")
    await audit_archive.archive(store=store, repo=repo, now=_later())
    await repo.delete(event.audit_event_id)

    alerts = []

    async def fake_alert(result):
        alerts.append(result)

    monkeypatch.setattr(audit_archive, "archive_store", lambda: store)
    monkeypatch.setattr(audit_archive, "_alert", fake_alert)
    report = await audit_archive.run_pass(verify_now=True)
    assert report["verify_failures"] == 1
    assert alerts[0]["missing"] == [event.audit_event_id]


async def test_s3_writes_are_conditional_and_carry_a_checksum():
    calls = []

    class Client:
        def put_object(self, **kwargs):
            calls.append(kwargs)

    WriteOnceS3Store("archive-bucket", client=Client()).put("audit-archive/t1/a.json", b"x")
    assert calls[0]["IfNoneMatch"] == "*"
    assert calls[0]["ChecksumAlgorithm"] == "SHA256"


async def test_s3_refuses_to_replace_an_existing_segment():
    class Conflict(Exception):
        response = {"Error": {"Code": "PreconditionFailed"}}

    class Client:
        def put_object(self, **kwargs):
            raise Conflict()

    with pytest.raises(SegmentExistsError):
        WriteOnceS3Store("archive-bucket", client=Client()).put("audit-archive/t1/a.json", b"x")


async def test_the_worker_is_registered_and_follows_the_bucket(monkeypatch):
    from types import SimpleNamespace

    from workers.runtime.roles import ROLE_TO_SPEC_NAMES
    from workers.runtime.specs import build_worker_specs

    specs = {spec.name: spec for spec in build_worker_specs(registry=SimpleNamespace(), settings=SimpleNamespace(
        semantic=SimpleNamespace(), kyber_workforce=SimpleNamespace(), storage_plane=SimpleNamespace(),
        delivery=SimpleNamespace(), ingestion_v2=SimpleNamespace()))}
    assert "audit_archive" in specs
    assert "audit_archive" in ROLE_TO_SPEC_NAMES["maintenance"]

    monkeypatch.setenv("AUDIT_ARCHIVE_ENABLED", "0")
    assert audit_archive.is_enabled() is False
    monkeypatch.setenv("AUDIT_ARCHIVE_ENABLED", "1")
    assert audit_archive.is_enabled() is True


async def test_verify_finds_an_event_moved_within_its_window():
    """Codex review: created_at is outside the hashed fields, yet the archive fixes it."""
    repo, ledger, store = await _setup()
    event = await _record(ledger, "t1", "read")
    await _record(ledger, "t1", "export")
    await audit_archive.archive(store=store, repo=repo, now=_later())

    moved = utc_now() + timedelta(minutes=1)  # still inside the sealed window
    repo._store[event.audit_event_id]["created_at"] = moved.isoformat()

    [result] = await audit_archive.verify("t1", store=store, repo=repo)
    assert result["intact"] is False
    assert result["altered"] == [event.audit_event_id]


async def test_two_writers_extending_one_chain_write_one_segment():
    """Codex review: concurrent passes must not fork the chain."""
    repo, ledger, store = await _setup()
    await _record(ledger, "t1", "read")
    first = await audit_archive.archive(store=store, repo=repo, now=_later())
    second = await audit_archive.archive(store=store, repo=repo, now=_later() + timedelta(seconds=5))
    assert first["segments"] == 1 and second["segments"] == 0
    # A writer that read the same (empty) chain and lost the claim writes nothing.
    claim = store.get(audit_archive._claim_key("t1", None))
    assert json.loads(claim)["segment_key"] == store.list("audit-archive/t1/")[0]
    [result] = await audit_archive.verify("t1", store=store, repo=repo)
    assert result["intact"] is True and result["segments"] == 1


async def test_a_claim_left_by_a_crashed_writer_is_finished_by_the_next_pass():
    repo, ledger, store = await _setup()
    await _record(ledger, "t1", "read")
    segment = json.dumps({"version": 1, "tenant_id": "t1", "from": "x", "to": "y",
                          "previous_segment_sha256": None, "events": []}, sort_keys=True)
    key = "audit-archive/t1/19700101T000000000000Z_20000101T000000000000Z.json"
    store.put(audit_archive._claim_key("t1", None),
              json.dumps({"segment_key": key, "segment": segment}).encode())

    report = await audit_archive.archive(store=store, repo=repo, now=_later())
    assert report["segments"] == 1
    assert store.list("audit-archive/t1/") == [key]
    assert store.get(key).decode() == segment


async def _two_segments_then_drop_the_first():
    repo, ledger, store = await _setup()
    await _record(ledger, "t1", "read")
    await audit_archive.archive(store=store, repo=repo, now=_later())
    second = await _record(ledger, "t1", "export")
    repo._store[second.audit_event_id]["created_at"] = (_later() + timedelta(minutes=1)).isoformat()
    await audit_archive.archive(store=store, repo=repo, now=_later() + timedelta(minutes=10))
    first_key, second_key = store.list("audit-archive/t1/")
    del store._objects[first_key]  # as S3 lifecycle expiry would
    return repo, store, second_key


async def test_a_segment_expired_by_retention_is_not_a_broken_link():
    """Codex review: routine retention expiry must not raise a mismatch."""
    repo, store, second_key = await _two_segments_then_drop_the_first()
    start, _ = audit_archive._segment_window(second_key)
    years_later = start + timedelta(days=2556)

    [result] = await audit_archive.verify("t1", store=store, repo=repo, now=years_later)
    assert result["broken_links"] == []
    assert result["expired_before"] == start.isoformat()
    # The first event's row is still in the ledger: that alone is not a fault.
    assert result["intact"] is True


async def test_a_recent_segment_that_is_gone_is_still_a_broken_link():
    repo, store, second_key = await _two_segments_then_drop_the_first()
    [result] = await audit_archive.verify("t1", store=store, repo=repo)
    assert result["broken_links"] == [second_key]
    assert result["intact"] is False
