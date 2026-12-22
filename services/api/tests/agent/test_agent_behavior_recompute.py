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
from shared.contracts_models.epistemic import EpistemicStatus

T, AGENT = "tenant-recompute", "a1"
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
    report = await recompute.recompute_agent(T, AGENT)
    assert (report["applied"], report["superseded"]) == (False, 1)
    assert await _stored() == before


@pytest.mark.asyncio
async def test_a_finding_the_check_no_longer_makes_is_removed_and_the_risk_is_unknown(monkeypatch):
    events = await _tool_calls("succeeded")
    await _old_outside(events[0], monkeypatch)
    assert (await _latest())["claim_state"] != "unknown"
    report = await recompute.recompute_agent(T, AGENT, apply=True)
    assert (report["removed"], report["not_rechecked"]) == (1, 0)
    assert await _stored() == []
    assert (await _latest())["claim_state"] == "unknown"


@pytest.mark.asyncio
async def test_other_findings_stay_and_are_what_the_new_assessment_reads(monkeypatch):
    events = await _tool_calls("failed")
    await assess_subject_signals(tenant_id=T, subject_kind="agent", subject_id=AGENT, new_signals=[
        signals._signal(T, AGENT, "execution", "low_tool_success", EpistemicStatus.DERIVED, events)])
    await _old_outside(events[0], monkeypatch)
    await recompute.recompute_agent(T, AGENT, apply=True)
    assert [s["source"] for s in await _stored()] == ["agent_behavior.low_tool_success"]
    assert (await _latest())["dimensions"] == ["execution"]


@pytest.mark.asyncio
async def test_a_finding_whose_events_were_not_read_again_is_kept_and_counted(monkeypatch):
    await _tool_calls("succeeded")
    await _old_outside("an-event-older-than-the-read", monkeypatch)
    report = await recompute.recompute_agent(T, AGENT, apply=True)
    assert (report["removed"], report["not_rechecked"]) == (0, 1)
    assert [s["detector_version"] for s in await _stored()] == [OLD]


@pytest.mark.asyncio
async def test_another_tenant_is_never_touched(monkeypatch):
    events = await _tool_calls("succeeded")
    await _old_outside(events[0], monkeypatch)
    report = await recompute.recompute_agent("other-tenant", AGENT, apply=True)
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
    report = await recompute.recompute_agent(T, AGENT, apply=True)
    assert report["removed"] == 2
    assert await RiskSignalRepository().list_by_subject(T, "agent", "canon", limit=50) == []


# ── A finding that is still true is never removed (review of repair 1c) ──────


async def _event(event_id: str, kind: str, at: str, **properties) -> None:
    r = AgentExecutionProjector().project({
        "messageId": event_id, "type": kind, "tenantId": T, "timestamp": at,
        "properties": {"agentId": AGENT, **properties}})
    await silver_writer.SilverFactWriter()._persist_generic(r.table, r.rows)


async def _spend(event_id: str, at: str, amount: str, currency: str = "USD", **properties) -> None:
    await _event(event_id, "agent_transaction_settled", at,
                 **{"actionId": event_id, "amount": amount, "currency": currency, **properties})


async def _busy(n: int = 1000) -> None:
    """Enough newer events to push every earlier one out of the usual read."""
    for i in range(n):
        await _event(f"busy{i:04d}", "agent_tool_invocation_observed", f"2026-11-12T10:{i // 60:02d}:{i % 60:02d}Z",
                     toolName="t", status="succeeded")


async def _grant(grant_id: str = "g", **scope) -> None:
    from repositories.repos import DelegationRepository

    await DelegationRepository().insert(grant_id, {
        "delegation_id": grant_id, "tenant_id": T, "grantee_entity_id": AGENT, "grantor_entity_id": "p",
        "starts_at": "2026-01-01T00:00:00Z", "scope": scope, "status": "active"})


async def _bind():
    from actions.agent_marketplace.identity_binding import AgentDeploymentIdentityBindingRepository
    from intelligence.risk360.agent_crosswalk import canonical_agent_for_runtime_ref

    await AgentDeploymentIdentityBindingRepository().bind(
        tenant_id=T, source_namespace="custom", source_agent_ref=AGENT,
        canonical_agent_entity_id="canon", bound_by="admin", source_deployment_id="d")
    return await canonical_agent_for_runtime_ref(T, AGENT)


async def _old_copy(event_id: str, binding, monkeypatch) -> None:
    from intelligence.risk360.agent_crosswalk import crosswalk_signals

    with monkeypatch.context() as m:
        m.setattr(signals, "AUTHORITY_VERSION", OLD)
        found = signals.signals_from_authority_checks(T, AGENT, [{"status": "outside", "evidence": [event_id]}])
    await assess_subject_signals(tenant_id=T, subject_kind="agent", subject_id="canon",
                                 new_signals=crosswalk_signals(found, binding))


async def _stored_for(subject: str) -> list[dict]:
    return await RiskSignalRepository().list_by_subject(T, "agent", subject, limit=50)


async def _assert_confirmed() -> None:
    report = await recompute.recompute_agent(T, AGENT, apply=True)
    assert (report["confirmed"], report["removed"], report["not_rechecked"]) == (1, 0, 0)
    assert [s["detector_version"] for s in await _stored()] == [signals.AUTHORITY_VERSION]


@pytest.mark.asyncio
async def test_an_overspend_older_than_the_usual_read_is_confirmed(monkeypatch):
    await _grant(daily_limit="100")
    await _event("sp", "agent_subagent_spawned", "2026-10-01T00:00:00Z", childAgentId="kid")
    await _spend("s1", "2026-11-10T09:00:00Z", "90")
    await _spend("s2", "2026-11-10T11:00:00Z", "50")
    await _busy(999)
    await _old_outside("s2", monkeypatch)
    await _assert_confirmed()


@pytest.mark.asyncio
async def test_a_grant_cited_on_an_older_phase_still_applies(monkeypatch):
    await _grant("g1", max_amount="10")
    await _grant("g2", max_amount="1000")
    await _event("i", "agent_transaction_initiated", "2026-11-08T09:00:00Z",
                 actionId="o1", amount="50", currency="USD", delegationId="g1")
    await _spend("s", "2026-11-10T11:00:00Z", "50", actionId="o1")
    await _busy(999)
    await _old_outside("s", monkeypatch)
    await _assert_confirmed()


@pytest.mark.asyncio
async def test_a_history_too_long_to_read_whole_clears_nothing(monkeypatch):
    from actions.agent import behavior_read_model as reads

    events = await _tool_calls("succeeded")
    await _old_outside(events[0], monkeypatch)
    monkeypatch.setattr(reads, "WINDOW_FACT_MAX_PAGES", 1)
    monkeypatch.setattr(reads, "WINDOW_FACT_PAGE_LIMIT", 10)
    report = await recompute.recompute_agent(T, AGENT, apply=True)
    assert (report["removed"], report["not_rechecked"]) == (0, 1)
    assert [s["detector_version"] for s in await _stored()] == [OLD]


@pytest.mark.asyncio
async def test_a_true_finding_and_its_canonical_copy_are_both_kept(monkeypatch):
    await _grant(daily_limit="100")
    await _spend("s1", "2026-11-10T09:00:00Z", "90")
    await _spend("s2", "2026-11-10T11:00:00Z", "50")
    await _old_outside("s2", monkeypatch)
    await _old_copy("s2", await _bind(), monkeypatch)
    report = await recompute.recompute_agent(T, AGENT, apply=True)
    assert (report["confirmed"], report["removed"]) == (2, 0)
    for subject in (AGENT, "canon"):
        assert [s["detector_version"] for s in await _stored_for(subject)] == [signals.AUTHORITY_VERSION]


@pytest.mark.asyncio
async def test_a_group_finding_keeps_only_the_events_still_outside(monkeypatch):
    await _grant(daily_limit="100")
    await _spend("j1", "2026-11-09T09:00:00Z", "90", "JPY")
    await _spend("j2", "2026-11-09T10:00:00Z", "50")
    await _spend("s1", "2026-11-10T09:00:00Z", "90")
    await _spend("s2", "2026-11-10T11:00:00Z", "50")
    with monkeypatch.context() as m:
        m.setattr(signals, "AUTHORITY_VERSION", OLD)
        found = signals.signals_from_adversarial(T, AGENT, [
            {"kind": "authority_boundary_exceeded", "basis": "observed", "evidence": ["j2", "s2"]}])
    await assess_subject_signals(tenant_id=T, subject_kind="agent", subject_id=AGENT, new_signals=found)
    report = await recompute.recompute_agent(T, AGENT, apply=True)
    assert (report["confirmed"], report["removed"]) == (1, 0)
    (stored,) = await _stored()
    assert signals.evidence_events(stored) == {"s2"}


@pytest.mark.asyncio
async def test_a_stopped_recheck_can_be_finished_by_running_it_again(monkeypatch):
    events = await _tool_calls("succeeded")
    await _old_outside(events[0], monkeypatch)
    await _old_copy(events[0], await _bind(), monkeypatch)
    real, calls = RiskSignalRepository.delete_scoped, []

    async def stops_at_the_second(self, *args):
        calls.append(args)
        if len(calls) == 2:
            raise ConnectionError("stopped")
        return await real(self, *args)

    with monkeypatch.context() as m:
        m.setattr(RiskSignalRepository, "delete_scoped", stops_at_the_second)
        with pytest.raises(ConnectionError):
            await recompute.recompute_agent(T, AGENT, apply=True)
    assert await recompute.agents_to_recheck(T) == [AGENT]
    await recompute.recompute_agent(T, AGENT, apply=True)
    assert await _stored_for(AGENT) == await _stored_for("canon") == []


@pytest.mark.asyncio
async def test_a_copy_left_after_its_binding_ended_is_still_rechecked(monkeypatch):
    from actions.agent_marketplace.identity_binding import AgentDeploymentIdentityBindingRepository

    events = await _tool_calls("succeeded")
    binding = await _bind()
    await _old_copy(events[0], binding, monkeypatch)
    await AgentDeploymentIdentityBindingRepository().update(binding.binding_ids[0], {"status": "revoked"})
    assert await recompute.agents_to_recheck(T) == [AGENT]
    assert (await recompute.recompute_agent(T, AGENT, apply=True))["removed"] == 1


@pytest.mark.asyncio
async def test_the_recheck_sends_no_alert_and_writes_no_snapshot(monkeypatch):
    from intelligence.agent_behavior import scheduler

    events = await _tool_calls("succeeded")
    await _old_outside(events[0], monkeypatch)

    async def never(*args, **kwargs):
        raise AssertionError("the recheck must not run the behavior job")

    monkeypatch.setattr(scheduler, "run_agent", never)
    assert (await recompute.recompute_agent(T, AGENT, apply=True))["removed"] == 1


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
