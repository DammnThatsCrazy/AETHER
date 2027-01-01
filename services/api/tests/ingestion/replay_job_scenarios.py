"""Scenarios for hosted ingestion replay.

They run in memory (``test_replay_jobs``) and against real PostgreSQL
(``tests/prod_equivalent/test_real_stack_ingestion_replay.py``). Each proves one
promise of ``ingestion.ingestion.replay_jobs`` with real job leases, the real
outbox and the real relay.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from governance.consent.erasure_fence import record_erasure_markers
from ingestion.ingestion import replay_jobs
from ingestion.ingestion.bronze_bulk import BronzeSDKEvent, OutboxEvent, ingest_many
from ingestion.ingestion.outbox_relay import EventOutboxRelay
from ingestion.ingestion.replay import REPLAY_SOURCE_SERVICE
from repositories.jobs_repo import get_jobs_repository
from workers.jobs.worker import JobWorker

RECEIVED = datetime(2026, 12, 1, tzinfo=timezone.utc)


class Bus:
    def __init__(self) -> None:
        self.events: list[Any] = []

    async def publish(self, event: Any) -> None:
        self.events.append(event)


def new_tenant() -> str:
    return f"tenant-replay-{uuid.uuid4().hex[:12]}"


def payload(tenant: str, number: int, user: str = "u1") -> dict[str, Any]:
    at = (RECEIVED + timedelta(seconds=number)).isoformat()
    return {
        "event_id": f"{tenant}-e{number}", "event_type": "track", "event_family": "core",
        "tenant_id": tenant, "user_id": user, "anonymous_id": f"anon-{user}", "session_id": "s1",
        "timestamp": at, "received_at": at, "ingested_at": at, "properties": {"n": number}, "context": {},
    }


async def seed(tenant: str, count: int, *, user: str = "u1", start: int = 0) -> None:
    """Rows that arrived and were delivered long ago: only Bronze matters here."""
    from shared.events.events import Topic

    records, outbox = [], []
    for number in range(start, start + count):
        body = payload(tenant, number, user)
        records.append(BronzeSDKEvent(
            tenant_id=tenant, event_id=body["event_id"], schema_version="1", batch_id="b",
            event_type="track", event_family="core", event_timestamp=body["timestamp"],
            received_at=body["received_at"], session_id="s1", anonymous_id=body["anonymous_id"],
            user_id=user, entity_id=None, payload=body, source="sdk", source_tag="t",
        ))
        outbox.append(OutboxEvent(
            tenant_id=tenant, event_id=body["event_id"], topic=Topic.SDK_EVENTS_VALIDATED.value,
            partition_key=tenant, payload=body,
        ))
    await ingest_many(records, outbox)


async def deliver() -> list[Any]:
    bus = Bus()
    relay = EventOutboxRelay(producer=bus, batch_size=500)
    while (await relay.drain_once()).claimed:
        pass
    return bus.events


def _worker(**changes: Any) -> JobWorker:
    return JobWorker(
        job_types=[replay_jobs.INGESTION_REPLAY_JOB_TYPE], backoff_base_seconds=0,
        backoff_cap_seconds=0, **changes,
    )


async def _enqueue(tenant: str, run_id: str, **scope: Any) -> dict[str, Any]:
    return await replay_jobs.enqueue_replay(
        replay_jobs.replay_run(tenant, run_id, **scope), requested_by="operator-1")


async def _view(tenant: str, job: dict[str, Any]) -> dict[str, Any]:
    return replay_jobs.run_view(await get_jobs_repository().get_job(tenant, job["id"]))


async def a_run_delivers_each_event_once_with_its_original_identity(tenant: str) -> None:
    await seed(tenant, 5)
    await deliver()
    job = await _enqueue(tenant, "run-1")
    assert (await _enqueue(tenant, "run-1"))["id"] == job["id"]
    await _worker().run_once()
    view = await _view(tenant, job)
    assert view["status"] == "succeeded" and view["counts"]["queued"] == 5
    events = [e for e in await deliver() if e.tenant_id == tenant]
    assert sorted(e.payload["event_id"] for e in events) == [f"{tenant}-e{n}" for n in range(5)]
    for event in events:
        assert event.source_service == REPLAY_SOURCE_SERVICE and event.correlation_id == "run-1"
        number = event.payload["properties"]["n"]
        assert event.payload["timestamp"] == payload(tenant, number)["timestamp"]
        assert event.payload["original_received_at"] == payload(tenant, number)["received_at"]


async def a_crash_between_queueing_and_checkpoint_repeats_nothing(
    tenant: str, monkeypatch: Any,
) -> None:
    """Three pages; the worker dies after queueing page two and another takes over."""
    monkeypatch.setattr(replay_jobs, "PAGE", 2)
    await seed(tenant, 6)
    await deliver()
    job = await _enqueue(tenant, "run-crash")
    repo = get_jobs_repository()
    original, calls = type(repo).update_payload, []

    async def dies_on_second(self: Any, *args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) == 2:
            raise ConnectionError("worker lost")
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(type(repo), "update_payload", dies_on_second)
    await _worker(worker_id="first").run_once()
    assert (await _view(tenant, job))["status"] == "retrying"
    await _worker(worker_id="second").run_once()
    view = await _view(tenant, job)
    assert view["status"] == "succeeded" and view["counts"]["queued"] == 6
    delivered = [e.payload["event_id"] for e in await deliver() if e.tenant_id == tenant]
    assert sorted(delivered) == [f"{tenant}-e{n}" for n in range(6)]


async def rights_are_read_when_the_run_reaches_the_event(tenant: str) -> None:
    await seed(tenant, 2, user="here")
    await seed(tenant, 2, user="gone", start=2)
    await deliver()
    job = await _enqueue(tenant, "run-erased")
    # Erased after the run was requested and before it ran.
    await record_erasure_markers(
        tenant, user_id="gone", anonymous_id=None, submitted_at=RECEIVED + timedelta(days=1))
    await _worker().run_once()
    view = await _view(tenant, job)
    assert view["counts"]["erased"] == 2 and view["counts"]["queued"] == 2
    assert {e.payload["user_id"] for e in await deliver() if e.tenant_id == tenant} == {"here"}


async def an_unreadable_authority_is_retried_and_loses_nothing(
    tenant: str, monkeypatch: Any,
) -> None:
    from ingestion.ingestion import readmission

    await seed(tenant, 2)
    await deliver()
    job = await _enqueue(tenant, "run-outage")
    real = readmission._refusal

    async def outage(*_args: Any) -> None:
        raise readmission.ReadmissionUnavailable("down")

    monkeypatch.setattr(readmission, "_refusal", outage)
    await _worker().run_once()
    view = await _view(tenant, job)
    assert view["status"] == "retrying" and view["counts"]["scanned"] == 0
    monkeypatch.setattr(readmission, "_refusal", real)
    await _worker().run_once()
    view = await _view(tenant, job)
    assert view["status"] == "succeeded" and view["counts"]["queued"] == 2


async def the_outbox_chain_stays_intact(tenant: str) -> None:
    """Replay rows join the tenant's tamper-evident chain like first deliveries."""
    await seed(tenant, 3)
    await _enqueue(tenant, "run-chain")
    await _worker().run_once()
    from repositories.repos import _IN_MEMORY_STORES, get_pool

    pool = await get_pool()
    if pool is None:
        rows = [r for r in _IN_MEMORY_STORES["event_outbox"].values() if r["tenant_id"] == tenant]
    else:
        rows = [dict(r) for r in await pool.fetch(
            "SELECT prev_hash, integrity_hash FROM event_outbox WHERE tenant_id = $1", tenant)]
    assert len(rows) == 6
    hashes = {row["integrity_hash"] for row in rows}
    assert len(hashes) == 6 and None not in hashes
    assert sum(row["prev_hash"] not in hashes for row in rows) == 1  # one head, no fork
    assert len({row["prev_hash"] for row in rows}) == 6


async def a_refused_request_never_restarts_a_failed_run(tenant: str) -> None:
    """Another scope under a failed run's id is refused and changes nothing; the same scope continues it."""
    import pytest

    from shared.common.common import ConflictError

    await seed(tenant, 2)
    await deliver()
    job = await _enqueue(tenant, "run-failed", event_types=["track"])
    repo = get_jobs_repository()
    claimed = await repo.claim_next("w", [replay_jobs.INGESTION_REPLAY_JOB_TYPE])
    assert claimed and claimed["id"] == job["id"]
    await repo.finish(job["id"], "failed", error="broken", worker_id="w")
    failed = await _view(tenant, job)
    assert failed["status"] == "failed"
    with pytest.raises(ConflictError):
        await _enqueue(tenant, "run-failed", event_types=["track"], limit=1)
    assert await _view(tenant, job) == failed
    again = await _enqueue(tenant, "run-failed", event_types=["track"])
    assert again["id"] == job["id"] and again["status"] == "queued"
    await _worker().run_once()
    assert (await _view(tenant, job))["counts"]["queued"] == 2
