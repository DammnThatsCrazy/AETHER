"""Recommendation family registration + suggestion adapter mapping."""

from __future__ import annotations

import dataclasses
import os

import pytest

os.environ.setdefault("AETHER_ENV", "local")

from config.settings import settings  # noqa: E402
from intelligence.intelligence.recommendation_families.ai_outcome_efficiency import (  # noqa: E402
    AIOutcomeEfficiencyRecommendationFamily,
)
from intelligence.intelligence.recommendation_families.base import (  # noqa: E402
    RecommendationGenerationContext,
)
from intelligence.intelligence.recommendation_families.registry import (  # noqa: E402
    RecommendationFamilyRegistry,
)


def _finding(**overrides):
    base = {
        "detector": "retry_waste",
        "tenant_id": "t-fam",
        "severity": "high",
        "title": "Retry waste on prov/model",
        "description": "3 of 5 invocations were retried.",
        "evidence_refs": ["inv-1", "inv-2", "inv-3"],
        "estimated_monthly_waste": {"USD": 60.0},
        "candidate_action": "Investigate the failure/retry causes.",
    }
    base.update(overrides)
    return base


def _context(findings):
    return RecommendationGenerationContext.from_signals(
        "t-fam", entity_id="entity-1",
        signals={"ai_efficiency_findings": findings},
    )


@pytest.fixture()
def recommendations_on(monkeypatch):
    patched = dataclasses.replace(
        settings.ai_economics, enabled=True, recommendations_enabled=True,
    )
    monkeypatch.setattr(settings, "ai_economics", patched)


@pytest.fixture()
def recommendations_off(monkeypatch):
    patched = dataclasses.replace(
        settings.ai_economics, enabled=True, recommendations_enabled=False,
    )
    monkeypatch.setattr(settings, "ai_economics", patched)


class TestRecommendationFamily:
    def test_family_registered(self):
        registry = RecommendationFamilyRegistry()
        family = registry.get("ai_outcome_efficiency")
        assert family is not None
        assert isinstance(family, AIOutcomeEfficiencyRecommendationFamily)

    def test_detect_false_when_flag_off(self, recommendations_off):
        family = AIOutcomeEfficiencyRecommendationFamily()
        assert family.detect(_context([_finding()])) is False

    def test_detect_true_with_findings_when_enabled(self, recommendations_on):
        family = AIOutcomeEfficiencyRecommendationFamily()
        assert family.detect(_context([_finding()])) is True
        assert family.detect(_context([])) is False

    def test_generate_maps_findings_to_evidence_and_actions(self, recommendations_on):
        family = AIOutcomeEfficiencyRecommendationFamily()
        findings = [
            _finding(),
            _finding(detector="cache_opportunity", severity="medium",
                     title="Low cache utilization", evidence_refs=["inv-9"]),
        ]
        recommendation = family.generate(_context(findings))
        assert recommendation.recommendation_type == "ai_outcome_efficiency"
        evidence_ids = {e.source_id for e in recommendation.evidence}
        assert "ai_efficiency:retry_waste" in evidence_ids
        assert "ai_efficiency:cache_opportunity" in evidence_ids
        action_keys = {a.action_key for a in recommendation.candidate_actions}
        assert "review_retry_waste" in action_keys
        assert "review_cache_opportunity" in action_keys
        # USD-only waste estimates sum into expected value (60 + 60)
        assert recommendation.expected_value == pytest.approx(120.0)
        assert recommendation.required_approval_level in ("standard", "elevated", "critical")
