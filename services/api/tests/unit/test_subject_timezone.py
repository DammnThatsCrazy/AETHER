"""One timezone resolution for a person, with evidence and an unknown state."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from identity.profile import subject_timezone as st
from identity.profile.subject_timezone import (
    DeviceZoneEvidence,
    PlaceZoneEvidence,
    device_evidence_from_sessions,
    resolve_from_evidence,
    resolve_subject_timezone,
)

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def _session(zone, events, days_ago):
    return {"session_id": f"s-{zone}-{days_ago}", "device_timezone": zone, "event_count": events,
            "first_seen_at": (NOW - timedelta(days=days_ago)).isoformat()}


def test_dominant_device_zone_is_known_with_share_and_effective_dates():
    device = device_evidence_from_sessions([
        _session("America/New_York", 80, 20), _session("America/New_York", 10, 2),
        _session("Europe/London", 10, 5),
    ])
    out = resolve_from_evidence(device, None, now=NOW)
    assert out["state"] == "known"
    assert out["zone"] == "America/New_York" and out["source"] == "device_reported"
    assert out["confidence"] == 0.9
    assert out["effective_from"] == (NOW - timedelta(days=20)).isoformat()
    assert out["freshness"] == "fresh"
    assert [c["zone"] for c in out["candidates"]] == ["America/New_York", "Europe/London"]


def test_split_device_zones_are_conflicted_not_guessed():
    device = device_evidence_from_sessions([
        _session("America/New_York", 50, 3), _session("Asia/Tokyo", 50, 4),
    ])
    out = resolve_from_evidence(device, None, now=NOW)
    assert out["state"] == "conflicted" and out["zone"] is None
    assert out["reason"] == "device_zones_split"


def test_zones_sharing_an_offset_do_not_conflict():
    # Detroit and New York report different names at the same offset.
    device = device_evidence_from_sessions([
        _session("America/New_York", 50, 3), _session("America/Detroit", 50, 4),
    ])
    assert resolve_from_evidence(device, None, now=NOW)["state"] == "known"


def test_device_and_residence_at_different_offsets_conflict():
    device = device_evidence_from_sessions([_session("Asia/Tokyo", 30, 1)])
    place = PlaceZoneEvidence(zone="America/Chicago", location_id="loc_1")
    out = resolve_from_evidence(device, place, now=NOW)
    assert out["state"] == "conflicted"
    assert out["reason"] == "device_and_residence_disagree"
    assert {c["source"] for c in out["candidates"]} == {"device_reported", "residence_place"}


def test_residence_alone_is_known_with_lower_confidence():
    out = resolve_from_evidence(DeviceZoneEvidence(), PlaceZoneEvidence("Europe/Berlin", "loc_2"), now=NOW)
    assert out["state"] == "known" and out["source"] == "residence_place"
    assert out["confidence"] == st.RESIDENCE_ONLY_CONFIDENCE
    assert out["freshness"] == "not_observed"


def test_no_evidence_is_unknown_and_says_why():
    out = resolve_from_evidence(DeviceZoneEvidence(), None, now=NOW)
    assert out["state"] == "unknown" and out["reason"] == "no_timezone_evidence"
    gone = DeviceZoneEvidence(available=False, reason="session_rollups_unavailable")
    assert resolve_from_evidence(gone, None, now=NOW)["reason"] == "session_rollups_unavailable"


def test_old_device_evidence_reads_stale():
    device = device_evidence_from_sessions([_session("America/New_York", 5, 60)])
    assert resolve_from_evidence(device, None, now=NOW)["freshness"] == "stale"


def test_invalid_zones_and_naive_times_are_ignored():
    device = device_evidence_from_sessions([
        {"device_timezone": "Mars/Base", "event_count": 9, "first_seen_at": NOW.isoformat()},
        {"device_timezone": "UTC", "event_count": 9, "first_seen_at": "2026-12-01T00:00:00"},
    ])
    assert sum(device.weight.values()) == 0


@pytest.mark.asyncio
async def test_reader_folds_sessions_and_skips_network_places(monkeypatch):
    class Analytics:
        async def query_sessions(self, tenant_id, params=None, **kwargs):
            return [_session("America/Denver", 12, 3)]

    async def ids(tenant_id, entity_id):
        return SimpleNamespace(available=True, user_ids=("u1",), truncated=False)

    async def facts(tenant_id, kind, sid):
        # A network place alone must never set the person's zone.
        return [{"role": "network_egress", "location_id": "loc_vpn"}]

    from graph.geo import location_facts

    monkeypatch.setattr(location_facts.location_fact_repo, "active_facts_for_subject", facts)
    out = await resolve_subject_timezone("t1", "e1", analytics=Analytics(), now=NOW, resolve_user_ids=ids)
    assert out["state"] == "known" and out["zone"] == "America/Denver"
    assert all(c["source"] == "device_reported" for c in out["candidates"])


def test_a_truncated_sample_never_establishes_a_zone():
    """1,000 London sessions read, more left out: unknown, so outreach prerequisites stay unmet."""
    device = device_evidence_from_sessions([_session("Europe/London", 5, d) for d in range(1, 20)])
    device.truncated = True
    out = resolve_from_evidence(device, None, now=NOW)
    assert (out["state"], out["reason"], out["zone"]) == ("unknown", "device_evidence_truncated", None)
    assert out["provisional_zone"] == "Europe/London"
    # Nor does a residence alone stand in for the device sessions left out.
    empty = DeviceZoneEvidence(truncated=True)
    place = PlaceZoneEvidence(zone="Europe/London", location_id="loc-1", confidence=0.8)
    assert resolve_from_evidence(empty, place, now=NOW)["state"] == "unknown"
    # A disagreement already in the sample stays a conflict.
    split = device_evidence_from_sessions([_session("Europe/London", 50, 3), _session("Asia/Tokyo", 50, 4)])
    split.truncated = True
    assert resolve_from_evidence(split, None, now=NOW)["state"] == "conflicted"
    # A complete read of the same London sample is known.
    device.truncated = False
    assert resolve_from_evidence(device, None, now=NOW)["state"] == "known"
