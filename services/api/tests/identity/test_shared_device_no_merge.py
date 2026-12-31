"""Shared-device must NOT merge — Scenario B (Blueprint Iota §8.3).

A device fingerprint alone (or a shared family device) must never auto-merge
two distinct people. The veto engine and merge policy block fingerprint-only
and shared-device candidates.
"""
from __future__ import annotations

import os
import sys
import uuid

import pytest

_BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _BACKEND_ROOT not in sys.path:
    sys.path.insert(0, _BACKEND_ROOT)

from repositories.repos import reset_in_memory_stores  # noqa: E402
from identity.identity.confidence import score_signals  # noqa: E402
from identity.identity.merge_policy import MergePolicyContext, evaluate  # noqa: E402
from identity.identity.models import ConfidenceTier, IdentitySignalType  # noqa: E402
from identity.identity.veto_engine import evaluate_vetoes  # noqa: E402

TENANT = "tenant_shared_device_no_merge"


@pytest.fixture(autouse=True)
def _reset():
    reset_in_memory_stores()


def test_fingerprint_only_is_blocked():
    result = score_signals(
        matching_signal_types=[IdentitySignalType.DEVICE_FINGERPRINT],
        consent_snapshot={"purposes": {"identity": True}},
        source_tenant_id=TENANT,
        target_tenant_id=TENANT,
    )
    assert result.tier == ConfidenceTier.BLOCKED
    assert result.score == 0.0


def test_shared_device_policy_rejects():
    # Only a fingerprint signal against an existing entity → BLOCKED / REJECT
    ctx = MergePolicyContext(
        tenant_id=TENANT,
        source_tenant_id=TENANT,
        matching_signal_types=[IdentitySignalType.DEVICE_FINGERPRINT],
        consent_snapshot={"purposes": {"identity": True}},
        existing_entity_ids=["person_a"],
    )
    res = evaluate(ctx)
    assert res.decision.value in ("blocked", "reject")
    assert res.confidence_tier == ConfidenceTier.BLOCKED


@pytest.mark.asyncio
async def test_shared_device_veto_blocks_merge():
    vetoes = await evaluate_vetoes(
        tenant_id=TENANT,
        candidate_tenant_id=TENANT,
        candidate_entity_types=["person"],
        candidate_statuses=["active"],
        candidate_verified_emails=[],
        candidate_authenticated_user_ids=[],
        candidate_device_ids=["shared_device_123"],
        candidate_has_revoked_consent=False,
        candidate_is_deleted=False,
        candidate_is_suppressed=False,
        candidate_source_namespaces=[],
        current_entity_type="person",
        current_device_ids=["shared_device_123"],
        current_verified_emails=[],
        current_authenticated_user_ids=[],
    )
    assert {v.veto_type.value for v in vetoes} == {"shared_device"}

    # The merge policy refuses on its own too: a fingerprint alone never merges two entities.
    ctx = MergePolicyContext(
        tenant_id=TENANT,
        source_tenant_id=TENANT,
        matching_signal_types=[IdentitySignalType.DEVICE_FINGERPRINT],
        consent_snapshot={"purposes": {"identity": True}},
        existing_entity_ids=["person_a", "person_b"],
    )
    res = evaluate(ctx)
    assert res.decision.value != "merge"
