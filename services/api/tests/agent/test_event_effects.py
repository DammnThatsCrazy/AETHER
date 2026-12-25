"""Everything stored from one event, and whether each part has caught up with it (WO-81)."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from actions.agent.event_effects import made_from
from ingestion.silver import writer as silver_writer
from intelligence.agent_behavior.scheduler import facts_by_day
from intelligence.agent_behavior.snapshot_store import BehaviorSnapshotRepository
from intelligence.agent_choice.case_files import CaseFileRepository
from intelligence.risk360.store import RiskSignalRepository
from journeys.measurement.repositories import conversion_repo
from repositories.repos import reset_in_memory_stores

from .test_work_lookup import T, TABLE, put

DAY = ("2026-12-10T00:00:00Z", "2026-12-11T00:00:00Z")


@pytest.fixture(autouse=True)
def stores():
    def clean():
        reset_in_memory_stores()
        silver_writer._local_tables.pop(TABLE, None)
        conversion_repo._local_store.clear()

    clean()
    yield
    clean()


async def snapshot(agent="bot"):
    held = await facts_by_day(T, agent, DAY)
    await BehaviorSnapshotRepository().put(T, agent, {"window": list(DAY)}, facts_seen=held[DAY[0]])


async def finding(event, version):
    await RiskSignalRepository().upsert_scoped(T, f"sig-{event}", {
        "signal_id": f"sig-{event}", "tenant_id": T, "subject_kind": "agent", "subject_id": "bot",
        "source": "agent_behavior.authority_outside_scope", "detector_version": version,
        "evidence_refs": [{"id": "x", "source": f"{TABLE}:{event}"}]})


async def states(event):
    found = await made_from(T, event)
    return {part["store"]: part["state"] for part in found["parts"]}


@pytest.mark.asyncio
async def test_an_event_names_everything_made_from_it_and_nothing_made_from_another():
    put("pay", "agent_transaction_settled", 1, run="r-1")
    put("other", "agent_transaction_settled", 2, run="r-2", agent="helper")
    conversion_repo._local_store["c-1"] = {"tenant_id": T, "conversion_id": "c-1", "source_event_id": "pay"}
    conversion_repo._local_store["c-2"] = {"tenant_id": "someone-else", "conversion_id": "c-2", "source_event_id": "pay"}
    await snapshot()
    await finding("pay", "current")
    await CaseFileRepository().insert("file-1", {"tenant_id": T, "agent_ref": "bot", "content": json.dumps({"decision": {"evidence": ["pay"]}})})
    await CaseFileRepository().insert("file-2", {"tenant_id": T, "agent_ref": "bot", "content": json.dumps({"decision": {"evidence": ["pay-2"]}})})
    parts = {part["store"]: part["ids"] for part in (await made_from(T, "pay"))["parts"]}
    assert parts[TABLE] == ["pay"] and parts["canonical_conversions"] == ["c-1"]
    assert parts["risk_signals"] == ["sig-pay"] and parts["agent_case_files"] == ["file-1"]
    assert len(parts["agent_behavior_snapshots"]) == 1
    assert set(await states("other")) == {TABLE, "agent_behavior_snapshots", "agent_lineage_runs"}


@pytest.mark.asyncio
async def test_a_late_event_shows_what_has_not_caught_up_and_the_next_job_clears_it():
    put("early", "agent_tool_called", 1)
    await snapshot()
    assert (await states("early"))["agent_behavior_snapshots"] == "current"
    put("late", "agent_tool_called", 2)
    assert (await states("late"))["agent_behavior_snapshots"] == "waiting"
    await snapshot()
    assert (await states("late"))["agent_behavior_snapshots"] == "current"


@pytest.mark.asyncio
async def test_a_finding_of_an_earlier_check_waits_and_a_sealed_file_never_changes():
    from intelligence.risk360.agent_behavior_signals import _AUTHORITY_KINDS, AUTHORITY_VERSION, SOURCE

    put("pay", "agent_transaction_settled", 1)
    kind = sorted(_AUTHORITY_KINDS)[0]
    for version, state in (("0", "waiting"), (AUTHORITY_VERSION, "current")):
        await RiskSignalRepository().upsert_scoped(T, "sig", {
            "signal_id": "sig", "tenant_id": T, "subject_kind": "agent", "subject_id": "bot", "source": f"{SOURCE}.{kind}",
            "detector_version": version, "evidence_refs": [{"id": "x", "source": f"{TABLE}:pay"}]})
        assert (await states("pay"))["risk_signals"] == state
    await CaseFileRepository().insert("file", {"tenant_id": T, "agent_ref": "bot", "content": json.dumps({"evidence": ["pay"]})})
    assert (await states("pay"))["agent_case_files"] == "sealed"


@pytest.mark.asyncio
async def test_an_unknown_event_and_another_workspaces_event_answer_alike():
    put("theirs", "agent_tool_called", 1, tenant="someone-else")
    answers = [await made_from(T, event) for event in ("theirs", "never")]
    assert [(a["state"], a["parts"]) for a in answers] == [("not_found", []), ("not_found", [])]


@pytest.mark.asyncio
async def test_a_part_that_cannot_be_read_is_named_and_the_rest_is_still_answered(monkeypatch):
    put("pay", "agent_transaction_settled", 1)

    async def down(*_, **__):
        raise ConnectionError("store down")

    monkeypatch.setattr(RiskSignalRepository, "list_scoped", down)
    found = await made_from(T, "pay")
    assert found["state"] == "partial" and found["not_read"] == ["risk_signals"]
    assert TABLE in {part["store"] for part in found["parts"]}


@pytest.mark.asyncio
async def test_the_route_needs_agent_manage_and_stays_in_the_workspace(monkeypatch):
    from actions.agent import deployment_routes
    from shared.auth.auth import Role, TenantContext
    from shared.common.common import ForbiddenError

    monkeypatch.setattr(deployment_routes, "_require_registry_enabled", lambda: None)
    put("pay", "agent_transaction_settled", 1)

    def request(tenant, permissions):
        return SimpleNamespace(state=SimpleNamespace(tenant=TenantContext(
            tenant_id=tenant, role=Role.EDITOR, permissions=permissions)))

    async def ask(tenant, permissions):
        return (await deployment_routes.agent_event_effects(request(tenant, permissions), "pay"))["data"]["state"]

    assert await ask(T, ["agent:manage"]) == "found" and await ask("someone-else", ["agent:manage"]) == "not_found"
    with pytest.raises(ForbiddenError):
        await ask(T, ["read"])
