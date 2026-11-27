"""Risk360 assessment producer: a subject's signals become a persisted assessment.

Risk360, Profile360, Agent360, Account360, Communications360 and Signals360
render risk only from a persisted exact-subject ``RiskAssessment``. Before this
producer, tenant subjects had signal adapters (behavioral scan, device risk,
geo, trust, fraud, agent behavior) but nothing that turned a subject's signals
into an assessment, except the agent behavior job and the fraud projection.

:func:`assess_subject_signals` is the one write path for everything else: it
merges the subject's persisted ``RiskSignal`` rows with newly produced ones
(deduplicated on the content-derived ``signal_id``), runs the deterministic
:func:`~intelligence.risk360.pipeline.compute_assessment`, and persists the run,
the assessment and the new signals through
:func:`~intelligence.risk360.pipeline.persist_assessment`. Nothing is
fabricated: a subject with no signals gets no assessment, and uncalibrated
signals keep ``score=None`` (the pipeline never promotes them to scores).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional, Sequence

from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.risk360.assessment_producer")

#: Persisted signals read per subject when re-assessing. A subject with more is
#: assessed on the newest page and the read is reported truncated.
MAX_SUBJECT_SIGNALS = 200


async def assess_subject_signals(
    *,
    tenant_id: str,
    subject_kind: str,
    subject_id: str,
    new_signals: Sequence[Any] = (),
    observed_at: Optional[datetime] = None,
) -> Optional[dict[str, Any]]:
    """Assess one subject from its persisted plus new signals; persist the result.

    Returns a small summary (assessment id, signal count, whether the persisted
    read was truncated) or ``None`` when the subject has no signals at all.
    """
    from intelligence.risk360.contracts import RiskSignal
    from intelligence.risk360.pipeline import compute_assessment, persist_assessment
    from intelligence.risk360.store import RiskSignalRepository

    if not tenant_id or not subject_kind or not subject_id:
        return None
    fresh: list[RiskSignal] = []
    for signal in new_signals:
        candidate = signal if isinstance(signal, RiskSignal) else RiskSignal.model_validate(signal)
        if (candidate.tenant_id, candidate.subject_kind, candidate.subject_id) != (
            tenant_id, subject_kind, subject_id,
        ):
            raise ValueError("a new signal names a different tenant or subject")
        fresh.append(candidate)

    rows = await RiskSignalRepository().list_by_subject(
        tenant_id, subject_kind, subject_id, limit=MAX_SUBJECT_SIGNALS + 1,
    )
    truncated = len(rows) > MAX_SUBJECT_SIGNALS
    merged: dict[str, RiskSignal] = {}
    for row in rows[:MAX_SUBJECT_SIGNALS]:
        try:
            stored = RiskSignal.model_validate({k: v for k, v in row.items() if not k.startswith("_")})
        except Exception:  # noqa: BLE001 - an unreadable stored row is skipped, never guessed
            metrics.increment("risk_assessment_producer_signal_unreadable")
            continue
        if (stored.tenant_id, stored.subject_kind, stored.subject_id) == (tenant_id, subject_kind, subject_id):
            merged[stored.signal_id] = stored
    for signal in fresh:
        merged[signal.signal_id] = signal
    if not merged:
        return None

    signals = sorted(merged.values(), key=lambda s: s.signal_id)
    result = compute_assessment(
        tenant_id=tenant_id, subject_kind=subject_kind, subject_id=subject_id,
        signals=signals, observed_at=observed_at or datetime.now(timezone.utc),
    )
    await persist_assessment(result, tenant_id=tenant_id, signals=fresh)
    metrics.increment("risk_assessment_producer_persisted", labels={"subject_kind": subject_kind})
    return {
        "assessment_id": result.assessment.assessment_id,
        "subject": {"kind": subject_kind, "id": subject_id},
        "signal_count": len(signals),
        "persisted_signal_read_truncated": truncated,
    }


async def assess_behavioral_scan(
    *, tenant_id: str, entity_id: str, scan: Any,
) -> Optional[dict[str, Any]]:
    """Feed one behavioral scan into the entity's Risk360 assessment.

    Each computed behavioral family becomes a derived, uncalibrated RiskSignal
    (``signal_from_behavioral_scan``); the entity is then re-assessed. Failures
    are logged and never fail the scan itself.
    """
    from intelligence.risk360.signals import signal_from_behavioral_scan

    try:
        signals = signal_from_behavioral_scan(
            scan, subject_kind="entity", subject_id=entity_id, tenant_id=tenant_id,
        )
        if not signals:
            return None
        return await assess_subject_signals(
            tenant_id=tenant_id, subject_kind="entity", subject_id=entity_id, new_signals=signals,
        )
    except Exception as exc:  # noqa: BLE001 - risk bookkeeping never fails the scan
        metrics.increment("risk_assessment_producer_failed", labels={"source": "behavioral_scan"})
        logger.warning("behavioral scan risk assessment failed: %s", type(exc).__name__)
        return None


__all__ = ["MAX_SUBJECT_SIGNALS", "assess_behavioral_scan", "assess_subject_signals"]
