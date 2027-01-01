"""Hosted ingestion replay, in memory. The same scenarios run on PostgreSQL in
tests/prod_equivalent/test_real_stack_ingestion_replay.py."""

from __future__ import annotations

from dataclasses import replace

import pytest

from config.settings import settings
from ingestion.ingestion import replay_jobs, replay_routes
from repositories import repos
from repositories.jobs_repo import reset_jobs_memory
from shared.common.common import ConflictError, NotFoundError, ServiceUnavailableError
from tests.ingestion import replay_job_scenarios as scenarios
from workers.jobs.handlers import HANDLER_REGISTRY, TENANT_INVOCABLE, unregister_handler


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    repos.reset_in_memory_stores()
    reset_jobs_memory()
    unregister_handler(replay_jobs.INGESTION_REPLAY_JOB_TYPE)
    monkeypatch.setattr(settings, "ingest_replay", replace(settings.ingest_replay, enabled=True))
    replay_jobs.register_ingestion_replay_handler()
    yield
    unregister_handler(replay_jobs.INGESTION_REPLAY_JOB_TYPE)
    reset_jobs_memory()
    repos.reset_in_memory_stores()


@pytest.fixture
def tenant() -> str:
    return scenarios.new_tenant()


async def test_a_run_delivers_each_event_once(tenant):
    await scenarios.a_run_delivers_each_event_once_with_its_original_identity(tenant)


async def test_a_crash_repeats_nothing(tenant, monkeypatch):
    await scenarios.a_crash_between_queueing_and_checkpoint_repeats_nothing(tenant, monkeypatch)


async def test_rights_are_read_when_the_run_reaches_the_event(tenant):
    await scenarios.rights_are_read_when_the_run_reaches_the_event(tenant)


async def test_an_unreadable_authority_is_retried(tenant, monkeypatch):
    await scenarios.an_unreadable_authority_is_retried_and_loses_nothing(tenant, monkeypatch)


async def test_the_outbox_chain_stays_intact(tenant):
    await scenarios.the_outbox_chain_stays_intact(tenant)


async def test_a_refused_request_never_restarts_a_failed_run(tenant):
    await scenarios.a_refused_request_never_restarts_a_failed_run(tenant)


async def test_a_run_id_cannot_be_reused_for_another_scope(tenant):
    await scenarios._enqueue(tenant, "run-1", event_types=["track"])
    with pytest.raises(ConflictError):
        await scenarios._enqueue(tenant, "run-1", event_types=["page"])


async def test_a_row_that_raises_is_named_and_the_run_is_partial(tenant, monkeypatch):
    await scenarios.seed(tenant, 3)
    real = replay_jobs.prepare_replay

    async def one_bad(tenant_id, proj, **kwargs):
        if proj["event_id"].endswith("e1"):
            raise ValueError("malformed")
        return await real(tenant_id, proj, **kwargs)

    monkeypatch.setattr(replay_jobs, "prepare_replay", one_bad)
    job = await scenarios._enqueue(tenant, "run-bad")
    await scenarios._worker().run_once()
    view = await scenarios._view(tenant, job)
    assert view["status"] == "partially_succeeded"
    assert view["counts"]["failed"] == 1 and view["counts"]["queued"] == 2
    assert view["failed_event_ids"] == [f"{tenant}-e1"]


async def test_filters_limit_and_preview(tenant):
    await scenarios.seed(tenant, 5)
    run = replay_jobs.replay_run(tenant, "preview", limit=2)
    preview = await replay_jobs.run_replay(run, dry_run=True)
    assert (preview["scanned"], preview["replayed"], preview["queued"]) == (2, 2, 0)
    assert preview["status"] == "dry_run" and preview["limit_reached"] is True
    other = replay_jobs.replay_run(tenant, "other", event_types=["page"])
    assert (await replay_jobs.run_replay(other, dry_run=True))["scanned"] == 0
    assert len(repos._IN_MEMORY_STORES["event_outbox"]) == 5  # the first deliveries only


async def test_the_handler_is_internal_and_follows_its_flag(monkeypatch):
    assert replay_jobs.INGESTION_REPLAY_JOB_TYPE not in TENANT_INVOCABLE
    unregister_handler(replay_jobs.INGESTION_REPLAY_JOB_TYPE)
    monkeypatch.setattr(settings, "ingest_replay", replace(settings.ingest_replay, enabled=False))
    replay_jobs.register_ingestion_replay_handler()
    assert replay_jobs.INGESTION_REPLAY_JOB_TYPE not in HANDLER_REGISTRY


async def test_a_hosted_run_needs_a_database(tenant, monkeypatch):
    from config.settings import Environment

    monkeypatch.setattr(settings, "env", Environment.STAGING)
    body = replay_routes.ReplayRequest(tenant_id=tenant, dry_run=False)
    with pytest.raises(ServiceUnavailableError):
        await replay_routes.replay_endpoint(body, producer=None)


async def test_a_run_is_visible_to_its_operator_and_only_under_its_tenant(tenant):
    await scenarios.seed(tenant, 1)
    job = await scenarios._enqueue(tenant, "run-1")
    view = await replay_routes.get_replay_run(job["id"], tenant)
    assert view["replay_run_id"] == "run-1" and view["status"] == "queued"
    with pytest.raises(NotFoundError):
        await replay_routes.get_replay_run(job["id"], "another-tenant")
