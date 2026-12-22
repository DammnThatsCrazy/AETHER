"""Journey versions record the exact source events of their steps."""

from __future__ import annotations

from journeys.measurement.engine.journey_compiler import _event_ids


def test_event_ids_are_ordered_unique_source_events():
    activities = [
        {"source_event_id": "evt-1"},
        {"source_event_id": "evt-2"},
        {"source_event_id": "evt-1"},  # a second activity from the same event
        {"source_event_id": None},  # server-side activity with no SDK event
        {"source_event_id": "  "},
        {"source_event_id": 42},  # never coerced into an id
        {},
        {"source_event_id": "evt-3"},
    ]
    assert _event_ids(activities) == ["evt-1", "evt-2", "evt-3"]


def test_no_activities_record_no_event_ids():
    assert _event_ids([]) == []
