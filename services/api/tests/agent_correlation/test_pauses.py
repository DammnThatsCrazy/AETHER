"""One part of agent attribution can be stopped alone; what arrived meanwhile is kept and finished later."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from actions.agent_correlation import repair
from actions.agent_correlation.mcp_server import handle_jsonrpc
from config.settings import AgentAttributionPauseConfig, settings
from journeys.measurement import attribution_jobs, attribution_repair
from journeys.measurement.repositories import attribution_run_repo, conversion_repo
from repositories.repos import reset_in_memory_stores
from shared.agents.pause import PARTS, paused
from shared.common.common import ServiceUnavailableError


@pytest.fixture(autouse=True)
def _clean():
    def wipe():
        reset_in_memory_stores()
        conversion_repo._local_store.clear()
        attribution_run_repo._local_runs.clear()
    wipe()
    yield
    wipe()


@pytest.fixture
def pause(monkeypatch):
    return lambda *parts: monkeypatch.setattr(settings, "agent_attribution_pause", AgentAttributionPauseConfig(parts=parts))


async def _call(service, tenant_id, task, call_id="c1"):
    return await service.ingest_record(tenant_id, "aether_mcp", "tool_call_reported", {
        "agent_platform": "xai_grok", "call_id": call_id, "correlation_token": task["correlation_token"],
        "occurred_at": datetime.now(timezone.utc).isoformat(), "output": "ok"})


def test_nothing_is_paused_unless_named_and_a_misspelt_part_is_refused(monkeypatch):
    assert not any(paused(part) for part in PARTS)
    with pytest.raises(ValueError, match="resolutoin"):
        AgentAttributionPauseConfig(parts=("resolutoin",))


@pytest.mark.asyncio
async def test_with_joining_paused_records_are_kept_and_joined_once_when_it_ends(service, tenant_id, pause):
    task = await service.register_task(tenant_id, agent_platform="xai_grok")
    pause("resolution")
    [result] = await _call(service, tenant_id, task)
    assert result["links"] == []
    assert await service.observations.get(tenant_id, result["observation_id"])
    later = datetime.now(timezone.utc) + timedelta(hours=1)
    held = await repair.repair_once(service, now=later)
    assert not any(held.values())
    pause()
    done = await repair.repair_once(service, now=later)
    assert done["records_joined"] == 1
    chain = await service.chain_for_task(tenant_id, task["task_ref"])
    assert result["observation_id"] in {o["observation_id"] for o in chain["observations"]}
    assert (await repair.repair_once(service, now=later))["records_joined"] == 0


@pytest.mark.asyncio
async def test_with_collection_paused_the_sender_is_told_to_try_again_and_reads_go_on(service, tenant_id, pause):
    task = await service.register_task(tenant_id, agent_platform="xai_grok")
    pause("collection")
    with pytest.raises(ServiceUnavailableError) as refused:
        await _call(service, tenant_id, task)
    assert refused.value.retryable and refused.value.details == {"paused": "collection"}
    assert await service.chain_for_task(tenant_id, task["task_ref"])


@pytest.mark.asyncio
async def test_with_reads_paused_no_surface_answers_and_records_still_arrive(service, tenant_id, pause):
    from actions.origin.resolver import resolve_chain

    task = await service.register_task(tenant_id, agent_platform="xai_grok")
    pause("reads")
    [result] = await _call(service, tenant_id, task)
    assert result["links"]
    for read in (service.chain_for_task(tenant_id, task["task_ref"]),
                 service.chain_for_observation(tenant_id, result["observation_id"]),
                 resolve_chain(tenant_id, "r", caller_is_admin=False)):
        with pytest.raises(ServiceUnavailableError):
            await read
    said = await handle_jsonrpc(service, tenant_id, {
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "aether_get_task_chain", "arguments": {"task_ref": task["task_ref"]}}})
    assert said["result"]["isError"] and "unavailable" in said["result"]["content"][0]["text"]


class _Jobs:
    def __init__(self):
        self.keys: list[str] = []

    async def enqueue(self, tenant_id, job_type, payload, **kwargs):
        self.keys.append(kwargs["idempotency_key"])
        return {"id": "job"}


def _conversion(key, tenant="t", at="2026-11-21T10:00:00Z", **more):
    return {"tenant_id": tenant, "conversion_id": f"id-{key}", "deduplication_key": key, "source_event_id": "e",
            "attribution_eligible": True, "conversion_status": "confirmed", "occurred_at": at, "created_at": at, **more}


@pytest.mark.asyncio
async def test_a_conversion_nobody_attributed_is_found_and_queued(monkeypatch, pause):
    jobs = _Jobs()
    monkeypatch.setattr(attribution_jobs, "_jobs_service", lambda: jobs)
    for row in (_conversion("lost"), _conversion("done"), _conversion("refused", attribution_eligible=False),
                _conversion("fresh", at="2026-11-21T11:55:00Z"), _conversion("lost", tenant="other")):
        conversion_repo._local_store[f"{row['tenant_id']}:{row['deduplication_key']}"] = row
    attribution_run_repo._local_runs["r"] = {"tenant_id": "t", "conversion_id": "id-done", "is_active": True}
    now = datetime(2026, 11, 21, 12, tzinfo=timezone.utc)

    pause("accounting")
    assert (await attribution_repair.repair_once(now=now))["queued"] == 0 and jobs.keys == []
    pause()
    out = await attribution_repair.repair_once(now=now)
    assert out == {"missing": 2, "queued": 2, "failed": 0} and len(set(jobs.keys)) == 1

    del conversion_repo._local_store["t:fresh"]
    # The same day has one key, so the queue drops the repeat; the next day may ask again.
    await attribution_repair.repair_once(now=now + timedelta(hours=1))
    assert len(set(jobs.keys)) == 1
    await attribution_repair.repair_once(now=now + timedelta(days=1))
    assert len(set(jobs.keys)) == 2


def test_the_search_for_missing_runs_is_a_maintenance_worker():
    from workers.runtime.roles import ROLE_TO_SPEC_NAMES
    from workers.runtime.specs import build_worker_specs

    assert "attribution_run_repair" in ROLE_TO_SPEC_NAMES["maintenance"]
    spec = next(s for s in build_worker_specs(registry=None, settings=settings) if s.name == "attribution_run_repair")
    assert spec.enabled() is settings.measurement_attribution.auto_on_conversion_enabled


@pytest.mark.asyncio
async def test_a_change_that_arrives_while_accounting_is_paused_waits_and_is_worked_once(monkeypatch, pause):
    """Its conversion already has a run, so nothing but the waiting job knows that it must be done again."""
    from repositories.jobs_repo import get_jobs_repository, reset_jobs_memory
    from workers.jobs.worker import JobWorker

    reset_jobs_memory()
    row = _conversion("changed", source_event_id="e2")
    conversion_repo._local_store["t:changed"] = row
    attribution_run_repo._local_runs["r"] = {"tenant_id": "t", "conversion_id": "id-changed", "is_active": True}
    ran = []

    class Engine:
        async def run_for_conversion(self, tenant_id, conversion_id, **kwargs):
            ran.append((conversion_id, kwargs["trigger_reason"]))
            return {"attribution_run_id": "r2"}

    monkeypatch.setattr(attribution_jobs, "_engine", Engine)
    attribution_jobs.register_conversion_attribution_handler()
    worker = JobWorker(repo=get_jobs_repository())

    pause("accounting")
    assert await attribution_jobs.queue_conversion_attribution(row) is True
    assert await worker.run_once() is False
    with pytest.raises(ServiceUnavailableError):                 # never reported as done, whoever calls it
        await attribution_jobs.run_conversion_attribution("t", {"deduplication_key": "changed", "source_event_id": "e2"})
    [waiting] = await get_jobs_repository().list_jobs("t", job_type=attribution_jobs.JOB_TYPE)
    assert (waiting["status"], waiting["attempts"], ran) == ("queued", 0, [])
    pause()
    assert await worker.run_once() is True and await worker.run_once() is False
    assert ran == [("id-changed", "conversion_received")]
    reset_jobs_memory()


@pytest.mark.asyncio
async def test_other_jobs_go_on_while_one_kind_is_held():
    from repositories.jobs_repo import get_jobs_repository, reset_jobs_memory

    reset_jobs_memory()
    repo = get_jobs_repository()
    await repo.enqueue("t", "held", {})
    await repo.enqueue("t", "free", {})
    assert (await repo.claim_next("w", except_types=["held"]))["job_type"] == "free"
    assert await repo.claim_next("w", except_types=["held"]) is None
    assert (await repo.claim_next("w"))["job_type"] == "held"
    reset_jobs_memory()
