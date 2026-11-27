"""Risk360 assessment producer: a subject's signals become a persisted assessment."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("AETHER_ENV", "local")

from intelligence.risk360.assessment_producer import (  # noqa: E402
    assess_behavioral_scan,
    assess_subject_signals,
)
from intelligence.risk360.signals import signal_from_behavioral_scan  # noqa: E402
from intelligence.risk360.store import RiskAssessmentRepository, RiskSignalRepository  # noqa: E402

SCAN = {
    "entity_id": "ent-producer-1", "signals_computed": 2, "scanned_at": "2026-11-26T12:00:00Z",
    "signals": {"intent_residue": {"confidence": 0.6}, "wallet_friction": {"confidence": 0.4},
                "sequence_scars": None},
}


@pytest.mark.asyncio
async def test_a_scan_persists_an_assessment_and_its_signals():
    summary = await assess_behavioral_scan(tenant_id="t-producer-1", entity_id="ent-producer-1", scan=SCAN)
    assert summary and summary["signal_count"] == 2 and not summary["persisted_signal_read_truncated"]
    stored = await RiskAssessmentRepository().get_scoped("t-producer-1", summary["assessment_id"])
    assert stored and stored["subject_id"] == "ent-producer-1"
    signals = await RiskSignalRepository().list_by_subject("t-producer-1", "entity", "ent-producer-1")
    assert len(signals) == 2 and all(row.get("score") is None for row in signals)


@pytest.mark.asyncio
async def test_reassessing_merges_persisted_signals_without_duplicates():
    first = await assess_behavioral_scan(tenant_id="t-producer-2", entity_id="ent-producer-1", scan=SCAN)
    again = await assess_subject_signals(tenant_id="t-producer-2", subject_kind="entity", subject_id="ent-producer-1")
    assert again["signal_count"] == first["signal_count"] == 2


@pytest.mark.asyncio
async def test_no_signals_means_no_assessment():
    assert await assess_subject_signals(tenant_id="t-producer-3", subject_kind="entity", subject_id="nobody") is None
    assert await assess_behavioral_scan(tenant_id="t-producer-3", entity_id="nobody",
                                        scan={"signals": {}, "scanned_at": "2026-11-26T12:00:00Z"}) is None


@pytest.mark.asyncio
async def test_a_signal_for_another_tenant_or_subject_is_refused():
    foreign = signal_from_behavioral_scan(SCAN, subject_kind="entity", subject_id="someone-else", tenant_id="t-x")
    with pytest.raises(ValueError):
        await assess_subject_signals(tenant_id="t-producer-4", subject_kind="entity",
                                     subject_id="ent-producer-1", new_signals=foreign)
