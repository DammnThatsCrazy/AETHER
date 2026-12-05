"""A datacenter network lookup becomes the person's geographic risk, citing the event."""

from __future__ import annotations

import pytest

import intelligence.risk360.assessment_producer as producer
from intelligence.risk360.signals import signal_from_geo_lookup


def _payload(**context) -> dict:
    return {
        "event_id": "evt-landing",
        "timestamp": "2026-11-21T10:00:00Z",
        "server_context": {"enrichment_state": "ready", **context},
    }


def test_the_geo_signal_cites_the_exact_event_when_given():
    signals = signal_from_geo_lookup(
        {"state": "ready", "asn_class": "datacenter", "datacenter_likelihood": 0.6},
        subject_kind="entity", subject_id="entity-1", tenant_id="t1",
        source_event_id="evt-landing",
    )
    assert len(signals) == 1
    events = [ref for ref in signals[0].evidence_refs if ref.id == "evt-landing"]
    assert [(ref.type, ref.source) for ref in events] == [("event", "ingestion.sdk_event")]
    without = signal_from_geo_lookup(
        {"state": "ready", "asn_class": "datacenter", "datacenter_likelihood": 0.6},
        subject_kind="entity", subject_id="entity-1", tenant_id="t1",
    )
    assert all(ref.id != "evt-landing" for ref in without[0].evidence_refs)
    # Each enriched event is its own observation: signals are upserted by id,
    # so a second place on the same network class must not replace the first
    # place's event evidence (Location360 joins risk by that exact event).
    other = signal_from_geo_lookup(
        {"state": "ready", "asn_class": "datacenter", "datacenter_likelihood": 0.6},
        subject_kind="entity", subject_id="entity-1", tenant_id="t1",
        source_event_id="evt-second-place",
    )
    assert len({signals[0].signal_id, other[0].signal_id, without[0].signal_id}) == 3
    assert signal_from_geo_lookup(
        {"state": "ready", "asn_class": "datacenter", "datacenter_likelihood": 0.6},
        subject_kind="entity", subject_id="entity-1", tenant_id="t1",
        source_event_id="evt-landing",
    )[0].signal_id == signals[0].signal_id


@pytest.mark.asyncio
async def test_a_datacenter_visit_assesses_the_person(monkeypatch):
    calls = []

    async def _assess(**kwargs):
        calls.append(kwargs)
        return {"assessment_id": "a1"}

    monkeypatch.setattr(producer, "assess_subject_signals", _assess)
    result = await producer.assess_network_egress_risk(
        tenant_id="t1", entity_id="entity-1",
        payload=_payload(asn_class="datacenter", datacenter_likelihood=0.6),
    )
    assert result == {"assessment_id": "a1"}
    (call,) = calls
    assert (call["tenant_id"], call["subject_kind"], call["subject_id"]) == ("t1", "entity", "entity-1")
    (signal,) = call["new_signals"]
    assert signal.score == 0.6
    assert any(ref.id == "evt-landing" and ref.type == "event" for ref in signal.evidence_refs)
    assert call["observed_at"].isoformat() == "2026-11-21T10:00:00+00:00"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        _payload(asn_class="network"),  # residential: no datacenter indicator
        _payload(asn_class="datacenter", datacenter_likelihood=0.0),
        {"event_id": "evt-landing", "server_context": {"enrichment_state": "not_provisioned",
                                                       "datacenter_likelihood": 0.9}},
        {"event_id": "evt-landing"},
    ],
)
async def test_no_datacenter_indicator_assesses_nothing(monkeypatch, payload):
    async def _assess(**kwargs):
        raise AssertionError("must not assess")

    monkeypatch.setattr(producer, "assess_subject_signals", _assess)
    assert await producer.assess_network_egress_risk(
        tenant_id="t1", entity_id="entity-1", payload=payload,
    ) is None


@pytest.mark.asyncio
async def test_a_failing_assessment_never_raises(monkeypatch):
    async def _assess(**kwargs):
        raise RuntimeError("store down")

    monkeypatch.setattr(producer, "assess_subject_signals", _assess)
    assert await producer.assess_network_egress_risk(
        tenant_id="t1", entity_id="entity-1",
        payload=_payload(asn_class="datacenter", datacenter_likelihood=0.6),
    ) is None
