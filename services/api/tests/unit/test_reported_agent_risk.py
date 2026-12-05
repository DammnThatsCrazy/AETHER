"""A tenant-reported agent risk signal is observed agentic risk on that agent."""

from __future__ import annotations

import pytest

from intelligence.risk360 import assessment_producer
from intelligence.risk360.signals import REPORTED_AGENT_RISK_SOURCE, signal_from_reported_agent_risk
from shared.contracts_models.epistemic import EpistemicStatus

TENANT = "tenant-agent-risk"


def _record(**overrides):
    row = {
        "signal_id": "obs-1", "tenant_id": TENANT, "agent_id": "agent-7",
        "risk_level": "high", "reason_codes": ["x"], "policy_flags": ["review"],
        "detected_at": "2026-11-30T10:00:00+00:00",
    }
    row.update(overrides)
    return row


def test_a_report_is_unscored_observed_agentic_risk_citing_the_row():
    [signal] = signal_from_reported_agent_risk(_record(), tenant_id=TENANT)
    assert (signal.subject_kind, signal.subject_id) == ("agent", "agent-7")
    assert signal.risk_dimension == "agentic"
    assert signal.source == REPORTED_AGENT_RISK_SOURCE
    assert signal.claim_state == EpistemicStatus.OBSERVED
    assert signal.score is None  # the reported level is never turned into a score
    assert signal.observed_at.isoformat() == "2026-11-30T10:00:00+00:00"
    [ref] = signal.evidence_refs
    assert (ref.id, ref.type, ref.source) == ("obs-1", "event", "obs_agent_risk_signals")
    assert ref.uri == "store://obs_agent_risk_signals/obs-1"


def test_the_signal_id_is_deterministic():
    a = signal_from_reported_agent_risk(_record(), tenant_id=TENANT)
    b = signal_from_reported_agent_risk(_record(), tenant_id=TENANT)
    assert a[0].signal_id == b[0].signal_id


@pytest.mark.parametrize("overrides, tenant", [
    ({"tenant_id": "other"}, TENANT),
    ({"agent_id": None}, TENANT),
    ({"signal_id": ""}, TENANT),
    ({}, ""),
])
def test_foreign_or_incomplete_rows_yield_nothing(overrides, tenant):
    assert signal_from_reported_agent_risk(_record(**overrides), tenant_id=tenant) == []


@pytest.mark.asyncio
async def test_the_producer_assesses_the_exact_agent(monkeypatch):
    calls = []

    async def fake_assess(**kwargs):
        calls.append(kwargs)
        return {"assessment_id": "a"}

    monkeypatch.setattr(assessment_producer, "assess_subject_signals", fake_assess)
    assert await assessment_producer.assess_reported_agent_risk(tenant_id=TENANT, record=_record())
    [call] = calls
    assert (call["subject_kind"], call["subject_id"]) == ("agent", "agent-7")
    assert call["new_signals"][0].source == REPORTED_AGENT_RISK_SOURCE


@pytest.mark.asyncio
async def test_the_producer_never_raises(monkeypatch):
    async def boom(**kwargs):
        raise RuntimeError("store down")

    monkeypatch.setattr(assessment_producer, "assess_subject_signals", boom)
    assert await assessment_producer.assess_reported_agent_risk(tenant_id=TENANT, record=_record()) is None
