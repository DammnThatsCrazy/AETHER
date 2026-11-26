"""Fidelity defects 6 and 7: identity confidence in attribution decisions.

6. In legacy SDK mode Silver holds the client-sent identityConfidence verbatim;
   it must never decide eligibility (a client could raise its own score).
7. Unknown identity is not silently trusted or dropped: it is included, its
   credit marked unverified, and verified/unverified credit reported apart.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from journeys.measurement.engine import attribution_engine as engine
from journeys.measurement.repositories.attribution_run_repo import _aggregate_campaign_credits

NOW = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)


def _reason(tp, minimum=0.5):
    return engine._touchpoint_exclusion_reason(
        {"occurred_at": (NOW - timedelta(hours=1)).isoformat(), **tp},
        conversion_ts=NOW, click_cutoff=NOW - timedelta(days=30), view_cutoff=NOW - timedelta(days=1),
        identity_confidence_min=minimum, fraud_policy="exclude", direct_traffic_policy="include",
        engaged_view_threshold_ms=0)


@pytest.fixture
def hints(monkeypatch):
    from config.settings import settings

    def set_mode(enabled: bool):
        monkeypatch.setattr(settings, "subject_hints", type(settings.subject_hints)(enabled=enabled))
    return set_mode


def test_client_asserted_confidence_never_excludes_in_legacy_mode(hints):
    hints(False)
    assert _reason({"identity_confidence": 0.1}) is None
    assert engine.decision_identity_confidence({"identity_confidence": 0.99}) is None


SERVER = {"identity_confidence_source": "server_derived"}


def test_server_derived_confidence_decides_in_hints_only_mode(hints):
    hints(True)
    assert _reason({**SERVER, "identity_confidence": 0.1}) == "low_identity_confidence"
    assert _reason({**SERVER, "identity_confidence": 0.9}) is None
    assert engine.decision_identity_confidence({**SERVER, "identity_confidence": "0.7"}) == pytest.approx(0.7)


def test_a_legacy_client_score_is_not_verified_after_the_flag_turns_on(hints):
    # Codex review on #909: rows projected while hints were off keep the
    # client's score; the flag alone does not make them server-derived.
    hints(True)
    assert engine.decision_identity_confidence({"identity_confidence": 0.99}) is None
    assert _reason({"identity_confidence": 0.1}) is None


def test_unknown_identity_is_included_not_dropped(hints):
    hints(True)
    assert _reason({}) is None
    assert _reason({"identity_confidence": None}) is None


def test_rollups_report_verified_and_unverified_credit_apart():
    credits = [
        {"attributed_conversion_count": "0.6", "identity_confidence": 0.9},
        {"attributed_conversion_count": "0.4", "identity_confidence": None},
        {"attributed_conversion_count": "1"},
    ]
    rollup = _aggregate_campaign_credits(credits, "linear")
    assert rollup["identity_verified_conversions"] == Decimal("0.6")
    assert rollup["identity_unverified_conversions"] == Decimal("1.4")
    assert rollup["total_attributed_conversions"] == Decimal("2.0")


# 8 ─ absence is not 0 or 1 ──────────────────────────────────────────────────

async def test_identity_confidence_without_scores_is_null_with_a_state(monkeypatch):
    from identity.profile.aggregator import Profile360Aggregator

    agg = Profile360Aggregator.__new__(Profile360Aggregator)
    agg._clusters = object()
    rows = {"e1": [{"tenant_id": "t", "entity_id": "e1", "identifier_type": "email"}],
            "e2": [{"tenant_id": "t", "entity_id": "e2", "identifier_type": "email", "confidence": 0.8},
                   {"tenant_id": "t", "entity_id": "e2", "identifier_type": "phone"}],
            "e3": []}

    async def scoped(_repo, tenant_id, filters, limit):
        return rows[filters["entity_id"]]

    monkeypatch.setattr(agg, "_scoped_find_many", scoped, raising=False)
    unscored = await agg.identity_confidence("e1", "t")
    assert unscored["overall_confidence"] is None and unscored["evidence_state"] == "unscored"
    assert unscored["breakdown_by_type"]["email"]["avg_confidence"] is None
    partial = await agg.identity_confidence("e2", "t")
    assert partial["overall_confidence"] == pytest.approx(0.8)
    assert partial["evidence_state"] == "partially_scored" and partial["scored_cluster_count"] == 1
    empty = await agg.identity_confidence("e3", "t")
    assert empty["overall_confidence"] is None and empty["evidence_state"] == "no_identity_clusters"
