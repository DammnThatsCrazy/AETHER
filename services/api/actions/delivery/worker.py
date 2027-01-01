"""DeliveryWorker — polls DeliveryJobs and dispatches via ProviderAdapters.

Uses lease semantics (SELECT FOR UPDATE SKIP LOCKED in PostgreSQL mode) so
multiple workers can run safely. Implements exponential backoff with jitter,
dead-letter after max_attempts, and durable ProviderReceipt recording.

Never marks a Suggestion or Notification as DELIVERED until a ProviderReceipt
with a real external_id is persisted.
"""

from __future__ import annotations

import asyncio
import random
import uuid
from datetime import datetime, timezone, timedelta
from typing import Any, Optional

from shared.common.all_rows import ALL_ROWS
from shared.logger.logger import get_logger

logger = get_logger("aether.delivery.worker")

# Backoff parameters
_BACKOFF_BASE_SECONDS = 30
_BACKOFF_MULTIPLIER = 2
_BACKOFF_MAX_SECONDS = 1800   # 30 minutes
_BACKOFF_JITTER = 0.20        # ±20%

_DEFAULT_BATCH_SIZE = 10
_DEFAULT_LEASE_SECONDS = 120
_DEFAULT_POLL_INTERVAL_SECONDS = 5


def _compute_next_attempt_at(attempt_number: int) -> str:
    """Exponential backoff with ±20% jitter, capped at _BACKOFF_MAX_SECONDS."""
    delay = _BACKOFF_BASE_SECONDS * (_BACKOFF_MULTIPLIER ** (attempt_number - 1))
    delay = min(delay, _BACKOFF_MAX_SECONDS)
    jitter = delay * _BACKOFF_JITTER * (2 * random.random() - 1)
    delay = max(1, delay + jitter)
    at = datetime.now(timezone.utc) + timedelta(seconds=delay)
    return at.isoformat()


# Job sources that carry a notification to a person: the consumer's first
# send and an operator replay (journeys/notification_intelligence/routes.py).
_QUIET_HOURS_SOURCES = frozenset({"notification", "notification-replay"})


class DeliveryWorker:
    """Polls DeliveryJob queue and dispatches via ProviderAdapterRegistry."""

    def __init__(
        self,
        job_repo: Any = None,
        intent_repo: Any = None,
        attempt_repo: Any = None,
        receipt_repo: Any = None,
        resource_link_repo: Any = None,
        adapter_registry: Any = None,
        *,
        notification_config_repo: Any = None,
        worker_id: Optional[str] = None,
        batch_size: int = _DEFAULT_BATCH_SIZE,
        lease_seconds: int = _DEFAULT_LEASE_SECONDS,
        poll_interval_seconds: float = _DEFAULT_POLL_INTERVAL_SECONDS,
    ) -> None:
        self._job_repo = job_repo
        self._intent_repo = intent_repo
        self._attempt_repo = attempt_repo
        self._receipt_repo = receipt_repo
        self._resource_link_repo = resource_link_repo
        self._registry = adapter_registry
        self._notification_config_repo = notification_config_repo
        self._worker_id = worker_id or f"worker-{uuid.uuid4().hex[:8]}"
        self._batch_size = batch_size
        self._lease_seconds = lease_seconds
        self._poll_interval = poll_interval_seconds
        self._running = False
        self._task: Optional[asyncio.Task] = None  # type: ignore[type-arg]

    # ── lifecycle ─────────────────────────────────────────────────────────────

    async def start(self) -> None:
        """Start the background poll loop."""
        from repositories.delivery_repos import (
            DeliveryJobRepository, DeliveryIntentRepository,
            DeliveryAttemptRepository, ProviderReceiptRepository,
            ExternalResourceLinkRepository,
        )
        from actions.delivery.adapters.base import ProviderAdapterRegistry

        if self._job_repo is None:
            self._job_repo = DeliveryJobRepository()
        if self._intent_repo is None:
            self._intent_repo = DeliveryIntentRepository()
        if self._attempt_repo is None:
            self._attempt_repo = DeliveryAttemptRepository()
        if self._receipt_repo is None:
            self._receipt_repo = ProviderReceiptRepository()
        if self._resource_link_repo is None:
            self._resource_link_repo = ExternalResourceLinkRepository()
        if self._registry is None:
            self._registry = ProviderAdapterRegistry.default()

        self._running = True
        self._task = asyncio.create_task(self._poll_loop(), name="delivery-worker")
        logger.info(f"DeliveryWorker {self._worker_id!r} started")

    async def stop(self) -> None:
        """Gracefully stop the worker."""
        self._running = False
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        logger.info(f"DeliveryWorker {self._worker_id!r} stopped")

    # ── poll loop ─────────────────────────────────────────────────────────────

    async def _poll_loop(self) -> None:
        while self._running:
            try:
                jobs = await self._job_repo.lease_next_batch(
                    worker_id=self._worker_id,
                    batch_size=self._batch_size,
                    lease_seconds=self._lease_seconds,
                )
                if jobs:
                    await asyncio.gather(
                        *[self._process_job(job) for job in jobs],
                        return_exceptions=True,
                    )
                else:
                    await asyncio.sleep(self._poll_interval)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.error(f"DeliveryWorker poll error: {exc}", exc_info=True)
                await asyncio.sleep(self._poll_interval)

    # ── job processing ────────────────────────────────────────────────────────

    async def _process_job(self, job: dict[str, Any]) -> None:
        job_id = job.get("id", "unknown")
        provider = job.get("provider_adapter", "")
        tenant_id = job.get("tenant_id", "")
        attempt_number = job.get("attempt_count", 0) + 1

        logger.info(
            f"Processing delivery job={job_id!r} provider={provider!r} "
            f"attempt={attempt_number} tenant={tenant_id!r}"
        )

        if await self._held_for_quiet_hours(job):
            return
        # Why this job is going out now (kept on the delivered job).
        delivery_decision = job.pop("_delivery_decision", None)

        start_ms = _now_ms()
        receipt_raw = None
        try:
            adapter = self._registry.get_or_raise(provider)
            credential = await self._resolve_credential(job)

            receipt_raw = await adapter.dispatch(
                payload=job.get("payload") or {},
                provider_config=job.get("provider_config") or {},
                credential=credential,
                idempotency_key=job.get("idempotency_key"),
            )
        except Exception as exc:
            duration_ms = _now_ms() - start_ms
            await self._on_failure(job, exc, attempt_number, duration_ms)
            return

        # Provider call succeeded — now persist (separate try so DB errors
        # don't re-trigger _on_failure and cause duplicate deliveries on retry)
        duration_ms = _now_ms() - start_ms
        if delivery_decision:
            job["_delivery_decision"] = delivery_decision
        try:
            await self._on_success(job, receipt_raw, attempt_number, duration_ms, adapter)
        except Exception as exc:
            logger.error(
                f"Persistence error after successful provider call job={job_id!r}: {exc}",
                exc_info=True,
            )

    async def _held_for_quiet_hours(self, job: dict[str, Any]) -> bool:
        """Hold a notification job inside quiet hours or until its digest time.

        Read at dispatch time, so the tenant's current settings decide. A held
        job goes back to the queue due when the hold ends; it keeps its
        attempt count (holding is not a failed attempt). Only notification
        jobs, first sends and replays alike, are gated; any other delivery
        (suggestions, rewards) is not. Every gated job records the decision
        on the job (``delivery_decision``): held and why, or sent and why.
        """
        payload = job.get("payload") or {}
        if payload.get("source") not in _QUIET_HOURS_SOURCES:
            return False
        from actions.delivery.models import DeliveryJobState
        from journeys.notification_intelligence.quiet_hours import evaluate_digest, evaluate_quiet_hours

        tenant_id = job.get("tenant_id", "")
        now = datetime.now(timezone.utc)
        try:
            if self._notification_config_repo is None:
                from repositories.repos import TenantNotificationConfigRepository
                self._notification_config_repo = TenantNotificationConfigRepository()
            config = await self._notification_config_repo.find_by_id(tenant_id) or {}
        except Exception as exc:
            # Unknown settings never hold a notification indefinitely.
            logger.warning(f"quiet_hours_config_unavailable job={job.get('id')!r} tenant={tenant_id!r}: {exc}")
            job["_delivery_decision"] = {"outcome": "sent", "reason": "settings_unavailable", "decided_at": now.isoformat()}
            return False
        if config.get("tenant_id") not in (None, "", tenant_id):
            job["_delivery_decision"] = {"outcome": "sent", "reason": "settings_not_this_tenant", "decided_at": now.isoformat()}
            return False

        severity = str(payload.get("priority") or "")
        channel = str(job.get("provider_adapter") or job.get("channel") or "")
        quiet = evaluate_quiet_hours(config, severity=severity, channel=channel, now=now)
        digest = evaluate_digest(
            config, severity=severity, channel=channel, queued_at=job.get("created_at"), now=now,
        )
        for decision in (quiet, digest):
            if decision.reason == "invalid_config":
                logger.warning(
                    f"delivery_window_unreadable job={job.get('id')!r} tenant={tenant_id!r} zone={decision.zone!r}: delivering"
                )
        held = [d for d in (quiet, digest) if d.held]
        if not held:
            job["_delivery_decision"] = {
                "outcome": "sent",
                "reason": digest.reason if digest.reason == "digest_due" else quiet.reason,
                "quiet_hours": quiet.reason,
                "digest": digest.reason,
                "decided_at": now.isoformat(),
            }
            return False

        # Both may hold: wait for the later one (it is checked again then).
        decision = max(held, key=lambda d: d.hold_until)  # type: ignore[arg-type,return-value]
        hold_until = decision.hold_until.astimezone(timezone.utc).isoformat()  # type: ignore[union-attr]
        await self._job_repo.release_job(job["id"], self._worker_id, {
            "state": DeliveryJobState.QUEUED.value,
            "next_attempt_at": hold_until,
            "leased_by": None,
            "lease_expires_at": None,
            "updated_at": _now_iso(),
            "delivery_decision": {
                "outcome": "held",
                "reason": decision.reason,
                "until": hold_until,
                "zone": decision.zone,
                "quiet_hours": quiet.reason,
                "digest": digest.reason,
                "decided_at": now.isoformat(),
            },
        })
        logger.info(
            f"Delivery HELD job={job.get('id')!r} tenant={tenant_id!r} {decision.reason} until {hold_until} ({decision.zone})"
        )
        return True

    async def _on_success(
        self, job: dict[str, Any], receipt_raw: Any,
        attempt_number: int, duration_ms: int, adapter: Any = None,
    ) -> None:
        from actions.delivery.models import (
            DeliveryAttemptOutcome, DeliveryJobState,
            DeliveryAttempt, ProviderReceipt, ExternalResourceLink,
            DeliveryIntentStatus,
        )

        job_id = job["id"]
        intent_id = job.get("intent_id", "")
        tenant_id = job.get("tenant_id", "")
        channel = job.get("channel", "notification")
        provider = job.get("provider_adapter", "")

        # Persist DeliveryAttempt
        attempt = DeliveryAttempt(
            job_id=job_id,
            intent_id=intent_id,
            tenant_id=tenant_id,
            attempt_number=attempt_number,
            outcome=DeliveryAttemptOutcome.SUCCESS,
            provider_adapter=provider,
            external_id=receipt_raw.external_id,
            http_status=receipt_raw.http_status,
            duration_ms=duration_ms,
            raw_response=receipt_raw.raw_response,
        )
        await self._attempt_repo.insert(attempt.id, attempt.model_dump())

        # Persist ProviderReceipt — validates non-empty, non-sim external_id
        try:
            from actions.delivery.models import DeliveryChannel
            ch_enum = DeliveryChannel(channel) if channel in [c.value for c in DeliveryChannel] else DeliveryChannel.NOTIFICATION
            receipt = ProviderReceipt(
                job_id=job_id,
                intent_id=intent_id,
                tenant_id=tenant_id,
                provider_adapter=provider,
                external_id=receipt_raw.external_id,
                channel=ch_enum,
                raw_response=receipt_raw.raw_response,
            )
            await self._receipt_repo.insert(receipt.id, receipt.model_dump())

            # Durable receipt evidence: every persisted delivery receipt leaves
            # an immutable audit trace (RewardReceiptEvidenceService.record).
            # Best-effort at the edge — a recording failure must not abort a
            # delivery that already has a durable ProviderReceipt.
            try:
                from value.rewards.receipt_evidence import get_receipt_evidence_service
                await get_receipt_evidence_service().record(
                    "delivery",
                    tenant_id=tenant_id,
                    receipt_id=receipt.id,
                    rail=provider,
                    external_id=receipt.external_id,
                    status="delivered",
                )
            except Exception as ev_exc:  # noqa: BLE001 — evidence is best-effort
                logger.warning(
                    f"delivery receipt evidence record failed job={job_id!r} "
                    f"rid={receipt.id}: {ev_exc}"
                )
        except Exception as exc:
            logger.error(f"ProviderReceipt validation failed for job={job_id!r}: {exc}")
            # This should never happen if adapters follow contract; treat as failure
            await self._mark_job_failed(job, f"ProviderReceipt invalid: {exc}", attempt_number)
            return

        # Update job → DELIVERED (lease-guarded: a stale worker whose lease
        # expired and whose batch was re-claimed must not overwrite the new
        # owner's active job — see DeliveryJobRepository.release_job)
        delivered = {
            "state": DeliveryJobState.DELIVERED.value,
            "attempt_count": attempt_number,
            "leased_by": None,
            "lease_expires_at": None,
            "updated_at": _now_iso(),
        }
        if job.get("_delivery_decision"):
            delivered["delivery_decision"] = job["_delivery_decision"]
        await self._job_repo.release_job(job_id, self._worker_id, delivered)

        # Load intent to get source object type/id for downstream steps
        intent_data = await self._intent_repo.find_by_id(intent_id) if intent_id else None
        source_type = (intent_data or {}).get("source_type", "")
        source_id = (intent_data or {}).get("source_id", "")

        # Persist ExternalResourceLink — always, with source object fields for outcome routing
        raw = receipt_raw.raw_response or {}
        external_url = raw.get("url") or raw.get("permalink") or raw.get("html_url")
        link = ExternalResourceLink(
            tenant_id=tenant_id,
            intent_id=intent_id,
            receipt_id=receipt.id,
            provider=provider,
            external_id=receipt_raw.external_id,
            external_url=external_url,
            aether_object_type=source_type,
            aether_object_id=source_id,
        )
        await self._resource_link_repo.insert(link.id, link.model_dump())

        # Independent verification is emitted only by an adapter read-back over
        # the same vault-resolved credential. Receipts and callbacks never feed it.
        await self._verify_action_resource(job, intent_data or {}, receipt, adapter, credential=None)

        # Transition source suggestion to DELIVERED only after confirmed provider receipt
        if source_type == "suggestion" and source_id:
            await self._advance_suggestion_delivered(source_id, receipt.id, tenant_id)

        # Check if all jobs for this intent are done
        await self._maybe_complete_intent(intent_id, tenant_id, DeliveryIntentStatus.DELIVERED)

        logger.info(
            f"Delivery SUCCESS job={job_id!r} external_id={receipt_raw.external_id!r} "
            f"attempt={attempt_number} duration={duration_ms}ms"
        )

    async def _on_failure(
        self, job: dict[str, Any], exc: Exception,
        attempt_number: int, duration_ms: int,
    ) -> None:
        from actions.delivery.adapters.base import RetryableProviderError
        from actions.delivery.models import (
            DeliveryAttemptOutcome, DeliveryJobState,
            DeliveryAttempt, DeliveryIntentStatus,
        )

        job_id = job["id"]
        intent_id = job.get("intent_id", "")
        tenant_id = job.get("tenant_id", "")
        provider = job.get("provider_adapter", "")
        max_attempts = job.get("max_attempts", 5)

        is_retryable = isinstance(exc, RetryableProviderError)
        outcome = (
            DeliveryAttemptOutcome.RETRYABLE if is_retryable
            else DeliveryAttemptOutcome.FAILURE
        )

        attempt = DeliveryAttempt(
            job_id=job_id,
            intent_id=intent_id,
            tenant_id=tenant_id,
            attempt_number=attempt_number,
            outcome=outcome,
            provider_adapter=provider,
            error_message=str(exc)[:1000],
            duration_ms=duration_ms,
        )
        await self._attempt_repo.insert(attempt.id, attempt.model_dump())

        if attempt_number >= max_attempts or not is_retryable:
            # Dead-letter the job (lease-guarded — see release_job)
            await self._job_repo.release_job(job_id, self._worker_id, {
                "state": DeliveryJobState.DEAD_LETTER.value,
                "attempt_count": attempt_number,
                "last_error": str(exc)[:500],
                "leased_by": None,
                "lease_expires_at": None,
                "updated_at": _now_iso(),
            })
            logger.error(
                f"Delivery DEAD-LETTER job={job_id!r} provider={provider!r} "
                f"attempt={attempt_number}/{max_attempts}: {exc}"
            )
            await self._maybe_complete_intent(
                intent_id, tenant_id, DeliveryIntentStatus.FAILED
            )
        else:
            # Schedule retry, respecting provider Retry-After when present
            retry_after = getattr(exc, "retry_after_seconds", None)
            if retry_after:
                from datetime import timedelta
                retry_at = (datetime.now(timezone.utc) + timedelta(seconds=int(retry_after))).isoformat()
            else:
                retry_at = _compute_next_attempt_at(attempt_number)
            await self._job_repo.release_job(job_id, self._worker_id, {
                "state": DeliveryJobState.FAILED.value,
                "attempt_count": attempt_number,
                "last_error": str(exc)[:500],
                "next_attempt_at": retry_at,
                "leased_by": None,
                "lease_expires_at": None,
                "updated_at": _now_iso(),
            })
            logger.warning(
                f"Delivery RETRY job={job_id!r} provider={provider!r} "
                f"attempt={attempt_number}/{max_attempts} next_at={retry_at}: {exc}"
            )

    async def _mark_job_failed(
        self, job: dict[str, Any], error: str, attempt_number: int
    ) -> None:
        from actions.delivery.models import DeliveryJobState
        await self._job_repo.release_job(job["id"], self._worker_id, {
            "state": DeliveryJobState.DEAD_LETTER.value,
            "attempt_count": attempt_number,
            "last_error": error[:500],
            "leased_by": None,
            "lease_expires_at": None,
            "updated_at": _now_iso(),
        })

    async def _maybe_complete_intent(
        self, intent_id: str, tenant_id: str, status: Any
    ) -> None:
        """Mark intent DELIVERED/FAILED if all its jobs have reached a terminal state."""
        if not intent_id:
            return
        try:
            from actions.delivery.models import DeliveryJobState, DeliveryIntentStatus
            jobs = await self._job_repo.find_many(
                filters={"intent_id": intent_id, "tenant_id": tenant_id},
                limit=ALL_ROWS,
            )
            terminal = {DeliveryJobState.DELIVERED.value, DeliveryJobState.DEAD_LETTER.value, DeliveryJobState.CANCELLED.value}
            if all(j.get("state") in terminal for j in jobs):
                all_delivered = all(j.get("state") == DeliveryJobState.DELIVERED.value for j in jobs)
                final_status = (
                    DeliveryIntentStatus.DELIVERED.value if all_delivered
                    else DeliveryIntentStatus.FAILED.value
                )
                await self._intent_repo.update(intent_id, {
                    "status": final_status,
                    "updated_at": _now_iso(),
                })
        except Exception as exc:
            logger.warning(f"Intent completion check failed for {intent_id!r}: {exc}")

    async def _resolve_credential(self, job: dict[str, Any]) -> Optional[str]:
        return await resolve_job_credential(job)

    async def _verify_action_resource(self, job: dict[str, Any], intent: dict[str, Any],
                                      receipt: Any, adapter: Any,
                                      credential: Optional[str]) -> None:
        if (intent.get("source_type") != "action" or job.get("provider_adapter") != "jira"
                or getattr(adapter, "adapter_name", None) != "jira"
                or not callable(getattr(adapter, "verify_readback", None))):
            return
        try:
            # Resolve again at verification time; no credential is persisted.
            credential = credential or await self._resolve_credential(job)
            if not credential:
                return
            from intelligence.intelligence.repositories import ActionDispatchRepository
            from actions.agent.dispatch_authority import read_dispatch_authorization
            from actions.delivery.models import ProviderExecutionVerification
            from repositories.delivery_repos import ProviderExecutionVerificationRepository
            dispatch_id = intent.get("source_id")
            dispatch = await ActionDispatchRepository().find_by_id(dispatch_id)
            if (not isinstance(dispatch, dict) or dispatch.get("tenant_id") != job.get("tenant_id")
                    or dispatch.get("id") != dispatch_id or dispatch.get("dispatch_id") != dispatch_id
                    or intent.get("tenant_id") != job.get("tenant_id")
                    or intent.get("id") != f"action-{dispatch_id}"
                    or job.get("intent_id") != intent.get("id")
                    or receipt.tenant_id != job.get("tenant_id")
                    or receipt.job_id != job.get("id") or receipt.intent_id != intent.get("id")
                    or receipt.provider_adapter != "jira" or dispatch.get("target_type") != "jira"
                    or job.get("payload") != dispatch.get("payload")
                    or job.get("idempotency_key") != dispatch_id):
                return
            authorization = await read_dispatch_authorization(
                tenant_id=job["tenant_id"], action_id=dispatch.get("action_id", ""), dispatch=dispatch)
            association = dispatch.get("journey_action_association") or dispatch.get("risk_action_association")
            if not authorization or not isinstance(association, dict):
                return
            subject_kind = (
                "journey" if dispatch.get("journey_action_association") else association.get("subject_kind")
            )
            if any(not isinstance(value, str) or not value or value != value.strip()
                   for value in (subject_kind, association.get("subject_id"), association.get("record_id"))):
                return
            verified = await adapter.verify_readback(
                receipt.external_id, job.get("payload") or {},
                job.get("provider_config") or {}, credential)
            if not verified:
                return
            import hashlib
            import json
            config = job.get("provider_config") or {}
            provider_site = str(config.get("base_url") or config.get("site_url") or "").rstrip("/")
            record = ProviderExecutionVerification(
                tenant_id=job["tenant_id"], dispatch_id=dispatch_id,
                intent_id=job["intent_id"], job_id=job["id"], receipt_id=receipt.id,
                provider=job.get("provider_adapter", ""), external_id=receipt.external_id,
                verification_kind="credential_bound_provider_resource_readback",
                verified=True, policy_decision_id=authorization["decision_id"],
                policy_evaluated_at=authorization["evaluated_at"],
                subject_kind=subject_kind,
                subject_id=association.get("subject_id", ""),
                association_record_id=association.get("record_id", ""),
                provider_resource_identity=f"{job.get('provider_adapter')}:{receipt.external_id}",
                provider_site=provider_site,
                requested_payload_sha256=hashlib.sha256(json.dumps(
                    job["payload"], sort_keys=True, separators=(",", ":"), allow_nan=False,
                ).encode()).hexdigest())
            await ProviderExecutionVerificationRepository().insert(record.id, record.model_dump())
        except Exception as exc:
            logger.warning("independent provider read-back unavailable job=%s: %s", job.get("id"), exc)

    async def _advance_suggestion_delivered(
        self, suggestion_id: str, receipt_id: str, tenant_id: str,
    ) -> None:
        """Transition the job tenant's suggestion to DELIVERED after a confirmed receipt."""
        try:
            from intelligence.suggestions.repository import SuggestionRepository
            repo = SuggestionRepository()
            await repo.patch(suggestion_id, tenant_id, {
                "status": "delivered",
                "delivery_receipt_id": receipt_id,
                "delivered_at": _now_iso(),
            })
            logger.info("suggestion_delivered id=%s receipt=%s", suggestion_id, receipt_id)
        except Exception as exc:
            logger.warning("advance_suggestion_delivered_failed id=%s: %s", suggestion_id, exc)

    # ── one-shot dispatch (used by routes/tests) ──────────────────────────────

    async def dispatch_now(self, job: dict[str, Any]) -> dict[str, Any]:
        """Synchronously dispatch a single job and return the result dict."""
        await self._process_job(job)
        updated = await self._job_repo.find_by_id(job["id"])
        return updated or job


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _now_ms() -> int:
    import time
    return int(time.time() * 1000)


async def resolve_job_credential(job: dict[str, Any]) -> Optional[str]:
    """Look up the job tenant's credential via secret_ref in provider_config.

    Raises RetryableProviderError on transient vault failures so the job
    is retried rather than dead-lettered.
    """
    from actions.delivery.adapters.base import RetryableProviderError
    provider_config = job.get("provider_config") or {}
    secret_ref = provider_config.get("secret_ref")
    tenant_id = job.get("tenant_id") or ""
    if not secret_ref or not tenant_id:
        return None
    try:
        from shared.credentials.service import credential_service
        secret = await credential_service.reveal(tenant_id, secret_ref)
        if secret:
            return secret
        from repositories.repos import ProvidersRepository
        record = await ProvidersRepository().find_for_tenant(tenant_id, secret_ref)
        if record:
            return record.get("api_key") or record.get("token")
        return None
    except Exception as exc:
        logger.warning(f"Credential resolution failed for secret_ref={secret_ref!r}: {exc}")
        raise RetryableProviderError(
            f"Transient vault failure resolving credential: {exc}"
        ) from exc


# Module-level singleton — started from main.py lifespan
delivery_worker = DeliveryWorker()
