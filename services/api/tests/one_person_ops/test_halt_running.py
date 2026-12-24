"""A stop reaches agent work that has already started."""

from __future__ import annotations

import pytest

from actions.agent import worker_bridge
from actions.agent.mutation_commit import commit_approved_mutations
from actions.agent.routes import (
    DispatchRequest,
    ObjectiveSubmission,
    _runtime_repo,
    dispatch_step,
    submit_objective,
)
from actions.agent.worker_routes import RunStatusUpdate, run_stop_check, update_run_status
from shared.common.common import ConflictError, ForbiddenError, NotFoundError

from .conftest import FakeRequest, set_ops_flags, tenant_id
from .test_mutation_commit import EDGE_MUTATION, VERTEX_MUTATION, FakeGraph, _approved_batch

pytestmark = pytest.mark.asyncio

PROPOSALS = {"proposed_mutations": [VERTEX_MUTATION]}


@pytest.fixture()
async def running(monkeypatch):
    """A worker's request and the run it is part-way through."""
    set_ops_flags(monkeypatch, worker_bridge_enabled=True, staged_mutation_review_enabled=True)
    monkeypatch.setattr(worker_bridge, "dispatch_to_worker", lambda envelope: {"dispatched": True})
    request = FakeRequest(tenant_id())
    objective = (await submit_objective(ObjectiveSubmission(goal="Long step"), request))["data"]
    run = (await dispatch_step(
        DispatchRequest(objective_id=objective["objective_id"], controller="nous"), request))["data"]
    worker = FakeRequest(request.state.tenant.tenant_id, {"agent:run_update"})
    await update_run_status(run["run_id"], RunStatusUpdate(status="running"), worker)
    yield worker, run["run_id"]
    await _runtime_repo.set_kyber_kill_switch("*", False, "operator-1", "test over", "")


async def _stop(tenant: str, enabled: bool = True) -> None:
    await _runtime_repo.set_kill_switch(tenant, enabled, "operator-1", "incident", "req-1")


async def _check(running) -> dict:
    worker, run_id = running
    return (await run_stop_check(run_id, worker))["data"]


async def test_a_running_step_may_carry_on_until_a_stop(running):
    assert (await _check(running))["stop"] is False


@pytest.mark.parametrize("fleet", [False, True])
async def test_a_running_step_is_told_to_stop(running, fleet):
    await _stop("*" if fleet else running[0].state.tenant.tenant_id)
    answer = await _check(running)
    assert answer["stop"] is True and "kill switch" in answer["reason"]


async def test_a_run_that_has_ended_is_told_to_stop(running):
    worker, run_id = running
    await update_run_status(run_id, RunStatusUpdate(status="failed", error="stopped"), worker)
    assert (await _check(running))["stop"] is True


async def test_only_the_worker_of_that_tenant_can_ask(running):
    worker, run_id = running
    with pytest.raises(ForbiddenError):
        await run_stop_check(run_id, FakeRequest(worker.state.tenant.tenant_id, {"agent:manage"}))
    with pytest.raises(NotFoundError):
        await run_stop_check(run_id, FakeRequest(tenant_id(), {"agent:run_update"}))


@pytest.mark.parametrize("status", ["running", "completed", "retry"])
async def test_a_stopped_run_ends_as_failed_and_its_result_is_not_kept(running, status):
    worker, run_id = running
    tenant = worker.state.tenant.tenant_id
    await _stop(tenant)
    with pytest.raises(ConflictError):
        await update_run_status(run_id, RunStatusUpdate(status=status, output=PROPOSALS), worker)
    run = await _runtime_repo.get_run(tenant, run_id)
    assert run["status"] == "failed" and "kill switch" in run["error"]
    assert not run.get("output")
    assert await _runtime_repo.count_review_batches(tenant, status="pending") == 0


async def test_a_stopped_run_does_not_come_back_when_the_stop_is_released(running):
    worker, run_id = running
    tenant = worker.state.tenant.tenant_id
    await _stop(tenant)
    await update_run_status(run_id, RunStatusUpdate(status="failed", error="kill switch"), worker)
    await _stop(tenant, enabled=False)
    with pytest.raises(ConflictError):
        await update_run_status(run_id, RunStatusUpdate(status="running"), worker)
    assert (await _check(running))["stop"] is True
    replay = await _runtime_repo.replay_run(tenant, run_id)
    assert replay["status"] == "queued"


async def test_a_run_finished_before_the_stop_stays_finished(running):
    worker, run_id = running
    await update_run_status(run_id, RunStatusUpdate(status="completed", output={"rows": 1}), worker)
    await _stop(worker.state.tenant.tenant_id)
    again = await update_run_status(run_id, RunStatusUpdate(status="completed", output={"rows": 1}), worker)
    assert again["data"]["status"] == "completed"


async def test_a_stop_halts_a_batch_between_graph_writes(running):
    tenant = running[0].state.tenant.tenant_id

    class StopsAfterFirstWrite(FakeGraph):
        async def add_vertex(self, vertex):
            await _stop(tenant)
            return await super().add_vertex(vertex)

    graph = StopsAfterFirstWrite()
    batch = await _approved_batch(tenant, [VERTEX_MUTATION, EDGE_MUTATION])
    result = await commit_approved_mutations(tenant, batch["batch_id"], "operator", graph=graph)
    assert len(graph.vertices) == 1 and graph.edges == []
    assert [r["status"] for r in result["results"]] == ["committed", "kill_switch_engaged"]
    assert result["batch_status"] != "committed"

    await _stop(tenant, enabled=False)
    resumed = await commit_approved_mutations(tenant, batch["batch_id"], "operator", graph=graph)
    assert resumed["batch_status"] == "committed" and len(graph.edges) == 1
