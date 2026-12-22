"""An operator's intervention decision is grounded, attested and idempotent."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from intelligence.risk360.intervention_decisions import (
    InterventionDecisionConflict,
    InterventionDecisionRejected,
    record_intervention_decision,
)
from intelligence.risk360.store import RiskInterventionRead
from shared.common.common import ForbiddenError

TENANT = "tenant-a"
NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


class Assessments:
    def __init__(self, rows):
        self.rows = rows

    async def list_by_subject(self, tenant_id, kind, subject_id, limit=50):
        return [r for r in self.rows if (r["tenant_id"], r["subject_kind"], r["subject_id"])
                == (tenant_id, kind, subject_id)][:limit]


class Interventions:
    def __init__(self):
        self.rows = {}

    async def get(self, tenant_id, record_id):
        return self.rows.get((tenant_id, record_id))

    async def list_for_subject(self, tenant_id, kind, subject_id, *, as_of=None, limit=100):
        return RiskInterventionRead(records=[r for (t, _), r in self.rows.items() if t == tenant_id
                                             and (r.subject_kind, r.subject_id) == (kind, subject_id)],
                                    complete=True)

    async def create(self, record):
        self.rows[(record.tenant_id, record.record_id)] = record
        return record


def _assessment(assessment_id, assessed_at, claim_state="derived", subject_id="entity-1"):
    return {"assessment_id": assessment_id, "tenant_id": TENANT, "subject_kind": "entity",
            "subject_id": subject_id, "assessed_at": assessed_at, "claim_state": claim_state}


def _tenant(admin=False):
    perms = {"read", "write"} | ({"admin"} if admin else set())

    def require(permission):
        if permission not in perms:
            raise ForbiddenError(f"Missing permission: {permission}")

    return SimpleNamespace(tenant_id=TENANT, user_id="operator-1", credential_class="legacy",
                           require_permission=require)


def _call(tenant, assessments, interventions, **overrides):
    body = {"subject_kind": "entity", "subject_id": "entity-1",
            "intervention_type": "require_human_review", "decision_state": "proposed",
            "label": "Review this person", "reversible": True, "requires_confirmation": True,
            "idempotency_key": "decision-1"}
    body.update(overrides)
    return record_intervention_decision(tenant=tenant, now=NOW, assessments=assessments,
                                        interventions=interventions, **body)


async def test_decision_cites_the_latest_assessment_and_the_authenticated_actor() -> None:
    store = Interventions()
    record, replayed = await _call(_tenant(), Assessments([
        _assessment("ras_old", "2026-12-01T00:00:00+00:00"),
        _assessment("ras_new", "2026-12-02T00:00:00+00:00"),
    ]), store)
    assert not replayed
    assert [ref.id for ref in record.evidence_refs] == ["ras_new"]
    assert (record.actor_kind, record.actor_id) == ("human", "operator-1")
    assert record.record_kind == "decision" and record.decision_state == "proposed"
    assert record.source_record_id == record.record_id


async def test_replay_returns_the_same_record_and_a_changed_body_conflicts() -> None:
    store, assessments = Interventions(), Assessments([_assessment("ras_1", "2026-12-02T00:00:00+00:00")])
    first, _ = await _call(_tenant(), assessments, store)
    again, replayed = await _call(_tenant(), assessments, store)
    assert replayed and again.record_id == first.record_id and len(store.rows) == 1
    with pytest.raises(InterventionDecisionConflict):
        await _call(_tenant(), assessments, store, label="Something else")


async def test_approval_needs_admin_and_the_same_intervention_type() -> None:
    store, assessments = Interventions(), Assessments([_assessment("ras_1", "2026-12-02T00:00:00+00:00")])
    proposed, _ = await _call(_tenant(), assessments, store)
    with pytest.raises(ForbiddenError):
        await _call(_tenant(), assessments, store, decision_state="approved",
                    idempotency_key="decision-2", intervention_id=proposed.intervention_id)
    with pytest.raises(InterventionDecisionConflict):
        await _call(_tenant(admin=True), assessments, store, decision_state="approved",
                    idempotency_key="decision-3", intervention_id=proposed.intervention_id,
                    intervention_type="quarantine_source")
    approved, _ = await _call(_tenant(admin=True), assessments, store, decision_state="approved",
                              idempotency_key="decision-4", intervention_id=proposed.intervention_id)
    assert approved.intervention_id == proposed.intervention_id
    assert approved.decision_state == "approved"


@pytest.mark.parametrize("rows", [
    [],
    [_assessment("ras_other", "2026-12-02T00:00:00+00:00", subject_id="entity-2")],
    [_assessment("ras_empty", "2026-12-02T00:00:00+00:00", claim_state="unknown")],
])
async def test_no_grounding_assessment_records_nothing(rows) -> None:
    store = Interventions()
    with pytest.raises(InterventionDecisionRejected):
        await _call(_tenant(), Assessments(rows), store)
    assert store.rows == {}


async def test_replay_with_surrounding_label_whitespace_returns_the_stored_decision() -> None:
    store, assessments = Interventions(), Assessments([_assessment("ras_1", "2026-12-02T00:00:00+00:00")])
    first, _ = await _call(_tenant(), assessments, store, label="  Review this person ")
    again, replayed = await _call(_tenant(), assessments, store, label="  Review this person ")
    assert replayed and again.record_id == first.record_id
    assert first.label == "Review this person"
