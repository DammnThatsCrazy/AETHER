"""Account deletion state machine and idempotent erasure processor."""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta
from typing import Any, Callable, Optional

from repositories.account_deletion import (
    AccountDeletionWorkflowRepository,
    DetachedRetentionStubRepository,
)
from repositories.repos import APIKeyRepository, AdminRepository, UserRepository
from tenancy.account_lifecycle import tenant_rows
from tenancy.account_lifecycle.models import (
    DeletionStatus,
    RECOVERY_WINDOW_DAYS,
    StorageResultStatus,
    validate_step_up_evidence,
)
from tenancy.account_lifecycle.storage_registry import (
    REGISTRY_VERSION,
    STORAGE_DOMAIN_REGISTRY,
    manifest_template,
    storage_domains_by_name,
    validate_storage_domain_coverage,
)
from shared.cache.cache import CacheKey
from shared.common.common import BadRequestError, ConflictError, NotFoundError
from shared.logger.logger import get_logger
from shared.temporal import SYSTEM_CLOCK, ensure_aware_utc, parse_instant_strict, to_iso_utc

logger = get_logger("aether.account_lifecycle")

# A run records each finished domain, so one silent for this long has died.
STALLED_AFTER = timedelta(hours=2)
# Stripe subscriptions that can no longer renew.
_ENDED = {"canceled", "incomplete_expired"}


def _now() -> datetime:
    return SYSTEM_CLOCK.now()


def _iso(value: datetime) -> str:
    return to_iso_utc(value)


def _parse_time(value: Any) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = parse_instant_strict(str(value))
    return ensure_aware_utc(parsed)


def receipt_digest(manifest: dict) -> str:
    """sha256 of the erasure manifest, canonical JSON, without its own receipt."""
    import json

    body = {k: v for k, v in manifest.items() if k != "receipt"}
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class AccountLifecycleService:
    """Durable account-deletion workflow.

    Dependencies are injectable so tests can exercise the state machine without
    a database. Production/non-local persistence remains the repository's
    PostgreSQL path; in-memory repositories are only the existing local mode.
    """

    def __init__(
        self,
        *,
        workflow_repo: AccountDeletionWorkflowRepository | None = None,
        retention_repo: DetachedRetentionStubRepository | None = None,
        now_factory: Callable[[], datetime] = _now,
    ) -> None:
        validate_storage_domain_coverage()
        self._workflow_repo = workflow_repo or AccountDeletionWorkflowRepository()
        self._retention_repo = retention_repo or DetachedRetentionStubRepository()
        self._now = now_factory

    async def request_deletion(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        reauth_evidence: dict[str, Any],
        actor_type: str = "tenant_user",
    ) -> dict:
        """Suspend immediately and open the durable 30-day recovery window."""

        if not tenant_id or not actor_id:
            raise BadRequestError("tenant_id and actor_id are required")
        if not idempotency_key or len(idempotency_key) > 256:
            raise BadRequestError("a bounded idempotency_key is required")
        now = self._now()
        safe_evidence = validate_step_up_evidence(reauth_evidence, now=now)

        existing = await self._workflow_repo.find_by_idempotency(tenant_id, idempotency_key)
        if existing:
            return self._public_workflow(existing)
        existing_workflows = await self._workflow_repo.find_by_tenant(tenant_id)
        active = [
            item for item in existing_workflows
            if item.get("status") in {DeletionStatus.RECOVERY.value, DeletionStatus.PROCESSING.value}
        ]
        if active:
            raise ConflictError("an account-deletion workflow is already active")

        tenant = await AdminRepository().find_by_id(tenant_id)
        if not tenant:
            raise NotFoundError("tenant")
        if str(tenant.get("status", "active")) not in {"active", "active_limited"}:
            raise ConflictError("tenant is not active and cannot open account recovery")

        return await self._open(
            tenant_id, actor_id=actor_id, actor_type=actor_type, evidence=safe_evidence,
            idempotency_key=idempotency_key, recovery_until=now + timedelta(days=RECOVERY_WINDOW_DAYS), now=now,
        )

    async def _open(
        self, tenant_id: str, *, actor_id: str, actor_type: str, evidence: dict[str, Any],
        idempotency_key: str, recovery_until: datetime, now: datetime,
    ) -> dict:
        request_id = f"adl_{uuid.uuid4().hex[:20]}"
        domains = manifest_template()
        workflow = {
            "id": request_id,
            "tenant_id": tenant_id,
            "requested_at": _iso(now),
            "recovery_until": _iso(recovery_until),
            "status": DeletionStatus.RECOVERY.value,
            "actor_id": actor_id,
            "actor_type": actor_type,
            "reauth_evidence": evidence,
            "idempotency_key": idempotency_key,
            "storage_results": {"domains": domains, "registry_version": REGISTRY_VERSION},
            "retry_count": 0,
            "completed_at": None,
            "failed_at": None,
            "cancelled_at": None,
            "erasure_manifest": {
                "version": 1,
                "recovery_window_days": RECOVERY_WINDOW_DAYS,
                "fully_erased": False,
                "domains": domains,
            },
        }
        # Nobody is charged for a workspace they asked to delete. If Stripe does
        # not take the change, the request fails here with nothing else changed.
        await self._set_renewal(tenant_id, renew=False)
        inserted = await self._workflow_repo.insert(workflow)
        if not inserted:
            replay = await self._workflow_repo.find_by_idempotency(tenant_id, idempotency_key)
            if replay:
                return self._public_workflow(replay)
            raise ConflictError("account-deletion idempotency conflict")

        try:
            await self._suspend(workflow)
        except Exception as exc:
            logger.exception("account deletion suspension failed: %s", exc)
            await self._workflow_repo.update_request(
                request_id,
                {"status": DeletionStatus.FAILED.value, "failed_at": _iso(self._now())},
            )
            raise

        return await self._get_required(request_id, tenant_id=tenant_id)

    async def _suspend(self, workflow: dict) -> None:
        """Close the workspace and end its access. Repeat to finish one that stopped part-way."""
        tenant_id, domains = workflow["tenant_id"], workflow["storage_results"]["domains"]
        tenant = await AdminRepository().find_by_id(tenant_id)
        if tenant and tenant.get("account_deletion_id") != workflow["id"]:
            await AdminRepository().update(
                tenant_id,
                {
                    "status": "suspended",
                    "suspension_reason": "account_deletion_recovery_window",
                    "account_deletion_id": workflow["id"],
                    "suspended_at": _iso(self._now()),
                    "prior_status": str(tenant.get("status") or "active"),
                },
            )
        await self._revoke_credentials(tenant_id, domains)
        await self._workflow_repo.update_request(
            workflow["id"],
            {
                "status": DeletionStatus.RECOVERY.value,
                "storage_results": {"domains": domains, "registry_version": REGISTRY_VERSION},
                "erasure_manifest": {**workflow["erasure_manifest"], "domains": domains},
            },
        )

    async def get_status(self, workflow_id: str, *, tenant_id: str) -> dict:
        return self._public_workflow(await self._get_required(workflow_id, tenant_id=tenant_id))

    async def get_projection_state(self, tenant_id: str) -> dict[str, Any]:
        """Return the tenant-scoped lifecycle facts needed by Account 360.

        This is a read-only projection contract, not a second lifecycle store.
        It exposes only current tenant status and the newest deletion workflow's
        public state; actor and re-authentication evidence stay private.
        """
        if not tenant_id:
            raise ValueError("tenant_id is required for account lifecycle projection")
        tenant = await AdminRepository().find_by_id(tenant_id)
        if tenant is None:
            raise LookupError("tenant lifecycle source is unavailable")
        workflows = await self._workflow_repo.find_by_tenant(tenant_id)
        for workflow in workflows:
            if workflow.get("tenant_id") != tenant_id:
                raise RuntimeError("account lifecycle repository returned a foreign tenant row")
        latest = max(
            workflows,
            key=lambda row: str(row.get("updated_at") or row.get("requested_at") or ""),
            default=None,
        )
        return {
            "tenant_id": tenant_id,
            "tenant_status": str(tenant.get("status") or "unknown"),
            "deletion_status": str(latest.get("status")) if latest else "none",
            "recovery_until": latest.get("recovery_until") if latest else None,
            "lifecycle_updated_at": (
                latest.get("updated_at") or latest.get("requested_at")
                if latest else tenant.get("updated_at")
            ),
        }

    async def cancel_during_window(
        self,
        workflow_id: str,
        *,
        tenant_id: str,
        actor_id: str,
        reauth_evidence: dict[str, Any],
    ) -> dict:
        now = self._now()
        safe_evidence = validate_step_up_evidence(reauth_evidence, now=now)
        workflow = await self._get_required(workflow_id, tenant_id=tenant_id)
        return await self._reactivate(workflow, now=now, cancelled_by=actor_id, evidence=safe_evidence)

    async def cancel_for_tenant(self, tenant_id: str, *, actor_id: str, reason: str) -> dict:
        """Cancel a deletion for a customer who is locked out of the suspended workspace."""
        open_workflows = [
            w for w in await self._workflow_repo.find_by_tenant(tenant_id)
            if w.get("status") in {DeletionStatus.RECOVERY.value, DeletionStatus.FAILED.value}
        ]
        if not open_workflows:
            raise NotFoundError("open account-deletion workflow")
        return await self._reactivate(
            open_workflows[0], now=self._now(), cancelled_by=actor_id, evidence={"operator_reason": reason},
        )

    async def _reactivate(self, workflow: dict, *, now: datetime, cancelled_by: str, evidence: dict) -> dict:
        workflow_id, tenant_id = workflow["id"], workflow["tenant_id"]
        # Nothing is erased before the window ends, so a request that failed
        # part-way can be cancelled like any other.
        if workflow.get("status") not in {DeletionStatus.RECOVERY.value, DeletionStatus.FAILED.value}:
            raise ConflictError("account deletion is no longer in the recovery window")
        if now >= _parse_time(workflow["recovery_until"]):
            raise ConflictError("the account-deletion recovery window has expired")

        await self._set_renewal(tenant_id, renew=True)
        await AdminRepository().update(
            tenant_id,
            {
                "status": (await AdminRepository().find_by_id(tenant_id) or {}).get("prior_status") or "active",
                "suspension_reason": None,
                "account_deletion_id": None,
                "reactivated_at": _iso(now),
            },
        )
        updated = await self._workflow_repo.update_request(
            workflow_id,
            {
                "status": DeletionStatus.CANCELLED.value,
                "cancelled_at": _iso(now),
                "erasure_manifest": {
                    **(workflow.get("erasure_manifest") or {}),
                    "cancellation": {"by": cancelled_by, "evidence": evidence},
                },
            },
        )
        if not updated:
            raise NotFoundError("account-deletion workflow")
        return await self.get_status(workflow_id, tenant_id=tenant_id)

    async def process_retry(
        self,
        workflow_id: str,
        *,
        tenant_id: str,
        now: datetime | None = None,
    ) -> dict:
        """Process due domains; replaying this call is safe and idempotent."""

        current = now or self._now()
        workflow = await self._get_required(workflow_id, tenant_id=tenant_id)
        status = workflow.get("status")
        if status == DeletionStatus.COMPLETED.value:
            return workflow
        if status == DeletionStatus.CANCELLED.value:
            raise ConflictError("cancelled account deletion cannot be processed")
        if current < _parse_time(workflow["recovery_until"]):
            raise ConflictError("account deletion is still within its recovery window")
        tenant = await AdminRepository().find_by_id(tenant_id)
        if tenant and tenant.get("account_deletion_id") != workflow_id:
            raise ConflictError("the workspace is active again, so this deletion no longer applies")
        await tenant_rows.refuse_if_wholly_held(tenant_id)
        if not await self._workflow_repo.claim(workflow_id, stalled_before=current - STALLED_AFTER):
            return await self._get_required(workflow_id, tenant_id=tenant_id)
        workflow = await self._get_required(workflow_id, tenant_id=tenant_id)
        domains = (workflow.get("storage_results") or {}).get("domains", {})
        for name, result in manifest_template().items():
            domains.setdefault(name, result)        # a workflow can be older than a domain
        try:
            for domain in STORAGE_DOMAIN_REGISTRY:
                result = domains[domain.name]
                if result["status"] in {
                    StorageResultStatus.COMPLETED.value,
                    StorageResultStatus.REVOKED.value,
                    StorageResultStatus.RETAINED.value,
                    StorageResultStatus.UNAVAILABLE.value,
                    StorageResultStatus.DEFERRED.value,
                }:
                    continue
                await self._process_domain(domain.name, workflow, result)
                result["completed_at"] = _iso(current)
                result["error"] = None
                await self._workflow_repo.update_request(
                    workflow_id, {"storage_results": {"domains": domains, "registry_version": REGISTRY_VERSION}},
                )
        except Exception as exc:
            logger.exception("account deletion domain failed: %s", exc)
            for item in domains.values():
                if item.get("status") == StorageResultStatus.PENDING.value:
                    item["status"] = StorageResultStatus.FAILED.value
                    item["error"] = type(exc).__name__
                    item["completed_at"] = _iso(current)

        has_failed = any(
            item.get("status") == StorageResultStatus.FAILED.value
            for item in domains.values()
        )
        next_status = DeletionStatus.FAILED.value if has_failed else DeletionStatus.COMPLETED.value
        manifest = dict(workflow.get("erasure_manifest") or {})
        manifest["domains"] = domains
        manifest["fully_erased"] = not any(
            item.get("status") in {
                StorageResultStatus.UNAVAILABLE.value,
                StorageResultStatus.DEFERRED.value,
            }
            for item in domains.values()
        )
        manifest["completion"] = (
            "failed" if has_failed else
            "completed_with_unavailable_or_deferred_domains"
            if not manifest["fully_erased"] else "completed"
        )
        manifest["receipt"] = await self._issue_receipt(
            workflow, manifest, outcome=next_status, at=current,
        )
        changes = {
            "status": next_status,
            "storage_results": {"domains": domains, "registry_version": REGISTRY_VERSION},
            "erasure_manifest": manifest,
        }
        if next_status == DeletionStatus.COMPLETED.value:
            changes["completed_at"] = _iso(current)
        else:
            changes["failed_at"] = _iso(current)
        await self._workflow_repo.update_request(workflow_id, changes)
        return await self._get_required(workflow_id, tenant_id=tenant_id)

    async def _issue_receipt(
        self, workflow: dict, manifest: dict, *, outcome: str, at: datetime,
    ) -> dict:
        """Offboarding receipt (PC-06): a digest of the final erasure manifest,
        recorded in the security audit ledger, which is retained after the
        tenant's own rows are gone. The receipt says what was erased, retained,
        unavailable or deferred; it never claims more than the manifest does.
        """
        digest = receipt_digest(manifest)
        receipt = {
            "sha256": digest,
            "issued_at": _iso(at),
            "outcome": outcome,
            "completion": manifest.get("completion"),
            "fully_erased": manifest.get("fully_erased"),
            "ledger_recorded": False,
        }
        try:
            from governance.security.audit_ledger import audit_ledger

            await audit_ledger.record(
                actor_id="account_lifecycle",
                actor_type="system",
                event_type="account_deletion.receipt",
                resource_type="account_deletion",
                action="offboard",
                outcome="allowed" if outcome == DeletionStatus.COMPLETED.value else "failed",
                tenant_id=workflow.get("tenant_id"),
                resource_id=workflow.get("id"),
                metadata={
                    "receipt_sha256": digest,
                    "completion": manifest.get("completion"),
                    "fully_erased": manifest.get("fully_erased"),
                    "domain_status": {
                        name: item.get("status")
                        for name, item in (manifest.get("domains") or {}).items()
                    },
                },
            )
            receipt["ledger_recorded"] = True
        except Exception as exc:  # noqa: BLE001 - never block an erasure on audit plumbing
            logger.error("offboarding receipt not written to the audit ledger: %s", exc)
        return receipt

    async def _revoke_credentials(self, tenant_id: str, domains: dict[str, dict]) -> None:
        from tenancy.auth.sessions import (
            public_ingest_service,
            service_credential_service,
            session_service,
        )

        session_count = await session_service.revoke_all_for_tenant(tenant_id)
        self._mark_result(domains["sessions"], StorageResultStatus.REVOKED.value, "revoke", session_count)
        credential_count = await service_credential_service.revoke_all_for_tenant(tenant_id)
        self._mark_result(
            domains["service_credentials"], StorageResultStatus.REVOKED.value, "revoke", credential_count
        )
        ingest_count = await public_ingest_service.revoke_all_for_tenant(tenant_id)
        self._mark_result(
            domains["public_ingest_identifiers"], StorageResultStatus.REVOKED.value, "revoke", ingest_count
        )
        key_count = await self._revoke_api_keys(tenant_id)
        self._mark_result(domains["api_keys"], StorageResultStatus.REVOKED.value, "revoke", key_count)

    @staticmethod
    def _mark_result(result: dict, status: str, action: str, count: int) -> None:
        result.update({"status": status, "action": action, "records_affected": count})

    async def _revoke_api_keys(self, tenant_id: str) -> int:
        """Revoke every key and drop it from the cache, or raise.

        A cached key is accepted for up to a day without reading its row, so an
        already revoked key is dropped again: an earlier attempt may have stopped
        between the two steps.
        """
        from dependencies.providers import get_registry

        repository = APIKeyRepository()
        cache = get_registry().cache
        keys: list[dict] = []
        while page := await repository.find_many(filters={"tenant_id": tenant_id}, limit=500, offset=len(keys)):
            keys += page
        revoked = 0
        for record in keys:
            if record.get("id") and record.get("status") != "revoked":
                await repository.update(
                    record["id"], {"status": "revoked", "revoked_at": _iso(self._now())},
                )
                revoked += 1
            if record.get("key_hash"):
                await cache.delete(CacheKey.api_key(record["key_hash"]))
        return revoked

    async def _process_domain(self, name: str, workflow: dict, result: dict) -> None:
        tenant_id = workflow["tenant_id"]
        if name == "tenant_core":
            users = await UserRepository().delete_by_entity("tenant_id", tenant_id)
            tenant_deleted = 1 if await AdminRepository().delete(tenant_id) else 0
            self._mark_result(result, StorageResultStatus.COMPLETED.value, "erase", users + tenant_deleted)
            return
        if name == "subscription":
            from shared.billing import stripe_client, stripe_repository
            account = await stripe_repository.get_billing_account(tenant_id) or {}
            subscription_id = account.get("stripe_subscription_id")
            ended = bool(subscription_id) and await stripe_client.cancel_subscription(subscription_id)
            self._mark_result(result, StorageResultStatus.REVOKED.value, "revoke", int(ended))
            return
        if name == "api_keys":
            deleted = await APIKeyRepository().delete_by_entity("tenant_id", tenant_id)
            self._mark_result(result, StorageResultStatus.COMPLETED.value, "erase", deleted)
            return
        if name == "sessions":
            from tenancy.auth.sessions import session_service
            count = await session_service.revoke_all_for_tenant(tenant_id)
            self._mark_result(result, StorageResultStatus.REVOKED.value, "revoke", count)
            return
        if name == "service_credentials":
            from tenancy.auth.sessions import service_credential_service
            count = await service_credential_service.revoke_all_for_tenant(tenant_id)
            self._mark_result(result, StorageResultStatus.REVOKED.value, "revoke", count)
            return
        if name == "public_ingest_identifiers":
            from tenancy.auth.sessions import public_ingest_service
            count = await public_ingest_service.revoke_all_for_tenant(tenant_id)
            self._mark_result(result, StorageResultStatus.REVOKED.value, "revoke", count)
            return
        if name == "notification_webhooks":
            from repositories.repos import WebhookRepository
            count = await WebhookRepository().delete_by_entity("tenant_id", tenant_id)
            self._mark_result(result, StorageResultStatus.COMPLETED.value, "erase", count)
            return
        if name == "dsr_erasure_markers":
            from governance.consent.erasure_fence import (
                ErasureMarkerRepository,
                record_tenant_erasure_fence,
            )
            # Fence the whole tenant before its subject markers go, so an
            # event still queued or redelivered cannot write erased data back.
            await record_tenant_erasure_fence(tenant_id)
            # Offsite copy for restores, and refuse every export built before.
            from governance.consent.erasure_journal import journal_tenant_deletion
            from governance.policy.revocation_epoch import revocation_epochs

            journal_tenant_deletion(tenant_id)
            await revocation_epochs.advance(tenant_id, reason="tenant_offboarded", actor_id="account_deletion")
            count = await ErasureMarkerRepository().delete_by_entity("tenant_id", tenant_id)
            self._mark_result(result, StorageResultStatus.COMPLETED.value, "erase", count)
            return
        if name == "provider_credentials":
            from connectors.provider_runtime.tenant_offboarding import close_tenant_sources
            from repositories.repos import ProvidersRepository
            await close_tenant_sources(tenant_id, actor="tenant_deletion")
            count = await ProvidersRepository().delete_by_entity("tenant_id", tenant_id)
            self._mark_result(result, StorageResultStatus.COMPLETED.value, "erase", count)
            return
        if name == "financial_accounts":
            from actions.agentic_observability.financial_accounts import disconnect_all
            count = await disconnect_all(tenant_id)
            self._mark_result(result, StorageResultStatus.COMPLETED.value, "erase", count)
            return
        if name == "source_snapshots":
            from connectors.integrations.source_operations import SourceSnapshotRepository
            count = await SourceSnapshotRepository().delete_by_entity("tenant_id", tenant_id)
            self._mark_result(result, StorageResultStatus.COMPLETED.value, "erase", count)
            return
        if name == "collector_health":
            from actions.agentic_observability.collector_health import CollectorHealthRepository
            count = await CollectorHealthRepository().delete_by_entity("tenant_id", tenant_id)
            self._mark_result(result, StorageResultStatus.COMPLETED.value, "erase", count)
            return
        if name == "web3_campaign_policy":
            from journeys.measurement.web3_policy import Web3PolicyRepository
            count = int(await Web3PolicyRepository().forget(tenant_id))
            self._mark_result(result, StorageResultStatus.COMPLETED.value, "erase", count)
            return
        if name == "webhook_delivery_claims":
            from journeys.notification_intelligence.customer_webhook_delivery import (
                CustomerWebhookDeliveryRepository,
            )
            count = await CustomerWebhookDeliveryRepository().claims.delete_by_tenant(tenant_id)
            self._mark_result(result, StorageResultStatus.COMPLETED.value, "erase", count)
            return
        if name == "webhook_delivery_attempts":
            from repositories.delivery_repos import DeliveryAttemptRepository
            count = await DeliveryAttemptRepository().delete_by_entity("tenant_id", tenant_id)
            self._mark_result(result, StorageResultStatus.COMPLETED.value, "erase", count)
            return
        if name == "agent_choice_records":
            from intelligence.agent_choice.case_files import CaseFileReleaseRepository, CaseFileRepository
            from intelligence.agent_choice.world_recipes import WorldRecipeRepository
            count = 0
            for repository in (CaseFileReleaseRepository(), CaseFileRepository(), WorldRecipeRepository()):
                count += await repository.delete_by_entity("tenant_id", tenant_id)
            self._mark_result(result, StorageResultStatus.COMPLETED.value, "erase", count)
            return
        if name in {"billing", "audit"}:
            stub_id = f"ret_{workflow['id']}_{name}"
            await self._retention_repo.insert(stub_id, {
                "workflow_id": workflow["id"],
                "domain": name,
                "tenant_ref": hashlib.sha256(tenant_id.encode()).hexdigest(),
                "retention_reason": "legal_obligation",
                "detached_at": _iso(self._now()),
                "source_records_erased": False,
            })
            self._mark_result(result, StorageResultStatus.RETAINED.value, "retain_detached_stub", 1)
            return
        if name == "graph":
            from dependencies.providers import get_registry
            count = await get_registry().graph.delete_tenant_data(tenant_id)
            self._mark_result(result, StorageResultStatus.COMPLETED.value, "erase", count)
            return
        if name == "object_store":
            count = await tenant_rows.erase_tenant_objects(tenant_id)
            self._mark_result(result, StorageResultStatus.COMPLETED.value, "erase", count)
            return
        if name == "caches":
            count = await tenant_rows.erase_tenant_caches(tenant_id)
            self._mark_result(result, StorageResultStatus.COMPLETED.value, "erase", count)
            return
        if name == "telemetry_warehouse":
            from dependencies.providers import get_registry
            if get_registry().clickhouse.mode == "clickhouse":
                result.update({
                    "status": StorageResultStatus.DEFERRED.value, "action": "not_attempted",
                    "reason": "ClickHouse rows are partitioned by tenant; an operator drops those partitions",
                })
                return
            self._mark_result(result, StorageResultStatus.COMPLETED.value, "erase", 0)
            return
        if name == "workspace_records":
            report = await tenant_rows.erase_tenant_rows(
                tenant_id, handled=frozenset({"tenants", "users"}),
            )
            result["kept"] = report["kept"]
            tenant_rows.raise_if_held(report)
            left = tenant_rows.undecided(report)
            self._mark_result(
                result, StorageResultStatus.DEFERRED.value if left else StorageResultStatus.COMPLETED.value,
                "erase", sum(report["erased"].values()),
            )
            if left:
                result["reason"] = f"rows left in {', '.join(left)}: no rule says whether to erase them"
                logger.error("tenant deletion left rows: tenant=%s tables=%s", tenant_id, left)
            return
        # Registry entries with no provider are initialized explicitly as
        # unavailable/deferred and are not dispatched here.
        descriptor = storage_domains_by_name()[name]
        result.update({"status": descriptor.mode, "action": "not_attempted", "reason": descriptor.reason})

    @staticmethod
    async def _set_renewal(tenant_id: str, *, renew: bool) -> None:
        """Stop or resume the paid subscription's renewal. Raises if Stripe does not confirm."""
        from shared.billing import stripe_client, stripe_repository

        account = await stripe_repository.get_billing_account(tenant_id) or {}
        if account.get("stripe_subscription_id") and account.get("subscription_status") not in _ENDED:
            await stripe_client.set_cancel_at_period_end(account["stripe_subscription_id"], not renew)

    async def delete_now(self, tenant_id: str, *, actor_id: str) -> dict:
        """Erase a tenant without the recovery window, for a platform operator.

        Same suspension, same domains, same receipt as a customer's own request;
        repeat the call to resume one that stopped part-way.
        """
        open_workflows = [
            w for w in await self._workflow_repo.find_by_tenant(tenant_id)
            if w.get("status") not in {DeletionStatus.COMPLETED.value, DeletionStatus.CANCELLED.value}
        ]
        now = self._now()
        if open_workflows:
            workflow = open_workflows[0]
            if workflow["status"] != DeletionStatus.PROCESSING.value and await AdminRepository().find_by_id(tenant_id):
                await self._suspend(workflow)
            await self._workflow_repo.update_request(workflow["id"], {"recovery_until": _iso(now)})
        else:
            workflow = await self._open(tenant_id, actor_id=actor_id, actor_type="platform_operator",
                                        evidence={"verified": True, "method": "platform_operator"},
                                        idempotency_key=f"operator:{uuid.uuid4().hex}", recovery_until=now, now=now)
        return await self.process_retry(workflow["id"], tenant_id=tenant_id, now=now)

    async def run_due(self, now: datetime | None = None) -> dict[str, int]:
        """Carry every open deletion forward: erase those whose window has ended.

        The workspace's own access ended with the request, so nobody else can.
        """
        current = now or self._now()
        counts = {"completed": 0, "failed": 0, "withdrawn": 0, "suspended": 0}
        for workflow in await self._workflow_repo.find_open():
            workflow_id, tenant_id = workflow["id"], workflow["tenant_id"]
            try:
                tenant = await AdminRepository().find_by_id(tenant_id)
                if tenant and tenant.get("account_deletion_id") != workflow_id:
                    if current - _parse_time(workflow["requested_at"]) < STALLED_AFTER:
                        continue  # the request may still be running
                    # It never suspended this workspace, or the workspace was reopened.
                    await self._workflow_repo.update_request(
                        workflow_id, {"status": DeletionStatus.CANCELLED.value, "cancelled_at": _iso(current)},
                    )
                    counts["withdrawn"] += 1
                elif current >= _parse_time(workflow["recovery_until"]):
                    done = await self.process_retry(workflow_id, tenant_id=tenant_id, now=current)
                    if done["status"] in counts:
                        counts[done["status"]] += 1
                elif workflow["status"] == DeletionStatus.FAILED.value:
                    await self._suspend(workflow)
                    counts["suspended"] += 1
            except Exception as exc:  # noqa: BLE001 - one tenant's failure never stops the rest
                counts["failed"] += 1
                logger.error("account deletion not advanced: workflow=%s error=%s", workflow_id, type(exc).__name__)
        return counts

    async def _get_required(self, workflow_id: str, *, tenant_id: str) -> dict:
        workflow = await self._workflow_repo.find_by_request_id(workflow_id)
        if not workflow or workflow.get("tenant_id") != tenant_id:
            raise NotFoundError("account-deletion workflow")
        return workflow

    @staticmethod
    def _public_workflow(workflow: dict) -> dict:
        result = dict(workflow)
        manifest = dict(result.get("erasure_manifest") or {})
        manifest.pop("cancellation", None)
        result["erasure_manifest"] = manifest
        evidence = dict(result.get("reauth_evidence") or {})
        evidence.pop("evidence_id", None)
        result["reauth_evidence"] = evidence
        return result


account_lifecycle_service = AccountLifecycleService()
