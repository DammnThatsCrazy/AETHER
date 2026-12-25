"""Finish correlation work that stopped part way, without waiting for the sender to send it again.

Two things can be left unfinished: a proven link whose graph write failed, and a record that was saved
but never joined because the process stopped. Both are found from their own rows, so nothing extra is
written on the normal path. Repeating either is safe: links and graph writes have fixed IDs.

A link that keeps failing waits longer each time and is set aside as ``dead_letter`` after
``MAX_ATTEMPTS``; sending the record again still retries it. A link whose record was erased is closed as
``record_gone`` and never written.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from shared.agents.pause import paused
from typing import Any, AsyncIterator, Optional

from actions.agent_correlation.engine import IngestResult
from actions.agent_correlation.service import CorrelationService
from shared.logger.logger import get_logger, metrics
from shared.temporal.instant import coerce_utc_lenient

logger = get_logger("aether.actions.agent_correlation.repair")

INTERVAL_SECONDS = 900.0
ORIGIN_CHECK_EVERY = 4  # passes: once an hour
MAX_ATTEMPTS = 12
FIRST_WAIT = timedelta(minutes=5)
MAX_WAIT = timedelta(hours=24)
MAX_ROWS = 1000
_PAGE = 200
_CLOSED = frozenset({"persisted", "not_applicable", "dead_letter", "record_gone"})
_UNFINISHED = (None, "failed", "partial", "unknown", "pending", "queued")


async def _rows(service: CorrelationService, queue: str, repo: Any, filters: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
    """At most ``MAX_ROWS``, newest first. The next pass goes on below them, so rows that keep failing
    or waiting never hide the older ones; after the oldest row it starts again from the newest."""
    before = service.repair_positions.pop(queue, None)
    for _ in range(MAX_ROWS // _PAGE):
        page = await repo.find_page_desc(filters, before=before, limit=_PAGE)
        for row in page:
            yield row
        if len(page) < _PAGE:
            return
        before = (str(page[-1].get("created_at") or ""), str(page[-1].get("id") or ""))
    if before is not None:
        service.repair_positions[queue] = before


def _wait(attempts: int) -> timedelta:
    return min(FIRST_WAIT * 2 ** min(attempts, 16), MAX_WAIT)


def _due(at: Any, wait: timedelta, now: datetime) -> bool:
    last = coerce_utc_lenient(at)
    return last is None or now - last >= wait


async def _repair_links(service: CorrelationService, now: datetime, out: dict[str, int]) -> None:
    for status in _UNFINISHED:
        async for row in _rows(service, f"links:{status}", service.verdicts, {"status": "linked", "graph_projection_status": status}):
            tenant_id, verdict_id = row["tenant_id"], row["verdict_id"]
            attempts = int(row.get("graph_projection_attempts") or 0)
            if not _due(row.get("graph_projected_at") or row.get("decided_at"), _wait(attempts), now):
                out["links_waiting"] += 1
                continue
            try:
                report = await service.engine.project_stored(tenant_id, row)
            except Exception as exc:  # noqa: BLE001 - one unreadable link must not stop the pass
                logger.warning("correlation repair could not read a link: %s", type(exc).__name__)
                report = {"graph_projection_status": "failed", "error_type": type(exc).__name__}
                await service.verdicts.mark_projection(tenant_id, verdict_id, report)
            if report is None:
                out["links_without_records"] += 1
                await service.verdicts.close_projection(tenant_id, verdict_id, "record_gone")
            elif report.get("graph_projection_status") in _CLOSED:
                out["links_restored"] += 1
            elif attempts + 1 >= MAX_ATTEMPTS:
                out["links_set_aside"] += 1
                await service.verdicts.close_projection(tenant_id, verdict_id, "dead_letter")
            else:
                out["links_failed"] += 1


async def _join_records(service: CorrelationService, now: datetime, out: dict[str, int]) -> None:
    async for row in _rows(service, "records", service.observations, {"correlation_completed_at": None}):
        # Without the keys a task token cannot be read, and joining now would drop that task for good.
        if service.keyring is None or not _due(row.get("created_at"), FIRST_WAIT, now):
            out["records_waiting"] += 1
            continue
        try:
            obs = await service.observations.get_observation(row["tenant_id"], row["observation_id"])
            if obs is None:
                continue
            await service.engine.finish(
                obs, IngestResult(observation_id=obs.observation_id, source_role=obs.source_role, duplicate=True))
            out["records_joined"] += 1
        except Exception as exc:  # noqa: BLE001 - one record must not stop the pass
            logger.warning("correlation repair could not join a record: %s", type(exc).__name__)
            out["records_failed"] += 1


async def repair_once(service: CorrelationService, *, now: Optional[datetime] = None) -> dict[str, int]:
    now = now or datetime.now(timezone.utc)
    out = dict.fromkeys(("links_restored", "links_failed", "links_waiting", "links_set_aside", "links_without_records",
                         "records_joined", "records_failed", "records_waiting"), 0)
    if paused("resolution"):
        return out
    await _join_records(service, now, out)
    await _repair_links(service, now, out)
    for name, value in out.items():
        metrics.gauge(f"agent_correlation_repair_{name}", value)
    return out


async def check_origins() -> dict[str, int]:
    """Whether agents work anywhere without their origins being reported; nobody has to open the page."""
    from actions.agent.deployments import get_deployment_repository
    from actions.origin.coverage import check_reporting

    deployed = await get_deployment_repository().list_all()
    return await check_reporting(sorted({row["tenant_id"] for row in deployed if row.get("tenant_id")}))


async def run_correlation_repair_loop(interval_seconds: float = INTERVAL_SECONDS) -> None:
    from actions.agent_correlation.routes import get_service

    passes = 0
    while True:
        try:
            if passes % ORIGIN_CHECK_EVERY == 0:
                await check_origins()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the check must not stop the repair
            logger.warning("origin reporting check failed: %s", type(exc).__name__)
            metrics.increment("agent_origin_check_errors_total")
        passes += 1
        try:
            out = await repair_once(get_service())
            if any(out.values()):
                logger.info("correlation repair: %s", out)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - a loop must never die on one tick
            logger.warning("correlation repair pass failed: %s", type(exc).__name__)
            metrics.increment("agent_correlation_repair_errors_total")
        await asyncio.sleep(interval_seconds)
