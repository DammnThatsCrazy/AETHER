"""Hosted ingestion replay: a durable job that queues deliveries in the outbox.

One run reads a tenant's Bronze rows in ``(received_at, id)`` pages, asks
``ingestion.ingestion.replay.prepare_replay`` about each row, and writes the ones
that may be replayed to ``event_outbox`` under a delivery id made of the run and
the event. The relay publishes them like any other row.

Crash and retry safety needs no journal:

* A page's deliveries are queued before its cursor is saved. A crash in between
  repeats the page, and the delivery ids make the second write add nothing.
* Another worker that takes over the job continues from the saved cursor.
* A rights, consent or erasure store that cannot be read ends the attempt, so the
  page is retried. The row is neither delivered nor recorded as refused.
* The window closes when the run is created, so a run ends and never replays what
  a replay or live traffic adds meanwhile.

``failed`` counts rows that raised, with their ids, and ``unreadable`` counts rows
whose compacted payload could not be read back. A run with either ends
``partial``.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Awaitable, Callable, Optional

from pydantic import BaseModel, ConfigDict, Field

from ingestion.ingestion.adapters.replay import ReplayIngressAdapter
from ingestion.ingestion.replay import (
    REPLAYED,
    _matches,
    _project_row,
    _window_bounds,
    prepare_replay,
    replay_delivery_id,
)
from shared.common.common import ConflictError, ServiceUnavailableError, utc_now
from shared.logger.logger import get_logger, metrics
from shared.temporal.instant import coerce_utc_lenient

logger = get_logger("aether.service.ingestion.replay_jobs")

INGESTION_REPLAY_JOB_TYPE = "ingestion.replay"
PAGE = 200
#: A preview answers inside one request, so it stops here and says so.
PREVIEW_ROWS = 10_000
_MAX_FAILED_IDS = 100
_COUNTS = (
    "scanned", "replayed", "queued", "rejected", "skipped", "erased", "refused",
    "unreadable", "failed",
)
_COLUMNS = (
    "id, tenant_id, event_id, event_type, event_family, event_timestamp, received_at, payload, "
    "payload_externalized, payload_descriptor_id"
)

Checkpoint = Callable[[dict[str, str], dict[str, Any]], Awaitable[None]]
Heartbeat = Callable[[], Awaitable[bool]]


class ReplayRun(BaseModel):
    """What one run covers. Fixed when the run is created."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    tenant_id: str = Field(min_length=1)
    run_id: str = Field(min_length=1, max_length=200)
    event_types: tuple[str, ...] = ()
    families: tuple[str, ...] = ()
    occurred_from: Optional[str] = None
    occurred_to: Optional[str] = None
    received_before: str
    limit: Optional[int] = Field(default=None, ge=1)


class ReplayInterrupted(RuntimeError):
    """The worker no longer holds this run."""


async def _page(run: ReplayRun, cursor: Optional[dict[str, str]], limit: int) -> list[dict[str, Any]]:
    """The next rows in receipt order, whatever their type: filters apply after."""
    from repositories.repos import _IN_MEMORY_STORES, get_pool

    before = coerce_utc_lenient(run.received_before)
    after = (coerce_utc_lenient(cursor["received_at"]), cursor["id"]) if cursor else None
    pool = await get_pool()
    if pool is None:
        rows = []
        for key, row in _IN_MEMORY_STORES.get("bronze_sdk_events", {}).items():
            received = coerce_utc_lenient(row.get("received_at"))
            if row.get("tenant_id") != run.tenant_id or received is None or received >= before:
                continue
            if after is None or (received, str(key)) > after:
                rows.append({**row, "id": str(key), "received_at": received})
        return sorted(rows, key=lambda row: (row["received_at"], row["id"]))[:limit]
    records = await pool.fetch(
        f"SELECT {_COLUMNS} FROM bronze_sdk_events "
        "WHERE tenant_id = $1 AND received_at < $2 "
        "AND ($3::timestamptz IS NULL OR (received_at, id) > ($3, $4)) "
        "ORDER BY received_at, id LIMIT $5",
        run.tenant_id, before, after[0] if after else None, after[1] if after else "", limit,
    )
    return [dict(record) for record in records]


async def _hydrated(row: dict[str, Any]) -> Optional[dict[str, Any]]:
    """The row with its payload, read back from storage when compaction moved it."""
    payload = row.get("payload")
    if row.get("payload_externalized"):
        from shared.storage.compaction import BronzeObjectCompactor

        try:
            payload = await BronzeObjectCompactor().read_payload(row)
        except Exception as exc:  # noqa: BLE001 - counted, and the run ends partial
            logger.warning("replay could not read a compacted payload: %s", type(exc).__name__)
            return None
    if isinstance(payload, str):
        payload = json.loads(payload)
    return {**row, "payload": payload or {}}


async def run_replay(
    run: ReplayRun,
    *,
    dry_run: bool,
    cursor: Optional[dict[str, str]] = None,
    counts: Optional[dict[str, Any]] = None,
    checkpoint: Optional[Checkpoint] = None,
    heartbeat: Optional[Heartbeat] = None,
    max_rows: Optional[int] = None,
) -> dict[str, Any]:
    """Replay (or preview) from ``cursor`` to the end of the run's window."""
    from ingestion.ingestion.bronze_bulk import OutboxEvent, enqueue_outbox
    from ingestion.ingestion.readmission import ReadmissionUnavailable
    from shared.events.events import Topic

    totals: dict[str, Any] = {key: int((counts or {}).get(key, 0)) for key in _COUNTS}
    totals["failed_event_ids"] = list((counts or {}).get("failed_event_ids") or [])
    filters = {
        "event_types": run.event_types, "families": run.families,
        "occurred_from": run.occurred_from, "occurred_to": run.occurred_to,
    }
    adapter = ReplayIngressAdapter()
    limit_reached = False
    read = 0
    while not limit_reached:
        if heartbeat is not None and not await heartbeat():
            raise ReplayInterrupted("ingestion replay lease was lost")
        if max_rows is not None and read >= max_rows:
            limit_reached = True
            break
        page = await _page(run, cursor, PAGE)
        if not page:
            break
        deliveries: list[OutboxEvent] = []
        run_stamp = utc_now().isoformat()
        for stored in page:
            if run.limit is not None and totals["scanned"] >= run.limit:
                limit_reached = True
                break
            read += 1
            cursor = {
                "received_at": coerce_utc_lenient(stored["received_at"]).isoformat(),
                "id": str(stored["id"]),
            }
            row = await _hydrated(stored)
            if row is None:
                totals["scanned"] += 1
                totals["unreadable"] += 1
                continue
            proj = _project_row(row)
            if proj is None or not _matches(proj, **filters):
                continue
            totals["scanned"] += 1
            try:
                outcome, payload = await prepare_replay(
                    run.tenant_id, proj, run_id=run.run_id, run_stamp=run_stamp, adapter=adapter,
                )
            except (ReadmissionUnavailable, OSError):
                raise  # the decision could not be made: retry the page
            except Exception as exc:
                if _is_store_error(exc):
                    raise
                logger.error("ingestion replay failed for one event: %s", type(exc).__name__)
                totals["failed"] += 1
                if len(totals["failed_event_ids"]) < _MAX_FAILED_IDS:
                    totals["failed_event_ids"].append(proj["event_id"])
                continue
            totals[outcome] += 1
            if outcome == REPLAYED and payload is not None:
                deliveries.append(OutboxEvent(
                    tenant_id=run.tenant_id,
                    event_id=replay_delivery_id(run.run_id, proj["event_id"]),
                    topic=Topic.SDK_EVENTS_VALIDATED.value,
                    partition_key=run.tenant_id,
                    payload=payload,
                ))
        if not dry_run:
            # Queue first, then move the cursor: see the module note.
            await enqueue_outbox(deliveries)
            totals["queued"] = totals["replayed"]
        if checkpoint is not None and cursor is not None:
            await checkpoint(cursor, totals)
    partial = bool(totals["failed"] or totals["unreadable"])
    status = "dry_run" if dry_run else "partial" if partial else "completed"
    metrics.increment("ingestion_replay_runs_total", labels={"status": status})
    return {
        "status": status, "dry_run": dry_run, "replay_run_id": run.run_id,
        "limit_reached": limit_reached, **totals,
    }


def _is_store_error(exc: Exception) -> bool:
    """A database failure says nothing about the row, so it must not count against it."""
    try:
        import asyncpg
    except ImportError:
        return False
    return isinstance(exc, (asyncpg.PostgresError, asyncpg.InterfaceError))


def replay_run(
    tenant_id: str, run_id: str, *, event_types: Any = (), families: Any = (),
    occurred_from: Optional[str] = None, occurred_to: Optional[str] = None,
    limit: Optional[int] = None, received_before: Optional[datetime] = None,
) -> ReplayRun:
    start, end = _window_bounds(occurred_from, occurred_to)
    return ReplayRun(
        tenant_id=tenant_id, run_id=run_id,
        event_types=tuple(sorted(set(event_types or ()))),
        families=tuple(sorted(set(families or ()))),
        occurred_from=start, occurred_to=end, limit=limit,
        received_before=(received_before or utc_now()).isoformat(),
    )


def _job_key(run_id: str) -> str:
    return "ingestion-replay:" + hashlib.sha256(run_id.encode()).hexdigest()


async def enqueue_replay(run: ReplayRun, *, requested_by: str) -> dict[str, Any]:
    """Create the run's job, or return the one that already has this run id.

    A failed run that is requested again continues from its saved cursor. The
    same run id with a different scope is refused and leaves the run as it is: a
    job's scope never changes, so it is compared before a failed run is restarted.
    """
    from config.settings import Environment, settings
    from repositories.repos import get_pool
    from workers.jobs.service import JobsService

    if settings.env != Environment.LOCAL and await get_pool() is None:
        raise ServiceUnavailableError("durable ingestion replay")
    scope = run.model_dump(mode="json")
    jobs = JobsService()
    job = await jobs.enqueue(
        run.tenant_id, INGESTION_REPLAY_JOB_TYPE, {"run": scope, "cursor": None, "counts": {}},
        idempotency_key=_job_key(run.run_id), requested_by=requested_by, max_attempts=5,
        requeue_failed=False,
    )
    stored = dict((job.get("payload") or {}).get("run") or {})
    if {**stored, "received_before": None} != {**scope, "received_before": None}:
        raise ConflictError("replay_run_id already used with a different request scope")
    if job["status"] == "failed":
        try:
            return await jobs.retry(run.tenant_id, job["id"])
        except ConflictError:  # The same request, sent twice, restarted it already.
            return await jobs.get_job(run.tenant_id, job["id"]) or job
    return job


def run_view(job: dict[str, Any]) -> dict[str, Any]:
    """What an operator may see of a run: progress and outcome, no event content."""
    payload = job.get("payload") or {}
    counts = payload.get("counts") or {}
    return {
        "replay_run_id": (payload.get("run") or {}).get("run_id"),
        "tenant_id": job.get("tenant_id"),
        "job_id": job.get("id"),
        "status": job.get("status"),
        "attempts": job.get("attempts"),
        "counts": {key: int(counts.get(key, 0)) for key in _COUNTS},
        "failed_event_ids": list(counts.get("failed_event_ids") or []),
        "result": job.get("result"),
        "error": job.get("error"),
    }


def register_ingestion_replay_handler() -> None:
    """Register the internal-only job while ``AETHER_INGESTION_REPLAY_ENABLED`` is on."""
    from config.settings import settings
    from workers.jobs.handlers import HANDLER_REGISTRY, JobOutcome, register_handler

    if not settings.ingest_replay.enabled or INGESTION_REPLAY_JOB_TYPE in HANDLER_REGISTRY:
        return

    @register_handler(INGESTION_REPLAY_JOB_TYPE, tenant_invocable=False)
    async def _handle(payload: dict, ctx: Any) -> JobOutcome:
        from repositories.jobs_repo import get_jobs_repository

        run = ReplayRun.model_validate(payload.get("run"))
        if run.tenant_id != ctx.tenant_id:
            return JobOutcome(status="failed", result={}, error="replay job tenant mismatch")
        jobs = get_jobs_repository()

        async def checkpoint(cursor: dict[str, str], counts: dict[str, Any]) -> None:
            payload.update(cursor=cursor, counts=dict(counts))
            if await jobs.update_payload(ctx.job_id, dict(payload), worker_id=ctx.worker_id) is None:
                raise ReplayInterrupted("ingestion replay lease was lost")

        result = await run_replay(
            run, dry_run=False, cursor=payload.get("cursor"), counts=payload.get("counts"),
            checkpoint=checkpoint, heartbeat=ctx.heartbeat,
        )
        return JobOutcome(
            status="succeeded" if result["status"] == "completed" else "partially_succeeded",
            result=result,
        )


__all__ = [
    "INGESTION_REPLAY_JOB_TYPE",
    "PREVIEW_ROWS",
    "ReplayInterrupted",
    "ReplayRun",
    "enqueue_replay",
    "register_ingestion_replay_handler",
    "replay_run",
    "run_replay",
    "run_view",
]
