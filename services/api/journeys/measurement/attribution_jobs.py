"""Automatic attribution when a canonical conversion is written.

The Silver writer persists ``canonical_conversions`` through
``ConversionRepository.upsert`` and then queues ``attribution.conversion_run``
on the durable jobs plane, so tenants no longer need to call
``POST /v1/attribution/runs`` for new conversions.

The job is idempotent per (conversion deduplication key, source event): a
redelivered event replays, while a new source record merging into the same
canonical conversion (for example an order webhook after a checkout event)
re-runs attribution. The payload carries the deduplication key, not a
conversion id, because a Postgres merge keeps the canonical row's original id.
Enqueue is fail-soft: a jobs-plane outage never fails ingestion, and
``POST /v1/attribution/runs`` or a backfill still recovers a missed run.
The job is internal-only; tenants cannot enqueue it. Kill switch:
``ATTRIBUTION_AUTO_ON_CONVERSION_ENABLED``.
"""
from __future__ import annotations

from typing import Any

from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.journeys.measurement.attribution_jobs")

JOB_TYPE = "attribution.conversion_run"
TRIGGER_REASON = "conversion_received"


def _jobs_service() -> Any:
    from workers.jobs.service import get_jobs_service

    return get_jobs_service()


def _engine() -> Any:
    from journeys.measurement.engine.attribution_engine import AttributionEngine

    return AttributionEngine()


def enabled() -> bool:
    from config.settings import settings

    return bool(settings.measurement_attribution.auto_on_conversion_enabled)


async def queue_conversion_attribution(row: dict[str, Any]) -> bool:
    """Queue attribution for one persisted canonical conversion. Never raises."""
    tenant_id = str(row.get("tenant_id") or "")
    key = str(row.get("deduplication_key") or "")
    source_event_id = str(row.get("source_event_id") or "")
    if not tenant_id or not key or not enabled():
        return False
    try:
        await _jobs_service().enqueue(
            tenant_id,
            JOB_TYPE,
            {"deduplication_key": key, "source_event_id": source_event_id},
            idempotency_key=f"attribution_conversion:{key}:{source_event_id}",
            requested_by="silver_conversion_writer",
            max_attempts=5,
        )
    except Exception as exc:  # noqa: BLE001 — the conversion is already durable
        metrics.increment("attribution_conversion_queue_failed_total")
        logger.warning(
            "conversion attribution enqueue failed tenant=%s: %s",
            tenant_id, type(exc).__name__,
        )
        return False
    metrics.increment("attribution_conversion_queued_total")
    return True


async def run_conversion_attribution(tenant_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Run attribution for the tenant's canonical conversion behind ``payload``."""
    from journeys.measurement.repositories.conversion_repo import ConversionRepository

    key = str(payload.get("deduplication_key") or "")
    source_event_id = str(payload.get("source_event_id") or "")
    conversion = await ConversionRepository().get_by_dedup_key(tenant_id, key)
    if conversion is None:
        # Not (yet) visible for this tenant: fail so the worker retries.
        raise LookupError("canonical conversion not found for tenant")
    try:
        run = await _engine().run_for_conversion(
            tenant_id,
            str(conversion["conversion_id"]),
            trigger_reason=TRIGGER_REASON,
            idempotency_key=f"{TRIGGER_REASON}:{key}:{source_event_id}",
        )
    except ValueError as exc:
        # Ineligible or otherwise not attributable: a retry cannot change that.
        return {"skipped": True, "reason": str(exc)}
    # Episodes that own this conversion's outcome record the run's credits
    # (exact, re-validated by the authority writer; best-effort).
    from journeys.measurement.episodes.conversion_linker import link_conversion_attribution

    await link_conversion_attribution(
        tenant_id, str(conversion["conversion_id"]), run=run if isinstance(run, dict) else None,
    )
    return run


def register_conversion_attribution_handler() -> None:
    """Register the internal-only handler exactly once per process."""
    from workers.jobs.handlers import HANDLER_REGISTRY, JobContext, JobOutcome, register_handler

    if JOB_TYPE in HANDLER_REGISTRY:
        return

    @register_handler(JOB_TYPE, tenant_invocable=False)
    async def _handle(payload: dict, ctx: JobContext) -> JobOutcome:
        try:
            result = await run_conversion_attribution(ctx.tenant_id, payload)
        except Exception as exc:  # noqa: BLE001 — the worker retries failed jobs
            logger.warning("conversion attribution failed: %s", type(exc).__name__)
            return JobOutcome(status="failed", result={}, error=type(exc).__name__)
        return JobOutcome(status="succeeded", result=result)
