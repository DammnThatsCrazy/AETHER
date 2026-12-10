"""Source reliability evaluations from provider-bridge ingestion outcomes."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from intelligence.risk360 import source_reliability as sr

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _clean_stores():
    from repositories.repos import _IN_MEMORY_STORES

    for name in (sr.OUTCOMES_TABLE, sr.EVALUATIONS_TABLE, "risk_signals", "risk_assessments"):
        _IN_MEMORY_STORES.pop(name, None)
    yield


def test_classification_rule():
    assert sr.classify({"accepted": 2, "duplicate": 0, "rejected": 0}, open_poisoning=0) == "insufficient_evidence"
    assert sr.classify({"accepted": 20, "duplicate": 0, "rejected": 1}, open_poisoning=0) == "reliable"
    assert sr.classify({"accepted": 18, "duplicate": 0, "rejected": 2}, open_poisoning=0) == "degraded"
    assert sr.classify({"accepted": 2, "duplicate": 4, "rejected": 0}, open_poisoning=0) == "degraded"
    assert sr.classify({"accepted": 7, "duplicate": 0, "rejected": 3}, open_poisoning=0) == "unreliable"
    assert sr.classify({"accepted": 20, "duplicate": 0, "rejected": 0}, open_poisoning=1) == "unreliable"


def test_outcomes_become_an_evaluation_a_signal_and_an_assessment():
    outcomes = [("src-1", "e1", "accepted", None), ("src-1", "e2", "accepted", None),
                ("src-1", "e2", "duplicate", None), ("src-1", "e3", "rejected", "ingress_decision_denied"),
                ("", "e4", "rejected", None)]
    assert asyncio.run(sr.record_outcomes_and_evaluate("t1", outcomes, observed_at=NOW)) == 1
    evaluation = asyncio.run(sr.SourceReliabilityEvaluationRepository().latest("t1", "src-1"))
    assert evaluation["counts"] == {"accepted": 2, "duplicate": 1, "rejected": 1}
    assert evaluation["rejection_reasons"] == {"ingress_decision_denied": 1}
    assert evaluation["classification"] == "degraded"  # rejected share is exactly 25%, not above it
    assert len(evaluation["evidence_outcomes"]) == 4
    from intelligence.risk360.store import RiskSignalRepository

    signals = asyncio.run(RiskSignalRepository().list_by_subject("t1", "source", "src-1", limit=10))
    assert len(signals) == 1 and signals[0]["risk_dimension"] == "data_quality"


def test_a_retry_does_not_inflate_counts_and_old_outcomes_leave_the_window():
    repo = sr.SourceIngestionOutcomeRepository()
    old = NOW - sr.EVALUATION_WINDOW - timedelta(days=1)
    asyncio.run(repo.record("t1", source_id="src-1", event_id="old", outcome="accepted", reason=None, observed_at=old))
    for _ in range(3):
        asyncio.run(sr.record_outcomes_and_evaluate("t1", [("src-1", "e1", "duplicate", None)], observed_at=NOW))
    evaluation = asyncio.run(sr.SourceReliabilityEvaluationRepository().latest("t1", "src-1"))
    assert evaluation["counts"] == {"accepted": 0, "duplicate": 1, "rejected": 0}
    assert evaluation["classification"] == "insufficient_evidence"


def test_evaluations_are_tenant_scoped():
    asyncio.run(sr.record_outcomes_and_evaluate(
        "t1", [("src-1", f"e{i}", "accepted", None) for i in range(3)], observed_at=NOW))
    assert asyncio.run(sr.SourceReliabilityEvaluationRepository().latest("t2", "src-1")) is None


def test_read_applies_window_and_observation_order_before_the_cap():
    repo = sr.SourceIngestionOutcomeRepository()

    async def seed():
        # A retried outcome created first but re-observed now must still count,
        # while newer-created rows outside the window must not fill the page.
        await repo.record("t1", source_id="src-1", event_id="old-retried", outcome="rejected",
                          reason="r", observed_at=NOW - timedelta(days=60))
        for i in range(5):
            await repo.record("t1", source_id="src-1", event_id=f"expired-{i}", outcome="accepted",
                              reason=None, observed_at=NOW - timedelta(days=40 + i))
        await repo.record("t1", source_id="src-1", event_id="old-retried", outcome="rejected",
                          reason="r", observed_at=NOW - timedelta(hours=1))
        return await repo.list_for_source(
            "t1", "src-1", limit=2,
            observed_from=NOW - sr.EVALUATION_WINDOW, observed_through=NOW,
        )

    rows = asyncio.run(seed())
    assert [row["event_id"] for row in rows] == ["old-retried"]
