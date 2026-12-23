"""Tests for the ingestion-level replay runner + operator route (WS-B4).

Covers the Bronze scan/iteration (stable order + type / family / occurrence-
window filters on the ORIGINAL instant), dry-run (counts only, zero publishes),
a real run (publishes SDK_EVENTS_VALIDATED events whose event_id / timestamp /
envelope occurred_at stay ORIGINAL per Invariant #15 while received_at /
ingested_at are the fresh replay stamps, source_service == ingestion.replay),
gateway rejection counting (never published), re-replay idempotency across
distinct run ids (identity-critical payload equality; the sdk_bronze_writer
consumer skips replay-originated events so no second Bronze row is minted),
the replay_run_id no-op, and the operator route kill switch (dry-run always
allowed; a real run is refused while AETHER_INGESTION_REPLAY_ENABLED is off).
"""

from __future__ import annotations

import pytest

from repositories.repos import _IN_MEMORY_STORES, reset_in_memory_stores
from ingestion.ingestion.replay import (
    REPLAY_SOURCE_SERVICE,
    iter_bronze_observations,
    replay_events,
    reset_run_journal,
)

TENANT = "tenant_replay"


class FakeProducer:
    """In-memory producer capturing every published Event."""

    def __init__(self, *, mode: str = "in-memory") -> None:
        self.events = []
        self.mode = mode

    async def publish(self, event) -> None:  # noqa: ANN001
        self.events.append(event)


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):  # noqa: ANN001
    monkeypatch.setenv("AETHER_ENV", "local")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    reset_in_memory_stores()
    reset_run_journal()
    yield
    reset_in_memory_stores()
    reset_run_journal()


def _seed(
    event_id: str,
    *,
    tenant: str = TENANT,
    event_type: str = "track",
    family: str = "core",
    occurred: str = "2026-09-05T00:00:00.000Z",
    received: str = "2026-09-05T00:00:00.100Z",
) -> None:
    """Seed a durable V2-shaped Bronze row whose payload is the flat normalized
    SDK dict the replay rebuild path consumes."""
    store = _IN_MEMORY_STORES.setdefault("bronze_sdk_events", {})
    store[event_id] = {
        "id": f"bronze::{tenant}:{event_id}",
        "tenant_id": tenant,
        "event_id": event_id,
        "schema_version": "1.0.0",
        "event_type": event_type,
        "event_family": family,
        "event_timestamp": occurred,
        "received_at": received,
        "payload": {
            "event_id": event_id,
            "tenant_id": tenant,
            "event_type": event_type,
            "event_family": family,
            "timestamp": occurred,
            "received_at": received,
            "ingested_at": "2026-09-05T00:00:00.200Z",
            "anonymous_id": f"anon-{event_id}",
            "user_id": f"u-{event_id}",
            "properties": {"amount": 1, "currency": "USD"},
            "context": {},
        },
    }


def _published(event) -> dict:  # noqa: ANN001
    return event.payload


# ── Bronze scan ───────────────────────────────────────────────────────────────

async def test_iter_bronze_observations_returns_stable_scan() -> None:
    _seed("e0", occurred="2026-09-05T00:00:00.000Z", received="2026-09-05T00:00:00.100Z")
    _seed("e1", occurred="2026-09-05T00:00:01.000Z", received="2026-09-05T00:00:00.300Z")
    _seed("e2", occurred="2026-09-05T00:00:02.000Z", received="2026-09-05T00:00:00.200Z")
    rows = await iter_bronze_observations(TENANT)
    assert [r["event_id"] for r in rows] == ["e0", "e2", "e1"]  # (received_at, event_id)


async def test_iter_bronze_observations_filters() -> None:
    _seed("e0", event_type="track", family="core", occurred="2026-09-05T00:00:00.000Z")
    _seed("e1", event_type="page", family="core", occurred="2026-09-05T00:30:00.000Z")
    _seed("e2", event_type="track", family="core", occurred="2026-09-05T01:00:00.000Z")

    by_type = await iter_bronze_observations(TENANT, event_types=["page"])
    assert [r["event_id"] for r in by_type] == ["e1"]

    by_family = await iter_bronze_observations(TENANT, families=["core"])
    assert {r["event_id"] for r in by_family} == {"e0", "e1", "e2"}

    # Window applies to the ORIGINAL occurrence instant (Invariant #15).
    window = await iter_bronze_observations(
        TENANT, occurred_from="2026-09-05T00:15:00.000Z", occurred_to="2026-09-05T00:45:00.000Z"
    )
    assert [r["event_id"] for r in window] == ["e1"]

    limited = await iter_bronze_observations(TENANT, limit=2)
    assert len(limited) == 2


async def test_occurrence_window_compares_utc_instants_and_excludes_unknown_times() -> None:
    _seed("before", occurred="2026-09-05T01:30:00+02:00")
    _seed("inside", occurred="2026-09-04T20:30:00-04:00")
    _seed("legacy-naive", occurred="2026-09-05T00:45:00")
    _seed("after", occurred="2026-09-05T03:00:00+00:00")
    _seed("invalid", occurred="not-an-instant")
    _seed("missing", occurred="")

    rows = await iter_bronze_observations(
        TENANT,
        occurred_from="2026-09-05T00:00:00Z",
        occurred_to="2026-09-05T02:00:00+00:00",
    )
    assert {row["event_id"] for row in rows} == {"inside", "legacy-naive"}


@pytest.mark.parametrize(
    ("occurred_from", "occurred_to"),
    [
        ("2026-09-05", None),
        ("2026-09-05T00:00:00", None),
        (None, "not-an-instant"),
        ("2026-09-05T02:00:00Z", "2026-09-05T01:00:00Z"),
    ],
)
async def test_invalid_occurrence_window_is_rejected_before_publish(
    occurred_from: str | None, occurred_to: str | None,
) -> None:
    from shared.common.common import BadRequestError

    _seed("e0")
    producer = FakeProducer()
    with pytest.raises(BadRequestError):
        await replay_events(
            TENANT,
            occurred_from=occurred_from,
            occurred_to=occurred_to,
            producer=producer,
            replay_run_id="invalid-window",
        )
    assert producer.events == []


# ── Dry run ───────────────────────────────────────────────────────────────────

async def test_dry_run_counts_without_publishing() -> None:
    for i in range(3):
        _seed(f"e{i}", occurred=f"2026-09-05T00:00:0{i}.000Z")
    producer = FakeProducer()
    result = await replay_events(TENANT, dry_run=True, producer=producer, replay_run_id="dry1")
    assert result["dry_run"] is True
    assert result["status"] == "dry_run"
    assert result["scanned"] == 3
    assert result["replayed"] == 3
    assert result["rejected"] == 0
    assert result["skipped"] == 0
    assert producer.events == []  # nothing published


# ── Real run: original-time preservation + replay surface ─────────────────────

async def test_real_run_publishes_replayed_observations() -> None:
    _seed("e0")
    producer = FakeProducer()
    result = await replay_events(TENANT, dry_run=False, producer=producer, replay_run_id="run1")
    assert result["status"] == "completed"
    assert result["replayed"] == 1
    assert result["published"] == 1
    assert result["replayed_event_ids"] == ["e0"]

    (event,) = producer.events
    from shared.events.events import Topic

    assert event.topic == Topic.SDK_EVENTS_VALIDATED
    assert event.source_service == REPLAY_SOURCE_SERVICE
    assert event.correlation_id == "run1"
    assert event.tenant_id == TENANT
    assert event.event_id == "e0"  # original event identity rides the bus Event

    p = _published(event)
    # Invariant #15: event_id + occurrence stay ORIGINAL…
    assert p["event_id"] == "e0"
    assert p["timestamp"] == "2026-09-05T00:00:00.000Z"
    env = p["observation_envelope"]
    assert env["observation"]["observation_id"] == "e0"
    # Same ORIGINAL instant (the additive JSON serializer may render UTC as Z).
    from datetime import datetime

    assert datetime.fromisoformat(
        env["observation"]["occurred_at"].replace("Z", "+00:00")
    ).isoformat() == "2026-09-05T00:00:00+00:00"
    # …while the receipt/ingest stamps are the FRESH replay instant. (The flat
    # payload keeps utc_now()'s "+00:00" spelling; the envelope JSON serializer
    # renders the same instant as "Z" — compare parsed instants.)
    assert p["received_at"] != "2026-09-05T00:00:00.100Z"
    assert p["received_at"] == p["ingested_at"]
    assert datetime.fromisoformat(
        env["observation"]["received_at"].replace("Z", "+00:00")
    ).isoformat() == datetime.fromisoformat(p["received_at"]).isoformat()
    # Replay delivery surface on the envelope (gateway-stamped provenance).
    assert env["source"]["source_type"] == "replay"
    assert env["source"]["source_provider"] == "sdk"
    assert env["source"]["source_native_id"] == "e0"
    assert env["provenance"]["adapter"] == "replay"
    assert env["provenance"]["credential_class"] == "OPERATOR_REPLAY"
    assert env["provenance"]["source_trust"] == "OPERATOR_REPLAY"
    assert env["quality"]["validation_state"] == "gateway:accepted"
    assert env["lineage"]["raw_record_ref"] == f"bronze::{TENANT}:e0"
    assert p["replayed_from_event_id"] == "e0"


async def test_gateway_rejected_row_is_counted_and_never_published() -> None:
    _seed("good")  # track/core → accepted
    _seed("bad", event_type="not_a_real_event", family="core")  # gateway rejection
    producer = FakeProducer()
    result = await replay_events(TENANT, dry_run=False, producer=producer, replay_run_id="run2")
    assert result["scanned"] == 2
    assert result["replayed"] == 1
    assert result["rejected"] == 1
    assert result["rejected_event_ids"] == ["bad"]
    assert result["published"] == 1
    assert [e.event_id for e in producer.events] == ["good"]


# ── Filters on a real run ─────────────────────────────────────────────────────

async def test_real_run_applies_type_and_window_filters() -> None:
    _seed("early", event_type="track", family="core", occurred="2026-09-05T00:00:00.000Z")
    _seed("late", event_type="track", family="core", occurred="2026-09-05T02:00:00.000Z")
    producer = FakeProducer()
    result = await replay_events(
        TENANT,
        event_types=["track"],
        occurred_from="2026-09-05T01:00:00.000Z",
        dry_run=False,
        producer=producer,
        replay_run_id="run3",
    )
    assert result["scanned"] == 1
    assert [e.event_id for e in producer.events] == ["late"]


# ── Idempotency / replay_run_id semantics ────────────────────────────────────

async def test_re_replay_across_run_ids_is_identity_preserving() -> None:
    """Distinct run ids re-deliver the SAME original event. The replay stamps
    (received_at/ingested_at) are fresh per run by design (Invariant #15), so
    the two payloads cannot be byte-identical; the identity-critical surface —
    event_id, occurrence timestamp, envelope occurred_at/observation_id and the
    replay provenance — is asserted equal instead."""
    _seed("e0")
    producer = FakeProducer()
    r1 = await replay_events(TENANT, dry_run=False, producer=producer, replay_run_id="r1")
    r2 = await replay_events(TENANT, dry_run=False, producer=producer, replay_run_id="r2")
    assert r1["published"] == 1 and r2["published"] == 1
    assert len(producer.events) == 2

    a, b = (_published(e) for e in producer.events)
    assert a["event_id"] == b["event_id"] == "e0"
    assert a["timestamp"] == b["timestamp"]
    assert a["replayed_from_event_id"] == b["replayed_from_event_id"]
    assert a["observation_envelope"]["observation"]["occurred_at"] == b[
        "observation_envelope"
    ]["observation"]["occurred_at"]
    assert a["observation_envelope"]["observation"]["observation_id"] == b[
        "observation_envelope"
    ]["observation"]["observation_id"]
    assert a["observation_envelope"]["source"] == b["observation_envelope"]["source"]
    assert a["observation_envelope"]["provenance"] == b["observation_envelope"]["provenance"]
    # Fresh replay receipt stamps per run — observed-vs-received split.
    assert a["received_at"] != b["received_at"]


async def test_replaying_never_mints_a_second_bronze_row() -> None:
    """The sdk_bronze_writer consumer skips replay-originated events — the
    durable Bronze row already exists (it is what was replayed)."""
    _seed("e0")
    producer = FakeProducer()
    await replay_events(TENANT, dry_run=False, producer=producer, replay_run_id="rb1")

    from ingestion.ingestion.workers import sdk_bronze_writer

    for event in producer.events:
        await sdk_bronze_writer(event)  # must no-op for source_service replay

    store = _IN_MEMORY_STORES["bronze_sdk_events"]
    assert len(store) == 1  # exactly the seeded row — no V1 duplicate


async def test_repeated_replay_run_id_is_a_no_op() -> None:
    _seed("e0")
    producer = FakeProducer()
    first = await replay_events(TENANT, dry_run=False, producer=producer, replay_run_id="same")
    second = await replay_events(TENANT, dry_run=False, producer=producer, replay_run_id="same")
    assert second == first
    assert len(producer.events) == 1  # published once only


async def test_partial_publish_run_id_does_not_retry_published_rows() -> None:
    _seed("e0", received="2026-09-05T00:00:00.100Z")
    _seed("e1", received="2026-09-05T00:00:00.200Z")

    class FailsOnSecondEvent(FakeProducer):
        def __init__(self) -> None:
            super().__init__()
            self.attempted: list[str] = []

        async def publish(self, event) -> None:  # noqa: ANN001
            self.attempted.append(event.event_id)
            if event.event_id == "e1":
                raise RuntimeError("injected publish failure")
            await super().publish(event)

    producer = FailsOnSecondEvent()
    first = await replay_events(
        TENANT, producer=producer, replay_run_id="partial-run",
    )
    assert first["status"] == "partial"
    assert first["published"] == 1
    assert producer.attempted == ["e0", "e1"]

    retry = await replay_events(
        TENANT, producer=producer, replay_run_id="partial-run",
    )
    assert retry == first
    assert producer.attempted == ["e0", "e1"]
    assert [event.event_id for event in producer.events] == ["e0"]


async def test_equivalent_timezone_bounds_share_the_same_run_scope() -> None:
    _seed("e0")
    producer = FakeProducer()
    first = await replay_events(
        TENANT,
        occurred_from="2026-09-05T00:00:00Z",
        producer=producer,
        replay_run_id="same-window",
    )
    second = await replay_events(
        TENANT,
        occurred_from="2026-09-04T20:00:00-04:00",
        producer=producer,
        replay_run_id="same-window",
    )
    assert second == first
    assert len(producer.events) == 1


async def test_run_id_scope_and_tenant_are_isolated() -> None:
    _seed("e0")
    producer = FakeProducer()
    await replay_events(TENANT, producer=producer, replay_run_id="scoped")
    from shared.common.common import ConflictError

    with pytest.raises(ConflictError):
        await replay_events(TENANT, event_types=["track"], producer=producer, replay_run_id="scoped")
    _seed("other", tenant="tenant_other")
    separate = await replay_events("tenant_other", producer=producer, replay_run_id="scoped")
    assert separate["replayed_event_ids"] == ["other"]


async def test_hosted_live_replay_fails_closed(monkeypatch) -> None:  # noqa: ANN001
    from shared.common.common import ServiceUnavailableError

    monkeypatch.setenv("AETHER_ENV", "production")
    producer = FakeProducer()
    with pytest.raises(ServiceUnavailableError):
        await replay_events(TENANT, producer=producer, replay_run_id="hosted")
    assert producer.events == []


@pytest.mark.parametrize("mode", ["kafka", "sqs", "uninitialized"])
async def test_local_live_replay_fails_closed_for_external_or_unknown_bus(mode: str) -> None:
    from shared.common.common import ServiceUnavailableError

    _seed("e0")
    producer = FakeProducer(mode=mode)
    with pytest.raises(ServiceUnavailableError):
        await replay_events(TENANT, producer=producer, replay_run_id=f"external-{mode}")
    assert producer.events == []


async def test_in_flight_same_run_id_is_rejected() -> None:
    import asyncio

    from shared.common.common import ConflictError

    _seed("e0")

    class BlockingProducer(FakeProducer):
        def __init__(self) -> None:
            super().__init__()
            self.started = asyncio.Event()
            self.release = asyncio.Event()

        async def publish(self, event) -> None:  # noqa: ANN001
            self.started.set()
            await self.release.wait()
            await super().publish(event)

    producer = BlockingProducer()
    first = asyncio.create_task(replay_events(TENANT, producer=producer, replay_run_id="busy"))
    await producer.started.wait()
    with pytest.raises(ConflictError):
        await replay_events(TENANT, producer=producer, replay_run_id="busy")
    producer.release.set()
    assert (await first)["published"] == 1


# ── Operator route wiring ─────────────────────────────────────────────────────

async def test_route_allows_dry_run_preview_while_replay_disabled() -> None:
    """Dry-run is the safe default and never needs the feature flag."""
    _seed("e0")
    from ingestion.ingestion.replay_routes import ReplayRequest, replay_endpoint

    body = ReplayRequest(tenant_id=TENANT, dry_run=True)
    result = await replay_endpoint(body, producer=FakeProducer())
    assert result["dry_run"] is True
    assert result["replayed"] == 1


async def test_route_refuses_a_real_run_while_replay_disabled(monkeypatch) -> None:  # noqa: ANN001
    import types

    from shared.common.common import ForbiddenError

    import ingestion.ingestion.replay_routes as rr

    # Patch the module's settings reference (frozen dataclass — patch the name,
    # not the attribute) to guarantee the kill switch is OFF for this test.
    monkeypatch.setattr(
        rr,
        "settings",
        types.SimpleNamespace(
            ingest_replay=types.SimpleNamespace(enabled=False),
            observation_envelope=types.SimpleNamespace(enabled=False),
            ingress_gateway=types.SimpleNamespace(enabled=False),
        ),
    )
    body = rr.ReplayRequest(tenant_id=TENANT, dry_run=False)
    with pytest.raises(ForbiddenError):
        await rr.replay_endpoint(body, producer=FakeProducer())


# ── non-resurrection (PC-06) ──────────────────────────────────────────────────

async def _erase(user_id: str, submitted_at: str) -> None:
    from governance.consent.erasure_fence import record_erasure_markers, reset_backfill_state

    reset_backfill_state()
    await record_erasure_markers(TENANT, user_id=user_id, anonymous_id=None,
                                 submitted_at=submitted_at)


async def test_replay_never_republishes_a_subject_erased_after_arrival() -> None:
    _seed("e0")  # u-e0, received 2026-09-05
    _seed("e1")
    await _erase("u-e0", "2026-10-01T00:00:00Z")
    producer = FakeProducer()
    result = await replay_events(TENANT, dry_run=False, producer=producer, replay_run_id="erased1")
    assert result["erased"] == 1
    assert [e.payload["user_id"] for e in producer.events] == ["u-e1"]


async def test_dry_run_reports_erased_rows_without_publishing() -> None:
    _seed("e0")
    await _erase("u-e0", "2026-10-01T00:00:00Z")
    producer = FakeProducer()
    result = await replay_events(TENANT, dry_run=True, producer=producer, replay_run_id="erased-dry")
    assert result["erased"] == 1 and result["replayed"] == 0
    assert producer.events == []


async def test_activity_after_the_erasure_is_new_data_and_replays() -> None:
    _seed("e0", occurred="2026-11-05T00:00:00.000Z", received="2026-11-05T00:00:00.100Z")
    await _erase("u-e0", "2026-10-01T00:00:00Z")
    producer = FakeProducer()
    result = await replay_events(TENANT, dry_run=False, producer=producer, replay_run_id="after")
    assert result["erased"] == 0 and result["published"] == 1


async def test_replayed_payload_keeps_its_original_receipt_time() -> None:
    _seed("e0", received="2026-09-05T00:00:00.100Z")
    producer = FakeProducer()
    await replay_events(TENANT, dry_run=False, producer=producer, replay_run_id="orig")
    payload = producer.events[0].payload
    assert payload["original_received_at"] == "2026-09-05T00:00:00.100Z"
    assert payload["received_at"] != payload["original_received_at"]


async def test_the_worker_judges_a_replayed_event_by_its_original_receipt(monkeypatch) -> None:
    """Even if a replayed event reaches the projection worker, the erasure
    check uses original_received_at, not the replay stamp."""
    from ingestion.ingestion import workers

    _seed("e0", received="2026-09-05T00:00:00.100Z")
    producer = FakeProducer()
    await replay_events(TENANT, dry_run=False, producer=producer, replay_run_id="w")
    event = producer.events[0]
    await _erase("u-e0", "2026-10-01T00:00:00Z")  # erased after arrival, before projection

    written = []

    class _Repo:
        async def record_processed_event(self, record):
            written.append(record)
            return True

    monkeypatch.setattr(workers, "_analytics_repo", lambda: _Repo())
    await workers.analytics_event_recorder(event)
    assert written == []
