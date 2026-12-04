"""Record a tenant operator's risk intervention decision for an exact subject.

``RiskInterventionRepository`` is the append-only intervention authority that
Risk360 reads (``interventions`` / ``audit_history``) and that a risk action
dispatch validates (``validate_current_risk_decision``). This is its decision
producer: an authenticated operator proposes, approves, rejects or withdraws
one intervention on a subject that already has a persisted risk assessment.

What the record proves, and what it does not:

* the decision is grounded on the subject's latest persisted RiskAssessment
  (with findings), read server side for the exact tenant and subject; the
  caller never supplies that evidence;
* the actor is the authenticated principal of the request, never a body field;
  the record attests who asked, not that they held authority to act;
* a decision never executes anything. Execution goes through action dispatch,
  which checks this record is the current approved decision.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any, Optional

from intelligence.risk360.contracts import (
    EvidenceRef,
    RiskInterventionDecisionState,
    RiskInterventionRecord,
    RiskInterventionType,
)
from intelligence.risk360.store import (
    RiskAssessmentRepository,
    RiskInterventionRepository,
)
from shared.contracts_models.epistemic import EpistemicStatus

SOURCE_SYSTEM = "aether.risk_interventions.api"
#: Decisions that commit the tenant to (or against) an intervention.
ADMIN_DECISION_STATES = frozenset({"approved", "rejected"})
#: Same bound Risk360 reads with; a larger history is not chosen from.
MAX_ASSESSMENT_SCAN = 50
MAX_INTERVENTION_SCAN = 500


class InterventionDecisionRejected(ValueError):
    """The decision cannot be recorded for this subject (caller-fixable)."""


class InterventionDecisionConflict(ValueError):
    """The idempotency key or intervention id already names a different decision."""


def _digest(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:32]


async def _grounding_assessment(
    tenant_id: str, subject_kind: str, subject_id: str, repo: Any,
) -> dict[str, Any]:
    rows = await repo.list_by_subject(
        tenant_id, subject_kind, subject_id, limit=MAX_ASSESSMENT_SCAN + 1,
    )
    if len(rows) > MAX_ASSESSMENT_SCAN:
        raise InterventionDecisionRejected("risk assessment history exceeds the supported bound")
    scoped = [
        row for row in rows
        if isinstance(row, dict)
        and row.get("tenant_id") == tenant_id
        and row.get("subject_kind") == subject_kind
        and row.get("subject_id") == subject_id
        and isinstance(row.get("assessment_id"), str) and row["assessment_id"]
    ]
    if len(scoped) != len(rows) or not scoped:
        raise InterventionDecisionRejected(
            "a persisted risk assessment for this exact subject is required"
        )
    latest = max(scoped, key=lambda row: str(row.get("assessed_at") or ""))
    if str(latest.get("claim_state") or "").lower() == EpistemicStatus.UNKNOWN.value:
        raise InterventionDecisionRejected(
            "the subject's latest risk assessment records no findings"
        )
    return latest


async def record_intervention_decision(
    *,
    tenant: Any,
    subject_kind: str,
    subject_id: str,
    intervention_type: RiskInterventionType,
    decision_state: RiskInterventionDecisionState,
    label: str,
    reversible: bool,
    requires_confirmation: bool,
    idempotency_key: str,
    intervention_id: Optional[str] = None,
    now: Optional[datetime] = None,
    assessments: Any = None,
    interventions: Any = None,
) -> tuple[RiskInterventionRecord, bool]:
    """Append one decision record; returns ``(record, replayed)``."""
    tenant_id = tenant.tenant_id
    if decision_state in ADMIN_DECISION_STATES:
        tenant.require_permission("admin")
    else:
        tenant.require_permission("write")
    if not all(isinstance(v, str) and v.strip()
               for v in (subject_kind, subject_id, label, idempotency_key)):
        raise InterventionDecisionRejected("subject, label and idempotency_key are required")
    # The stored record keeps the stripped label; compare replays on the same value.
    label = label.strip()

    assessments = assessments or RiskAssessmentRepository()
    interventions = interventions or RiskInterventionRepository()
    record_id = f"rid_{_digest(tenant_id, idempotency_key)}"
    intervention_id = intervention_id or f"riv_{_digest(tenant_id, 'intervention', idempotency_key)}"
    requested = {
        "intervention_id": intervention_id, "subject_kind": subject_kind,
        "subject_id": subject_id, "intervention_type": intervention_type,
        "decision_state": decision_state, "label": label,
        "reversible": reversible, "requires_confirmation": requires_confirmation,
    }

    existing = await interventions.get(tenant_id, record_id)
    if existing is not None:
        if {key: getattr(existing, key) for key in requested} != requested:
            raise InterventionDecisionConflict("idempotency_key already names a different decision")
        return existing, True

    history = await interventions.list_for_subject(
        tenant_id, subject_kind, subject_id, as_of=None, limit=MAX_INTERVENTION_SCAN,
    )
    if not history.complete:
        raise InterventionDecisionRejected("intervention history for this subject is incomplete")
    prior = [row for row in history.records if row.intervention_id == intervention_id]
    if any(row.intervention_type != intervention_type for row in prior):
        raise InterventionDecisionConflict("intervention_id names a different intervention type")

    assessment = await _grounding_assessment(tenant_id, subject_kind, subject_id, assessments)
    at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    actor_id = tenant.user_id or tenant.tenant_id
    record = RiskInterventionRecord(
        record_id=record_id,
        intervention_id=intervention_id,
        tenant_id=tenant_id,
        subject_kind=subject_kind,
        subject_id=subject_id,
        intervention_type=intervention_type,
        label=label,
        record_kind="decision",
        decision_state=decision_state,
        requires_confirmation=requires_confirmation,
        reversible=reversible,
        actor_kind="human" if tenant.user_id else "service",
        actor_id=actor_id,
        actor_evidence_refs=[EvidenceRef(
            id=f"{getattr(tenant, 'credential_class', 'legacy')}:{actor_id}",
            type="annotation",
            source="aether.auth.authenticated_request",
            observedAt=at.isoformat(),
        )],
        evidence_refs=[EvidenceRef(
            id=assessment["assessment_id"],
            type="model_output",
            source="risk360.risk_assessments",
            observedAt=str(assessment.get("assessed_at") or "") or None,
            uri=f"store://risk_assessments/{assessment['assessment_id']}",
        )],
        observed_at=at,
        effective_at=at,
        recorded_at=at,
        claim_state=EpistemicStatus.OBSERVED,
        source_system=SOURCE_SYSTEM,
        source_record_id=record_id,
    )
    return await interventions.create(record), False


__all__ = [
    "ADMIN_DECISION_STATES",
    "InterventionDecisionConflict",
    "InterventionDecisionRejected",
    "SOURCE_SYSTEM",
    "record_intervention_decision",
]
