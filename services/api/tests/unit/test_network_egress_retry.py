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


def _place_payload(event_id: str, city: str, region: str, country: str = "US") -> dict:
    payload = _payload(event_id)
    payload["server_context"] = {"country_code": country, "region_code": region, "city": city,
                                 "provider": "deterministic_test"}
    return payload


@pytest.mark.asyncio
async def test_a_late_superseded_place_does_not_hide_a_real_return_to_it(wired, monkeypatch):
    """London at t2, a delayed Miami from t1, then a genuine return to Miami at t3."""
    async def _record(fact, *, source, consent_subject_ids):
        wired["recorded"].append(fact.source_observation_id)
        late = fact.source_observation_id == "evt-miami-late"
        return SimpleNamespace(recorded=True, location_id=f"loc-{fact.source_observation_id}",
                               superseded_by="loc-evt-london" if late else None)

    monkeypatch.setattr(producers, "record_location_fact", _record)
    wired["entity"] = "entity-1"
    await producers.record_network_egress(_place_payload("evt-london", "London", "ENG", "GB"), "t1")
    await producers.record_network_egress(_place_payload("evt-miami-late", "Miami", "FL"), "t1")
    await producers.record_network_egress(_place_payload("evt-miami-back", "Miami", "FL"), "t1")
    assert wired["recorded"] == ["evt-london", "evt-miami-late", "evt-miami-back"]
    # London stays the current place until the return is recorded.
    await producers.record_network_egress(_place_payload("evt-miami-again", "Miami", "FL"), "t1")
    assert wired["recorded"][-1] == "evt-miami-back"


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


def _zoned_payload(time_zone="America/Los_Angeles", **server) -> dict:
    payload = _payload("evt-tz")
    payload["server_context"] = {**payload["server_context"], "time_zone": time_zone, **server}
    return payload


class _RecordingAuthority:
    def __init__(self) -> None:
        self.calls = []

    async def open_assertion_covering(self, **_kwargs):
        return None

    async def record_source_assertion(self, *, location_id, assertion):
        self.calls.append((location_id, assertion))
        return {"id": "geo-tz-1"}


@pytest.mark.asyncio
async def test_the_geo_lookups_zone_is_asserted_for_the_place_it_located(monkeypatch):
    import graph.geo.temporal_timezone as temporal

    authority = _RecordingAuthority()
    monkeypatch.setattr(temporal, "geo_temporal_timezone_authority", authority)
    assert await producers.record_egress_place_timezone("loc-1", _zoned_payload()) == {"id": "geo-tz-1"}
    ((location_id, assertion),) = authority.calls
    assert location_id == "loc-1"
    assert assertion.timezone_id == "America/Los_Angeles"
    assert assertion.source_provider == "network_geo.deterministic_test"
    assert assertion.source_record_id == "evt-tz"
    assert assertion.evidence_refs == ("evt-tz",)
    assert assertion.observed_at == assertion.effective_from
    assert assertion.observed_at.isoformat() == "2026-11-21T10:00:00+00:00"


@pytest.mark.asyncio
async def test_the_device_zone_is_never_asserted_for_the_egress_place(monkeypatch):
    """Behind a VPN the device (Los Angeles) and the egress place (London) differ."""
    import graph.geo.temporal_timezone as temporal

    authority = _RecordingAuthority()
    monkeypatch.setattr(temporal, "geo_temporal_timezone_authority", authority)
    payload = _payload("evt-vpn")
    payload["server_context"] = {"country_code": "GB", "city": "London", "provider": "deterministic_test"}
    payload["context"] = {"timezone": "America/Los_Angeles", "timeZoneSource": "device"}
    assert await producers.record_egress_place_timezone("loc-london", payload) is None
    assert authority.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("location_id", "server"),
    [
        (None, {}),  # nothing recorded
        ("loc-1", {"time_zone": None}),
        ("loc-1", {"time_zone": ""}),
        ("loc-1", {"time_zone": 5}),
        ("loc-1", {"provider": None}),  # a zone with no named source is no assertion
    ],
)
async def test_no_place_zone_assertion_without_a_provider_zone(monkeypatch, location_id, server):
    import graph.geo.temporal_timezone as temporal

    class _Authority:
        async def record_source_assertion(self, **kwargs):
            raise AssertionError("must not assert")

    monkeypatch.setattr(temporal, "geo_temporal_timezone_authority", _Authority())
    payload = _zoned_payload(**({"time_zone": server.pop("time_zone")} if "time_zone" in server else {}), **server)
    assert await producers.record_egress_place_timezone(location_id, payload) is None


@pytest.mark.asyncio
async def test_an_invalid_zone_records_nothing_and_never_raises():
    # The real authority validates the IANA zone before any store access.
    assert await producers.record_egress_place_timezone(
        "loc-1", _zoned_payload(time_zone="Mars/Olympus_Mons"),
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


@pytest.mark.asyncio
async def test_continued_activity_never_fills_the_timezone_read(monkeypatch):
    """Repeats of an asserted zone are not re-recorded, so the place stays readable
    past the authority's bounded assertion read."""
    from datetime import datetime, timedelta, timezone

    import graph.geo.temporal_timezone as temporal
    from graph.geo.location_facts import LocationFactRepository
    from graph.geo.temporal_timezone import (
        TIMEZONE_ASSERTION_READ_CAP,
        GeoTemporalTimezoneAuthority,
        TimezoneAssertionRepository,
    )
    from repositories.repos import reset_in_memory_stores
    from shared.geo.models import LocationFact, Region

    reset_in_memory_stores()
    facts = LocationFactRepository()
    assertions = TimezoneAssertionRepository()
    authority = GeoTemporalTimezoneAuthority(assertions=assertions, location_facts=facts)
    monkeypatch.setattr(temporal, "geo_temporal_timezone_authority", authority)
    start = datetime(2026, 11, 1, tzinfo=timezone.utc)
    await facts.record(LocationFact(
        location_id="loc-busy", tenant_id="t-busy", subject_type="entity", subject_id="ent-busy",
        role="network_egress", precision_class="city", region_type="city",
        region=Region(region_id="region-busy", region_type="city", name="San Francisco",
                      country_code="US"),
        observed_at=start, valid_from=start, provider="deterministic_test",
        evidence_refs=["evt-0"]))
    try:
        for i in range(TIMEZONE_ASSERTION_READ_CAP + 5):
            payload = _zoned_payload()
            payload["event_id"] = f"evt-busy-{i}"
            payload["timestamp"] = (start + timedelta(hours=i + 1)).isoformat()
            await producers.record_egress_place_timezone("loc-busy", payload)
        rows = await assertions.for_location("t-busy", "loc-busy")
        assert len(rows) == 1
        read = await authority.timezone_for_location(
            tenant_id="t-busy", subject_kind="entity", subject_id="ent-busy",
            location_id="loc-busy", as_of=datetime.now(timezone.utc), historical=False)
        assert read.content["timezoneId"] == "America/Los_Angeles"
        # A different zone from the same source is a new fact and is recorded.
        changed = _zoned_payload(time_zone="America/Denver")
        changed["event_id"] = "evt-busy-zone"
        changed["timestamp"] = (start + timedelta(days=10)).isoformat()
        await producers.record_egress_place_timezone("loc-busy", changed)
        assert len(await assertions.for_location("t-busy", "loc-busy")) == 2
    finally:
        reset_in_memory_stores()


@pytest.mark.asyncio
@pytest.mark.parametrize("agent_fields", [
    {"agent_id": "agent-7"},
    {"validated_agent_deployment": {"agent_id": "agent-7", "deployment_id": "dep-1"}},
])
async def test_an_event_an_agent_sent_is_not_the_persons_place_or_risk(wired, monkeypatch, agent_fields):
    """An agent running in a datacenter for the person is expected infrastructure."""
    import intelligence.risk360.assessment_producer as producer

    assessed = []

    async def _assess(**kwargs):
        assessed.append(kwargs)

    monkeypatch.setattr(producer, "assess_network_egress_risk", _assess)
    wired["entity"] = "entity-1"
    payload = {**_payload("evt-agent"), **agent_fields}
    payload["server_context"] = {**payload["server_context"], "datacenter_likelihood": 0.9,
                                 "enrichment_state": "ready"}
    assert await producers.record_network_egress(payload, "t1") is None
    assert wired["recorded"] == [] and assessed == []
