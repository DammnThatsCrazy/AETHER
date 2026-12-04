"""A provider hard bounce on a bound recipient is observed communication risk."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from intelligence.risk360 import assessment_producer
from intelligence.risk360.signals import (
    RECIPIENT_HARD_BOUNCE_DIMENSION,
    RECIPIENT_HARD_BOUNCE_SOURCE,
    signal_from_recipient_hard_bounce,
)
from shared.contracts_models.epistemic import EpistemicStatus

TENANT = "tenant-bounce"


def _fact(**overrides):
    row = {
        "tenant_id": TENANT, "fact_id": "fact-1", "source_event_type": "email_bounced",
        "bounce_type": "hard", "recipient_entity_id": "ent-1",
        "recipient_identity_binding_id": "bind-1", "occurred_at": "2026-11-26T08:00:05+00:00",
    }
    row.update(overrides)
    return row


def test_hard_bounce_is_unscored_observed_communication_risk_on_the_recipient():
    [signal] = signal_from_recipient_hard_bounce(_fact(), tenant_id=TENANT)
    assert (signal.subject_kind, signal.subject_id) == ("entity", "ent-1")
    assert signal.risk_dimension == RECIPIENT_HARD_BOUNCE_DIMENSION == "communication"
    assert signal.source == RECIPIENT_HARD_BOUNCE_SOURCE
    assert signal.claim_state == EpistemicStatus.OBSERVED
    assert signal.score is None
    assert {ref.uri for ref in signal.evidence_refs} == {
        "store://silver_comms_facts/fact-1", "store://comms_provider_identities/bind-1",
    }


@pytest.mark.parametrize("overrides", [
    {"bounce_type": "soft"}, {"bounce_type": None}, {"source_event_type": "email_delivered"},
    {"recipient_identity_binding_id": None},  # an unverified (SDK-asserted) recipient
    {"recipient_entity_id": None}, {"fact_id": None}, {"tenant_id": "other"},
])
def test_only_a_persisted_hard_bounce_on_a_bound_recipient_counts(overrides):
    assert signal_from_recipient_hard_bounce(_fact(**overrides), tenant_id=TENANT) == []


@pytest.mark.asyncio
async def test_silver_results_assess_only_comms_hard_bounces(monkeypatch):
    calls = []

    async def fake_assess(**kwargs):
        calls.append(kwargs)
        return {"assessment_id": "a"}

    monkeypatch.setattr(assessment_producer, "assess_subject_signals", fake_assess)
    results = [
        SimpleNamespace(table="silver_comms_facts", rows=[_fact(), _fact(fact_id="f2", bounce_type="soft")]),
        SimpleNamespace(table="silver_revenue_facts", rows=[_fact(fact_id="f3")]),
    ]
    assert await assessment_producer.assess_recipients_for_silver_results(results) == 1
    [call] = calls
    assert (call["subject_kind"], call["subject_id"]) == ("entity", "ent-1")


@pytest.mark.asyncio
async def test_a_risk_outage_never_raises(monkeypatch):
    async def broken(**_):
        raise RuntimeError("down")

    monkeypatch.setattr(assessment_producer, "assess_subject_signals", broken)
    results = [SimpleNamespace(table="silver_comms_facts", rows=[_fact()])]
    assert await assessment_producer.assess_recipients_for_silver_results(results) == 0
