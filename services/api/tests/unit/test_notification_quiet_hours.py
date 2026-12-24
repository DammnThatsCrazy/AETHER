"""Quiet hours decide when a notification may reach a person."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from journeys.notification_intelligence.quiet_hours import evaluate_quiet_hours


def _utc(*args) -> datetime:
    return datetime(*args, tzinfo=timezone.utc)


def _decide(config, now, severity="P2", channel="slack"):
    return evaluate_quiet_hours(config, severity=severity, channel=channel, now=now)


OVERNIGHT_LA = {"quiet_hours": {"start": "22:00", "end": "07:00"}, "timezone": "America/Los_Angeles"}


def test_overnight_window_holds_until_local_end():
    # 23:30 Los Angeles (PST, UTC-8) on 2026-12-10 is 07:30Z on the 11th.
    decision = _decide(OVERNIGHT_LA, _utc(2026, 12, 11, 7, 30))
    assert decision.held
    assert decision.hold_until == _utc(2026, 12, 11, 15, 0)  # 07:00 PST


def test_after_midnight_part_of_window_holds_until_same_morning():
    # 03:00 PST on the 11th is 11:00Z.
    decision = _decide(OVERNIGHT_LA, _utc(2026, 12, 11, 11, 0))
    assert decision.hold_until == _utc(2026, 12, 11, 15, 0)


def test_outside_window_delivers():
    # 12:00 PST is 20:00Z.
    decision = _decide(OVERNIGHT_LA, _utc(2026, 12, 11, 20, 0))
    assert not decision.held and decision.reason == "outside_quiet_hours"


def test_window_end_is_exclusive():
    assert not _decide(OVERNIGHT_LA, _utc(2026, 12, 11, 15, 0)).held


def test_same_day_window():
    config = {"quiet_hours": {"start": "12:00", "end": "13:00"}, "timezone": "UTC"}
    assert _decide(config, _utc(2026, 12, 11, 12, 30)).hold_until == _utc(2026, 12, 11, 13, 0)
    assert not _decide(config, _utc(2026, 12, 11, 13, 30)).held


def test_window_zone_overrides_config_zone_and_utc_is_the_default():
    config = {"quiet_hours": {"start": "22:00", "end": "07:00", "timezone": "Europe/London"},
              "timezone": "America/Los_Angeles"}
    assert _decide(config, _utc(2026, 12, 11, 23, 0)).zone == "Europe/London"
    no_zone = {"quiet_hours": {"start": "22:00", "end": "07:00"}}
    decision = _decide(no_zone, _utc(2026, 12, 11, 23, 0))
    assert decision.zone == "UTC" and decision.hold_until == _utc(2026, 12, 12, 7, 0)


def test_dst_spring_forward_end_lands_on_the_real_instant():
    # US clocks jump 02:00 -> 03:00 on 2027-03-14; 07:00 that morning is PDT (UTC-7).
    decision = _decide(OVERNIGHT_LA, _utc(2027, 3, 14, 9, 0))  # 01:00 PST
    assert decision.hold_until == _utc(2027, 3, 14, 14, 0)


def test_p0_and_machine_channels_pass_through():
    now = _utc(2026, 12, 11, 7, 30)
    assert _decide(OVERNIGHT_LA, now, severity="P0").reason == "exempt_severity"
    assert _decide(OVERNIGHT_LA, now, channel="webhook").reason == "machine_channel"
    assert _decide(OVERNIGHT_LA, now, severity="P1").held


@pytest.mark.parametrize("config", [
    {},
    {"quiet_hours": None},
    {"quiet_hours": {"start": "22:00"}},
    {"quiet_hours": {"start": "08:00", "end": "08:00"}},
])
def test_no_window_delivers(config):
    assert not _decide(config, _utc(2026, 12, 11, 7, 30)).held


@pytest.mark.parametrize("config", [
    {"quiet_hours": {"start": "25:00", "end": "07:00"}},
    {"quiet_hours": {"start": "10pm", "end": "07:00"}},
    {"quiet_hours": {"start": "22:00", "end": "07:00"}, "timezone": "PST"},
])
def test_unreadable_window_delivers_and_says_so(config):
    decision = _decide(config, _utc(2026, 12, 11, 23, 30))
    assert not decision.held and decision.reason == "invalid_config"


def test_naive_now_is_rejected():
    with pytest.raises(ValueError):
        _decide(OVERNIGHT_LA, datetime(2026, 12, 11, 7, 30))
