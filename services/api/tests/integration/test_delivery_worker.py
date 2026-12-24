"""Integration tests for DeliveryWorker — in-memory backend."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from repositories.repos import reset_in_memory_stores
from actions.delivery.adapters.base import (
    AdapterReceipt,
    ProviderAdapter,
    ProviderAdapterRegistry,
    RetryableProviderError,
    ProviderError,
)
from actions.delivery.models import (
    DeliveryChannel,
    DeliveryIntent,
    DeliveryJob,
    DeliveryJobPriority,
    DeliveryJobState,
    DeliveryIntentStatus,
)
from actions.delivery.worker import DeliveryWorker
from repositories.delivery_repos import (
    DeliveryIntentRepository,
    DeliveryJobRepository,
    DeliveryAttemptRepository,
    ProviderReceiptRepository,
    ExternalResourceLinkRepository,
)


class SuccessAdapter(ProviderAdapter):
    adapter_name = "success"

    def __init__(self) -> None:
        self.calls = []

    async def dispatch(self, payload, provider_config, *, credential=None, idempotency_key=None):
        self.calls.append(payload)
        return AdapterReceipt(
            external_id=f"ext-{len(self.calls)}",
            raw_response={"ok": True},
            http_status=200,
        )


class FailureAdapter(ProviderAdapter):
    adapter_name = "failure"
    call_count = 0

    async def dispatch(self, payload, provider_config, *, credential=None, idempotency_key=None):
        self.call_count += 1
        raise ProviderError("provider rejected", http_status=400)


class RetryableAdapter(ProviderAdapter):
    adapter_name = "retryable"
    call_count = 0

    async def dispatch(self, payload, provider_config, *, credential=None, idempotency_key=None):
        self.call_count += 1
        raise RetryableProviderError("transient error", http_status=503)


@pytest.fixture(autouse=True)
def clean_stores():
    reset_in_memory_stores()
    yield
    reset_in_memory_stores()


def _make_registry(*adapters):
    registry = ProviderAdapterRegistry()
    for a in adapters:
        registry.register(a)
    return registry


async def _create_job(job_repo, intent_repo, provider_adapter: str, max_attempts: int = 5) -> dict:
    intent = DeliveryIntent(
        tenant_id="t1",
        source_type="notification",
        source_id="notif-001",
        channels=[provider_adapter],
    )
    await intent_repo.insert(intent.id, intent.model_dump())

    job = DeliveryJob(
        intent_id=intent.id,
        tenant_id="t1",
        channel=DeliveryChannel.NOTIFICATION,
        provider_adapter=provider_adapter,
        priority=DeliveryJobPriority.P2,
        payload={"title": "Test"},
        max_attempts=max_attempts,
    )
    await job_repo.insert(job.id, job.model_dump())
    return job.model_dump()


@pytest.mark.asyncio
async def test_worker_delivers_job_on_success():
    intent_repo = DeliveryIntentRepository()
    job_repo = DeliveryJobRepository()
    attempt_repo = DeliveryAttemptRepository()
    receipt_repo = ProviderReceiptRepository()
    link_repo = ExternalResourceLinkRepository()

    adapter = SuccessAdapter()
    registry = _make_registry(adapter)

    worker = DeliveryWorker(
        job_repo=job_repo,
        intent_repo=intent_repo,
        attempt_repo=attempt_repo,
        receipt_repo=receipt_repo,
        resource_link_repo=link_repo,
        adapter_registry=registry,
    )

    job = await _create_job(job_repo, intent_repo, "success")
    await worker._process_job(job)

    updated = await job_repo.find_by_id(job["id"])
    assert updated["state"] == DeliveryJobState.DELIVERED.value
    assert updated["attempt_count"] == 1

    receipts = await receipt_repo.find_for_intent(job["intent_id"])
    assert len(receipts) == 1
    assert receipts[0]["external_id"] == "ext-1"
    assert not receipts[0]["external_id"].startswith("sim-")


@pytest.mark.asyncio
async def test_worker_dead_letters_on_non_retryable_failure():
    intent_repo = DeliveryIntentRepository()
    job_repo = DeliveryJobRepository()
    attempt_repo = DeliveryAttemptRepository()
    receipt_repo = ProviderReceiptRepository()
    link_repo = ExternalResourceLinkRepository()

    adapter = FailureAdapter()
    registry = _make_registry(adapter)

    worker = DeliveryWorker(
        job_repo=job_repo,
        intent_repo=intent_repo,
        attempt_repo=attempt_repo,
        receipt_repo=receipt_repo,
        resource_link_repo=link_repo,
        adapter_registry=registry,
    )

    job = await _create_job(job_repo, intent_repo, "failure", max_attempts=3)
    await worker._process_job(job)

    updated = await job_repo.find_by_id(job["id"])
    # Non-retryable error → immediate dead-letter
    assert updated["state"] == DeliveryJobState.DEAD_LETTER.value

    receipts = await receipt_repo.find_for_intent(job["intent_id"])
    assert len(receipts) == 0  # No receipt — delivery never confirmed


@pytest.mark.asyncio
async def test_worker_schedules_retry_on_retryable_failure():
    intent_repo = DeliveryIntentRepository()
    job_repo = DeliveryJobRepository()
    attempt_repo = DeliveryAttemptRepository()
    receipt_repo = ProviderReceiptRepository()
    link_repo = ExternalResourceLinkRepository()

    adapter = RetryableAdapter()
    registry = _make_registry(adapter)

    worker = DeliveryWorker(
        job_repo=job_repo,
        intent_repo=intent_repo,
        attempt_repo=attempt_repo,
        receipt_repo=receipt_repo,
        resource_link_repo=link_repo,
        adapter_registry=registry,
    )

    job = await _create_job(job_repo, intent_repo, "retryable", max_attempts=3)
    await worker._process_job(job)

    updated = await job_repo.find_by_id(job["id"])
    # First retryable failure → back to failed state with next_attempt_at in future
    assert updated["state"] == DeliveryJobState.FAILED.value
    assert updated["next_attempt_at"] > updated["updated_at"]


@pytest.mark.asyncio
async def test_worker_dead_letters_after_max_attempts():
    intent_repo = DeliveryIntentRepository()
    job_repo = DeliveryJobRepository()
    attempt_repo = DeliveryAttemptRepository()
    receipt_repo = ProviderReceiptRepository()
    link_repo = ExternalResourceLinkRepository()

    adapter = RetryableAdapter()
    registry = _make_registry(adapter)

    worker = DeliveryWorker(
        job_repo=job_repo,
        intent_repo=intent_repo,
        attempt_repo=attempt_repo,
        receipt_repo=receipt_repo,
        resource_link_repo=link_repo,
        adapter_registry=registry,
    )

    job = await _create_job(job_repo, intent_repo, "retryable", max_attempts=1)
    await worker._process_job(job)

    updated = await job_repo.find_by_id(job["id"])
    # max_attempts=1 hit on first attempt → dead-letter
    assert updated["state"] == DeliveryJobState.DEAD_LETTER.value


@pytest.mark.asyncio
async def test_worker_intent_completed_after_all_jobs_delivered():
    intent_repo = DeliveryIntentRepository()
    job_repo = DeliveryJobRepository()
    attempt_repo = DeliveryAttemptRepository()
    receipt_repo = ProviderReceiptRepository()
    link_repo = ExternalResourceLinkRepository()

    adapter = SuccessAdapter()
    registry = _make_registry(adapter)

    worker = DeliveryWorker(
        job_repo=job_repo,
        intent_repo=intent_repo,
        attempt_repo=attempt_repo,
        receipt_repo=receipt_repo,
        resource_link_repo=link_repo,
        adapter_registry=registry,
    )

    job = await _create_job(job_repo, intent_repo, "success")
    await worker._process_job(job)

    intent = await intent_repo.find_by_id(job["intent_id"])
    assert intent["status"] == DeliveryIntentStatus.DELIVERED.value


def _bare_worker() -> DeliveryWorker:
    return DeliveryWorker(
        job_repo=DeliveryJobRepository(),
        intent_repo=DeliveryIntentRepository(),
        attempt_repo=DeliveryAttemptRepository(),
        receipt_repo=ProviderReceiptRepository(),
        resource_link_repo=ExternalResourceLinkRepository(),
        adapter_registry=ProviderAdapterRegistry(),
    )


@pytest.mark.asyncio
async def test_worker_credential_resolves_only_within_job_tenant():
    from repositories.repos import ProvidersRepository

    providers = ProvidersRepository()
    await providers.upsert("notif_channel:other", {"api_key": "other-token", "tenant_id": "other_tenant"})
    await providers.upsert("notif_channel:own", {"api_key": "own-token", "tenant_id": "own_tenant"})
    await providers.upsert("notif_channel:untagged", {"api_key": "untagged-token"})
    worker = _bare_worker()

    def job(ref: str, tenant_id: str = "own_tenant") -> dict:
        return {"tenant_id": tenant_id, "provider_config": {"secret_ref": ref, "tenant_id": "other_tenant"}}

    assert await worker._resolve_credential(job("notif_channel:other")) is None
    assert await worker._resolve_credential(job("notif_channel:untagged")) is None
    assert await worker._resolve_credential(job("notif_channel:own", tenant_id="")) is None
    assert await worker._resolve_credential(job("notif_channel:own")) == "own-token"


@pytest.mark.asyncio
async def test_worker_credential_reads_tenant_credential_store():
    from shared.credentials.in_memory import InMemoryCredentialBackend
    from shared.credentials.service import credential_service

    InMemoryCredentialBackend.reset()
    ref = "action_integration:own_tenant:cfg-1"
    await credential_service.create("own_tenant", ref, "own-jira-token")
    worker = _bare_worker()
    try:
        own = {"tenant_id": "own_tenant", "provider_config": {"secret_ref": ref}}
        other = {"tenant_id": "other_tenant", "provider_config": {"secret_ref": ref}}
        assert await worker._resolve_credential(own) == "own-jira-token"
        assert await worker._resolve_credential(other) is None
    finally:
        InMemoryCredentialBackend.reset()


# ── Quiet hours (checked at dispatch time) ───────────────────────────────────

class _ConfigRepo:
    def __init__(self, config=None, error=None):
        self._config, self._error = config, error

    async def find_by_id(self, tenant_id):
        if self._error:
            raise self._error
        return self._config


def _window_around_now(minutes_before: int, minutes_after: int) -> dict:
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    fmt = lambda dt: dt.strftime("%H:%M")  # noqa: E731
    return {"start": fmt(now - timedelta(minutes=minutes_before)), "end": fmt(now + timedelta(minutes=minutes_after))}


async def _quiet_worker(config_repo):
    job_repo, intent_repo = DeliveryJobRepository(), DeliveryIntentRepository()
    adapter = SuccessAdapter()
    worker = DeliveryWorker(
        job_repo=job_repo, intent_repo=intent_repo,
        attempt_repo=DeliveryAttemptRepository(), receipt_repo=ProviderReceiptRepository(),
        resource_link_repo=ExternalResourceLinkRepository(), adapter_registry=_make_registry(adapter),
        notification_config_repo=config_repo,
    )
    return worker, job_repo, intent_repo, adapter


async def _notification_job(job_repo, intent_repo, severity="P2", source="notification") -> dict:
    job = await _create_job(job_repo, intent_repo, "success")
    job["payload"] = {"title": "Test", "priority": severity, "source": source}
    await job_repo.insert(job["id"], job)
    return job


@pytest.mark.asyncio
async def test_worker_holds_notification_inside_quiet_hours_until_window_ends():
    from datetime import datetime, timezone

    config = {"tenant_id": "t1", "quiet_hours": _window_around_now(60, 60), "timezone": "UTC"}
    worker, job_repo, intent_repo, adapter = await _quiet_worker(_ConfigRepo(config))
    job = await _notification_job(job_repo, intent_repo)

    await worker._process_job(job)

    held = await job_repo.find_by_id(job["id"])
    assert adapter.calls == []
    assert held["state"] == DeliveryJobState.QUEUED.value
    assert held["attempt_count"] == 0  # holding is not a failed attempt
    due = datetime.fromisoformat(held["next_attempt_at"])
    minutes = (due - datetime.now(timezone.utc)).total_seconds() / 60
    assert 55 <= minutes <= 61
    # Not runnable again until the window ends.
    assert await job_repo.lease_next_batch(worker_id="w2", batch_size=10, lease_seconds=60) == []


@pytest.mark.asyncio
async def test_worker_delivers_outside_quiet_hours():
    config = {"tenant_id": "t1", "quiet_hours": _window_around_now(-120, 180), "timezone": "UTC"}
    worker, job_repo, intent_repo, adapter = await _quiet_worker(_ConfigRepo(config))
    job = await _notification_job(job_repo, intent_repo)
    await worker._process_job(job)
    assert len(adapter.calls) == 1
    assert (await job_repo.find_by_id(job["id"]))["state"] == DeliveryJobState.DELIVERED.value


@pytest.mark.asyncio
async def test_worker_sends_p0_and_non_notification_jobs_through_quiet_hours():
    config = {"tenant_id": "t1", "quiet_hours": _window_around_now(60, 60), "timezone": "UTC"}
    worker, job_repo, intent_repo, adapter = await _quiet_worker(_ConfigRepo(config))
    await worker._process_job(await _notification_job(job_repo, intent_repo, severity="P0"))
    await worker._process_job(await _notification_job(job_repo, intent_repo, source="suggestion"))
    assert len(adapter.calls) == 2


@pytest.mark.asyncio
async def test_worker_delivers_when_settings_cannot_be_read_or_belong_to_another_tenant():
    worker, job_repo, intent_repo, adapter = await _quiet_worker(_ConfigRepo(error=RuntimeError("db down")))
    await worker._process_job(await _notification_job(job_repo, intent_repo))

    other = {"tenant_id": "t2", "quiet_hours": _window_around_now(60, 60), "timezone": "UTC"}
    worker2, job_repo2, intent_repo2, adapter2 = await _quiet_worker(_ConfigRepo(other))
    await worker2._process_job(await _notification_job(job_repo2, intent_repo2))
    assert len(adapter.calls) == 1 and len(adapter2.calls) == 1


@pytest.mark.asyncio
async def test_worker_holds_replayed_notification_inside_quiet_hours():
    # Replays are queued with source "notification-replay" and must be held too.
    config = {"tenant_id": "t1", "quiet_hours": _window_around_now(60, 60), "timezone": "UTC"}
    worker, job_repo, intent_repo, adapter = await _quiet_worker(_ConfigRepo(config))
    job = await _notification_job(job_repo, intent_repo, source="notification-replay")

    await worker._process_job(job)

    held = await job_repo.find_by_id(job["id"])
    assert adapter.calls == []
    assert held["state"] == DeliveryJobState.QUEUED.value
    assert held["attempt_count"] == 0


@pytest.mark.asyncio
async def test_worker_holds_a_low_priority_notification_for_the_digest_and_records_why():
    from datetime import datetime, timedelta, timezone

    send = (datetime.now(timezone.utc) + timedelta(hours=2)).strftime("%H:%M")
    config = {"tenant_id": "t1", "timezone": "UTC", "digest": {"enabled": True, "frequency": "daily", "send_time": send}}
    worker, job_repo, intent_repo, adapter = await _quiet_worker(_ConfigRepo(config))
    job = await _notification_job(job_repo, intent_repo, severity="P3")

    await worker._process_job(job)

    held = await job_repo.find_by_id(job["id"])
    assert adapter.calls == []
    assert held["state"] == DeliveryJobState.QUEUED.value
    assert held["delivery_decision"]["outcome"] == "held"
    assert held["delivery_decision"]["reason"] == "digest"
    assert held["delivery_decision"]["until"] == held["next_attempt_at"]


@pytest.mark.asyncio
async def test_worker_sends_urgent_notifications_through_the_digest_and_records_why():
    from datetime import datetime, timedelta, timezone

    send = (datetime.now(timezone.utc) + timedelta(hours=2)).strftime("%H:%M")
    config = {"tenant_id": "t1", "timezone": "UTC", "digest": {"enabled": True, "send_time": send}}
    worker, job_repo, intent_repo, adapter = await _quiet_worker(_ConfigRepo(config))
    job = await _notification_job(job_repo, intent_repo, severity="P1")

    await worker._process_job(job)

    sent = await job_repo.find_by_id(job["id"])
    assert len(adapter.calls) == 1
    assert sent["state"] == DeliveryJobState.DELIVERED.value
    assert sent["delivery_decision"]["outcome"] == "sent"
    assert sent["delivery_decision"]["digest"] == "not_digested_severity"


@pytest.mark.asyncio
async def test_worker_honours_a_tenant_exemption_through_quiet_hours():
    config = {"tenant_id": "t1", "quiet_hours": _window_around_now(60, 60), "timezone": "UTC",
              "quiet_hours_exemptions": {"severities": ["P1"]}}
    worker, job_repo, intent_repo, adapter = await _quiet_worker(_ConfigRepo(config))
    await worker._process_job(await _notification_job(job_repo, intent_repo, severity="P1"))
    await worker._process_job(await _notification_job(job_repo, intent_repo, severity="P2"))
    assert len(adapter.calls) == 1  # P1 exempted, P2 still held
