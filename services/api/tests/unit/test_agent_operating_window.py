"""An agent's execution time is judged against its deployment's declared hours."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

import graph.geo.location_producers as producers
import intelligence.risk360.assessment_producer as producer
from actions.agent.deployments import AgentDeployment
from actions.agent.operating_window import normalize_operating_window, within_operating_window
from ingestion.ingestion.workers import _validated_agent_deployment_marker
from intelligence.risk360.signals import signal_from_agent_operating_window

WEEKDAYS_9_TO_5_NY = {"timezone": "America/New_York",
                      "ranges": [{"days": ["mon", "tue", "wed", "thu", "fri"], "start": "09:00", "end": "17:00"}]}
NIGHT_SHIFT_UTC = {"timezone": "UTC", "ranges": [{"days": ["fri"], "start": "22:00", "end": "06:00"}]}


def _at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def test_window_is_read_in_its_own_zone_across_daylight_saving():
    window = normalize_operating_window(WEEKDAYS_9_TO_5_NY)
    # Wednesday 14:00 UTC is 09:00 EST (winter) and 10:00 EDT (summer).
    assert within_operating_window(window, _at("2026-12-02T14:00:00"))
    assert within_operating_window(window, _at("2026-07-01T13:00:00"))
    # 13:30 UTC in winter is 08:30 New York: before the window opens.
    assert not within_operating_window(window, _at("2026-12-02T13:30:00"))
    # Saturday is outside.
    assert not within_operating_window(window, _at("2026-12-05T15:00:00"))


def test_a_range_crossing_midnight_belongs_to_its_start_day():
    window = normalize_operating_window(NIGHT_SHIFT_UTC)
    assert within_operating_window(window, _at("2026-12-04T23:00:00"))  # Friday night
    assert within_operating_window(window, _at("2026-12-05T05:59:00"))  # into Saturday
    assert not within_operating_window(window, _at("2026-12-05T06:00:00"))
    assert not within_operating_window(window, _at("2026-12-05T23:00:00"))  # Saturday night


def test_window_validation_rejects_bad_declarations():
    with pytest.raises(ValueError):
        normalize_operating_window({"timezone": "Mars/Base", "ranges": [{"days": ["mon"], "start": "09:00", "end": "10:00"}]})
    with pytest.raises(ValueError):
        normalize_operating_window({"timezone": "UTC", "ranges": [{"days": ["mon"], "start": "9am", "end": "10:00"}]})
    with pytest.raises(ValueError):
        normalize_operating_window({"timezone": "UTC", "ranges": [{"days": ["someday"], "start": "09:00", "end": "10:00"}]})
    with pytest.raises(ValueError):
        normalize_operating_window({"timezone": "UTC", "ranges": []})
    assert normalize_operating_window(None) is None


def test_deployment_carries_a_normalized_window():
    deployment = AgentDeployment(
        tenant_id="t1", agent_id="agent-1", display_name="Agent", external_platform="api_agent",
        authorized_operating_window={"timezone": "UTC", "ranges": [{"days": ["Friday", "mon"], "start": "09:00", "end": "10:00"}]},
    )
    assert deployment.authorized_operating_window["ranges"][0]["days"] == ["mon", "fri"]
    with pytest.raises(ValidationError):
        AgentDeployment(tenant_id="t1", agent_id="a", display_name="A", external_platform="api_agent",
                        authorized_operating_window={"timezone": "UTC"})


def _signals(window, at):
    return signal_from_agent_operating_window(
        tenant_id="t1", agent_id="agent-1", deployment_id="dep-1", window=window,
        observed_at=at, source_event_id="evt-run",
    )


def test_outside_the_window_the_agent_gets_an_inferred_agentic_signal():
    assert _signals(WEEKDAYS_9_TO_5_NY, _at("2026-12-02T15:00:00")) == []
    assert _signals(None, _at("2026-12-05T15:00:00")) == []
    assert _signals(WEEKDAYS_9_TO_5_NY, None) == []
    [signal] = _signals(WEEKDAYS_9_TO_5_NY, _at("2026-12-05T15:00:00"))
    assert (signal.subject_kind, signal.subject_id) == ("agent", "agent-1")
    assert signal.risk_dimension == "agentic"
    assert signal.claim_state.value == "inferred" and signal.score is None
    assert {ref.id for ref in signal.evidence_refs} >= {"evt-run"}


def test_marker_sanitizer_keeps_only_a_valid_window():
    good = _validated_agent_deployment_marker({"validated_agent_deployment": {
        "deployment_id": "dep-1", "agent_id": "agent-1", "authorized_operating_window": NIGHT_SHIFT_UTC,
    }})
    assert good["authorized_operating_window"]["timezone"] == "UTC"
    bad = _validated_agent_deployment_marker({"validated_agent_deployment": {
        "deployment_id": "dep-1", "agent_id": "agent-1", "authorized_operating_window": {"timezone": "nope"},
    }})
    assert "authorized_operating_window" not in bad


@pytest.mark.asyncio
async def test_recorder_assesses_the_agent_on_every_validated_event(monkeypatch):
    seen = []

    async def _assess(**kwargs):
        seen.append(kwargs)
        return {"ok": True}

    async def _egress(payload, tenant_id):
        return None

    async def _territory(**kwargs):
        return None

    monkeypatch.setattr(producer, "assess_subject_signals", _assess)
    monkeypatch.setattr(producer, "assess_agent_execution_territory", _territory)
    monkeypatch.setattr(producers, "record_network_egress", _egress)

    class _Event:
        tenant_id = "t1"
        payload = {
            "event_id": "evt-run", "timestamp": "2026-12-05T15:00:00Z",
            "validated_agent_deployment": {
                "deployment_id": "dep-1", "agent_id": "agent-1",
                "authorized_operating_window": WEEKDAYS_9_TO_5_NY,
            },
        }

    await producers.location_fact_recorder(_Event())
    assert [(c["subject_kind"], c["subject_id"]) for c in seen] == [("agent", "agent-1")]


@pytest.mark.asyncio
async def test_risk_lands_on_the_canonical_agent_its_deployment_is_bound_to(monkeypatch):
    """runtime-1 bound to canonical-1 in its namespace: the assessment is canonical-1's, which Agent360 reads."""
    from actions.agent_marketplace.identity_binding import AgentDeploymentIdentityBindingRepository
    from repositories.repos import reset_in_memory_stores

    reset_in_memory_stores()
    seen = []

    async def _assess(**kwargs):
        seen.append((kwargs["subject_kind"], kwargs["subject_id"]))
        return {"ok": True}

    monkeypatch.setattr(producer, "assess_subject_signals", _assess)
    marker = _validated_agent_deployment_marker({"validated_agent_deployment": {
        "deployment_id": "dep-1", "agent_id": "runtime-1", "agent_source_namespace": "Acme-Runtime",
        "authorized_operating_window": WEEKDAYS_9_TO_5_NY,
    }})
    assert marker["agent_source_namespace"] == "acme-runtime"
    payload = {"event_id": "evt-run", "timestamp": "2026-12-05T15:00:00Z", "validated_agent_deployment": marker}

    # No binding: the source reference is the only identity there is.
    await producer.assess_agent_operating_window(tenant_id="t1", payload=payload)
    bindings = AgentDeploymentIdentityBindingRepository()
    row = {"tenant_id": "t1", "source_namespace": "acme-runtime", "source_agent_ref": "runtime-1",
           "canonical_agent_entity_id": "canonical-1", "status": "active", "source_deployment_id": "dep-1"}
    await bindings.insert("b1", row)
    await bindings.insert("bx", {**row, "tenant_id": "t2", "canonical_agent_entity_id": "other"})
    await producer.assess_agent_operating_window(tenant_id="t1", payload=payload)
    # Bound two ways: no guess, nothing recorded.
    await bindings.insert("b2", {**row, "canonical_agent_entity_id": "canonical-2"})
    await producer.assess_agent_operating_window(tenant_id="t1", payload=payload)
    assert seen == [("agent", "runtime-1"), ("agent", "canonical-1")]
    reset_in_memory_stores()
