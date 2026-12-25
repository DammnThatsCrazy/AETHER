"""Stored BehaviorSnapshots and drift over stored windows (WO-100)."""
from __future__ import annotations

import pytest

from ingestion.silver.projectors.agent_execution_projector import AgentExecutionProjector
from intelligence.agent_behavior.facts import normalize_rows
from intelligence.agent_behavior.snapshot_store import (
    BehaviorSnapshotRepository, drift_over_stored_windows, record_window, snapshot_id,
)
from repositories.repos import reset_in_memory_stores

T = "tenant-snap"
D1, D2 = ("2026-10-22T00:00:00Z", "2026-10-23T00:00:00Z"), ("2026-10-23T00:00:00Z", "2026-10-24T00:00:00Z")


def facts(day, status, tenant=T, n=30):
    rows = []
    for i in range(n):
        rows.extend(AgentExecutionProjector().project({
            "messageId": f"{tenant}-{day}-{i:03d}", "type": "agent_tool_invocation_observed", "tenantId": tenant,
            "timestamp": f"2026-10-{day}T10:{i // 60:02d}:{i % 60:02d}Z",
            "properties": {"agentId": "a1", "toolName": "t", "status": status}}).rows)
    return normalize_rows(rows, tenant)


@pytest.fixture(autouse=True)
def _clean():
    reset_in_memory_stores()
    yield
    reset_in_memory_stores()


@pytest.mark.asyncio
async def test_recompute_is_idempotent_and_rebuildable():
    repo = BehaviorSnapshotRepository()
    f = facts("22", "succeeded")
    first = await record_window(repo, T, "a1", f, D1)
    again = await record_window(repo, T, "a1", list(reversed(f)), D1)
    assert first == again
    rows = await repo.windows(T, "a1")
    assert len(rows) == 1 and rows[0]["id"] == snapshot_id(T, "a1", D1)
    assert rows[0]["snapshot"]["rates"]["tool_success_rate"]["n"] == 30
    assert await repo.delete(rows[0]["id"]) and await repo.windows(T, "a1") == []
    assert await record_window(repo, T, "a1", f, D1) == first, "losing a cached row loses no evidence"
    assert await repo.delete_by_agent(T, "a1") == 1
    assert await record_window(repo, T, "a1", f, D1) is None, "a day somebody deleted stays deleted"


@pytest.mark.asyncio
async def test_windows_only_include_facts_inside_the_window_and_tenant():
    repo = BehaviorSnapshotRepository()
    mixed = facts("22", "succeeded") + facts("23", "failed") + facts("22", "failed", tenant="other")
    snap = await record_window(repo, T, "a1", mixed, D1)
    assert snap["rates"]["tool_success_rate"]["value"] == 1.0 and snap["rates"]["tool_success_rate"]["n"] == 30
    assert await repo.windows("other", "a1") == []


@pytest.mark.asyncio
async def test_drift_needs_two_windows_then_detects_separation():
    repo = BehaviorSnapshotRepository()
    assert (await drift_over_stored_windows(repo, T, "a1"))["status"] == "insufficient_windows"
    await record_window(repo, T, "a1", facts("22", "succeeded"), D1)
    assert (await drift_over_stored_windows(repo, T, "a1"))["status"] == "insufficient_windows"
    await record_window(repo, T, "a1", facts("23", "failed"), D2)
    drift = await drift_over_stored_windows(repo, T, "a1", [{"first_seen": "2026-10-23T05:00:00Z"}])
    assert drift["status"] == "drift_detected" and drift["dimensions"][0]["feature"] == "tool_success_rate"
    assert drift["coincident_configuration_changes"]
    assert await repo.purge_before(T, "a1", D2[1]) == 1
    assert len(await repo.windows(T, "a1")) == 1


@pytest.mark.asyncio
async def test_snapshot_routes_store_and_report_drift(monkeypatch):
    import dataclasses
    from types import SimpleNamespace

    import actions.agent.deployment_routes as routes
    from ingestion.silver import writer as silver_writer
    from shared.common.common import BadRequestError

    # monkeypatch restores the shared settings, so later tests keep the default registry state.
    monkeypatch.setattr(routes.settings, "external_agent_telemetry", dataclasses.replace(
        routes.settings.external_agent_telemetry, enabled=True, registry_enabled=True))
    silver_writer.reset_local_tables()

    def req(tenant=T):
        t = SimpleNamespace(tenant_id=tenant, user_id="u", site_ids=[], require_permission=lambda _: None)
        return SimpleNamespace(state=SimpleNamespace(tenant=t))

    for day, status in (("22", "succeeded"), ("23", "failed")):
        for i in range(30):
            r = AgentExecutionProjector().project({
                "messageId": f"rt-{day}-{i:03d}", "type": "agent_tool_invocation_observed", "tenantId": T,
                "timestamp": f"2026-10-{day}T10:00:{i:02d}Z",
                "properties": {"agentId": "a1", "toolName": "t", "status": status}})
            await silver_writer.SilverFactWriter()._persist_generic(r.table, r.rows)
    for w in (D1, D2):
        out = (await routes.record_behavior_snapshot(
            "a1", routes.BehaviorSnapshotRequest(window_start=w[0], window_end=w[1]), req()))["data"]
        assert out["snapshot"]["rates"]["tool_success_rate"]["n"] == 30
    drift = (await routes.behavior_drift("a1", req()))["data"]["drift"]
    assert drift["status"] == "drift_detected"
    assert (await routes.behavior_drift("a1", req("other-tenant")))["data"]["drift"]["status"] == "insufficient_windows"
    cal = (await routes.behavior_calibration("a1", req()))["data"]["calibration"]
    assert cal["calibrated"] is False
    assert cal["features"]["tool_success_rate"]["status"] == "insufficient_evidence"
    assert (await routes.behavior_calibration("a1", req("other-tenant")))["data"]["calibration"]["agents"] == 0
    with pytest.raises(BadRequestError):
        await routes.record_behavior_snapshot(
            "a1", routes.BehaviorSnapshotRequest(window_start=D2[0], window_end=D1[0]), req())
    silver_writer.reset_local_tables()


@pytest.mark.asyncio
async def test_window_bounds_compare_as_instants_not_strings():
    # Codex review on #867: as strings, a "+00:00" bound or a date-only bound
    # orders wrongly against the facts' "...Z" times.
    repo = BehaviorSnapshotRepository()
    f = facts("22", "succeeded")
    for window in (("2026-10-22T00:00:00+00:00", "2026-10-23T00:00:00+00:00"),
                   ("2026-10-22", "2026-10-23"),
                   ("2026-10-21T20:00:00-04:00", "2026-10-22T20:00:00-04:00")):
        snap = await record_window(repo, T, "a1", f, window)
        assert snap["rates"]["tool_success_rate"]["n"] == 30, window
    # The 10:00Z facts sit before a 10:00 bound expressed as 06:00-04:00 +1s.
    late = await record_window(repo, T, "a1", f, ("2026-10-22T06:00:30-04:00", "2026-10-23T00:00:00Z"))
    assert late["rates"]["tool_success_rate"]["n"] == 0


@pytest.mark.asyncio
async def test_purge_before_compares_instants():
    repo = BehaviorSnapshotRepository()
    await record_window(repo, T, "a1", facts("22", "succeeded"), D1)
    # 23:00-02:00 on the 22nd is 01:00Z on the 23rd, so D1 (ending 00:00Z) is
    # older and purged; as strings "2026-10-23..." sorts after "2026-10-22...".
    assert await repo.purge_before(T, "a1", "2026-10-22T23:00:00-02:00") == 1


@pytest.mark.asyncio
async def test_snapshot_route_reads_the_window_and_skips_a_truncated_one(monkeypatch):
    # Codex review on #867: the route used the newest 1,000 facts, so a busy
    # agent's older window was stored partial over a complete snapshot.
    import dataclasses
    from types import SimpleNamespace

    import actions.agent.behavior_read_model as read_model
    import actions.agent.deployment_routes as routes

    # monkeypatch restores the shared settings, so later tests keep the default registry state.
    monkeypatch.setattr(routes.settings, "external_agent_telemetry", dataclasses.replace(
        routes.settings.external_agent_telemetry, enabled=True, registry_enabled=True))
    t = SimpleNamespace(tenant_id=T, user_id="u", site_ids=[], require_permission=lambda _: None)
    req = SimpleNamespace(state=SimpleNamespace(tenant=t))
    calls = []

    async def window_facts(tenant_id, agent_ref, window):
        calls.append((tenant_id, agent_ref, window))
        return facts("22", "succeeded"), truncated

    async def newest_facts(*_a, **_k):
        raise AssertionError("snapshot must not use the newest-facts read")

    monkeypatch.setattr(read_model, "load_window_facts", window_facts)
    monkeypatch.setattr(read_model, "load_behavior_facts", newest_facts)
    body = routes.BehaviorSnapshotRequest(window_start=D1[0], window_end=D1[1])

    truncated = True
    out = (await routes.record_behavior_snapshot("a1", body, req))["data"]
    assert out == {"snapshot": None, "recorded": False, "source_truncated": True}
    assert await BehaviorSnapshotRepository().windows(T, "a1") == []

    truncated = False
    out = (await routes.record_behavior_snapshot("a1", body, req))["data"]
    assert out["recorded"] is True and out["snapshot"]["rates"]["tool_success_rate"]["n"] == 30
    assert calls == [(T, "a1", D1), (T, "a1", D1)]


@pytest.mark.asyncio
async def test_windows_returns_the_latest_windows_even_when_older_ones_were_backfilled():
    # Codex review on #867: find_many limits by insertion time, so recording
    # older windows after newer ones pushed the real latest windows out and
    # drift compared historical snapshots.
    repo = BehaviorSnapshotRepository()
    await record_window(repo, T, "a1", facts("22", "succeeded"), D1)
    await record_window(repo, T, "a1", facts("23", "failed"), D2)
    for day in range(1, 21):  # backfill October 1-20 afterwards
        start = f"2026-10-{day:02d}T00:00:00Z"
        end = f"2026-10-{day + 1:02d}T00:00:00Z"
        await record_window(repo, T, "a1", [], (start, end))
    latest = await repo.windows(T, "a1", limit=2)
    assert [(r["window_start"], r["window_end"]) for r in latest] == [D1, D2]
    assert (await drift_over_stored_windows(repo, T, "a1"))["status"] == "drift_detected"


def _windows(n, tenant=T, agent="a1"):
    from datetime import datetime, timedelta, timezone

    start = datetime(2010, 1, 1, tzinfo=timezone.utc)
    for i in range(n):
        w = tuple((start + timedelta(days=i + d)).isoformat() for d in (0, 1))
        yield {"id": snapshot_id(tenant, agent, w), "tenant_id": tenant, "agent_ref": agent,
               "window_start": w[0], "window_end": w[1], "snapshot": {"window": list(w)}}


async def _store(n, **who):
    repo = BehaviorSnapshotRepository()
    rows = list(_windows(n, **who))
    for row in rows:
        await repo.insert(row["id"], row)
    return repo, rows


async def _left(repo, tenant=T, agent="a1"):
    """Stored windows. The note of what was deleted is a row of its own."""
    return len(await repo._stored(tenant, agent))


@pytest.mark.asyncio
async def test_deleting_an_agents_snapshots_leaves_none_and_touches_nobody_else():
    repo, _ = await _store(250)
    await _store(3, agent="a2")
    await _store(3, tenant="other")
    assert await repo.delete_by_agent(T, "a1") == 250
    assert await _left(repo) == 0
    assert await _left(repo, agent="a2") == 3 and await _left(repo, tenant="other") == 3


@pytest.mark.asyncio
async def test_the_cutoff_removes_only_older_windows():
    repo, rows = await _store(250)
    assert await repo.purge_before(T, "a1", rows[25]["window_end"]) == 25
    assert await _left(repo) == 225
    assert await repo.find_by_id(rows[24]["id"]) is None and await repo.find_by_id(rows[25]["id"])


@pytest.mark.asyncio
async def test_more_windows_than_one_read_allows_are_all_deleted():
    repo, _ = await _store(5001)
    assert await repo.delete_by_agent(T, "a1") == 5001
    assert await _left(repo) == 0


@pytest.mark.asyncio
async def test_a_delete_that_fails_midway_is_finished_by_the_next_one(monkeypatch):
    repo, _ = await _store(201)
    await _store(3, tenant="other")
    real, done = BehaviorSnapshotRepository.delete, []

    async def fails_at_the_hundredth(self, record_id):
        if len(done) == 100:
            raise ConnectionError("database went away")
        done.append(record_id)
        return await real(self, record_id)

    monkeypatch.setattr(BehaviorSnapshotRepository, "delete", fails_at_the_hundredth)
    with pytest.raises(ConnectionError):  # never reported as done
        await repo.delete_by_agent(T, "a1")
    assert await _left(repo) == 101
    monkeypatch.setattr(BehaviorSnapshotRepository, "delete", real)
    assert await repo.delete_by_agent(T, "a1") == 101
    assert await _left(repo) == 0 and await _left(repo, tenant="other") == 3


@pytest.mark.asyncio
async def test_a_day_stored_while_a_delete_is_reading_hides_none_of_the_others(monkeypatch):
    repo, rows = await _store(450)
    real, added = BehaviorSnapshotRepository.find_many, []

    async def day_added_after_the_first_page(self, *args, **kwargs):
        page = await real(self, *args, **kwargs)
        if not added:
            added.append("late")
            await repo.insert("late", {**rows[0], "id": "late"})
        return page

    monkeypatch.setattr(BehaviorSnapshotRepository, "find_many", day_added_after_the_first_page)
    assert await repo.delete_by_agent(T, "a1") >= 450
    assert not [r for r in rows if await repo.find_by_id(r["id"])]


@pytest.fixture
def delete_as(monkeypatch):
    """Call the delete route as one kind of caller; return its result or error status."""
    import dataclasses
    from types import SimpleNamespace

    import actions.agent.deployment_routes as routes
    from shared.auth.auth import Role, TenantContext

    monkeypatch.setattr(routes.settings, "external_agent_telemetry", dataclasses.replace(
        routes.settings.external_agent_telemetry, enabled=True, registry_enabled=True))

    async def call(permissions=("admin",), credential="human_session", user="u-1", before=None):
        tenant = TenantContext(tenant_id=T, user_id=user, role=Role.ADMIN if "admin" in permissions else Role.VIEWER,
                               permissions=list(permissions), credential_class=credential)
        request = SimpleNamespace(state=SimpleNamespace(tenant=tenant), headers={})
        return (await routes.delete_behavior_snapshots("a1", request, before=before))["data"]
    return call


@pytest.mark.asyncio
async def test_a_signed_in_admin_deletes_all_or_only_older_snapshots(delete_as, monkeypatch):
    import actions.agent.deployment_routes as routes

    logged = []
    monkeypatch.setattr(routes.logger, "info", lambda message, extra=None: logged.append(extra))
    repo, rows = await _store(30)
    assert await delete_as(before=rows[10]["window_end"]) == {"agent_ref": "a1", "deleted": 10}
    assert await delete_as() == {"agent_ref": "a1", "deleted": 20}
    assert [(e["agent_ref"], e["before"], e["deleted"]) for e in logged] == [
        ("a1", rows[10]["window_end"], 10), ("a1", None, 20)]
    assert await _left(repo) == 0


@pytest.mark.asyncio
async def test_a_day_stored_while_it_is_being_deleted_does_not_stay(monkeypatch):
    """The writer looked before the delete was on record, and stored its row after the rows were listed."""
    repo, snap = BehaviorSnapshotRepository(), {"window": ["2026-11-01T00:00:00Z", "2026-11-02T00:00:00Z"]}
    real = BehaviorSnapshotRepository.insert

    async def insert(self, record_id, data):
        if "snapshot" in data:
            await repo.delete_by_agent(T, "raced")
        return await real(self, record_id, data)

    monkeypatch.setattr(BehaviorSnapshotRepository, "insert", insert)
    assert await repo.put(T, "raced", snap) is None
    assert await repo.windows(T, "raced") == []


@pytest.mark.asyncio
async def test_a_delete_hides_every_row_at_once_even_when_it_fails_midway(monkeypatch):
    repo = BehaviorSnapshotRepository()
    for agent in ("mine", "other"):
        for day in range(1, 4):
            await repo.put(T, agent, {"window": [f"2026-11-0{day}T00:00:00Z", f"2026-11-0{day + 1}T00:00:00Z"]})

    async def broken(*_args):
        raise RuntimeError("down")

    with monkeypatch.context() as failing:
        failing.setattr(BehaviorSnapshotRepository, "delete", broken)
        with pytest.raises(RuntimeError):
            await repo.delete_by_agent(T, "mine")
    assert await repo.windows(T, "mine") == [] and len(await repo.windows(T, "other")) == 3
    assert await repo.delete_by_agent(T, "mine") == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("caller", [
    {"permissions": ("agent:manage", "read")},          # signed in, not an admin
    {"credential": "tenant_api_key"},                    # an admin key is not a person
    {"credential": "delegated_agent"},
])
async def test_only_a_signed_in_admin_may_delete(delete_as, caller):
    from shared.common.common import ForbiddenError

    repo, _ = await _store(2)
    with pytest.raises(ForbiddenError):
        await delete_as(**caller)
    assert await _left(repo) == 2


@pytest.mark.asyncio
async def test_a_legal_hold_refuses_the_delete(delete_as):
    from shared.common.common import ConflictError
    from shared.storage.lifecycle import StorageLifecycle

    repo, _ = await _store(2)
    await StorageLifecycle().place_hold(T, reason="inquiry")
    with pytest.raises(ConflictError, match="legal hold"):
        await delete_as()
    assert await _left(repo) == 2


@pytest.mark.asyncio
async def test_an_unreadable_cutoff_deletes_nothing(delete_as):
    from shared.common.common import BadRequestError

    repo, _ = await _store(2)
    with pytest.raises(BadRequestError):
        await delete_as(before="last tuesday")
    assert await _left(repo) == 2


async def test_a_missing_current_snapshot_makes_the_current_assessment_unavailable():
    # Today's window (D3) was skipped as truncated: the D1→D2 change is history,
    # kept with its own periods, never today's drift.
    repo = BehaviorSnapshotRepository()
    await record_window(repo, T, "a1", facts("22", "succeeded"), D1)
    await record_window(repo, T, "a1", facts("23", "failed"), D2)
    d3_end = "2026-10-25T00:00:00Z"
    drift = await drift_over_stored_windows(repo, T, "a1", expected_window_end=d3_end)
    assert drift["status"] == "current_assessment_unavailable"
    assert drift["historical"]["status"] == "drift_detected"
    assert drift["historical"]["assessment"]["recent_window"] == list(D2)
    from intelligence.risk360.agent_behavior_signals import signals_from_drift
    assert signals_from_drift(T, "a1", drift) == []
    current = await drift_over_stored_windows(repo, T, "a1", expected_window_end=D2[1])
    assert current["status"] == "drift_detected"
