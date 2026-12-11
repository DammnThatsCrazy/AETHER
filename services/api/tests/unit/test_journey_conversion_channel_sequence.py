"""The converting path stops at the first conversion."""

from __future__ import annotations

from journeys.measurement.engine.journey_compiler import _conversion_channel_sequence


def _act(channel, at):
    return {"channel": channel, "source": "", "occurred_at": at}


def test_activity_after_the_first_conversion_is_not_part_of_the_path():
    activities = [_act("paid_search", "2026-11-01T10:00:00Z"),
                  _act("display", "2026-11-02T10:00:00Z"),
                  _act("email", "2026-11-05T10:00:00Z")]
    conversions = [{"occurred_at": "2026-11-03T10:00:00Z"}, {"occurred_at": "2026-11-06T10:00:00Z"}]
    assert _conversion_channel_sequence(activities, conversions) == ["paid_search", "display"]


def test_unconverted_or_unorderable_journeys_have_no_bounded_path():
    activities = [_act("paid_search", "2026-11-01T10:00:00Z")]
    assert _conversion_channel_sequence(activities, []) is None
    assert _conversion_channel_sequence(activities, [{"occurred_at": None}]) is None
    assert _conversion_channel_sequence(
        [_act("paid_search", "not-a-time")], [{"occurred_at": "2026-11-03T10:00:00Z"}]) is None
