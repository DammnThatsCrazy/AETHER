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
        return SimpleNamespace(recorded=True, location_id="loc-1")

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
        return SimpleNamespace(recorded=False, location_id=None)

    monkeypatch.setattr(producer, "assess_network_egress_risk", _assess)
    monkeypatch.setattr(producers, "record_location_fact", _refused)
    wired["entity"] = "entity-1"
    assert not (await producers.record_network_egress(_payload("evt-2"), "t1")).recorded
    assert calls == []


def _device_payload(**context) -> dict:
    payload = _payload("evt-tz")
    payload["context"] = {"timezone": "America/Los_Angeles", "timeZoneSource": "device", **context}
    return payload


@pytest.mark.asyncio
async def test_the_device_timezone_is_asserted_for_the_recorded_place(monkeypatch):
    import graph.geo.temporal_timezone as temporal

    calls = []

    class _Authority:
        async def record_source_assertion(self, *, location_id, assertion):
            calls.append((location_id, assertion))
            return {"id": "geo-tz-1"}

    monkeypatch.setattr(temporal, "geo_temporal_timezone_authority", _Authority())
    assert await producers.record_device_timezone("loc-1", _device_payload()) == {"id": "geo-tz-1"}
    ((location_id, assertion),) = calls
    assert location_id == "loc-1"
    assert assertion.timezone_id == "America/Los_Angeles"
    assert assertion.source_provider == "sdk.device_timezone"
    assert assertion.source_record_id == "evt-tz"
    assert assertion.evidence_refs == ("evt-tz",)
    assert assertion.observed_at == assertion.effective_from
    assert assertion.observed_at.isoformat() == "2026-11-21T10:00:00+00:00"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("location_id", "context"),
    [
        (None, {}),  # nothing recorded
        ("loc-1", {"timeZoneSource": "configured"}),  # not device-reported
        ("loc-1", {"timeZoneSource": None}),
        ("loc-1", {"timezone": 5}),
    ],
)
async def test_no_device_zone_assertion_without_a_device_reported_zone(monkeypatch, location_id, context):
    import graph.geo.temporal_timezone as temporal

    class _Authority:
        async def record_source_assertion(self, **kwargs):
            raise AssertionError("must not assert")

    monkeypatch.setattr(temporal, "geo_temporal_timezone_authority", _Authority())
    assert await producers.record_device_timezone(location_id, _device_payload(**context)) is None


@pytest.mark.asyncio
async def test_an_invalid_zone_records_nothing_and_never_raises():
    # The real authority validates the IANA zone before any store access.
    assert await producers.record_device_timezone(
        "loc-1", _device_payload(timezone="Mars/Olympus_Mons"),
    ) is None



@pytest.mark.asyncio
async def test_the_egress_fact_records_its_transformation_lineage(wired, monkeypatch):
    facts = []

    async def _record(fact, *, source, consent_subject_ids):
        facts.append(fact)
        return SimpleNamespace(recorded=True, location_id="loc-1")

    monkeypatch.setattr(producers, "record_location_fact", _record)
    wired["entity"] = "entity-1"
    await producers.record_network_egress(_payload("evt-9"), "t1")
    (fact,) = facts
    assert fact.normalization_version == producers.NETWORK_EGRESS_NORMALIZATION_VERSION
    assert fact.raw_record_ref == "sdk_event:evt-9"
    assert fact.source_observation_id == "evt-9"
