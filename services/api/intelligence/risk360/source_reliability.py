"""Source reliability: a source's ingestion outcomes become a recorded evaluation.

The gateway stamps each observation with an ingress credential class
(``provenance.source_trust``); that says how a record arrived, not whether the
source behaves well. This module records what happened to every record a
rights-admitted source delivered through the provider bridge (accepted into
Bronze, rejected by the ingress decision, or a duplicate of an earlier
delivery) and evaluates the source from those outcomes over a rolling window:

* ``source_ingestion_outcomes`` holds one row per (tenant, source, event,
  outcome). An event accepted once and re-delivered later has one
  ``accepted`` and one ``duplicate`` row; further retries replace that
  ``duplicate`` row, so retries never inflate the counts.
* ``source_reliability_evaluations`` holds the latest evaluation per
  (tenant, source): the window, the per-outcome counts, the open poisoning
  evidence count, the classification and the outcome rows it was computed
  from.

The classification is a deterministic rule on observed shares, never a
reputation score: ``unreliable`` with any open poisoning evidence or more than
25% rejected, ``degraded`` above 5% rejected or above 50% duplicates,
``reliable`` otherwise. Fewer than :data:`MIN_EVALUATED_OUTCOMES` outcomes in
the window records ``insufficient_evidence``, which Risk360 does not treat as
an evaluation. Records rejected before rights admission (no source id) are not
attributable to a source and are not counted.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional

from repositories.repos import TenantOwnedRepository
from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.risk360.source_reliability")

OUTCOMES_TABLE = "source_ingestion_outcomes"
EVALUATIONS_TABLE = "source_reliability_evaluations"
EVALUATOR_VERSION = "source_ingestion_outcomes/1"
OUTCOMES = ("accepted", "duplicate", "rejected")
#: Rolling window an evaluation covers.
EVALUATION_WINDOW = timedelta(days=30)
#: Outcome rows read per evaluation; a source with more in the window is
#: evaluated as truncated (the counts cover the newest rows only).
MAX_EVALUATED_OUTCOMES = 1000
#: Outcomes needed in the window before a classification is recorded.
MIN_EVALUATED_OUTCOMES = 3
#: Outcome rows cited as evidence on an evaluation (newest first).
MAX_EVIDENCE_OUTCOMES = 50
REJECTED_DEGRADED_SHARE = 0.05
REJECTED_UNRELIABLE_SHARE = 0.25
DUPLICATE_DEGRADED_SHARE = 0.5


def _digest(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:32]


def _instant(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    return parsed if parsed.tzinfo is not None else None


class SourceIngestionOutcomeRepository(TenantOwnedRepository):
    """One row per (tenant, source, event, outcome): what ingestion did with it."""

    def __init__(self) -> None:
        super().__init__(OUTCOMES_TABLE)

    async def record(
        self,
        tenant_id: str,
        *,
        source_id: str,
        event_id: str,
        outcome: str,
        reason: Optional[str],
        observed_at: datetime,
    ) -> dict[str, Any]:
        if not tenant_id or not source_id or not event_id:
            raise ValueError("a source ingestion outcome needs a tenant, source and event")
        if outcome not in OUTCOMES:
            raise ValueError(f"unknown ingestion outcome {outcome!r}")
        if observed_at.tzinfo is None:
            raise ValueError("observed_at must carry a timezone")
        record_id = f"src_out_{_digest(tenant_id, source_id, event_id, outcome)}"
        return await self.upsert(
            record_id,
            {
                "outcome_id": record_id,
                "tenant_id": tenant_id,
                "source_id": source_id,
                "event_id": event_id,
                "outcome": outcome,
                "reason": reason,
                "observed_at": observed_at.astimezone(timezone.utc).isoformat(),
            },
            tenant_id,
        )

    async def list_for_source(
        self,
        tenant_id: str,
        source_id: str,
        *,
        limit: int,
        observed_from: Optional[datetime] = None,
        observed_through: Optional[datetime] = None,
    ) -> list[dict[str, Any]]:
        """Newest-observed outcomes for one source, window applied before the cap.

        ``record`` refreshes ``observed_at`` on a retried outcome while keeping
        the row's ``created_at``, so the read orders by observation time (not
        creation) and filters the evaluation window first; otherwise expired
        rows could fill the page and hide current outcomes.
        """
        lower = observed_from.astimezone(timezone.utc) if observed_from else None
        upper = observed_through.astimezone(timezone.utc) if observed_through else None
        pool = await self._ensure_pool()
        if pool is None:
            candidates = []
            for row in self._store.values():
                if not (
                    isinstance(row, dict)
                    and row.get("tenant_id") == tenant_id
                    and row.get("source_id") == source_id
                ):
                    continue
                observed = _instant(row.get("observed_at"))
                if observed is None:
                    continue
                if (lower and observed < lower) or (upper and observed > upper):
                    continue
                candidates.append((observed, str(row.get("outcome_id") or ""), row))
            candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
            return [dict(row) for _, _, row in candidates[:limit]]
        await self._ensure_table()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                f"""SELECT data FROM {OUTCOMES_TABLE}
                   WHERE tenant_id = $1
                     AND data->>'source_id' = $2
                     AND ($3::timestamptz IS NULL OR (data->>'observed_at')::timestamptz >= $3)
                     AND ($4::timestamptz IS NULL OR (data->>'observed_at')::timestamptz <= $4)
                   ORDER BY (data->>'observed_at')::timestamptz DESC, id DESC
                   LIMIT $5""",
                tenant_id,
                source_id,
                lower,
                upper,
                limit,
            )
        out: list[dict[str, Any]] = []
        for record in rows:
            data = record["data"]
            if isinstance(data, str):
                data = json.loads(data)
            if (
                isinstance(data, dict)
                and data.get("tenant_id") == tenant_id
                and data.get("source_id") == source_id
            ):
                out.append(data)
        return out


class SourceReliabilityEvaluationRepository(TenantOwnedRepository):
    """The latest reliability evaluation per (tenant, source)."""

    def __init__(self) -> None:
        super().__init__(EVALUATIONS_TABLE)

    @staticmethod
    def evaluation_id(tenant_id: str, source_id: str) -> str:
        return f"src_rel_{_digest(tenant_id, source_id)}"

    async def put(self, tenant_id: str, evaluation: dict[str, Any]) -> dict[str, Any]:
        return await self.upsert(evaluation["evaluation_id"], evaluation, tenant_id)

    async def latest(self, tenant_id: str, source_id: str) -> Optional[dict[str, Any]]:
        row = await self.for_tenant(tenant_id).find_by_id(
            self.evaluation_id(tenant_id, source_id)
        )
        if (
            isinstance(row, dict)
            and row.get("tenant_id") == tenant_id
            and row.get("source_id") == source_id
        ):
            return row
        return None


def classify(
    counts: dict[str, int], *, open_poisoning: int
) -> str:
    total = sum(counts.get(outcome, 0) for outcome in OUTCOMES)
    if total < MIN_EVALUATED_OUTCOMES:
        return "insufficient_evidence"
    rejected_share = counts.get("rejected", 0) / total
    duplicate_share = counts.get("duplicate", 0) / total
    if open_poisoning > 0 or rejected_share > REJECTED_UNRELIABLE_SHARE:
        return "unreliable"
    if rejected_share > REJECTED_DEGRADED_SHARE or duplicate_share > DUPLICATE_DEGRADED_SHARE:
        return "degraded"
    return "reliable"


async def _open_poisoning_count(tenant_id: str, source_id: str) -> int:
    """Open or acknowledged poisoning evidence recorded against the source."""
    from intelligence.risk360.store import RiskPoisoningEvidenceRepository

    read = await RiskPoisoningEvidenceRepository().list_for_subject(
        tenant_id, "source", source_id, source_id=source_id, as_of=None, limit=200,
    )
    return sum(1 for record in read.records if record.status in {"open", "acknowledged"})


async def evaluate_source_reliability(
    tenant_id: str, source_id: str, *, now: Optional[datetime] = None
) -> Optional[dict[str, Any]]:
    """Evaluate one source from its ingestion outcomes; persist and return it."""
    if not tenant_id or not source_id:
        return None
    evaluated_at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    window_start = evaluated_at - EVALUATION_WINDOW
    rows = await SourceIngestionOutcomeRepository().list_for_source(
        tenant_id,
        source_id,
        limit=MAX_EVALUATED_OUTCOMES + 1,
        observed_from=window_start,
        observed_through=evaluated_at,
    )
    truncated = len(rows) > MAX_EVALUATED_OUTCOMES
    in_window: list[tuple[datetime, dict[str, Any]]] = []
    for row in rows[:MAX_EVALUATED_OUTCOMES]:
        observed_at = _instant(row.get("observed_at"))
        if (
            observed_at is None
            or row.get("outcome") not in OUTCOMES
            or not isinstance(row.get("outcome_id"), str)
            or observed_at < window_start
            or observed_at > evaluated_at
        ):
            continue
        in_window.append((observed_at, row))
    in_window.sort(key=lambda item: (item[0], item[1]["outcome_id"]), reverse=True)
    counts = {outcome: 0 for outcome in OUTCOMES}
    rejection_reasons: dict[str, int] = {}
    for _, row in in_window:
        counts[row["outcome"]] += 1
        if row["outcome"] == "rejected":
            reason = str(row.get("reason") or "unspecified")
            rejection_reasons[reason] = rejection_reasons.get(reason, 0) + 1
    open_poisoning = await _open_poisoning_count(tenant_id, source_id)
    classification = classify(counts, open_poisoning=open_poisoning)
    evaluation = {
        "evaluation_id": SourceReliabilityEvaluationRepository.evaluation_id(tenant_id, source_id),
        "tenant_id": tenant_id,
        "source_id": source_id,
        "evaluator_version": EVALUATOR_VERSION,
        "classification": classification,
        "window_start": window_start.isoformat(),
        "window_end": evaluated_at.isoformat(),
        "evaluated_at": evaluated_at.isoformat(),
        "counts": counts,
        "rejection_reasons": rejection_reasons,
        "open_poisoning_evidence": open_poisoning,
        "outcome_read_truncated": truncated,
        "evidence_outcomes": [
            {"outcome_id": row["outcome_id"], "event_id": row.get("event_id"),
             "outcome": row["outcome"], "observed_at": observed_at.isoformat()}
            for observed_at, row in in_window[:MAX_EVIDENCE_OUTCOMES]
        ],
    }
    await SourceReliabilityEvaluationRepository().put(tenant_id, evaluation)
    if classification != "insufficient_evidence":
        from intelligence.risk360.assessment_producer import assess_subject_signals

        await assess_subject_signals(
            tenant_id=tenant_id, subject_kind="source", subject_id=source_id,
            new_signals=[source_reliability_signal(evaluation)], observed_at=evaluated_at,
        )
    metrics.increment(
        "source_reliability_evaluations_recorded", labels={"classification": classification},
    )
    return evaluation


SOURCE_RELIABILITY_SIGNAL_SOURCE = "aether.source_reliability"


def evaluation_evidence_refs(evaluation: dict[str, Any]) -> list[Any]:
    """The outcome rows an evaluation was computed from, as EvidenceRefs."""
    from graph.operational_intelligence.models import EvidenceRef

    return [
        EvidenceRef(
            id=row["outcome_id"],
            type="event",
            source=OUTCOMES_TABLE,
            observedAt=row.get("observed_at"),
            uri=f"store://{OUTCOMES_TABLE}/{row['outcome_id']}",
        )
        for row in evaluation.get("evidence_outcomes") or []
        if isinstance(row, dict) and isinstance(row.get("outcome_id"), str)
    ]


def source_reliability_signal(evaluation: dict[str, Any]) -> Any:
    """The evaluation as one derived ``data_quality`` RiskSignal on the source.

    The id is stable per (tenant, source), so a re-evaluation replaces the
    earlier signal. ``value`` is the measured rejected share; ``score`` stays
    None because the rule is not a calibrated probability.
    """
    from intelligence.risk360.contracts import RiskSignal
    from shared.contracts_models.epistemic import EpistemicStatus

    counts = evaluation["counts"]
    total = sum(counts.values())
    return RiskSignal(
        signal_id=f"rsk_srcrel_{_digest(evaluation['tenant_id'], evaluation['source_id'])[:24]}",
        tenant_id=evaluation["tenant_id"],
        subject_kind="source",
        subject_id=evaluation["source_id"],
        risk_dimension="data_quality",
        claim_state=EpistemicStatus.DERIVED,
        evidence_refs=evaluation_evidence_refs(evaluation),
        source=SOURCE_RELIABILITY_SIGNAL_SOURCE,
        detector_version=f"{EVALUATOR_VERSION}:{evaluation['classification']}",
        observed_at=_instant(evaluation["evaluated_at"]),
        value=(counts.get("rejected", 0) / total) if total else None,
    )


async def record_outcomes_and_evaluate(
    tenant_id: str,
    outcomes: Iterable[tuple[str, str, str, Optional[str]]],
    *,
    observed_at: Optional[datetime] = None,
) -> int:
    """Record ``(source_id, event_id, outcome, reason)`` rows, then re-evaluate
    each source touched. Returns the number of sources evaluated. Failures are
    logged and counted, never raised: reliability bookkeeping never fails
    ingestion."""
    at = observed_at or datetime.now(timezone.utc)
    sources: set[str] = set()
    repository = SourceIngestionOutcomeRepository()
    try:
        for source_id, event_id, outcome, reason in outcomes:
            if not source_id or not event_id:
                continue
            await repository.record(
                tenant_id, source_id=source_id, event_id=event_id, outcome=outcome,
                reason=reason, observed_at=at,
            )
            sources.add(source_id)
        for source_id in sorted(sources):
            await evaluate_source_reliability(tenant_id, source_id, now=at)
    except Exception as exc:  # noqa: BLE001 - never fail ingestion on bookkeeping
        metrics.increment("source_reliability_bookkeeping_failed")
        logger.warning("source reliability bookkeeping failed: %s", type(exc).__name__)
        return 0
    return len(sources)


__all__ = [
    "EVALUATOR_VERSION",
    "MIN_EVALUATED_OUTCOMES",
    "SourceIngestionOutcomeRepository",
    "SourceReliabilityEvaluationRepository",
    "classify",
    "evaluate_source_reliability",
    "record_outcomes_and_evaluate",
]
