"""One activity read the same way on every surface: the audit's London / Virginia case.

A customer lives in London. An agent deployed for them runs from Virginia at
03:00 London time. Read naively, Aether would say the customer is in
Virginia, active overnight, and made the decision. Each surface must instead
say what the original audit called the correct interpretation:

========== ==========================================================
Location    the agent's infrastructure is in Virginia (agent fact);
            the customer's own place is not written from this event
Activity    the agent performed an unattended task (actor: automated)
Identity    the agent acted for the customer (performer vs principal)
Patterns    the customer's heatmap, timezone and routine leave it out
Risk        execution inside the declared territory is expected
Time        the agent's own operating hours are judged, not the
            customer's
========== ==========================================================
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import graph.geo.location_producers as producers
import intelligence.risk360.assessment_producer as risk_producer
from graph.geo.location_policy import TenantLocationPolicy
from identity.profile.session_activity import activity_heatmap, person_event_weight, routine_profile
from identity.profile.subject_timezone import device_evidence_from_sessions, resolve_from_evidence
from ingestion.ingestion.workers import build_analytics_event_record
from repositories.repos import AnalyticsRepository, reset_in_memory_stores
from shared.cache.cache import CacheClient

NOW = datetime(2026, 12, 16, 3, 0, tzinfo=timezone.utc)  # 03:00 in London (GMT)
MARKER = {
    "deployment_id": "dep-va", "agent_id": "agent-va",
    "authorized_execution_countries": ["US", "GB"],
    "authorized_operating_window": {"timezone": "America/New_York",
                                    "ranges": [{"days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
                                                "start": "20:00", "end": "23:59"}]},
}


def _agent_event(event_id="evt-agent", at=NOW):
    return {
        "event_id": event_id, "event_type": "track", "timestamp": at.isoformat(),
        "user_id": "customer-sdk", "session_id": f"sess-{event_id}",
        "validated_agent_deployment": dict(MARKER),
        "server_context": {"enrichment_state": "ready", "country_code": "US", "region_code": "VA",
                           "city": "Ashburn", "asn_class": "datacenter"},
        "context": {"timezone": "America/New_York"},
    }


def _customer_event(event_id, at):
    return {
        "event_id": event_id, "event_type": "page", "timestamp": at.isoformat(),
        "user_id": "customer-sdk", "session_id": f"sess-{event_id}",
        "context": {"timezone": "Europe/London"},
    }


@pytest.fixture(autouse=True)
def _clean():
    reset_in_memory_stores()
    yield
    reset_in_memory_stores()


@pytest.mark.asyncio
async def test_location_the_agent_place_is_the_agents_and_not_the_customers(monkeypatch):
    written: list = []

    async def _record(fact, *, source, **kwargs):
        written.append((fact.subject_type, fact.subject_id, fact.role, source))
        from graph.geo.location_authority import LocationRecordOutcome

        return LocationRecordOutcome(True)

    class _Policies:
        async def for_tenant(self, tenant_id):
            return TenantLocationPolicy(tenant_id=tenant_id,
                                        enabled_sources=["network_egress", "agent_execution"])

    async def _no_risk(**kwargs):
        return None

    monkeypatch.setattr(producers, "record_location_fact", _record)
    monkeypatch.setattr(producers, "TenantLocationPolicyRepository", _Policies)
    monkeypatch.setattr(producers, "_recent", producers._RecentSeen())
    monkeypatch.setattr(risk_producer, "assess_agent_operating_window", _no_risk)

    class _Event:
        tenant_id = "t1"
        payload = _agent_event()

    await producers.location_fact_recorder(_Event())
    assert written == [("agent", "agent-va", "agent_execution_region", "agent_execution")]


@pytest.mark.asyncio
async def test_risk_inside_the_territory_is_expected_and_the_customer_is_not_assessed(monkeypatch):
    assessed: list = []

    async def _assess(**kwargs):
        assessed.append((kwargs["subject_kind"], kwargs["subject_id"], kwargs["new_signals"][0].source))
        return {"ok": True}

    monkeypatch.setattr(risk_producer, "assess_subject_signals", _assess)
    # Virginia is inside the declared territory: no geographic signal.
    assert await risk_producer.assess_agent_execution_territory(tenant_id="t1", payload=_agent_event()) is None
    # 03:00 London is 22:00 New York, inside the agent's own operating hours.
    assert await risk_producer.assess_agent_operating_window(tenant_id="t1", payload=_agent_event()) is None
    # Outside its hours the agent, never the customer, is flagged.
    late = _agent_event("evt-late", NOW + timedelta(hours=6))  # 04:00 New York
    await risk_producer.assess_agent_operating_window(tenant_id="t1", payload=late)
    assert assessed == [("agent", "agent-va", "agent.operating_window")]


@pytest.mark.asyncio
async def test_activity_identity_and_patterns_read_the_agent_work_as_the_agents():
    repo = AnalyticsRepository(CacheClient())
    # Six weeks of the customer's own weekday mornings in London.
    for w in range(6):
        at = (NOW - timedelta(days=16 + 7 * w)).replace(hour=8)
        await repo.record_processed_event(build_analytics_event_record(
            _customer_event(f"c{w}", at), tenant_id="t1", event_id=f"c{w}"))
    # Six weeks of the agent's overnight work in the customer's name.
    for w in range(6):
        at = NOW - timedelta(days=16 + 7 * w)
        await repo.record_processed_event(build_analytics_event_record(
            _agent_event(f"a{w}", at), tenant_id="t1", event_id=f"a{w}"))

    agent_row = build_analytics_event_record(_agent_event(), tenant_id="t1", event_id="a-now")
    actor = agent_row["actor"]
    assert actor["automation"] == "automated"
    assert actor["performer"]["kind"] == "agent" and actor["principal"]["sdkId"] == "customer-sdk"

    sessions = await repo.query_sessions("t1", {"user_id": "customer-sdk"}, limit=100)
    assert len(sessions) == 12
    _, summary = activity_heatmap(sessions)
    # Not "the customer is active overnight": only their own mornings count.
    assert summary["peak_hour_local"] == 8
    assert summary["excluded_automated_sessions"] == 6
    resolution = resolve_from_evidence(device_evidence_from_sessions(sessions), None, now=NOW)
    assert resolution["state"] == "known" and resolution["zone"] == "Europe/London"
    routine = routine_profile(sessions, now=NOW)
    assert routine["state"] == "established"
    assert all(slot["hour_local"] == 8 for slot in routine["routine_slots"])


@pytest.mark.asyncio
async def test_an_agent_acting_in_the_persons_own_session_does_not_move_their_zone_or_hour():
    repo = AnalyticsRepository(CacheClient())
    person_at = (NOW - timedelta(days=2)).replace(hour=8)
    agent_at = person_at - timedelta(hours=1)  # the agent acted first, from New York
    person = {**_customer_event("p1", person_at), "session_id": "shared"}
    agent = {**_agent_event("a1", agent_at), "session_id": "shared"}
    await repo.record_processed_event(build_analytics_event_record(agent, tenant_id="t1", event_id="a1"))
    await repo.record_processed_event(build_analytics_event_record(person, tenant_id="t1", event_id="p1"))

    [session] = await repo.query_sessions("t1", {"user_id": "customer-sdk"}, limit=10)
    assert session["device_timezone"] == "Europe/London"  # latest event's zone, as before
    assert session["person_device_timezone"] == "Europe/London"
    assert session["automated_event_count"] == 1

    # Agent last: device_timezone now reads New York, the person's does not.
    later = {**_agent_event("a2", person_at + timedelta(hours=1)), "session_id": "shared"}
    await repo.record_processed_event(build_analytics_event_record(later, tenant_id="t1", event_id="a2"))
    [session] = await repo.query_sessions("t1", {"user_id": "customer-sdk"}, limit=10)
    assert session["device_timezone"] == "America/New_York"
    assert session["person_device_timezone"] == "Europe/London"

    resolution = resolve_from_evidence(device_evidence_from_sessions([session]), None, now=NOW)
    assert resolution["zone"] == "Europe/London"
    _, summary = activity_heatmap([session])
    assert summary["peak_hour_local"] == 8  # the person's 08:00, not the agent's 07:00


async def test_an_unvalidated_agent_claim_is_not_the_persons_zone_or_activity():
    """A client-claimed agent the registry did not validate is not human evidence."""
    repo = AnalyticsRepository(CacheClient())
    person_at = (NOW - timedelta(days=2)).replace(hour=8)
    claimed = {**_customer_event("c1", person_at + timedelta(hours=2)), "session_id": "shared",
               "context": {"timezone": "Asia/Tokyo", "agentId": "agent-unregistered"}}
    person = {**_customer_event("p1", person_at), "session_id": "shared"}
    await repo.record_processed_event(build_analytics_event_record(person, tenant_id="t1", event_id="p1"))
    await repo.record_processed_event(build_analytics_event_record(claimed, tenant_id="t1", event_id="c1"))

    [session] = await repo.query_sessions("t1", {"user_id": "customer-sdk"}, limit=10)
    assert session["unknown_actor_event_count"] == 1
    assert session["automated_event_count"] == 0
    assert session["device_timezone"] == "Asia/Tokyo"
    assert session["person_device_timezone"] == "Europe/London"
    assert session["person_last_seen_at"] < session["last_seen_at"]

    resolution = resolve_from_evidence(device_evidence_from_sessions([session]), None, now=NOW)
    assert resolution["zone"] == "Europe/London"
    _, summary = activity_heatmap([session])
    assert summary["excluded_unknown_actor_events"] == 1
    assert summary["peak_hour_local"] == 8

    # A session made only of claimed-agent events gives the person nothing.
    alone = {**claimed, "event_id": "c2", "session_id": "claimed-only"}
    await repo.record_processed_event(build_analytics_event_record(alone, tenant_id="t1", event_id="c2"))
    rows = await repo.query_sessions("t1", {"session_id": "claimed-only"}, limit=10)
    assert person_event_weight(rows[0]) == 0
    assert device_evidence_from_sessions(rows) == device_evidence_from_sessions([])


async def test_a_session_that_began_before_the_window_still_shows_recent_person_activity():
    from identity.profile.session_activity import person_events_since

    repo = AnalyticsRepository(CacheClient())
    cutoff = NOW - timedelta(days=30)
    first = {**_customer_event("p1", cutoff - timedelta(minutes=10)), "session_id": "straddle"}
    recent = {**_customer_event("p2", cutoff + timedelta(hours=1)), "session_id": "straddle"}
    agent = {**_agent_event("a1", cutoff + timedelta(days=20)), "session_id": "straddle"}
    for event_id, event in (("p1", first), ("p2", recent), ("a1", agent)):
        await repo.record_processed_event(build_analytics_event_record(event, tenant_id="t1", event_id=event_id))
    [session] = await repo.query_sessions("t1", {"session_id": "straddle"}, limit=10)
    assert person_events_since([session], cutoff) == 2

    # Only the agent acted inside the window: the person is inactive in it.
    quiet = {**_customer_event("q1", cutoff - timedelta(days=1)), "session_id": "quiet"}
    late_agent = {**_agent_event("a2", cutoff + timedelta(days=5)), "session_id": "quiet"}
    for event_id, event in (("q1", quiet), ("a2", late_agent)):
        await repo.record_processed_event(build_analytics_event_record(event, tenant_id="t1", event_id=event_id))
    [quiet_session] = await repo.query_sessions("t1", {"session_id": "quiet"}, limit=10)
    assert person_events_since([quiet_session], cutoff) == 0
