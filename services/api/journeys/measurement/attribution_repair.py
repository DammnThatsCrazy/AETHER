"""Find conversions that never got an attribution run, without anyone asking.

A conversion queues its own run when it is written. The queue can be down, the job can fail for good or
accounting can be paused; the conversion then has no credits and nothing says so. This pass finds
eligible conversions with no active run and queues them again, once per conversion and day. The job is
the ordinary one, so a run that did happen in between is only repeated, never doubled.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Optional

from journeys.measurement import attribution_jobs
from journeys.measurement.repositories.conversion_repo import ConversionRepository
from shared.agents.pause import paused
from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.journeys.measurement.attribution_repair")

INTERVAL_SECONDS = 3600.0
#: Time an ordinary run may take before its absence means something.
GRACE = timedelta(minutes=30)
WINDOW = timedelta(days=7)
MAX_ROWS = 500


async def repair_once(*, now: Optional[datetime] = None) -> dict[str, int]:
    now = now or datetime.now(timezone.utc)
    out = {"missing": 0, "queued": 0, "failed": 0}
    if paused("accounting"):
        return out
    rows = await ConversionRepository().list_without_active_run(after=now - WINDOW, before=now - GRACE, limit=MAX_ROWS)
    out["missing"] = len(rows)
    for row in rows:
        try:
            await attribution_jobs._jobs_service().enqueue(  # noqa: SLF001 - one queue for one job type
                str(row["tenant_id"]), attribution_jobs.JOB_TYPE,
                {"deduplication_key": str(row["deduplication_key"]), "source_event_id": str(row.get("source_event_id") or "")},
                idempotency_key=f"attribution_missing:{row['deduplication_key']}:{now:%Y-%m-%d}",
                requested_by="attribution_run_repair", max_attempts=5)
            out["queued"] += 1
        except Exception as exc:  # noqa: BLE001 - one conversion must not stop the pass
            logger.warning("missing attribution run could not be queued: %s", type(exc).__name__)
            out["failed"] += 1
    metrics.gauge("attribution_runs_missing", out["missing"])
    return out


async def run_attribution_repair_loop(interval_seconds: float = INTERVAL_SECONDS) -> None:
    while True:
        try:
            out = await repair_once()
            if any(out.values()):
                logger.info("attribution run repair: %s", out)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - a loop must never die on one tick
            logger.warning("attribution run repair failed: %s", type(exc).__name__)
            metrics.increment("attribution_run_repair_errors_total")
        await asyncio.sleep(interval_seconds)
