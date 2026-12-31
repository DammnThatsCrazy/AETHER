"""Unit tests: connector taxonomy enums and descriptor validation."""
from __future__ import annotations

import pytest

from connectors.integrations.connectors.base import (
    GraphWritePolicy,
    LakeWritePolicy,
    ModelTrainingEligibility,
)


def test_lake_write_policy_values():
    assert LakeWritePolicy.NEVER.value == "never"
    assert LakeWritePolicy.TENANT_ONLY.value == "tenant_only"
    assert LakeWritePolicy.OLYMPUS_BASELINE_ELIGIBLE.value == "olympus_baseline_eligible"
    assert LakeWritePolicy.OLYMPUS_BASELINE_ALLOWED.value == "olympus_baseline_allowed"
    assert LakeWritePolicy.QUARANTINE_ONLY.value == "quarantine_only"


def test_graph_write_policy_values():
    assert GraphWritePolicy.NONE.value == "none"
    assert GraphWritePolicy.TENANT_GRAPH_ONLY.value == "tenant_graph_only"
    assert GraphWritePolicy.OLYMPUS_GRAPH_ALLOWED.value == "olympus_graph_allowed"


def test_model_training_eligibility_values():
    assert ModelTrainingEligibility.NEVER.value == "never"
    assert ModelTrainingEligibility.COMPLIANCE_REVIEW_REQUIRED.value == "compliance_review_required"
    assert ModelTrainingEligibility.OLYMPUS_ALLOWED.value == "olympus_allowed"
