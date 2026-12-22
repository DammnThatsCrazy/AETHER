"""A new current journey version re-attributes the conversions it records."""

from __future__ import annotations

import pytest

from journeys.measurement import attribution_jobs

TENANT = "tenant-a"


class Jobs:
    def __init__(self) -> None:
        self.enqueued: list[tuple] = []

    async def enqueue(self, tenant_id, job_type, payload, *, idempotency_key, **_):
        self.enqueued.append((tenant_id, payload, idempotency_key))


@pytest.fixture
def jobs(monkeypatch):
    service = Jobs()
    monkeypatch.setattr(attribution_jobs, "_jobs_service", lambda: service)
    monkeypatch.setattr(attribution_jobs, "enabled", lambda: True)

    from journeys.measurement.repositories import conversion_repo

    rows = {
        "c-1": {"conversion_id": "c-1", "deduplication_key": "k-1", "attribution_eligible": True},
        "c-2": {"conversion_id": "c-2", "deduplication_key": "k-2", "attribution_eligible": False},
    }

    async def get(self, tenant_id, conversion_id):
        return rows.get(conversion_id) if tenant_id == TENANT else None

    monkeypatch.setattr(conversion_repo.ConversionRepository, "get", get)
    return service


async def test_each_eligible_conversion_is_queued_once_per_version(jobs) -> None:
    version = {"tenant_id": TENANT, "journey_version_id": "v-2", "conversion_ids": '["c-1", "c-2"]'}
    assert await attribution_jobs.queue_journey_reattribution(version) == 1
    assert jobs.enqueued == [
        (TENANT, {"deduplication_key": "k-1", "journey_version_id": "v-2"}, "attribution_journey:k-1:v-2"),
    ]


async def test_oversized_or_empty_versions_queue_nothing(jobs) -> None:
    many = [f"c-{i}" for i in range(attribution_jobs.MAX_JOURNEY_REATTRIBUTIONS + 1)]
    assert await attribution_jobs.queue_journey_reattribution(
        {"tenant_id": TENANT, "journey_version_id": "v", "conversion_ids": many}
    ) == 0
    assert await attribution_jobs.queue_journey_reattribution(
        {"tenant_id": TENANT, "journey_version_id": "v", "conversion_ids": []}
    ) == 0
    assert jobs.enqueued == []


async def test_job_skips_when_the_active_run_already_links_the_version(monkeypatch) -> None:
    from journeys.measurement.repositories import attribution_run_repo, conversion_repo

    async def by_key(self, tenant_id, key):
        return {"conversion_id": "c-1", "deduplication_key": key}

    async def active(self, tenant_id, conversion_id):
        return {"journey_version_id": "v-2", "status": "complete", "is_active": True}

    calls: list[dict] = []

    class Engine:
        async def run_for_conversion(self, tenant_id, conversion_id, **kwargs):
            calls.append(kwargs)
            return {"attribution_run_id": "r", "status": "complete", "is_active": True}

    monkeypatch.setattr(conversion_repo.ConversionRepository, "get_by_dedup_key", by_key)
    monkeypatch.setattr(attribution_run_repo.AttributionRunRepository, "get_active_run", active)
    monkeypatch.setattr(attribution_jobs, "_engine", lambda: Engine())

    skipped = await attribution_jobs.run_conversion_attribution(
        TENANT, {"deduplication_key": "k-1", "journey_version_id": "v-2"},
    )
    assert skipped == {"skipped": True, "reason": "active_run_already_links_journey_version"}
    assert calls == []

    await attribution_jobs.run_conversion_attribution(
        TENANT, {"deduplication_key": "k-1", "journey_version_id": "v-3"},
    )
    assert calls == [{
        "trigger_reason": "journey_version_changed",
        "idempotency_key": "journey_version_changed:k-1:v-3",
    }]
