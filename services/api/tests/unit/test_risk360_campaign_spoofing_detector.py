"""Campaign-spoofing poisoning evidence from unowned canonical campaign claims."""

from __future__ import annotations

import asyncio

import pytest

from intelligence.risk360 import poisoning_producer as pp
from intelligence.risk360.store import RiskPoisoningEvidenceRepository

FOREIGN = "00000000-0000-4000-8000-00000000f0f0"


def _row(**over):
    row = {"tenant_id": "t-spoof", "source_event_id": "evt-1", "profile_id": "user-1",
           "occurred_at": "2026-11-21T10:05:00.000Z", "source_connector_id": None}
    row.update(over)
    return row


@pytest.fixture
def resolved(monkeypatch):
    async def _canonical(tenant_id, user_id):
        return f"ent-{user_id}"

    import identity.identity.profile_identity as pi

    monkeypatch.setattr(pi, "canonical_entity_for_sdk_user", _canonical)


def _read(entity="ent-user-1"):
    return asyncio.run(RiskPoisoningEvidenceRepository().list_for_subject("t-spoof", "entity", entity))


def test_unowned_canonical_campaign_records_evidence_on_the_person(resolved):
    ev = asyncio.run(pp.record_unowned_campaign_claim(
        _row(), canonical_campaign_id=FOREIGN, resolution_status="invalid"))
    assert ev.poisoning_type == "campaign_spoofing"
    assert ev.subject_kind == "entity" and ev.subject_id == "ent-user-1"
    assert ev.source_id == pp.SDK_EVENT_SOURCE_ID and ev.source_record_id == "evt-1"
    assert [r.id for r in ev.evidence_refs] == ["evt-1"]
    again = asyncio.run(pp.record_unowned_campaign_claim(
        _row(), canonical_campaign_id=FOREIGN, resolution_status="invalid"))
    # A redelivered event keeps the first evidence version.
    assert again is None
    assert [r.evidence_id for r in _read().records].count(ev.evidence_id) == 1


@pytest.mark.parametrize("cid,status,over", [
    ("not-a-uuid", "invalid", {}),
    (FOREIGN, "resolved", {}),
    (None, "invalid", {}),
    (FOREIGN, "invalid", {"profile_id": None}),
    (FOREIGN, "invalid", {"source_event_id": ""}),
    (FOREIGN, "invalid", {"occurred_at": "2026-11-21T10:05:00"}),
])
def test_non_claims_record_nothing(resolved, cid, status, over):
    assert asyncio.run(pp.record_unowned_campaign_claim(
        _row(source_event_id="evt-x", **over) if "source_event_id" not in over else _row(**over),
        canonical_campaign_id=cid, resolution_status=status)) is None


def test_unresolved_person_records_nothing(monkeypatch):
    async def _none(tenant_id, user_id):
        return None

    import identity.identity.profile_identity as pi

    monkeypatch.setattr(pi, "canonical_entity_for_sdk_user", _none)
    assert asyncio.run(pp.record_unowned_campaign_claim(
        _row(source_event_id="evt-2"), canonical_campaign_id=FOREIGN, resolution_status="invalid")) is None
