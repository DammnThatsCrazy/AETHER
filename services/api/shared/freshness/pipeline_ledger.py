"""In-flight ledger for the Bronze → Silver pipeline.

``event_outbox`` already records every event the ingest transaction accepted.
The relay carries the row id on the bus event (``Event.outbox_id``) and the
Silver fact projector stamps ``silver_projected_at`` once Silver has handled
the event (projected it, or found nothing for Silver to project). A tenant's
Silver copy is therefore current through the oldest of its rows that is not
yet stamped, or through now when there is none.

This lets freshness tell an idle tenant (nothing in flight: current) from a
backed-up pipeline (events waiting: stale). A projection that raised leaves
its row unstamped, so only that tenant's freshness is held back until a replay
handles it. Dead-lettered rows were never delivered and are excluded; outbox
dead letters are alerted on separately.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from shared.logger.logger import get_logger, metrics
from shared.temporal.instant import assume_utc

logger = get_logger("aether.freshness.pipeline_ledger")

_OUTBOX_TABLE = "event_outbox"
_DEAD_LETTER = "dead_letter"

_PG_MARK_SQL = (
    f"UPDATE {_OUTBOX_TABLE} SET silver_projected_at = now() "
    "WHERE id = $1 AND silver_projected_at IS NULL"
)
_PG_OLDEST_SQL = (
    f"SELECT min(created_at) FROM {_OUTBOX_TABLE} "
    "WHERE tenant_id = $1 AND silver_projected_at IS NULL "
    f"AND status <> '{_DEAD_LETTER}'"
)


def _parse(value: object) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else assume_utc(value)
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else assume_utc(parsed)


async def mark_silver_projected(outbox_id: str) -> None:
    """Stamp one outbox row as handled by Silver. Never raises."""
    if not outbox_id:
        return
    try:
        from repositories.repos import get_pool

        pool = await get_pool()
        if pool is None:
            from ingestion.ingestion.bronze_bulk import _memory_stores

            _, outbox = _memory_stores()
            row = outbox.get(outbox_id)
            if row is not None and not row.get("silver_projected_at"):
                row["silver_projected_at"] = datetime.now(timezone.utc).isoformat()
            return
        async with pool.acquire() as conn:
            await conn.execute(_PG_MARK_SQL, outbox_id)
    except Exception:  # noqa: BLE001 - freshness bookkeeping never fails projection
        metrics.increment("silver_pipeline_ledger_mark_failed")
        logger.warning("silver pipeline ledger mark failed", extra={"outbox_id": outbox_id})


async def silver_current_through(tenant_id: str) -> Optional[datetime]:
    """Instant through which the tenant's Silver copy is complete.

    The oldest unstamped, deliverable outbox row's ``created_at``; now when the
    tenant has none. ``None`` when the ledger cannot be read (unknown).
    """
    if not tenant_id:
        return None
    try:
        from repositories.repos import get_pool

        pool = await get_pool()
        if pool is None:
            from ingestion.ingestion.bronze_bulk import _memory_stores

            _, outbox = _memory_stores()
            pending = [
                parsed
                for row in outbox.values()
                if row.get("tenant_id") == tenant_id
                and not row.get("silver_projected_at")
                and row.get("status") != _DEAD_LETTER
                and (parsed := _parse(row.get("created_at"))) is not None
            ]
            oldest = min(pending) if pending else None
        else:
            async with pool.acquire() as conn:
                oldest = _parse(await conn.fetchval(_PG_OLDEST_SQL, tenant_id))
    except Exception:  # noqa: BLE001 - an unreadable ledger is unknown freshness
        metrics.increment("silver_pipeline_ledger_read_failed")
        return None
    return oldest if oldest is not None else datetime.now(timezone.utc)
