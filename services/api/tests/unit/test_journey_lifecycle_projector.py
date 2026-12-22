"""Journey lifecycle events become journey step facts and canonical activities."""

from __future__ import annotations

import pytest

from ingestion.silver.dispatcher import _ALL_PROJECTORS
from ingestion.silver.projectors.journey_lifecycle_projector import (
    JOURNEY_STEP_TABLE,
    JourneyLifecycleProjector,
)
from journeys.measurement.silver_adapters import adapt_from_silver

_TYPES = (
    "journey_started", "journey_paused", "journey_resumed", "journey_continued",
    "journey_completed", "journey_abandoned", "journey_checkpoint",
)


def _event(event_type: str, **properties) -> dict:
    return {
        "id": "8a4c0a2e-2f1e-4d55-9a57-3b1d2a0c9e11",
        "type": event_type,
        "tenant_id": "tenant-a",
        "userId": "user-1",
        "anonymousId": "anon-1",
        "sessionId": "sess-1",
        "timestamp": "2026-11-21T10:03:00Z",
        "properties": properties,
    }


@pytest.mark.parametrize("event_type", _TYPES)
def test_each_lifecycle_event_projects_one_step_row(event_type):
    result = JourneyLifecycleProjector().project(_event(event_type, journeyName="checkout", step="pay"))
    assert result.table == JOURNEY_STEP_TABLE
    [row] = result.rows
    assert row["activity_type"] == event_type
    assert row["journey_name"] == "checkout"
    assert row["step_name"] == "pay"
    assert row["session_id"] == "sess-1"


def test_other_events_are_not_projected():
    assert JourneyLifecycleProjector().project(_event("page_view")) is None


def test_unusable_labels_are_dropped_not_guessed():
    result = JourneyLifecycleProjector().project(
        _event("journey_abandoned", journeyName="  ", step="x" * 300, reason=7),
    )
    [row] = result.rows
    assert row["journey_name"] is None and row["step_name"] is None and row["reason"] is None


def test_abandonment_adapts_to_an_exact_journey_abandoned_activity():
    [row] = JourneyLifecycleProjector().project(
        _event("journey_abandoned", journeyName="checkout", step="checkout", reason="left_page"),
    ).rows
    activity = adapt_from_silver(JOURNEY_STEP_TABLE, row)
    assert activity["activity_type"] == "journey_abandoned"
    assert activity["activity_family"] == "web2"
    assert activity["session_id"] == "sess-1"
    assert activity["silver_table"] == JOURNEY_STEP_TABLE
    assert activity["idempotency_key"].startswith("jstep:")


def test_the_dispatcher_runs_the_projector():
    assert any(isinstance(p, JourneyLifecycleProjector) for p in _ALL_PROJECTORS)


class _Writer:
    def __init__(self, reject=()):
        self.calls, self.reject = [], set(reject)

    async def record_journey_dropoff(self, **kwargs):
        if kwargs["step_id"] in self.reject:
            raise ValueError("dropoff_requires_exact_canonical_journey_abandoned_step")
        self.calls.append(kwargs)


@pytest.mark.asyncio
async def test_compiler_records_a_dropoff_only_for_abandoned_steps(monkeypatch):
    import journeys.measurement.episodes.related_authorities as authorities
    from journeys.measurement.engine.journey_compiler import _record_version_dropoffs

    writer = _Writer(reject={"s3"})
    monkeypatch.setattr(authorities, "EpisodeJourneyAuthorityWriter", lambda: writer)
    steps = [
        {"step_id": "s1", "activity_type": "page_view"},
        {"step_id": "s2", "activity_type": "journey_abandoned"},
        {"step_id": "s3", "activity_type": "journey_abandoned"},
    ]
    version = {"journey_id": "j1", "journey_version_id": "v1"}
    assert await _record_version_dropoffs("tenant-a", version, steps) == 1
    assert writer.calls == [
        {"tenant_id": "tenant-a", "journey_id": "j1", "journey_version_id": "v1", "step_id": "s2"},
    ]
    assert await _record_version_dropoffs("tenant-a", {"journey_id": "j1"}, steps) == 0
