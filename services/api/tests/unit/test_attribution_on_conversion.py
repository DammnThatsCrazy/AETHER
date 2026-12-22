"""Attribution runs automatically when a canonical conversion is written.

The Silver writer queues ``attribution.conversion_run`` on the durable jobs
plane for every canonical conversion it persists. The job is idempotent per
(conversion dedup key, source event), so redeliveries replay while a new
source record merging into the same conversion re-runs attribution. Enqueue
is fail-soft: a jobs outage never fails ingestion.
"""

from __future__ import annotations

import dataclasses

import pytest

from ingestion.silver.projectors.base import ProjectionResult
from ingestion.silver.writer import SilverFactWriter
from journeys.measurement import attribution_jobs
from journeys.measurement.repositories import conversion_repo


class _FakeJobs:
    def __init__(self, fail: bool = False):
        self.calls: list[tuple] = []
        self.fail = fail

    async def enqueue(self, tenant_id, job_type, payload, **kwargs):
        if self.fail:
            raise RuntimeError("jobs plane down")
        self.calls.append((tenant_id, job_type, payload, kwargs))
        return {"id": f"job-{len(self.calls)}"}


def _conversion(tenant="t-auto", source="evt-1", key="dedup-1"):
    return {
        "tenant_id": tenant, "conversion_type": "purchase", "gross_value": "10",
        "currency": "USD", "deduplication_key": key, "source_event_id": source,
        "occurred_at": "2026-11-21T10:00:00Z", "authority_rank": 90,
    }


@pytest.fixture(autouse=True)
def _clean_local_conversions():
    saved = dict(conversion_repo._local_store)
    conversion_repo._local_store.clear()
    yield
    conversion_repo._local_store.clear()
    conversion_repo._local_store.update(saved)


@pytest.fixture
def jobs(monkeypatch):
    fake = _FakeJobs()
    monkeypatch.setattr(attribution_jobs, "_jobs_service", lambda: fake)
    return fake


def _set_flag(monkeypatch, enabled: bool):
    from config.settings import settings

    monkeypatch.setattr(
        settings, "measurement_attribution",
        dataclasses.replace(settings.measurement_attribution, auto_on_conversion_enabled=enabled),
    )


@pytest.mark.asyncio
async def test_writing_a_canonical_conversion_queues_attribution(jobs, monkeypatch):
    _set_flag(monkeypatch, True)
    await SilverFactWriter().persist(
        [ProjectionResult(table="canonical_conversions", rows=[_conversion()])]
    )
    assert len(jobs.calls) == 1
    tenant, job_type, payload, kwargs = jobs.calls[0]
    assert (tenant, job_type) == ("t-auto", attribution_jobs.JOB_TYPE)
    assert payload == {"deduplication_key": "dedup-1", "source_event_id": "evt-1"}
    assert kwargs["idempotency_key"] == "attribution_conversion:dedup-1:evt-1"


@pytest.mark.asyncio
async def test_flag_off_queues_nothing(jobs, monkeypatch):
    _set_flag(monkeypatch, False)
    await SilverFactWriter().persist(
        [ProjectionResult(table="canonical_conversions", rows=[_conversion()])]
    )
    assert jobs.calls == []


@pytest.mark.asyncio
async def test_jobs_outage_never_fails_the_conversion_write(monkeypatch):
    _set_flag(monkeypatch, True)
    monkeypatch.setattr(attribution_jobs, "_jobs_service", lambda: _FakeJobs(fail=True))
    written = await SilverFactWriter().persist(
        [ProjectionResult(table="canonical_conversions", rows=[_conversion()])]
    )
    assert written == 1
    assert await conversion_repo.ConversionRepository().get_by_dedup_key("t-auto", "dedup-1")


@pytest.mark.asyncio
async def test_handler_runs_attribution_for_the_canonical_conversion(monkeypatch):
    repo = conversion_repo.ConversionRepository()
    stored = await repo.upsert(_conversion())
    calls = []

    class _Engine:
        async def run_for_conversion(self, tenant_id, conversion_id, **kwargs):
            calls.append((tenant_id, conversion_id, kwargs))
            return {"run_id": "run-1", "status": "completed"}

    monkeypatch.setattr(attribution_jobs, "_engine", lambda: _Engine())
    result = await attribution_jobs.run_conversion_attribution(
        "t-auto", {"deduplication_key": "dedup-1", "source_event_id": "evt-1"}
    )
    assert result["run_id"] == "run-1"
    tenant, conversion_id, kwargs = calls[0]
    assert (tenant, conversion_id) == ("t-auto", stored["conversion_id"])
    assert kwargs["trigger_reason"] == "conversion_received"
    assert kwargs["idempotency_key"] == "conversion_received:dedup-1:evt-1"


@pytest.mark.asyncio
async def test_handler_isolates_tenants_and_skips_ineligible(monkeypatch):
    await conversion_repo.ConversionRepository().upsert(_conversion(tenant="t-other"))
    with pytest.raises(LookupError):
        await attribution_jobs.run_conversion_attribution(
            "t-auto", {"deduplication_key": "dedup-1", "source_event_id": "evt-1"}
        )

    await conversion_repo.ConversionRepository().upsert(
        {**_conversion(key="dedup-2"), "attribution_eligible": False}
    )

    class _Engine:
        async def run_for_conversion(self, tenant_id, conversion_id, **kwargs):
            raise ValueError("Conversion is not attribution-eligible")

    monkeypatch.setattr(attribution_jobs, "_engine", lambda: _Engine())
    result = await attribution_jobs.run_conversion_attribution(
        "t-auto", {"deduplication_key": "dedup-2", "source_event_id": "evt-1"}
    )
    assert result == {"skipped": True, "reason": "Conversion is not attribution-eligible"}


def test_handler_is_registered_internal_only():
    from workers.jobs.handlers import HANDLER_REGISTRY, TENANT_INVOCABLE

    attribution_jobs.register_conversion_attribution_handler()
    assert attribution_jobs.JOB_TYPE in HANDLER_REGISTRY
    assert attribution_jobs.JOB_TYPE not in TENANT_INVOCABLE
