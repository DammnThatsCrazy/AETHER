"""Pipeline-lag watermarks for Silver-fed authorities (in-flight ledger).

The outbox row is the ledger: the relay carries its id on the bus event, and
the Silver projector stamps ``silver_projected_at`` once Silver has handled it.
A tenant's Silver copy is current through the oldest unprojected outbox row
(or now when there is none), so an idle tenant stays fresh while the pipeline
is healthy and goes stale when its events sit unprojected.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from shared.events.events import Event, Topic
from shared.freshness import pipeline_ledger
from shared.freshness import source_watermarks as wm
from shared.store import InMemoryStore


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    from ingestion.ingestion import bronze_bulk

    _, outbox = bronze_bulk._memory_stores()
    saved = dict(outbox)
    outbox.clear()
    wm.reset_for_tests(InMemoryStore("test_pipeline_ledger"))
    yield outbox
    outbox.clear()
    outbox.update(saved)
    wm.reset_for_tests(None)


def _row(outbox, row_id, tenant, created, status="published", projected=None):
    outbox[row_id] = {
        "id": row_id, "tenant_id": tenant, "status": status,
        "created_at": created.isoformat(), "silver_projected_at": projected,
    }


def test_event_carries_outbox_id_across_serialization():
    event = Event(topic=Topic.SDK_EVENTS_VALIDATED, payload={"a": 1}, outbox_id="ob-1")
    assert Event.deserialize(event.serialize()).outbox_id == "ob-1"
    plain = Event(topic=Topic.SDK_EVENTS_VALIDATED, payload={})
    assert "outbox_id" not in plain.serialize()


@pytest.mark.asyncio
async def test_current_through_is_oldest_unprojected_row_per_tenant(_isolated):
    now = datetime.now(timezone.utc)
    _row(_isolated, "a-old", "t-a", now - timedelta(hours=2))
    _row(_isolated, "a-done", "t-a", now - timedelta(hours=3), projected=now.isoformat())
    _row(_isolated, "b-dead", "t-b", now - timedelta(hours=5), status="dead_letter")
    through_a = await pipeline_ledger.silver_current_through("t-a")
    through_b = await pipeline_ledger.silver_current_through("t-b")
    assert through_a == now - timedelta(hours=2)
    # No unprojected deliverable rows: current as of now.
    assert through_b is not None and through_b >= now

    await pipeline_ledger.mark_silver_projected("a-old")
    assert await pipeline_ledger.silver_current_through("t-a") >= now


@pytest.mark.asyncio
async def test_idle_tenant_stays_fresh_when_pipeline_is_drained(_isolated):
    old = datetime.now(timezone.utc) - timedelta(days=2)
    await wm.advance_source_watermark("t-idle", "execution_facts", at=old, force=True)
    marks = await wm.read_source_watermarks("t-idle", {"execution_facts", "analytics_events"})
    assert datetime.fromisoformat(marks["execution_facts"]) > old + timedelta(days=1)
    # Authorities not fed by the Silver pipeline keep write-only semantics.
    assert marks["analytics_events"] is None


@pytest.mark.asyncio
async def test_unprojected_rows_hold_the_watermark_back(_isolated):
    now = datetime.now(timezone.utc)
    await wm.advance_source_watermark("t-lag", "execution_facts", at=now - timedelta(hours=4), force=True)
    _row(_isolated, "lag-1", "t-lag", now - timedelta(hours=1))
    marks = await wm.read_source_watermarks("t-lag", {"execution_facts"})
    assert datetime.fromisoformat(marks["execution_facts"]) == now - timedelta(hours=1)


@pytest.mark.asyncio
async def test_a_later_write_cannot_hide_an_older_unprojected_event(_isolated):
    # An event from 3h ago is still unprojected while a write 1h ago advanced
    # the watermark: Silver is only complete through 3h ago.
    now = datetime.now(timezone.utc)
    await wm.advance_source_watermark("t-gap", "execution_facts", at=now - timedelta(hours=1), force=True)
    _row(_isolated, "gap-1", "t-gap", now - timedelta(hours=3))
    marks = await wm.read_source_watermarks("t-gap", {"execution_facts"})
    assert datetime.fromisoformat(marks["execution_facts"]) == now - timedelta(hours=3)


@pytest.mark.asyncio
async def test_pipeline_never_invents_freshness_for_a_never_written_source(_isolated):
    marks = await wm.read_source_watermarks("t-new", {"execution_facts"})
    assert marks["execution_facts"] is None


def _relay_event(outbox_id, event_type="agent_execution_started"):
    return Event(
        topic=Topic.SDK_EVENTS_VALIDATED,
        tenant_id="t-proj",
        source_service="ingestion.outbox_relay",
        payload={"event_id": f"e-{outbox_id}", "event_type": event_type, "tenant_id": "t-proj", "properties": {}},
        outbox_id=outbox_id,
    )


@pytest.mark.asyncio
async def test_silver_projector_stamps_handled_rows_but_not_failed_ones(_isolated, monkeypatch):
    from ingestion.ingestion import workers

    now = datetime.now(timezone.utc)
    _row(_isolated, "ob-unhandled", "t-proj", now)
    _row(_isolated, "ob-failed", "t-proj", now)

    # Not a Silver event type: Silver is done with it.
    await workers.silver_fact_projector(_relay_event("ob-unhandled", "not_a_silver_event"))
    assert _isolated["ob-unhandled"]["silver_projected_at"]

    async def boom(self, envelope):
        raise RuntimeError("projector failed")

    from ingestion.silver.dispatcher import SilverDispatcher

    monkeypatch.setattr(SilverDispatcher, "project_with_outcome", boom)
    await workers.silver_fact_projector(_relay_event("ob-failed"))
    # A projection that raised leaves the row in flight (held back, honest).
    assert not _isolated["ob-failed"]["silver_projected_at"]


@pytest.mark.asyncio
async def test_one_failed_projector_keeps_the_row_in_flight(_isolated, monkeypatch):
    # project_with_outcome catches a single projector's exception and reports
    # it in failed_projectors instead of raising. That projector's facts are
    # missing, so the row must not be stamped as projected.
    from ingestion.ingestion import workers
    from ingestion.silver import dispatcher as dispatcher_module

    _row(_isolated, "ob-partial", "t-proj", datetime.now(timezone.utc))

    async def partial(self, envelope):
        return dispatcher_module.ProjectionOutcome(results=[], failed_projectors=["AgentExecutionProjector"])

    monkeypatch.setattr(dispatcher_module.SilverDispatcher, "project_with_outcome", partial)
    await workers.silver_fact_projector(_relay_event("ob-partial"))
    assert not _isolated["ob-partial"]["silver_projected_at"]


@pytest.mark.parametrize("event_type", ["agent_execution_started", "commerce.order.created"])
async def test_a_fact_that_could_not_be_stored_leaves_the_row_in_flight(_isolated, monkeypatch, event_type):
    """The writer logs a failed write and carries on, so the projector has to ask it what failed."""
    from ingestion.ingestion import workers
    from ingestion.silver.writer import SilverFactWriter

    _row(_isolated, "ob-lost", "t-proj", datetime.now(timezone.utc))

    async def refuse(self, table, rows):
        raise ValueError("cannot store")

    monkeypatch.setattr(SilverFactWriter, "_persist_generic", refuse)
    event = _relay_event("ob-lost", event_type)
    event.payload["properties"] = {"agentId": "bot", "taskId": "x"}
    if event_type.startswith("commerce"):
        from ingestion.silver.projectors.base import ProjectionResult
        from ingestion.silver.projectors.provider_commerce_order_projector import ProviderCommerceOrderProjector

        monkeypatch.setattr(ProviderCommerceOrderProjector, "project",
                            lambda self, payload: ProjectionResult("silver_revenue_facts", [{"tenant_id": "t-proj"}]))
        assert await workers._project_provider_commerce_order(event) is False
        return
    await workers.silver_fact_projector(event)
    assert _isolated["ob-lost"]["silver_projected_at"] is None
