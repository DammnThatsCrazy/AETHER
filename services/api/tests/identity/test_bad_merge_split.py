"""Projections restate after an identity split — Scenario C (Blueprint Iota §10, §5.6)."""
from __future__ import annotations

import os
import sys
import uuid

import pytest

_BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _BACKEND_ROOT not in sys.path:
    sys.path.insert(0, _BACKEND_ROOT)

from repositories.repos import reset_in_memory_stores  # noqa: E402
from identity.identity.graph_versioner import GraphVersioner  # noqa: E402
from identity.identity.merge_ledger import MergeLedger  # noqa: E402
from identity.identity.models import ConfidenceBand, DecisionType, IdentityDecisionRecord  # noqa: E402
from replay.projections.projection_restatement_orchestrator import ProjectionRestatementOrchestrator  # noqa: E402
from shared.common.common import utc_now  # noqa: E402

TENANT = "tenant_bad_merge_split"


@pytest.fixture(autouse=True)
def _reset():
    reset_in_memory_stores()


@pytest.fixture
def graph_versioner():
    return GraphVersioner()


@pytest.fixture
def merge_ledger(graph_versioner):
    return MergeLedger(graph_versioner=graph_versioner, event_producer=None)


@pytest.fixture
def orchestrator():
    return ProjectionRestatementOrchestrator()


@pytest.mark.asyncio
async def test_split_candidate_queues_restatement(orchestrator):
    decision = IdentityDecisionRecord(
        id=str(uuid.uuid4()),
        tenant_id=TENANT,
        decision_type=DecisionType.MANUAL_SPLIT,
        candidate_source_identity_ids=["src_a"],
        candidate_canonical_entity_ids=["person_merged_bad", "person_b"],
        selected_canonical_entity_id="person_merged_bad",
        confidence=1.0,
        confidence_band=ConfidenceBand.VERY_HIGH,
        positive_evidence=[],
        negative_evidence=[{"type": "operator_report", "description": "bad merge reported"}],
        vetoes=[],
        policy_version="1.0.0",
        graph_version_before="v1",
        graph_version_after="v2",
        explanation="split bad merge — shred identity per §10",
        decided_by="operator:op_001",
        decided_at=utc_now().isoformat(),
    )
    job = await orchestrator.queue_restatement(decision)
    assert job.tenant_id == TENANT
    assert job.trigger_decision_id == decision.id
    assert job.status == "queued"
    # split must restate at least profile + journey
    from identity.identity.models import ProjectionType

    assert ProjectionType.PROFILE_360 in job.projections
    assert ProjectionType.JOURNEY in job.projections

    # Queue inspection does not execute the durable worker; no completion is
    # claimed until a registered jobs-platform handler actually runs.
    queued = await orchestrator.run_restatement(job.id)
    assert queued.status == "queued"
