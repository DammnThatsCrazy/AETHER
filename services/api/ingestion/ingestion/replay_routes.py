"""Operator route for ingestion-level replay (WS-B4).

The minimal OPERATOR surface over :func:`ingestion.ingestion.replay.replay_events`
— Kyber-operator-only (router-level ``require_kyber_operator``), targeting one
tenant's durable Bronze SDK events. Original-time preservation (Invariant #15)
is owned by the replay runner/adapter, not this route; this file only exposes
the run + its kill switch:

- ``dry_run`` defaults to True: an operator previews counts (rows scanned /
  would-replay / gateway-rejected / skipped) with ZERO publishes.
- A REAL run (``dry_run=false``) requires ``AETHER_INGESTION_REPLAY_ENABLED``
  (``settings.ingest_replay.enabled``) — the flag-gated adoption switch shared
  with the rest of WS-B. When the flag is OFF a real run is refused with a
  403 (``ForbiddenError``); the dry-run preview stays available so operators
  can always size a replay before it is enabled.

A hosted real run is a durable job (``ingestion.ingestion.replay_jobs``); its
progress is at ``GET /v1/kyber/ingest/replay/runs/{job_id}``.
"""

from __future__ import annotations

import uuid
from typing import Any, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from config.settings import Environment, settings
from dependencies.providers import get_producer
from ingestion.ingestion.replay import REPLAY_SOURCE_SERVICE, replay_events
from ingestion.ingestion.replay_jobs import (
    INGESTION_REPLAY_JOB_TYPE,
    PREVIEW_ROWS,
    enqueue_replay,
    replay_run,
    run_replay,
    run_view,
)
from governance.security.request_context import require_kyber_operator
from repositories.jobs_repo import get_jobs_repository
from repositories.repos import get_pool
from shared.common.common import ForbiddenError, NotFoundError

kyber_replay_router = APIRouter(
    prefix="/v1/kyber/ingest/replay",
    tags=["Kyber Ingestion Replay"],
    dependencies=[Depends(require_kyber_operator)],
)


class ReplayRequest(BaseModel):
    """One operator-initiated replay scan request against a tenant's Bronze."""

    tenant_id: str = Field(
        ..., description="Target tenant whose durable Bronze events are replayed"
    )
    event_types: list[str] = Field(
        default_factory=list, description="Restrict to these original event types"
    )
    families: list[str] = Field(
        default_factory=list, description="Restrict to these Envelope-B families"
    )
    occurred_from: Optional[str] = Field(
        default=None, description="ISO-8601 inclusive lower bound on ORIGINAL occurrence"
    )
    occurred_to: Optional[str] = Field(
        default=None, description="ISO-8601 inclusive upper bound on ORIGINAL occurrence"
    )
    limit: Optional[int] = Field(
        default=None, ge=1, description="Cap on rows scanned (stable Bronze order)"
    )
    dry_run: bool = Field(
        default=True, description="Preview counts with zero publishes (safe default)"
    )
    replay_run_id: Optional[str] = Field(
        default=None,
        description="Caller-supplied run id — repeating a completed id is a no-op",
    )


async def replay_endpoint(
    body: ReplayRequest,
    producer: Any = Depends(get_producer),
    requested_by: str = "kyber_operator",
) -> dict[str, Any]:
    """POST /v1/kyber/ingest/replay/events — run (or preview) an ingestion replay.

    With a database, a preview reads Bronze in pages up to ``PREVIEW_ROWS`` and a
    real run becomes a durable job whose progress is at ``/runs/{job_id}``.
    Without one (local development) both run in this request.
    """
    if not body.dry_run and not settings.ingest_replay.enabled:
        raise ForbiddenError(
            "ingestion-level replay is disabled "
            "(AETHER_INGESTION_REPLAY_ENABLED=false); "
            "pass dry_run=true to preview what a run would replay"
        )
    if settings.env != Environment.LOCAL or await get_pool() is not None:
        run = replay_run(
            body.tenant_id,
            (body.replay_run_id or "").strip() or uuid.uuid4().hex,
            event_types=body.event_types,
            families=body.families,
            occurred_from=body.occurred_from,
            occurred_to=body.occurred_to,
            limit=body.limit,
        )
        if body.dry_run:
            return await run_replay(run, dry_run=True, max_rows=PREVIEW_ROWS)
        return run_view(await enqueue_replay(run, requested_by=requested_by))
    return await replay_events(
        body.tenant_id,
        event_types=body.event_types or None,
        families=body.families or None,
        occurred_from=body.occurred_from,
        occurred_to=body.occurred_to,
        limit=body.limit,
        dry_run=body.dry_run,
        producer=producer,
        replay_run_id=body.replay_run_id,
    )


@kyber_replay_router.post("/events", summary="Replay durable Bronze SDK events")
async def post_replay(
    body: ReplayRequest,
    operator: Any = Depends(require_kyber_operator),
) -> dict[str, Any]:
    return await replay_endpoint(
        body, producer=None, requested_by=str(getattr(operator, "actor_id", "") or "kyber_operator")
    )


@kyber_replay_router.get("/runs/{job_id}", summary="Progress of one hosted ingestion replay")
async def get_replay_run(job_id: str, tenant_id: str) -> dict[str, Any]:
    """Counts, failed event ids and outcome of one run. No event content."""
    job = await get_jobs_repository().get_job(tenant_id, job_id)
    if job is None or job.get("job_type") != INGESTION_REPLAY_JOB_TYPE:
        raise NotFoundError("ingestion replay run")
    return run_view(job)


@kyber_replay_router.get("/status", summary="Ingestion replay service status")
async def replay_status() -> dict[str, Any]:
    """Operator visibility: the kill-switch state + the bus source_service label
    replayed events carry (so operators can filter live-vs-replay downstream)."""
    return {
        "enabled": settings.ingest_replay.enabled,
        "source_service": REPLAY_SOURCE_SERVICE,
        "dry_run_default": True,
    }
