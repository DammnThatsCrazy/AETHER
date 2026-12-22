"""Results stored by the earlier permission check are not read as new ones."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from ingestion.silver import writer as silver_writer
from ingestion.silver.projectors.agent_execution_projector import AgentExecutionProjector
from intelligence.agent_behavior import recompute
from intelligence.risk360 import agent_behavior_signals as signals
from intelligence.risk360.assessment_producer import assess_subject_signals
from intelligence.risk360.store import RiskAssessmentRepository, RiskSignalRepository
from repositories.repos import reset_in_memory_stores

T, AGENT = "tenant-recompute", "a1"
NOW = datetime(2026, 11, 2, 3, 0, tzinfo=timezone.utc)
OLD = "agent_behavior_model/1"


@pytest.fixture(autouse=True)
def _clean():
    reset_in_memory_stores()
    silver_writer.reset_local_tables()
    yield
    reset_in_memory_stores()
    silver_writer.reset_local_tables()


async def _tool_calls(status: str) -> list[str]:
    for i in range(30):
        r = AgentExecutionProjector().project({
            "messageId": f"m{i:03d}", "type": "agent_tool_invocation_observed", "tenantId": T,
            "timestamp": f"2026-11-01T10:00:{i:02d}Z",
            "properties": {"agentId": AGENT, "toolName": "t", "status": status}})
        await silver_writer.SilverFactWriter()._persist_generic(r.table, r.rows)
    from actions.agent.behavior_read_model import load_behavior_inputs

    return [f.event_id for f in (await load_behavior_inputs(T, AGENT, include_handoffs=False)).facts]


async def _old_outside(event_id: str, monkeypatch) -> None:
    """An ``outside permission`` signal as the earlier check stored it."""
    with monkeypatch.context() as m:
        m.setattr(signals, "AUTHORITY_VERSION", OLD)
        found = signals.signals_from_authority_checks(T, AGENT, [{"status": "outside", "evidence": [event_id]}])
    await assess_subject_signals(tenant_id=T, subject_kind="agent", subject_id=AGENT, new_signals=found,
                                 observed_at=datetime(2026, 10, 1, tzinfo=timezone.utc))


async def _stored() -> list[dict]:
    return await RiskSignalRepository().list_by_subject(T, "agent", AGENT, limit=50)


async def _latest() -> dict:
    rows = await RiskAssessmentRepository().list_by_subject(T, "agent", AGENT, limit=50)
    return max(rows, key=lambda r: str(r.get("assessed_at") or ""))


def test_the_permission_check_has_its_own_version():
    (outside,) = signals.signals_from_authority_checks(T, AGENT, [{"status": "outside", "evidence": ["e"]}])
    (attack,) = signals.signals_from_adversarial(
        T, AGENT, [{"kind": "authority_boundary_exceeded", "basis": "observed", "evidence": ["e"]}])
    (guard,) = signals.signals_from_adversarial(
        T, AGENT, [{"kind": "guardrail_triggered", "basis": "observed", "evidence": ["e"]}])
    assert outside.detector_version == attack.detector_version == signals.AUTHORITY_VERSION != OLD
    assert guard.detector_version == OLD  # what it reads did not change


@pytest.mark.asyncio
async def test_looking_changes_nothing(monkeypatch):
    events = await _tool_calls("succeeded")
    await _old_outside(events[0], monkeypatch)
    before = await _stored()
    report = await recompute.recompute_agent(T, AGENT, now=NOW)
    assert (report["applied"], report["superseded"]) == (False, 1)
    assert await _stored() == before


@pytest.mark.asyncio
async def test_a_finding_the_check_no_longer_makes_is_removed_and_the_risk_is_unknown(monkeypatch):
    events = await _tool_calls("succeeded")
    await _old_outside(events[0], monkeypatch)
    assert (await _latest())["claim_state"] != "unknown"
    report = await recompute.recompute_agent(T, AGENT, now=NOW, apply=True)
    assert (report["removed"], report["not_rechecked"]) == (1, 0)
    assert await _stored() == []
    assert (await _latest())["claim_state"] == "unknown"


@pytest.mark.asyncio
async def test_other_findings_stay_and_are_what_the_new_assessment_reads(monkeypatch):
    events = await _tool_calls("failed")
    await _old_outside(events[0], monkeypatch)
    await recompute.recompute_agent(T, AGENT, now=NOW, apply=True)
    assert [s["source"] for s in await _stored()] == ["agent_behavior.low_tool_success"]
    assert (await _latest())["dimensions"] == ["execution"]


@pytest.mark.asyncio
async def test_a_finding_whose_events_were_not_read_again_is_kept_and_counted(monkeypatch):
    await _tool_calls("succeeded")
    await _old_outside("an-event-older-than-the-read", monkeypatch)
    report = await recompute.recompute_agent(T, AGENT, now=NOW, apply=True)
    assert (report["removed"], report["not_rechecked"]) == (0, 1)
    assert [s["detector_version"] for s in await _stored()] == [OLD]


@pytest.mark.asyncio
async def test_another_tenant_is_never_touched(monkeypatch):
    events = await _tool_calls("succeeded")
    await _old_outside(events[0], monkeypatch)
    report = await recompute.recompute_agent("other-tenant", AGENT, now=NOW, apply=True)
    assert report["superseded"] == 0 and len(await _stored()) == 1


@pytest.mark.asyncio
async def test_the_copy_under_the_canonical_agent_is_removed_too(monkeypatch):
    from actions.agent_marketplace.identity_binding import AgentDeploymentIdentityBindingRepository
    from intelligence.risk360.agent_crosswalk import canonical_agent_for_runtime_ref, crosswalk_signals

    events = await _tool_calls("succeeded")
    await _old_outside(events[0], monkeypatch)
    await AgentDeploymentIdentityBindingRepository().bind(
        tenant_id=T, source_namespace="custom", source_agent_ref=AGENT,
        canonical_agent_entity_id="canon", bound_by="admin", source_deployment_id="d")
    binding = await canonical_agent_for_runtime_ref(T, AGENT)
    with monkeypatch.context() as m:
        m.setattr(signals, "AUTHORITY_VERSION", OLD)
        found = signals.signals_from_authority_checks(T, AGENT, [{"status": "outside", "evidence": [events[0]]}])
    await assess_subject_signals(tenant_id=T, subject_kind="agent", subject_id="canon",
                                 new_signals=crosswalk_signals(found, binding))
    report = await recompute.recompute_agent(T, AGENT, now=NOW, apply=True)
    assert report["removed"] == 2
    assert await RiskSignalRepository().list_by_subject(T, "agent", "canon", limit=50) == []


@pytest.mark.asyncio
async def test_a_cut_short_read_does_not_clear_a_finding_whose_earlier_spends_may_be_unread(monkeypatch):
    """Daily limits add up a day's earlier spends; the oldest day read may lack some."""
    from actions.agent import behavior_read_model as reads

    events = await _tool_calls("succeeded")
    await _old_outside(events[0], monkeypatch)
    real = reads.load_behavior_facts

    async def cut_short(*args, **kwargs):
        return (await real(*args, **kwargs))[0], True

    monkeypatch.setattr(reads, "load_behavior_facts", cut_short)
    report = await recompute.recompute_agent(T, AGENT, now=NOW, apply=True)
    assert (report["removed"], report["not_rechecked"]) == (0, 1)


@pytest.mark.asyncio
async def test_a_tenants_agents_come_from_its_stored_findings(monkeypatch):
    """An agent with no active deployment still has findings to recheck."""
    events = await _tool_calls("succeeded")
    await _old_outside(events[0], monkeypatch)
    assert await recompute.agents_to_recheck(T) == [AGENT]
    assert await recompute.agents_to_recheck("other-tenant") == []


def test_the_command_only_counts_without_apply(monkeypatch, capsys):
    import asyncio
    import json

    asyncio.run(_seed(monkeypatch))
    monkeypatch.setattr("sys.argv", ["recompute", "--tenant", T])
    assert recompute.main() == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert (out["agent_ref"], out["applied"], out["superseded"]) == (AGENT, False, 1)


async def _seed(monkeypatch) -> None:
    await _old_outside((await _tool_calls("succeeded"))[0], monkeypatch)
