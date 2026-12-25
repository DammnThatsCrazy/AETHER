"""A registered agent's network place is stored as its own agent_execution_region fact."""

from __future__ import annotations

import pytest

import graph.geo.location_authority as authority
import graph.geo.location_producers as producers
from graph.geo.location_policy import TenantLocationPolicy
from shared.geo.models import LocationFact
from tests.unit.test_geo_location_transitions import _Gateway, _Store


class _Policies:
    def __init__(self, *sources):
        self.sources = list(sources)

    async def for_tenant(self, tenant_id):
        return TenantLocationPolicy(tenant_id=tenant_id, enabled_sources=self.sources)


@pytest.fixture
def quiet_graph(monkeypatch):
    receipts: list = []

    async def _receipt(tenant_id, subject_id):
        receipts.append(subject_id)
        return None  # no person ever consented here

    async def _noop(*args, **kwargs):
        return None

    monkeypatch.setattr(authority, "_consent_receipt", _receipt)
    monkeypatch.setattr(authority, "_ensure_region_vertex", _noop)
    monkeypatch.setattr(authority, "build_location_edge_intents", lambda *a, **k: [])
    monkeypatch.setattr(authority, "_expire_edges", _noop)
    return receipts


def _fact(subject_type="agent", role="agent_execution_region", subject_id="agent-1"):
    return LocationFact(location_id="tmp", tenant_id="t1", subject_type=subject_type, subject_id=subject_id,
                        role=role, precision_class="country",
                        region=authority.city_region("US", "Ashburn"))


async def _record(fact, source="agent_execution", deployment="dep-1", sources=("agent_execution",)):
    return await authority.record_location_fact(
        fact, source=source, store=_Store(), graph_client=object(), gateway=_Gateway(),
        policies=_Policies(*sources), agent_deployment_id=deployment,
    )


@pytest.mark.asyncio
async def test_an_agent_fact_is_recorded_on_the_deployment_registration_not_consent(quiet_graph):
    outcome = await _record(_fact())
    assert outcome.recorded is True
    assert quiet_graph == []  # no person's consent was looked up


@pytest.mark.asyncio
async def test_the_agent_path_cannot_write_a_person_or_another_role(quiet_graph):
    assert (await _record(_fact(subject_type="entity", subject_id="person-1"))).reason == "agent_location_not_authorized"
    assert (await _record(_fact(role="network_egress"))).reason == "agent_location_not_authorized"
    assert (await _record(_fact(), deployment=None)).reason == "agent_location_not_authorized"
    # An agent subject through a person's source is refused too.
    refused = await _record(_fact(), source="network_egress", sources=("network_egress",))
    assert refused.reason == "agent_location_not_authorized"


@pytest.mark.asyncio
async def test_the_tenant_must_enable_the_agent_execution_source(quiet_graph):
    assert (await _record(_fact(), sources=())).reason == "source_not_enabled"


@pytest.mark.asyncio
async def test_producer_keys_the_fact_by_the_agent_from_the_validated_marker(monkeypatch):
    recorded: list = []

    async def _record_fact(fact, *, source, agent_deployment_id=None, **kwargs):
        recorded.append((fact, source, agent_deployment_id))
        return authority.LocationRecordOutcome(True)

    class _Repo:
        async def for_tenant(self, tenant_id):
            return TenantLocationPolicy(tenant_id=tenant_id, enabled_sources=["agent_execution"])

    monkeypatch.setattr(producers, "record_location_fact", _record_fact)
    monkeypatch.setattr(producers, "TenantLocationPolicyRepository", _Repo)
    monkeypatch.setattr(producers, "_recent", producers._RecentSeen())
    payload = {
        "event_id": "evt-1", "timestamp": "2026-12-01T00:00:00Z", "user_id": "person-sdk-1",
        "validated_agent_deployment": {"deployment_id": "dep-1", "agent_id": "agent-1"},
        "server_context": {"enrichment_state": "ready", "country_code": "US", "city": "Ashburn"},
    }
    await producers.record_agent_execution_region(payload, "t1")
    [(fact, source, deployment)] = recorded
    assert (fact.subject_type, fact.subject_id, fact.role) == ("agent", "agent-1", "agent_execution_region")
    assert (source, deployment) == ("agent_execution", "dep-1")
    # Without a validated marker nothing is written.
    recorded.clear()
    await producers.record_agent_execution_region({**payload, "validated_agent_deployment": None}, "t1")
    assert recorded == []


@pytest.mark.asyncio
async def test_interleaved_agents_each_keep_their_own_repeat_suppression(monkeypatch):
    recorded: list = []

    async def _record_fact(fact, *, source, agent_deployment_id=None, **kwargs):
        recorded.append(fact.subject_id)
        return authority.LocationRecordOutcome(True)

    class _Repo:
        async def for_tenant(self, tenant_id):
            return TenantLocationPolicy(tenant_id=tenant_id, enabled_sources=["agent_execution"])

    monkeypatch.setattr(producers, "record_location_fact", _record_fact)
    monkeypatch.setattr(producers, "TenantLocationPolicyRepository", _Repo)
    monkeypatch.setattr(producers, "_recent", producers._RecentSeen())

    def _event(agent, n):
        return {"event_id": f"evt-{agent}-{n}", "timestamp": "2026-12-01T00:00:00Z",
                "validated_agent_deployment": {"deployment_id": f"dep-{agent}", "agent_id": agent},
                "server_context": {"enrichment_state": "ready", "country_code": "US", "city": "Ashburn"}}

    for n, agent in enumerate(["agent-a", "agent-b", "agent-a", "agent-b", "agent-a"]):
        await producers.record_agent_execution_region(_event(agent, n), "t1")
    # Each agent's first sighting is stored; its unchanged repeats are not.
    assert recorded == ["agent-a", "agent-b"]


@pytest.mark.asyncio
async def test_a_suppressed_repeat_still_links_its_event_to_the_stored_place(monkeypatch):
    from graph.geo.location_facts import LocationFactRepository
    from repositories.repos import reset_in_memory_stores

    reset_in_memory_stores()
    facts = LocationFactRepository()
    recorded: list = []

    async def _record_fact(fact, *, source, agent_deployment_id=None, **kwargs):
        stored = fact.model_copy(update={"location_id": "loc-a"})
        await facts.record(stored)
        recorded.append(fact.source_observation_id)
        return authority.LocationRecordOutcome(True, location_id="loc-a")

    class _Repo:
        async def for_tenant(self, tenant_id):
            return TenantLocationPolicy(tenant_id=tenant_id, enabled_sources=["agent_execution"])

    monkeypatch.setattr(producers, "record_location_fact", _record_fact)
    monkeypatch.setattr(producers, "TenantLocationPolicyRepository", _Repo)
    monkeypatch.setattr(producers, "_recent", producers._RecentSeen())

    def _event(event_id):
        return {"event_id": event_id, "timestamp": "2026-12-01T00:00:00Z",
                "validated_agent_deployment": {"deployment_id": "dep-a", "agent_id": "agent-a"},
                "server_context": {"enrichment_state": "ready", "country_code": "US", "city": "Ashburn"}}

    await producers.record_agent_execution_region(_event("evt-1"), "t1")
    await producers.record_agent_execution_region(_event("evt-2"), "t1")  # same place, within the hour
    assert recorded == ["evt-1"]  # the repeat was not re-recorded
    for event_id in ("evt-1", "evt-2"):
        assert [r["location_id"] for r in await facts.facts_for_observation("t1", event_id)] == ["loc-a"]
    # Another tenant's row is never linked.
    assert await facts.link_observation("loc-a", "evt-x", tenant_id="t2") is False
    reset_in_memory_stores()


@pytest.mark.asyncio
async def test_linking_never_touches_a_revoked_or_foreign_fact():
    from graph.geo.location_facts import LocationFactRepository
    from repositories.repos import reset_in_memory_stores

    reset_in_memory_stores()
    facts = LocationFactRepository()
    await facts.insert("loc-r", {"location_id": "loc-r", "tenant_id": "t1", "lifecycle_state": "revoked",
                                  "observation_ids": ["e0"]})
    assert await facts.link_observation("loc-r", "e1", tenant_id="t1") is False
    row = await facts.find_by_id("loc-r")
    assert row["lifecycle_state"] == "revoked" and row["observation_ids"] == ["e0"]
    reset_in_memory_stores()


@pytest.mark.asyncio
async def test_one_reference_in_two_namespaces_is_two_canonical_agents(monkeypatch):
    """Deployments in two namespaces share runtime-1 but are bound to different Agents: separate facts, no cross-link."""
    from actions.agent_marketplace.identity_binding import AgentDeploymentIdentityBindingRepository
    from repositories.repos import reset_in_memory_stores

    reset_in_memory_stores()
    subjects: list = []

    async def _record_fact(fact, *, source, agent_deployment_id=None, **kwargs):
        subjects.append((fact.subject_id, agent_deployment_id))
        return authority.LocationRecordOutcome(True, location_id=f"loc-{fact.subject_id}")

    class _Repo:
        async def for_tenant(self, tenant_id):
            return TenantLocationPolicy(tenant_id=tenant_id, enabled_sources=["agent_execution"])

    monkeypatch.setattr(producers, "record_location_fact", _record_fact)
    monkeypatch.setattr(producers, "TenantLocationPolicyRepository", _Repo)
    monkeypatch.setattr(producers, "_recent", producers._RecentSeen())
    bindings = AgentDeploymentIdentityBindingRepository()
    for ns, canonical in (("ns-a", "canonical-a"), ("ns-b", "canonical-b")):
        await bindings.insert(f"b-{ns}", {"tenant_id": "t1", "source_namespace": ns, "source_agent_ref": "runtime-1",
                                          "canonical_agent_entity_id": canonical, "status": "active"})

    def _event(event_id, deployment_id, namespace):
        return {"event_id": event_id, "timestamp": "2026-12-01T00:00:00Z",
                "validated_agent_deployment": {"deployment_id": deployment_id, "agent_id": "runtime-1",
                                               "agent_source_namespace": namespace},
                "server_context": {"enrichment_state": "ready", "country_code": "US", "city": "Ashburn"}}

    await producers.record_agent_execution_region(_event("evt-a", "dep-a", "ns-a"), "t1")
    await producers.record_agent_execution_region(_event("evt-b", "dep-b", "ns-b"), "t1")  # same place, other agent
    assert subjects == [("canonical-a", "dep-a"), ("canonical-b", "dep-b")]
    # A reference bound two ways in one namespace records nothing.
    await bindings.insert("b-dup", {"tenant_id": "t1", "source_namespace": "ns-a", "source_agent_ref": "runtime-1",
                                    "canonical_agent_entity_id": "canonical-z", "status": "active"})
    assert await producers.record_agent_execution_region(_event("evt-c", "dep-a", "ns-a"), "t1") is None
    assert len(subjects) == 2
    reset_in_memory_stores()


@pytest.mark.asyncio
async def test_a_cached_person_place_is_not_linked_after_location_consent_is_withdrawn(monkeypatch):
    """The cache is no licence: the person's location consent is re-asked before each link."""
    from graph.geo.location_facts import LocationFactRepository
    from repositories.repos import reset_in_memory_stores

    reset_in_memory_stores()
    facts = LocationFactRepository()
    consent = {"granted": True}

    async def _record_fact(fact, *, source, **kwargs):
        await facts.record(fact.model_copy(update={"location_id": "loc-p"}))
        return authority.LocationRecordOutcome(True, location_id="loc-p")

    async def _receipt(tenant_id, subject_id):
        return "rcpt-1" if consent["granted"] else None

    async def _entity(tenant_id, user_id):
        return "ent-1"

    async def _noop(*args, **kwargs):
        return None

    class _Repo:
        async def for_tenant(self, tenant_id):
            return TenantLocationPolicy(tenant_id=tenant_id, enabled_sources=["network_egress"])

    import identity.identity.profile_identity as profile_identity
    import intelligence.risk360.assessment_producer as risk_producer

    monkeypatch.setattr(producers, "record_location_fact", _record_fact)
    monkeypatch.setattr(producers, "TenantLocationPolicyRepository", _Repo)
    monkeypatch.setattr(producers, "_recent", producers._RecentSeen())
    monkeypatch.setattr(producers, "record_egress_place_timezone", _noop)
    monkeypatch.setattr(producers, "record_location_activity", _noop)
    monkeypatch.setattr(risk_producer, "assess_network_egress_risk", _noop)
    monkeypatch.setattr(authority, "_consent_receipt", _receipt)
    monkeypatch.setattr(profile_identity, "canonical_entity_for_sdk_user", _entity)

    def _event(event_id):
        return {"event_id": event_id, "user_id": "sdk-1", "timestamp": "2026-12-01T00:00:00Z",
                "server_context": {"country_code": "GB", "city": "London"}}

    await producers.record_network_egress(_event("evt-1"), "t1")
    await producers.record_network_egress(_event("evt-2"), "t1")  # cached repeat, consent stands
    assert [r["location_id"] for r in await facts.facts_for_observation("t1", "evt-2")] == ["loc-p"]

    consent["granted"] = False  # withdrawn while the place is still cached
    await producers.record_network_egress(_event("evt-3"), "t1")
    assert await facts.facts_for_observation("t1", "evt-3") == []
    # The place is forgotten, so the next event goes through the full authority check.
    assert producers._recent.seen_location(("t1", "sdk-1", "GB", None, "London")) is False
    reset_in_memory_stores()
