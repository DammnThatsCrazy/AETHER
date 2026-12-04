"""A visit place is retried until it is stored, not hidden by the repeat cache."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import graph.geo.location_producers as producers


def _payload(event_id: str) -> dict:
    return {
        "user_id": "visitor-1", "event_id": event_id, "timestamp": "2026-11-21T10:00:00Z",
        "server_context": {"country_code": "US", "region_code": "CA", "city": "San Francisco",
                           "provider": "deterministic_test"},
    }


@pytest.fixture
def wired(monkeypatch):
    producers._recent._data.clear()
    state = {"entity": None, "recorded": []}

    class _Policy:
        async def for_tenant(self, tenant_id):
            return SimpleNamespace(enabled_sources=[producers.SOURCE_NETWORK_EGRESS])

    async def _entity(tenant_id, user_id):
        return state["entity"]

    async def _record(fact, *, source, consent_subject_ids):
        state["recorded"].append(fact.source_observation_id)
        return SimpleNamespace(recorded=True)

    import identity.identity.profile_identity as profile_identity

    monkeypatch.setattr(producers, "TenantLocationPolicyRepository", _Policy)
    monkeypatch.setattr(profile_identity, "canonical_entity_for_sdk_user", _entity)
    monkeypatch.setattr(producers, "record_location_fact", _record)
    yield state
    producers._recent._data.clear()


@pytest.mark.asyncio
async def test_an_event_before_identity_resolves_does_not_hide_the_place(wired):
    # The first event arrives before its person resolves: nothing is stored.
    assert await producers.record_network_egress(_payload("evt-1"), "t1") is None
    # The person's next event from the same place is recorded, not skipped.
    wired["entity"] = "entity-1"
    assert (await producers.record_network_egress(_payload("evt-2"), "t1")).recorded
    assert wired["recorded"] == ["evt-2"]
    # Once stored, repeats from the same place are skipped.
    assert await producers.record_network_egress(_payload("evt-3"), "t1") is None
    assert wired["recorded"] == ["evt-2"]


@pytest.mark.asyncio
async def test_a_recorded_place_assesses_its_network_risk_for_the_person(wired, monkeypatch):
    import intelligence.risk360.assessment_producer as producer

    calls = []

    async def _assess(*, tenant_id, entity_id, payload):
        calls.append((tenant_id, entity_id, payload["event_id"]))

    monkeypatch.setattr(producer, "assess_network_egress_risk", _assess)
    # Not resolved yet: no place, so no risk derived from the lookup.
    assert await producers.record_network_egress(_payload("evt-1"), "t1") is None
    assert calls == []
    wired["entity"] = "entity-1"
    assert (await producers.record_network_egress(_payload("evt-2"), "t1")).recorded
    assert calls == [("t1", "entity-1", "evt-2")]


@pytest.mark.asyncio
async def test_a_refused_place_derives_no_network_risk(wired, monkeypatch):
    import intelligence.risk360.assessment_producer as producer

    calls = []

    async def _assess(**kwargs):
        calls.append(kwargs)

    async def _refused(fact, *, source, consent_subject_ids):
        return SimpleNamespace(recorded=False)

    monkeypatch.setattr(producer, "assess_network_egress_risk", _assess)
    monkeypatch.setattr(producers, "record_location_fact", _refused)
    wired["entity"] = "entity-1"
    assert not (await producers.record_network_egress(_payload("evt-2"), "t1")).recorded
    assert calls == []
