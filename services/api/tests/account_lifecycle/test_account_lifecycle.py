from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from repositories.account_deletion import AccountDeletionWorkflowRepository
from repositories.delivery_repos import DeliveryAttemptRepository
from repositories.repos import (
    APIKeyRepository,
    AdminRepository,
    ProvidersRepository,
    WebhookRepository,
    reset_in_memory_stores,
)
from repositories.typed_repo import reset_typed_in_memory_stores
from tenancy.account_lifecycle.models import validate_step_up_evidence
from tenancy.account_lifecycle.service import AccountLifecycleService
from tenancy.account_lifecycle.storage_registry import (
    STORAGE_DOMAIN_REGISTRY,
    TENANT_SCOPED_REPOSITORY_REGISTRY,
    validate_storage_domain_coverage,
)
from tenancy.auth.sessions import (
    public_ingest_service,
    service_credential_service,
    session_service,
)
from shared.common.common import BadRequestError, ConflictError


@pytest.fixture(autouse=True)
def clean_stores():
    reset_in_memory_stores()
    reset_typed_in_memory_stores()


def evidence(at: datetime | None = None) -> dict:
    return {
        "verified": True,
        "method": "mfa",
        "evidence_id": "reauth-123",
        "verified_at": (at or datetime.now(timezone.utc)).isoformat(),
        "assurance_level": "step_up",
        "provider": "test-auth",
    }


async def principal(tenant_id: str = "tenant-a") -> None:
    await AdminRepository().insert(tenant_id, {
        "status": "active", "plan_tier": "beta", "name": "Acme"
    })


@pytest.mark.asyncio
async def test_step_up_is_required_and_expired_evidence_is_rejected():
    now = datetime.now(timezone.utc)
    with pytest.raises(BadRequestError):
        validate_step_up_evidence({"verified": False}, now=now)
    with pytest.raises(BadRequestError):
        validate_step_up_evidence(evidence(now - timedelta(minutes=16)), now=now)


@pytest.mark.asyncio
async def test_request_suspends_and_revokes_all_exposed_credentials():
    await principal()
    session = await session_service.create_session("tenant-a", "user-a")
    await service_credential_service._accounts.insert("acct-a", {
        "tenant_id": "tenant-a", "status": "active", "name": "worker"
    })
    _, credential = await service_credential_service.issue_credential(
        "tenant-a", "acct-a", purpose="test", permissions=["read"]
    )
    ingest = await public_ingest_service.issue_identifier("tenant-a")
    await APIKeyRepository().insert("key-a", {
        "tenant_id": "tenant-a", "status": "active", "key_hash": "hash-a"
    })

    service = AccountLifecycleService()
    workflow = await service.request_deletion(
        tenant_id="tenant-a", actor_id="user-a", idempotency_key="delete-1",
        reauth_evidence=evidence(),
    )

    assert workflow["status"] == "recovery"
    assert (await AdminRepository().find_by_id("tenant-a"))["status"] == "suspended"
    with pytest.raises(Exception):
        await session_service.validate_session(session.token)
    with pytest.raises(Exception):
        await service_credential_service.validate_credential(_)
    assert (await APIKeyRepository().find_by_id("key-a"))["status"] == "revoked"
    assert (await public_ingest_service._repo.find_by_id(ingest["id"]))["status"] == "revoked"
    assert credential["tenant_id"] == "tenant-a"
    assert workflow["storage_results"]["domains"]["graph"]["status"] == "unavailable"
    assert workflow["storage_results"]["domains"]["object_store"]["status"] == "deferred"
    assert set(workflow["erasure_manifest"]["domains"]) == {
        domain.name for domain in STORAGE_DOMAIN_REGISTRY
    }


@pytest.mark.asyncio
async def test_recovery_cancellation_reactivates_tenant_but_keeps_audit_trail():
    await principal()
    service = AccountLifecycleService()
    workflow = await service.request_deletion(
        tenant_id="tenant-a", actor_id="user-a", idempotency_key="delete-2",
        reauth_evidence=evidence(),
    )
    cancelled = await service.cancel_during_window(
        workflow["id"], tenant_id="tenant-a", actor_id="user-a",
        reauth_evidence=evidence(),
    )
    assert cancelled["status"] == "cancelled"
    assert (await AdminRepository().find_by_id("tenant-a"))["status"] == "active"
    with pytest.raises(ConflictError):
        await service.cancel_during_window(
            workflow["id"], tenant_id="tenant-a", actor_id="user-a",
            reauth_evidence=evidence(),
        )


@pytest.mark.asyncio
async def test_processing_is_idempotent_and_retains_billing_and_audit_as_detached_stubs():
    start = datetime(2026, 8, 1, tzinfo=timezone.utc)
    await principal()
    await WebhookRepository().insert("hook-a", {"tenant_id": "tenant-a", "url": "https://example.com"})
    await ProvidersRepository().insert("provider-a", {"tenant_id": "tenant-a", "encrypted_api_key": "ciphertext"})
    await DeliveryAttemptRepository().insert("attempt-a", {"tenant_id": "tenant-a", "webhook_id": "hook-a"})
    service = AccountLifecycleService(now_factory=lambda: start)
    workflow = await service.request_deletion(
        tenant_id="tenant-a", actor_id="user-a", idempotency_key="delete-3",
        reauth_evidence=evidence(start),
    )
    due = start + timedelta(days=30, seconds=1)
    completed = await service.process_retry(
        workflow["id"], tenant_id="tenant-a", now=due
    )
    replay = await service.process_retry(
        workflow["id"], tenant_id="tenant-a", now=due + timedelta(seconds=1)
    )

    assert completed["status"] == "completed"
    assert replay["id"] == completed["id"]
    assert replay["retry_count"] == 1
    assert replay["erasure_manifest"]["fully_erased"] is False
    assert replay["erasure_manifest"]["completion"] == (
        "completed_with_unavailable_or_deferred_domains"
    )
    assert replay["storage_results"]["domains"]["billing"]["status"] == "retained"
    assert replay["storage_results"]["domains"]["audit"]["status"] == "retained"
    stubs = await service._retention_repo.find_many(limit=10)
    assert {stub["domain"] for stub in stubs} == {"billing", "audit"}
    assert all("tenant_id" not in stub for stub in stubs)
    assert await WebhookRepository().find_by_id("hook-a") is None
    assert await ProvidersRepository().find_by_id("provider-a") is None
    assert await DeliveryAttemptRepository().find_by_id("attempt-a") is None
    assert await AdminRepository().find_by_id("tenant-a") is None


@pytest.mark.asyncio
async def test_idempotency_replays_same_workflow_without_new_suspension():
    await principal()
    service = AccountLifecycleService()
    first = await service.request_deletion(
        tenant_id="tenant-a", actor_id="user-a", idempotency_key="same",
        reauth_evidence=evidence(),
    )
    replay = await service.request_deletion(
        tenant_id="tenant-a", actor_id="user-a", idempotency_key="same",
        reauth_evidence=evidence(),
    )
    assert replay["id"] == first["id"]
    assert await AccountDeletionWorkflowRepository().count({"tenant_id": "tenant-a"}) == 1


def test_new_tenant_scoped_repository_without_domain_coverage_fails_closed():
    repositories = dict(TENANT_SCOPED_REPOSITORY_REGISTRY)
    repositories["new_tenant_repository"] = "missing_domain"
    with pytest.raises(AssertionError, match="missing account-erasure coverage"):
        validate_storage_domain_coverage(repositories, STORAGE_DOMAIN_REGISTRY)


@pytest.mark.asyncio
async def test_completed_offboarding_issues_a_ledgered_receipt():
    """PC-06: the final manifest carries a digest that the retained security
    audit ledger also holds, so the receipt outlives the tenant's rows."""
    from governance.security.audit_ledger import audit_ledger
    from tenancy.account_lifecycle.service import receipt_digest

    start = datetime(2026, 8, 1, tzinfo=timezone.utc)
    await principal()
    service = AccountLifecycleService(now_factory=lambda: start)
    workflow = await service.request_deletion(
        tenant_id="tenant-a", actor_id="user-a", idempotency_key="delete-receipt",
        reauth_evidence=evidence(start),
    )
    done = await service.process_retry(
        workflow["id"], tenant_id="tenant-a", now=start + timedelta(days=30, seconds=1)
    )
    manifest = done["erasure_manifest"]
    receipt = manifest["receipt"]
    assert receipt["sha256"] == receipt_digest(manifest)
    assert receipt["ledger_recorded"] is True
    assert receipt["fully_erased"] is False  # never claims more than the manifest

    events = await audit_ledger._repo.list_for_tenant("tenant-a", limit=200)
    ledgered = [e for e in events if e.get("event_type") == "account_deletion.receipt"]
    assert ledgered and ledgered[-1]["metadata"]["receipt_sha256"] == receipt["sha256"]

    tampered = dict(manifest, fully_erased=True)
    assert receipt_digest(tampered) != receipt["sha256"]


@pytest.mark.asyncio
async def test_closing_a_workspace_erases_its_case_files_releases_and_what_ifs():
    from intelligence.agent_choice.case_files import CaseFileReleaseRepository, CaseFileRepository
    from intelligence.agent_choice.world_recipes import WorldRecipeRepository

    start = datetime(2026, 8, 1, tzinfo=timezone.utc)
    await principal()
    repos = (CaseFileRepository(), CaseFileReleaseRepository(), WorldRecipeRepository())
    for repo in repos:
        assert TENANT_SCOPED_REPOSITORY_REGISTRY[repo.table_name] == "agent_choice_records"
        for tenant in ("tenant-a", "tenant-b"):
            await repo.insert(f"{repo.table_name}-{tenant}", {"tenant_id": tenant})
    service = AccountLifecycleService(now_factory=lambda: start)
    workflow = await service.request_deletion(
        tenant_id="tenant-a", actor_id="user-a", idempotency_key="files", reauth_evidence=evidence(start))
    # A closing that began before this domain existed gets it too.
    stored = await service._workflow_repo.find_by_request_id(workflow["id"])
    stored["storage_results"]["domains"].pop("agent_choice_records")
    await service._workflow_repo.update_request(workflow["id"], {"storage_results": stored["storage_results"]})
    done = await service.process_retry(workflow["id"], tenant_id="tenant-a", now=start + timedelta(days=31))
    assert done["erasure_manifest"]["domains"]["agent_choice_records"]["records_affected"] == 3
    for repo in repos:
        assert [row["tenant_id"] for row in await repo.find_many(limit=10)] == ["tenant-b"]
