"""An event still queued when a person was erased must not bring that person back in any store."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from governance.consent.erasure_fence import record_erasure_markers
from ingestion.ingestion import workers
from ingestion.silver import writer as silver_writer
from repositories import repos
from shared.events.events import Event, Topic

T, ERASED = "t-late", "2026-12-10T00:00:00Z"
EARLY, LATE = "2026-12-01T10:00:00Z", "2026-12-20T10:00:00Z"


@pytest.fixture(autouse=True)
def clean():
    repos.reset_in_memory_stores()
    silver_writer._local_tables.clear()
    yield
    repos.reset_in_memory_stores()
    silver_writer._local_tables.clear()


def queued(received, *, user="sam", principal=None, **extra):
    return Event(topic=Topic.SDK_EVENTS_VALIDATED, tenant_id=T, source_service="ingestion.batch", payload={
        "event_id": "4f1c1f0e-0000-4000-8000-000000000001", "tenant_id": T, "event_type": "agent_task_started",
        "event_family": "agent", "session_id": "s-1", "user_id": user, "anonymous_id": None,
        "properties": {"agentId": "helper", "taskId": "task-1", **({"principalId": principal} if principal else {})},
        "timestamp": received, "received_at": received, "schema_version": "1.0.0", "source": "sdk", **extra})


def stored(who="sam"):
    tables = {**repos._IN_MEMORY_STORES, **{name: dict(enumerate(rows)) for name, rows in silver_writer._local_tables.items()}}
    return sorted(name for name, rows in tables.items() if name != "dsr_erasure_markers"
                  for row in rows.values() if who in json.dumps(row, default=str))


async def deliver(event):
    for handler in (workers.sdk_bronze_writer, workers.silver_normalizer, workers.silver_fact_projector):
        await handler(event)


async def test_an_event_received_before_the_erasure_writes_nothing():
    await record_erasure_markers(T, user_id="sam", anonymous_id=None, submitted_at=ERASED)
    await deliver(queued(EARLY))
    await deliver(queued(EARLY, user="pat", principal="sam"))              # sam is only named in it
    await deliver(queued(LATE, original_received_at=EARLY))                # a replay is judged by its first arrival
    assert stored() == []


async def test_what_comes_after_the_erasure_and_other_people_are_kept():
    await record_erasure_markers(T, user_id="sam", anonymous_id=None, submitted_at=ERASED)
    await deliver(queued(EARLY, user="pat"))
    assert stored("pat") and stored() == []
    await deliver(queued(LATE))
    assert stored()


async def test_a_held_back_event_counts_as_handled(monkeypatch):
    """Left open, it would keep the workspace's data marked as incomplete for ever."""
    from shared.freshness import pipeline_ledger

    done = []

    async def mark(outbox_id):
        done.append(outbox_id)

    monkeypatch.setattr(pipeline_ledger, "mark_silver_projected", mark)
    await record_erasure_markers(T, user_id="sam", anonymous_id=None, submitted_at=ERASED)
    event = queued(EARLY)
    event.outbox_id = "ob-1"
    await workers.silver_fact_projector(event)
    assert done == ["ob-1"] and stored() == []


def every_reader_of_accepted_events():
    """As production attaches them, so that a reader added later is checked too."""
    from workers.runtime.consumer_specs import CONSUMER_SPECS

    readers = []
    consumer = SimpleNamespace(subscribe=lambda topic, handler: readers.append(handler) if topic is Topic.SDK_EVENTS_VALIDATED else None)
    for spec in CONSUMER_SPECS:
        if Topic.SDK_EVENTS_VALIDATED in spec.topics:
            spec.handler_factory(SimpleNamespace(consumer=consumer, producer=None))
    return readers


def name_of(reader):
    return getattr(reader, "func", reader).__name__


@pytest.mark.parametrize("reader", every_reader_of_accepted_events(), ids=name_of)
async def test_every_reader_holds_the_event_back(reader, monkeypatch):
    await record_erasure_markers(T, user_id="sam", anonymous_id=None, submitted_at=ERASED)
    before, seen = stored(""), []
    monkeypatch.setattr(workers.metrics, "increment", lambda name, *a, **k: seen.append((name, *(k.get("labels") or {}).values())))
    await reader(queued(EARLY))
    assert ("erased_subject_events_held_back_total", name_of(reader)) in seen
    assert stored("") == before


def test_the_wiring_was_read():
    assert len(every_reader_of_accepted_events()) >= 8
