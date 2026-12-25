"""Scheduled agent behavior job (default OFF, derived writes only)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import pytest

from ingestion.silver import writer as silver_writer
from ingestion.silver.projectors.agent_execution_projector import AgentExecutionProjector
from intelligence.agent_behavior import scheduler
from intelligence.agent_behavior.snapshot_store import BehaviorSnapshotRepository
from repositories.repos import reset_in_memory_stores

T = "tenant-sched"
NOW = datetime(2026, 11, 2, 3, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _clean():
    reset_in_memory_stores()
    silver_writer.reset_local_tables()
    yield
    reset_in_memory_stores()
    silver_writer.reset_local_tables()


async def _facts(day, status, n=30, agent="a1"):
    for i in range(n):
        r = AgentExecutionProjector().project({
            "messageId": f"{agent}-{day}-{i:03d}", "type": "agent_tool_invocation_observed", "tenantId": T,
            "timestamp": f"2026-11-{day}T10:00:{i:02d}Z",
            "properties": {"agentId": agent, "toolName": "t", "status": status}})
        await silver_writer.SilverFactWriter()._persist_generic(r.table, r.rows)


def test_window_is_the_last_complete_utc_day():
    assert scheduler.last_complete_day(NOW) == ("2026-11-01T00:00:00Z", "2026-11-02T00:00:00Z")
    assert scheduler.last_complete_day(datetime(2026, 11, 2, 0, 0, tzinfo=timezone.utc))[0] == "2026-11-01T00:00:00Z"


@pytest.mark.asyncio
async def test_pass_records_snapshots_is_idempotent_and_skips_agents_without_facts():
    await _facts("01", "succeeded")
    first = await scheduler.run_once(NOW, agents=[(T, "a1"), (T, "ghost")])
    again = await scheduler.run_once(NOW, agents=[(T, "a1"), (T, "ghost")])
    assert first.snapshots_recorded == 1 and first.skipped_no_facts == 1 and not first.errors
    assert again.snapshots_recorded == 1
    rows = await BehaviorSnapshotRepository().windows(T, "a1")
    assert len(rows) == 1 and rows[0]["window_start"] == "2026-11-01T00:00:00Z"
    assert await BehaviorSnapshotRepository().windows("other-tenant", "a1") == []


@pytest.mark.asyncio
async def test_second_day_with_separated_behavior_detects_drift_and_persists_an_assessment():
    from intelligence.risk360.store import RiskAssessmentRepository

    await _facts("01", "succeeded")
    await scheduler.run_once(NOW, agents=[(T, "a1")])
    await _facts("02", "failed")
    nxt = datetime(2026, 11, 3, 3, 0, tzinfo=timezone.utc)
    report = await scheduler.run_once(nxt, agents=[(T, "a1")])
    assert report.drift_detected == 1 and report.assessments_persisted == 1
    rows = await RiskAssessmentRepository().find_many(filters={"tenant_id": T}, limit=10)
    assert rows and all(r.get("tenant_id") == T for r in rows)


@pytest.mark.asyncio
async def test_one_agent_failure_does_not_stop_the_pass(monkeypatch):
    await _facts("01", "succeeded", agent="good")
    real = scheduler.run_agent

    async def flaky(tenant, agent, window, report):
        if agent == "bad":
            raise RuntimeError("boom")
        await real(tenant, agent, window, report)

    monkeypatch.setattr(scheduler, "run_agent", flaky)
    report = await scheduler.run_once(NOW, agents=[(T, "bad"), (T, "good")])
    assert report.snapshots_recorded == 1 and report.errors == [f"{T}:bad:RuntimeError"]


@pytest.mark.asyncio
async def test_active_agents_lists_only_active_registered_deployments():
    from actions.agent.deployments import get_deployment_repository

    repo = get_deployment_repository()
    mk = lambda agent, t: repo.create(t, {"agent_id": agent, "display_name": "b", "external_platform": "web_widget",  # noqa: E731
                                          "environment": "production", "consent_mode": "tenant_managed"},
                                      actor="t", request_id="r")
    live, paused = await mk("live", T), await mk("paused", T)
    await mk("other", "tenant-b")
    await repo.transition(T, paused["id"], "paused", actor="t", request_id="r")
    # the in-memory repository is process-shared, so ignore other tests' tenants
    active, registered = await scheduler.active_agents()
    mine = [p for p in scheduler.fair_batch(active, 500, registered=registered) if p[0] in {T, "tenant-b"}]
    assert mine == [("tenant-b", "other"), (T, "live")]
    assert live["id"]


def test_worker_is_registered_off_by_default_under_maintenance():
    import dataclasses

    from config.settings import settings
    from workers.runtime.roles import ROLE_TO_SPEC_NAMES
    from workers.runtime.specs import build_worker_specs

    assert "agent_behavior_jobs" in ROLE_TO_SPEC_NAMES["maintenance"]
    spec = next(sp for sp in build_worker_specs(registry=None, settings=settings) if sp.name == "agent_behavior_jobs")
    assert spec.enabled() is False and not getattr(spec, "required", False)
    on = dataclasses.replace(settings.external_agent_telemetry, behavior_jobs_enabled=True)
    patched = dataclasses.replace(settings, external_agent_telemetry=on)
    spec_on = next(sp for sp in build_worker_specs(registry=None, settings=patched) if sp.name == "agent_behavior_jobs")
    assert spec_on.enabled() is True



@pytest.mark.asyncio
async def test_window_snapshot_is_not_crowded_out_by_newer_traffic():
    """1,200 facts today must not hide yesterday's 30 from yesterday's snapshot:
    the snapshot pages through the requested window instead of reading the newest 1,000."""
    await _facts("01", "succeeded", n=30)
    for i in range(1200):
        r = AgentExecutionProjector().project({
            "messageId": f"a1-02-{i:04d}", "type": "agent_tool_invocation_observed", "tenantId": T,
            "timestamp": f"2026-11-02T{1 + i // 3600:02d}:{(i // 60) % 60:02d}:{i % 60:02d}Z",
            "properties": {"agentId": "a1", "toolName": "t", "status": "failed"}})
        await silver_writer.SilverFactWriter()._persist_generic(r.table, r.rows)
    later = datetime(2026, 11, 2, 23, 0, tzinfo=timezone.utc)  # window is still 2026-11-01
    report = await scheduler.run_once(later, agents=[(T, "a1")])
    assert report.snapshots_recorded == 1 and report.skipped_truncated_snapshots == 0
    [row] = await BehaviorSnapshotRepository().windows(T, "a1")
    snap = row["snapshot"]
    assert snap["window"] == ["2026-11-01T00:00:00Z", "2026-11-02T00:00:00Z"]
    assert snap["rates"]["tool_success_rate"]["n"] == 30
    assert snap["rates"]["tool_success_rate"]["value"] == 1.0


@pytest.mark.asyncio
async def test_window_too_large_to_read_whole_never_overwrites_a_stored_snapshot(monkeypatch):
    from actions.agent import behavior_read_model

    await _facts("01", "succeeded", n=30)
    first = await scheduler.run_once(NOW, agents=[(T, "a1")])
    assert first.snapshots_recorded == 1
    before = await BehaviorSnapshotRepository().windows(T, "a1")

    monkeypatch.setattr(behavior_read_model, "WINDOW_FACT_PAGE_LIMIT", 5)
    monkeypatch.setattr(behavior_read_model, "WINDOW_FACT_MAX_PAGES", 2)
    again = await scheduler.run_once(NOW, agents=[(T, "a1")])
    assert again.snapshots_recorded == 0 and again.skipped_truncated_snapshots == 1
    assert await BehaviorSnapshotRepository().windows(T, "a1") == before


def _registry(monkeypatch, pairs):
    """The registered deployments; the caller may change the rows between passes."""
    from actions.agent import deployments

    rows = [{"tenant_id": t, "agent_id": a, "status": "active"} for t, a in pairs]

    class Registry:
        async def list_all(self):
            return rows

    monkeypatch.setattr(deployments, "get_deployment_repository", lambda: Registry())
    return rows


@pytest.fixture
def visits(monkeypatch):
    """Agents in the order the job worked on them, without the work itself."""
    seen: list[tuple[str, str]] = []

    async def visit(tenant, agent, window, report):
        seen.append((tenant, agent))

    monkeypatch.setattr(scheduler, "run_agent", visit)
    return seen


async def _new_process_pass(monkeypatch):
    """One pass in a process that has just started: nothing remembered in memory."""
    monkeypatch.setattr(scheduler, "_rotation_after", None, raising=False)
    return await scheduler.run_once(NOW, tenants=[])


def _agents(n, tenant=T):
    return [(tenant, f"a{i:04d}") for i in range(n)]


@pytest.mark.asyncio
async def test_a_restart_continues_after_the_last_finished_agent(monkeypatch, visits):
    from repositories.repos import BehaviorRotationRepository

    _registry(monkeypatch, _agents(5))
    monkeypatch.setattr(scheduler, "MAX_AGENTS_PER_PASS", 2)
    await _new_process_pass(monkeypatch)
    assert await BehaviorRotationRepository().position() == (T, "a0001", 1)  # kept in storage, not in the process
    await _new_process_pass(monkeypatch)
    assert visits == _agents(4)


@pytest.mark.asyncio
async def test_2001_agents_are_all_reached_in_five_passes_with_a_restart_each_time(monkeypatch, visits):
    _registry(monkeypatch, _agents(1900) + _agents(101, "tenant-b"))
    for _ in range(5):
        await _new_process_pass(monkeypatch)
    assert len(visits) == 2500 and len(set(visits)) == 2001
    assert len(set(visits[:2001])) == 2001


@pytest.mark.asyncio
async def test_a_pass_that_stops_halfway_repeats_none_and_skips_none(monkeypatch, visits):
    _registry(monkeypatch, _agents(4))
    visit = scheduler.run_agent

    async def stopped(tenant, agent, window, report):
        if agent == "a0002":
            raise asyncio.CancelledError
        await visit(tenant, agent, window, report)

    monkeypatch.setattr(scheduler, "run_agent", stopped)
    with pytest.raises(asyncio.CancelledError):
        await scheduler.run_once(NOW, tenants=[])
    monkeypatch.setattr(scheduler, "run_agent", visit)
    monkeypatch.setattr(scheduler, "MAX_AGENTS_PER_PASS", 2)
    await scheduler.run_once(NOW, tenants=[])
    assert visits == _agents(4)


@pytest.mark.asyncio
async def test_a_second_job_cannot_move_the_position_back(monkeypatch, visits):
    from repositories.repos import BehaviorRotationRepository

    _registry(monkeypatch, _agents(6))
    rotation = BehaviorRotationRepository()
    assert await rotation.advance(None, (T, "a0000", 0))
    assert not await rotation.advance(None, (T, "a0003", 3))
    assert await rotation.advance((T, "a0000", 0), (T, "a0001", 1))
    assert not await rotation.advance((T, "a0000", 0), (T, "a0000", 0))
    assert await rotation.position() == (T, "a0001", 1)

    visit = scheduler.run_agent

    async def overtaken(tenant, agent, window, report):
        await visit(tenant, agent, window, report)
        await rotation.advance((T, "a0001", 1), (T, "a0004", 4))  # the other job, further along

    monkeypatch.setattr(scheduler, "run_agent", overtaken)
    report = await scheduler.run_once(NOW, tenants=[])
    assert await rotation.position() == (T, "a0004", 4)
    assert visits == [(T, "a0002")] and report.agents_not_reached == 5  # leaves the rest to the other job


@pytest.mark.asyncio
async def test_a_removed_agent_does_not_restart_the_rotation(monkeypatch, visits):
    rows = _registry(monkeypatch, _agents(4) + _agents(4, "tenant-b"))
    monkeypatch.setattr(scheduler, "MAX_AGENTS_PER_PASS", 4)
    await scheduler.run_once(NOW, tenants=[])
    assert set(visits) == {*_agents(2), *_agents(2, "tenant-b")}
    for row in rows:
        if row["agent_id"] == "a0000" or (row["tenant_id"], row["agent_id"]) == visits[-1]:
            row["status"] = "revoked"
    await scheduler.run_once(NOW, tenants=[])
    assert set(visits[4:]) == {(t, a) for t in (T, "tenant-b") for a in ("a0002", "a0003")}


@pytest.mark.asyncio
async def test_a_newly_registered_agent_makes_the_job_skip_none(monkeypatch, visits):
    tenants = [f"t{i:03d}" for i in range(100)]
    before = [(t, f"a{i}") for t in tenants for i in range(5)]
    rows = _registry(monkeypatch, before)
    monkeypatch.setattr(scheduler, "MAX_AGENTS_PER_PASS", 150)
    await scheduler.run_once(NOW, tenants=[])
    # Sorts before the saved agent, in the saved agent's own tenant.
    rows.append({"tenant_id": visits[-1][0], "agent_id": "a", "status": "active"})
    for _ in range(3):
        await scheduler.run_once(NOW, tenants=[])
    assert set(before) <= set(visits) and len(visits) == 600


@pytest.mark.asyncio
async def test_a_tenant_that_disappears_does_not_restart_the_rotation(monkeypatch, visits):
    rows = _registry(monkeypatch, [(t, f"a{i}") for t in ("t-a", "t-b", "t-c") for i in range(4)])
    monkeypatch.setattr(scheduler, "MAX_AGENTS_PER_PASS", 8)
    await scheduler.run_once(NOW, tenants=[])
    assert visits[-1] == ("t-b", "a2")
    rows[:] = [r for r in rows if r["tenant_id"] != "t-b"]
    monkeypatch.setattr(scheduler, "MAX_AGENTS_PER_PASS", 3)
    await scheduler.run_once(NOW, tenants=[])
    assert visits[8:] == [("t-c", "a2"), ("t-a", "a3"), ("t-c", "a3")]


@pytest.mark.asyncio
async def test_a_last_agent_deleted_from_the_registry_keeps_its_place(monkeypatch, visits):
    rows = _registry(monkeypatch, _agents(5))
    monkeypatch.setattr(scheduler, "MAX_AGENTS_PER_PASS", 2)
    await scheduler.run_once(NOW, tenants=[])
    del rows[1]
    await scheduler.run_once(NOW, tenants=[])
    assert visits == _agents(4)


@pytest.mark.asyncio
async def test_the_report_says_how_many_agents_were_not_reached(monkeypatch, visits):
    _registry(monkeypatch, _agents(5))
    monkeypatch.setattr(scheduler, "MAX_AGENTS_PER_PASS", 3)
    out = (await scheduler.run_once(NOW, tenants=[])).to_dict()
    assert (out["agents_total"], out["agents_seen"], out["agents_not_reached"]) == (5, 3, 2)
    named = await scheduler.run_once(NOW, agents=[(T, "a0000")], tenants=[])
    assert (named.agents_total, named.agents_not_reached) == (1, 0)


@pytest.mark.asyncio
async def test_one_failing_agent_does_not_stop_the_position(monkeypatch, visits):
    from repositories.repos import BehaviorRotationRepository

    _registry(monkeypatch, _agents(3))
    visit = scheduler.run_agent

    async def flaky(tenant, agent, window, report):
        if agent == "a0001":
            raise RuntimeError("boom")
        await visit(tenant, agent, window, report)

    monkeypatch.setattr(scheduler, "run_agent", flaky)
    report = await scheduler.run_once(NOW, tenants=[])
    assert report.errors == [f"{T}:a0001:RuntimeError"] and visits == [(T, "a0000"), (T, "a0002")]
    assert await BehaviorRotationRepository().position() == (T, "a0002", 2)


@pytest.mark.asyncio
async def test_a_position_that_cannot_be_saved_does_not_stop_the_pass(monkeypatch, visits):
    from repositories.repos import BehaviorRotationRepository

    async def broken(self, expected, new):
        raise ConnectionError("storage")

    monkeypatch.setattr(BehaviorRotationRepository, "advance", broken)
    _registry(monkeypatch, _agents(2))
    report = await scheduler.run_once(NOW, tenants=[])
    assert visits == _agents(2) and report.errors == ["rotation:ConnectionError"]


@pytest.mark.asyncio
async def test_naming_the_agents_leaves_the_position_alone(visits):
    from repositories.repos import BehaviorRotationRepository

    await scheduler.run_once(NOW, agents=[(T, "a0009")], tenants=[])
    assert await BehaviorRotationRepository().position() is None


def test_tenants_still_take_turns():
    pairs = [("t-a", f"a{i:02d}") for i in range(6)] + [("t-b", "b00"), ("t-c", "c00")]
    first = scheduler.fair_batch(pairs, 3)
    assert {t for t, _ in first} == {"t-a", "t-b", "t-c"}  # one tenant cannot fill a batch
    seen, after = [], None
    for _ in range(3):
        batch = scheduler.fair_batch(pairs, 3, after)
        seen += batch
        after = batch[-1]
    assert sorted(set(seen)) == sorted(pairs)  # every agent visited within ceil(8 / 3) passes


@pytest.mark.asyncio
async def test_a_partial_authority_section_still_reaches_the_risk_job(monkeypatch):
    from dataclasses import replace

    from actions.agent import behavior_read_model
    from intelligence.risk360 import signals

    r = AgentExecutionProjector().project({
        "messageId": "pay-1", "type": "agent_transaction_initiated", "tenantId": T,
        "timestamp": "2026-11-01T10:00:00Z",
        "properties": {"agentId": "a1", "amount": "20.00", "currency": "USD", "actionType": "purchase"}})
    await silver_writer.SilverFactWriter()._persist_generic(r.table, r.rows)
    load, bundle, seen = behavior_read_model.load_behavior_inputs, signals.signals_from_evidence_bundle, []

    async def cut_short(*args, **kwargs):
        return replace(await load(*args, **kwargs), truncated=True)

    def capture(evidence, **kwargs):
        seen.append(evidence.agent_behavior["authority_checks"])
        return bundle(evidence, **kwargs)

    monkeypatch.setattr(behavior_read_model, "load_behavior_inputs", cut_short)
    monkeypatch.setattr(signals, "signals_from_evidence_bundle", capture)
    report = await scheduler.run_once(NOW, agents=[(T, "a1")])
    assert not report.errors
    assert [len(checks) for checks in seen] == [1]


# ── Days the job was not running (WO-88) ─────────────────────────────


async def _starts():
    return [r["window_start"][:10] for r in await BehaviorSnapshotRepository().windows(T, "a1", limit=200)]


@pytest.mark.asyncio
async def test_days_missed_while_the_job_was_stopped_are_filled_in():
    for day in ("01", "02", "03", "04"):
        await _facts(day, "succeeded" if day == "01" else "failed")
    await scheduler.run_once(NOW, agents=[(T, "a1")])
    report = await scheduler.run_once(datetime(2026, 11, 5, 3, 0, tzinfo=timezone.utc), agents=[(T, "a1")])
    assert await _starts() == ["2026-11-01", "2026-11-02", "2026-11-03", "2026-11-04"]
    assert (report.missed_days_filled, report.missed_days_pending) == (2, 0)
    # Yesterday is compared with the day before it, which the gap would have hidden.
    assert report.drift_detected == 0
    again = await scheduler.run_once(datetime(2026, 11, 5, 9, 0, tzinfo=timezone.utc), agents=[(T, "a1")])
    assert again.missed_days_filled == 0


@pytest.mark.asyncio
async def test_a_long_gap_is_filled_over_several_passes_newest_first(monkeypatch):
    monkeypatch.setattr(scheduler, "MAX_MISSED_DAYS_PER_AGENT", 2)
    await _facts("01", "succeeded")
    await scheduler.run_once(NOW, agents=[(T, "a1")])
    later = datetime(2026, 11, 7, 3, 0, tzinfo=timezone.utc)
    first = await scheduler.run_once(later, agents=[(T, "a1")])
    assert (first.missed_days_filled, first.missed_days_pending) == (2, 2)
    assert await _starts() == ["2026-11-01", "2026-11-04", "2026-11-05", "2026-11-06"]
    second = await scheduler.run_once(later, agents=[(T, "a1")])
    assert (second.missed_days_filled, second.missed_days_pending) == (2, 0)


@pytest.mark.asyncio
async def test_a_new_agent_has_no_missed_days():
    await _facts("01", "succeeded")
    report = await scheduler.run_once(NOW, agents=[(T, "a1")])
    assert (report.missed_days_filled, report.missed_days_pending) == (0, 0)


async def _late(day, i, agent="a1", status="failed"):
    r = AgentExecutionProjector().project({
        "messageId": f"late-{day}-{i:03d}", "type": "agent_tool_invocation_observed", "tenantId": T,
        "timestamp": f"2026-11-{day}T18:00:{i:02d}Z", "properties": {"agentId": agent, "toolName": "t", "status": status}})
    await silver_writer.SilverFactWriter()._persist_generic(r.table, r.rows)


async def _counted():
    return {r["window_start"][8:10]: r["snapshot"]["rates"]["tool_success_rate"]["n"]
            for r in await BehaviorSnapshotRepository().windows(T, "a1", limit=200)}


@pytest.mark.asyncio
async def test_facts_that_arrive_late_are_added_to_their_day():
    for day in ("01", "02"):
        await _facts(day, "succeeded")
        await scheduler.run_once(datetime(2026, 11, int(day) + 1, 3, 0, tzinfo=timezone.utc), agents=[(T, "a1")])
    for i in range(5):
        await _late("01", i)
    report = await scheduler.run_once(datetime(2026, 11, 3, 9, 0, tzinfo=timezone.utc), agents=[(T, "a1")])
    assert await _counted() == {"01": 35, "02": 30} and report.late_days_updated == 1
    again = await scheduler.run_once(datetime(2026, 11, 3, 15, 0, tzinfo=timezone.utc), agents=[(T, "a1")])
    assert again.late_days_updated == 0


@pytest.mark.asyncio
async def test_a_fact_that_arrives_weeks_late_reopens_its_day_once():
    for day in ("01", "25"):
        await _facts(day, "succeeded")
    await scheduler.run_once(NOW, agents=[(T, "a1")])
    later = datetime(2026, 11, 26, 3, 0, tzinfo=timezone.utc)
    while (await scheduler.run_once(later, agents=[(T, "a1")])).missed_days_pending:
        pass
    await _late("01", 0)
    report = await scheduler.run_once(later, agents=[(T, "a1")])
    assert (await _counted())["01"] == 31 and report.late_days_updated == 1
    assert (await scheduler.run_once(later, agents=[(T, "a1")])).late_days_updated == 0


@pytest.mark.asyncio
async def test_a_day_too_large_to_read_stays_pending_until_it_can_be_read(monkeypatch):
    from actions.agent import behavior_read_model

    await _facts("01", "succeeded", n=30)
    with monkeypatch.context() as small:
        small.setattr(behavior_read_model, "WINDOW_FACT_PAGE_LIMIT", 5)
        small.setattr(behavior_read_model, "WINDOW_FACT_MAX_PAGES", 2)
        report = await scheduler.run_once(NOW, agents=[(T, "a1")])
    assert (report.snapshots_recorded, report.missed_days_pending) == (0, 1)
    again = await scheduler.run_once(NOW, agents=[(T, "a1")])
    assert (again.snapshots_recorded, again.missed_days_pending) == (1, 0)


@pytest.mark.asyncio
async def test_a_deleted_day_is_not_brought_back_by_the_job():
    from datetime import timedelta

    for day in ("01", "02", "03"):
        await _facts(day, "succeeded")
        await scheduler.run_once(NOW + timedelta(days=int(day) - 1), agents=[(T, "a1")])
    repo = BehaviorSnapshotRepository()
    assert await repo.purge_before(T, "a1", "2026-11-03T00:00:00Z") == 1
    await _late("01", 0)
    again = await scheduler.run_once(NOW + timedelta(days=2), agents=[(T, "a1")])
    assert await _starts() == ["2026-11-02", "2026-11-03"] and again.missed_days_pending == 0
    assert await repo.delete_by_agent(T, "a1") == 2
    gone = await scheduler.run_once(NOW + timedelta(days=2), agents=[(T, "a1")])
    assert await _starts() == [] and (gone.snapshots_recorded, gone.missed_days_pending) == (0, 0)


@pytest.mark.asyncio
async def test_traffic_after_the_day_does_not_count_against_reading_it(monkeypatch):
    from actions.agent import behavior_read_model

    await _facts("01", "succeeded", n=8)
    await _facts("02", "succeeded", n=50)
    monkeypatch.setattr(behavior_read_model, "WINDOW_FACT_PAGE_LIMIT", 5)
    monkeypatch.setattr(behavior_read_model, "WINDOW_FACT_MAX_PAGES", 3)
    report = await scheduler.run_once(NOW, agents=[(T, "a1")])
    assert report.skipped_truncated_snapshots == 0 and await _counted() == {"01": 8}
