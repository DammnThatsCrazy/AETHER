"""A person's routine in their own local time, and change against it, without agent activity."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from identity.profile.session_activity import activity_heatmap, person_event_weight, routine_profile

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)  # a Sunday


def _session(sid, at, *, events=5, automated=0, zone="Europe/London"):
    return {"session_id": sid, "first_seen_at": at.isoformat(), "event_count": events,
            "automated_event_count": automated, "device_timezone": zone}


def _weekday_mornings(weeks, start_days_ago, hour_utc=8):
    out = []
    for w in range(weeks):
        day = NOW - timedelta(days=start_days_ago + 7 * w)
        day = day - timedelta(days=(day.weekday() - 2) % 7)  # that week's Wednesday
        out.append(_session(f"m{start_days_ago}-{w}", day.replace(hour=hour_utc, minute=0)))
    return out


def test_person_weight_leaves_out_automation():
    assert person_event_weight({"event_count": 10, "automated_event_count": 4}) == 6
    assert person_event_weight({"event_count": 3, "automated_event_count": 3}) == 0
    assert person_event_weight({"event_count": 7}) == 7  # older rollup: unchanged


def test_a_regular_slot_is_established_and_recent_activity_in_it_is_consistent():
    rows = _weekday_mornings(6, 20) + _weekday_mornings(1, 3)
    out = routine_profile(rows, now=NOW)
    assert out["state"] == "established"
    assert {"day_type": "weekday", "hour_local": 8} == {k: out["routine_slots"][0][k] for k in ("day_type", "hour_local")}
    assert out["change"] == "consistent"


def test_activity_moving_to_new_hours_is_a_shift():
    rows = _weekday_mornings(6, 20) + _weekday_mornings(2, 1, hour_utc=2)
    out = routine_profile(rows, now=NOW)
    assert out["change"] == "shifted"
    assert out["recent_in_routine_share"] == 0.0


def test_too_little_history_is_insufficient_not_an_empty_routine():
    out = routine_profile(_weekday_mornings(2, 20), now=NOW)
    assert out["state"] == "insufficient_history" and out["change"] is None


def test_an_agent_working_overnight_does_not_become_the_persons_routine():
    # Weeks of 03:00 sessions that an agent performed entirely.
    overnight = [_session(f"a{w}", (NOW - timedelta(days=20 + 7 * w)).replace(hour=3), automated=5)
                 for w in range(6)]
    out = routine_profile(overnight, now=NOW)
    assert out["state"] == "insufficient_history"
    _, summary = activity_heatmap(overnight)
    assert summary["sample_size"] == 0
    assert summary["excluded_automated_sessions"] == 6
    assert summary["excluded_automated_events"] == 30


def test_forecast_needs_baseline_and_recent_human_support():
    rows = _weekday_mornings(6, 20)
    assert not routine_profile(rows, now=NOW)["engagement_windows"]
    prediction = routine_profile(rows + _weekday_mornings(1, 3), now=NOW)["engagement_windows"]
    assert prediction[0]["start_hour_local"] == 8 and prediction[0]["claim_state"] == "inferred"
    assert not routine_profile(rows + _weekday_mornings(2, 1, hour_utc=2), now=NOW)["engagement_windows"]
