"""An agent's own network place is judged against its declared territory, not the person's risk."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

import graph.geo.location_producers as producers
import intelligence.risk360.assessment_producer as producer
from actions.agent.deployments import AgentDeployment
from ingestion.ingestion.workers import _validated_agent_deployment_marker
from intelligence.risk360.signals import signal_from_agent_execution_territory


def _payload(country: str = "US", territory=("US", "IE"), **context) -> dict:
    marker = {"deployment_id": "dep-1", "agent_id": "agent-1"}
    if territory is not None:
        marker["authorized_execution_countries"] = list(territory)
    return {
        "event_id": "evt-run",
        "timestamp": "2026-12-01T04:00:00Z",
        "user_id": "sdk-user-1",
        "validated_agent_deployment": marker,
        "server_context": {
            "enrichment_state": "ready", "country_code": country,
            "asn_class": "datacenter", "datacenter_likelihood": 0.9, **context,
        },
    }


def _signals(country, territory):
    return signal_from_agent_execution_territory(
        tenant_id="t1", agent_id="agent-1", deployment_id="dep-1",
        observed_country=country, authorized_countries=territory,
        source_event_id="evt-run",
    )


def test_inside_the_territory_even_a_datacenter_is_expected():
    assert _signals("US", ["US", "IE"]) == []
    assert _signals("us", ["US"]) == []


def test_no_declared_territory_or_unknown_country_is_not_a_violation():
    assert _signals("SG", []) == []
    assert _signals(None, ["US"]) == []
    assert _signals("", ["US"]) == []


def test_outside_the_territory_the_agent_gets_an_inferred_geographic_signal():
    [signal] = _signals("SG", ["US", "IE"])
    assert (signal.subject_kind, signal.subject_id) == ("agent", "agent-1")
    assert signal.risk_dimension == "geographic"
    assert signal.claim_state.value == "inferred"
    assert signal.score is None
    assert {ref.id for ref in signal.evidence_refs} >= {"evt-run"}
    assert any(ref.uri == "store://agent_deployments/dep-1" for ref in signal.evidence_refs)
    # Each event is its own observation.
    [other] = signal_from_agent_execution_territory(
        tenant_id="t1", agent_id="agent-1", deployment_id="dep-1",
        observed_country="SG", authorized_countries=["US"], source_event_id="evt-other",
    )
    assert other.signal_id != signal.signal_id


@pytest.mark.asyncio
async def test_assessment_reads_the_territory_from_the_validated_marker(monkeypatch):
    calls = []

    async def _assess(**kwargs):
        calls.append(kwargs)
        return {"assessment_id": "a1"}

    monkeypatch.setattr(producer, "assess_subject_signals", _assess)
    assert await producer.assess_agent_execution_territory(tenant_id="t1", payload=_payload("US")) is None
    assert await producer.assess_agent_execution_territory(
        tenant_id="t1", payload=_payload("SG", territory=None)) is None
    assert await producer.assess_agent_execution_territory(
        tenant_id="t1", payload={**_payload("SG"), "server_context": {"enrichment_state": "failed"}}) is None
    assert calls == []
    result = await producer.assess_agent_execution_territory(tenant_id="t1", payload=_payload("SG"))
    assert result == {"assessment_id": "a1"}
    [call] = calls
    assert (call["subject_kind"], call["subject_id"]) == ("agent", "agent-1")


@pytest.mark.asyncio
async def test_an_sdk_claim_alone_is_never_judged(monkeypatch):
    async def _never(**kwargs):  # pragma: no cover - must not run
        raise AssertionError("an unvalidated claim must not be assessed")

    monkeypatch.setattr(producer, "assess_subject_signals", _never)
    payload = _payload("SG")
    payload.pop("validated_agent_deployment")
    payload["context"] = {"agentDeployment": {"deploymentId": "dep-1", "agentId": "agent-1"}}
    assert await producer.assess_agent_execution_territory(tenant_id="t1", payload=payload) is None


@pytest.mark.asyncio
async def test_the_stream_consumer_judges_the_agent_and_never_the_person(monkeypatch):
    territory_calls, person_calls = [], []

    async def _territory(**kwargs):
        territory_calls.append(kwargs)

    async def _person_risk(**kwargs):  # pragma: no cover - must not run
        person_calls.append(kwargs)

    async def _egress(payload, tenant_id):
        return None  # the person's location path skips agent events itself

    monkeypatch.setattr(producer, "assess_agent_execution_territory", _territory)
    monkeypatch.setattr(producer, "assess_network_egress_risk", _person_risk)
    monkeypatch.setattr(producers, "record_network_egress", _egress)

    class _Event:
        tenant_id = "t1"
        payload = _payload("SG")

    await producers.location_fact_recorder(_Event())
    assert [c["tenant_id"] for c in territory_calls] == ["t1"]
    assert person_calls == []

    class _HumanEvent:
        tenant_id = "t1"
        payload = {k: v for k, v in _payload("SG").items() if k != "validated_agent_deployment"}

    territory_calls.clear()
    await producers.location_fact_recorder(_HumanEvent())
    assert territory_calls == []


def test_the_marker_keeps_only_valid_territory_codes():
    marker = _validated_agent_deployment_marker({"validated_agent_deployment": {
        "deployment_id": "dep-1", "agent_id": "agent-1",
        "authorized_execution_countries": ["US", "ie", "USA", 7, "IE"],
    }})
    assert marker["authorized_execution_countries"] == ["US", "IE"]
    bare = _validated_agent_deployment_marker({"validated_agent_deployment": {
        "deployment_id": "dep-1", "agent_id": "agent-1", "authorized_execution_countries": ["usa"],
    }})
    assert "authorized_execution_countries" not in bare


def _deployment(**overrides) -> AgentDeployment:
    return AgentDeployment(
        tenant_id="t1", agent_id="agent-1", display_name="Agent",
        external_platform="api_agent", **overrides,
    )


def test_deployment_territory_is_normalized_and_validated():
    assert _deployment().authorized_execution_countries == []
    assert _deployment(authorized_execution_countries=[" us", "IE", "US"]).authorized_execution_countries == ["US", "IE"]
    with pytest.raises(ValidationError):
        _deployment(authorized_execution_countries=["USA"])
    with pytest.raises(ValidationError):
        _deployment(authorized_execution_countries=["U1"])
