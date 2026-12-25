"""Freshness that cannot be established is unknown, never fresh."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from identity.profile.aggregator import _DIMENSION_FRESHNESS_SLA_HOURS, _freshness_state


def _ago(hours):
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()


def test_missing_unparseable_or_future_times_are_unknown():
    assert _freshness_state(None, 24) == "unknown"
    assert _freshness_state("not-a-time", 24) == "unknown"
    assert _freshness_state(_ago(-5), 24) == "unknown"


def test_fresh_aging_stale():
    assert _freshness_state(_ago(1), 24) == "fresh"
    assert _freshness_state(_ago(13), 24) == "aging"
    assert _freshness_state(_ago(30), 24) == "stale"


def test_each_kind_of_evidence_has_its_own_expectation():
    # A wallet link or a past transfer does not decay; a behavior model does.
    assert _freshness_state(_ago(10_000), _DIMENSION_FRESHNESS_SLA_HOURS["wallets"]) == "not_applicable"
    assert _freshness_state(_ago(10_000), _DIMENSION_FRESHNESS_SLA_HOURS["transfers"]) == "not_applicable"
    assert _freshness_state(_ago(48), _DIMENSION_FRESHNESS_SLA_HOURS["behavior"]) == "stale"
    # The entity record keeps the shared 24h SLA (tests/unit/test_profile_360_truth.py).
    assert _freshness_state(_ago(48), _DIMENSION_FRESHNESS_SLA_HOURS["entity"]) == "stale"


def test_a_failed_read_is_unavailable_and_blocks_readiness():
    import asyncio

    from tests.profile360.test_aggregator import _make_aggregator

    agg = _make_aggregator()

    class _Down:
        async def find_for_entity(self, *_a, **_k):
            raise RuntimeError("behavior store down")

    agg._behavior = _Down()
    q = asyncio.run(agg.quality("user-1", "t-a"))
    assert q["freshness_by_dimension"]["behavior"] == "unavailable" or "behavior" in q["missing_dimensions"]
    assert q["readiness_status"] != "ready"


def test_profile_intelligence_windows_use_when_the_activity_happened():
    from identity.profile.intelligence import _in_window, measurement_instant

    cutoff = _ago(24 * 30)
    recomputed_old = {"materialized_at": _ago(24), "data": {"last_activity_at": _ago(24 * 180)}}
    assert _in_window(recomputed_old, cutoff) is False
    assert measurement_instant(recomputed_old)[1] == "occurred"
    # Offsets compare as instants, not strings.
    assert _in_window({"occurred_at": "2999-01-01T00:00:00+05:00"}, cutoff) is True
    assert _in_window({}, cutoff) is False
