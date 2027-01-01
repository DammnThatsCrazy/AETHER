"""Run the syncs of connected ad accounts: on a schedule, and when one is requested.

Each pass claims the sources that are due, runs every connector's own incremental
sync and records the outcome. Several workers can run this at once: a claim is a
lease on the row, and an outcome is recorded only while that lease holds. Spend
writes are idempotent, so a repeated window never counts twice.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Optional
from urllib.parse import quote, quote_plus

from journeys.measurement.connectors.ad_accounts import (
    AD_ACCOUNT_FAMILIES,
    account_field_for,
    load_connector_class,
)
from journeys.measurement.connectors.base import SyncResult
from journeys.measurement.repositories.measurement_connector_repo import MeasurementConnectorRepository
from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.journeys.measurement.source_sync")

#: How soon a requested sync is picked up.
INTERVAL_SECONDS = 60.0
#: Sources synced at the same time by one worker.
CONCURRENCY = 4
SYNC_TIMEOUT_SECONDS = 600.0
#: Longer than a sync can take, so a live worker never loses its claim to another.
LEASE = timedelta(minutes=15)
RETRY_AFTER_FAILURE = timedelta(hours=1)
DEFAULT_CADENCE = timedelta(hours=12)
CADENCE: Mapping[str, timedelta] = {
    "google_ads": timedelta(hours=6),
    "meta_ads": timedelta(hours=6),
    "tiktok_ads": timedelta(hours=6),
}

_MAX_MESSAGE_LENGTH = 300


def _health_message(family: str, config: Mapping[str, Any], errors: list[str]) -> Optional[str]:
    """What went wrong, for the source's health view, without stored credentials.

    Provider and HTTP client errors can quote the request, and Meta takes its
    token as a URL parameter.
    """
    if not errors:
        return None
    message = "; ".join(errors[:3])
    account_field = account_field_for(family)
    secrets = {str(v) for k, v in config.items() if k != account_field and isinstance(v, str) and len(v) >= 6}
    variants = {form for s in secrets for form in (s, quote(s, safe=""), quote_plus(s))}
    for value in sorted(variants, key=len, reverse=True):
        message = message.replace(value, "[redacted]")
    return message[:_MAX_MESSAGE_LENGTH]


async def _run_connector(row: Mapping[str, Any], timeout: float) -> SyncResult:
    family, cursor = row["connector_type"], dict(row.get("cursor_state") or {})
    try:
        connector = load_connector_class(family)(
            connector_id=row["connector_id"],
            tenant_id=row["tenant_id"],
            config=dict(row.get("config") or {}),
            cursor_state=cursor,
        )
        return await asyncio.wait_for(connector.sync_incremental(cursor), timeout)
    except Exception as exc:  # noqa: BLE001 - a source that breaks is recorded as failed, like any other
        timed_out = isinstance(exc, asyncio.TimeoutError)
        return SyncResult(
            connector_id=row["connector_id"],
            connector_type=family,
            spend_records_written=0,
            conversion_records_written=0,
            touchpoint_records_written=0,
            errors=[f"Sync timed out after {timeout:g} seconds" if timed_out else f"{type(exc).__name__}: {exc}"],
            cursor_state=cursor,
        )


async def _sync_source(
    repo: MeasurementConnectorRepository, row: Mapping[str, Any], lease_until: datetime, timeout: float
) -> str:
    family = row["connector_type"]
    result = await _run_connector(row, timeout)
    if result.success:
        health, wait = "healthy", CADENCE.get(family, DEFAULT_CADENCE)
    else:
        health, wait = ("degraded" if result.spend_records_written else "error"), RETRY_AFTER_FAILURE
    recorded = await repo.finish_claimed_sync(
        row["tenant_id"], row["connector_id"],
        lease_until=lease_until,
        success=result.success,
        cursor_state=result.cursor_state,
        health_status=health,
        health_message=_health_message(family, row.get("config") or {}, result.errors),
        next_sync_at=datetime.now(timezone.utc) + wait,
    )
    outcome = health if recorded else "superseded"
    logger.info(
        "campaign source sync: connector=%s platform=%s outcome=%s spend_records=%d",
        row["connector_id"], family, outcome, result.spend_records_written,
    )
    return outcome


async def sync_due_sources(*, timeout: float = SYNC_TIMEOUT_SECONDS) -> dict[str, int]:
    """Sync every source that is due, a few at a time. Returns a count per outcome."""
    repo = MeasurementConnectorRepository()
    outcomes: dict[str, int] = {}
    while True:
        now = datetime.now(timezone.utc)
        lease_until = now + LEASE
        rows = await repo.claim_due(AD_ACCOUNT_FAMILIES, now=now, lease_until=lease_until, limit=CONCURRENCY)
        if not rows:
            return outcomes
        for outcome in await asyncio.gather(
            *(_sync_source(repo, row, lease_until, timeout) for row in rows), return_exceptions=True
        ):
            if isinstance(outcome, BaseException):
                # The outcome could not be stored; the claim runs out and the source is retried.
                logger.warning("campaign source sync not recorded: %s", type(outcome).__name__)
                metrics.increment("campaign_source_sync_unrecorded_total")
                outcome = "unrecorded"
            outcomes[outcome] = outcomes.get(outcome, 0) + 1


async def run_source_sync_loop(interval_seconds: float = INTERVAL_SECONDS) -> None:
    while True:
        try:
            await sync_due_sources()
        except Exception as exc:  # noqa: BLE001 - a loop must never die on one pass
            logger.warning("campaign source sync pass failed: %s", type(exc).__name__)
            metrics.increment("campaign_source_sync_pass_errors_total")
        await asyncio.sleep(interval_seconds)
