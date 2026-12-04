"""An escalated or reopened support case is observed operational risk (Support360 risk)."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

os.environ.setdefault("AETHER_ENV", "local")
os.environ.setdefault("JWT_SECRET", "test-secret")

import intelligence.risk360.assessment_producer as assessment_producer  # noqa: E402
from intelligence.risk360.signals import (  # noqa: E402
    SUPPORT_CASE_ESCALATION_DIMENSION,
    SUPPORT_CASE_ESCALATION_SOURCE,
    signal_from_support_case_escalation,
)
from journeys.support360.cases import (  # noqa: E402
    SupportCaseEventInput,
    SupportCaseEventType,
    SupportCaseIngestionService,
    SupportCaseRepository,
    reset_local_support_case_store,
)
from shared.contracts_models.epistemic import EpistemicStatus  # noqa: E402

TENANT = "tenant-esc"
CONNECTION = "connection-esc"
AT = datetime(2026, 11, 22, 12, 2, tzinfo=timezone.utc)


def _event_row(**overrides):
    row = {
        "event_type": "support_case_escalated",
        "source_event_id": "evt-esc",
        "evidence_refs": [
            {"id": "evt-esc", "type": "event", "source": "desk",
             "uri": "provider-event://connection-esc/evt-esc"},
            {"id": CONNECTION, "type": "entity", "source": "provider_connections",
             "uri": f"store://provider_connections/{CONNECTION}"},
        ],
    }
    row.update(overrides)
    return row


def test_escalation_is_unscored_observed_operational_risk_on_the_case():
    [signal] = signal_from_support_case_escalation(
        _event_row(), tenant_id=TENANT, case_id="case-1", observed_at=AT,
    )
    assert (signal.subject_kind, signal.subject_id) == ("support_case", "case-1")
    assert signal.risk_dimension == SUPPORT_CASE_ESCALATION_DIMENSION == "operational"
    assert signal.source == SUPPORT_CASE_ESCALATION_SOURCE
    assert signal.claim_state == EpistemicStatus.OBSERVED
    assert signal.score is None
    assert {ref.id for ref in signal.evidence_refs} == {"evt-esc", CONNECTION}


def test_reopen_is_also_observed_and_ids_are_stable():
    first = signal_from_support_case_escalation(
        _event_row(event_type="support_case_reopened"), tenant_id=TENANT, case_id="case-1",
    )
    again = signal_from_support_case_escalation(
        _event_row(event_type="support_case_reopened"), tenant_id=TENANT, case_id="case-1",
    )
    assert len(first) == 1 and first[0].signal_id == again[0].signal_id
    assert first[0].detector_version == "support_case_reopened/1"


@pytest.mark.parametrize("overrides", [
    {"event_type": "support_case_resolved"},
    {"event_type": "support_case_created"},
    {"source_event_id": ""},
    {"evidence_refs": []},
    # The provider event the signal cites must be this exact event.
    {"evidence_refs": [{"id": "other", "type": "event", "source": "desk", "uri": "x://y"}]},
])
def test_other_events_or_missing_provider_evidence_yield_nothing(overrides):
    assert signal_from_support_case_escalation(
        _event_row(**overrides), tenant_id=TENANT, case_id="case-1",
    ) == []


def test_no_tenant_or_case_yields_nothing():
    assert signal_from_support_case_escalation(_event_row(), tenant_id="", case_id="c") == []
    assert signal_from_support_case_escalation(_event_row(), tenant_id=TENANT, case_id="") == []


class _Connections:
    async def find(self, connection_id):
        if connection_id != CONNECTION:
            return None
        return SimpleNamespace(
            tenant_id=TENANT, connection_id=CONNECTION, provider_identity="desk",
            state="verified", last_verified_at="2026-11-01T00:00:00Z",
        )


def _input(event_id, event_type):
    return SupportCaseEventInput(
        source_case_id="ext-1", source_event_id=event_id, event_type=event_type, occurred_at=AT,
    )


@pytest.fixture
def service():
    reset_local_support_case_store()
    yield SupportCaseIngestionService(cases=SupportCaseRepository(), connections=_Connections())
    reset_local_support_case_store()


@pytest.mark.asyncio
async def test_ingesting_an_escalation_assesses_the_exact_case(service, monkeypatch):
    calls = []

    async def fake_assess(**kwargs):
        calls.append(kwargs)
        return {"assessment_id": "a-1"}

    monkeypatch.setattr(assessment_producer, "assess_subject_signals", fake_assess)
    case = await service.ingest(TENANT, CONNECTION, _input("e-1", SupportCaseEventType.CREATED))
    assert calls == []
    await service.ingest(TENANT, CONNECTION, _input("e-2", SupportCaseEventType.ESCALATED))
    [call] = calls
    assert (call["tenant_id"], call["subject_kind"], call["subject_id"]) == (
        TENANT, "support_case", case["case_id"],
    )
    [signal] = call["new_signals"]
    assert signal.risk_dimension == "operational"
    assert any(ref.uri == f"provider-event://{CONNECTION}/e-2" for ref in signal.evidence_refs)


@pytest.mark.asyncio
async def test_a_risk_outage_never_fails_the_recorded_case_event(service, monkeypatch):
    async def broken(**_):
        raise RuntimeError("risk store down")

    monkeypatch.setattr(assessment_producer, "assess_subject_signals", broken)
    await service.ingest(TENANT, CONNECTION, _input("e-1", SupportCaseEventType.CREATED))
    escalated = await service.ingest(
        TENANT, CONNECTION, _input("e-2", SupportCaseEventType.ESCALATED),
    )
    assert escalated["lifecycle_state"] == "escalated"
