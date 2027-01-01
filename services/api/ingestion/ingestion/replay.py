"""Ingestion replay of Bronze evidence with original-time preservation.

This module decides what happens to one row (:func:`prepare_replay`) and runs a
replay that publishes directly, which is restricted to an explicitly local,
in-memory backend. Its ``replay_run_id`` journal lives only as long as the
process. A hosted run is a durable job that queues deliveries in the event
outbox instead: see ``ingestion.ingestion.replay_jobs``.

Bronze remains the replay source. The replay adapter keeps the original
``event_id`` and occurrence time, adds a fresh delivery time, and marks
``source_service == REPLAY_SOURCE_SERVICE``. The Bronze writer skips this source,
so replay does not create a second Bronze row.
"""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Optional, Sequence

from shared.common.common import (
    BadRequestError,
    ConflictError,
    ServiceUnavailableError,
    utc_now,
)
from shared.events.events import Event, Topic
from shared.logger.logger import get_logger, metrics
from shared.temporal.instant import coerce_utc_lenient

from ingestion.ingestion.adapters.replay import (
    REPLAY_CONTEXT_KEY,
    ReplayIngressAdapter,
)
from ingestion.ingestion.gateway import validate_and_stamp

logger = get_logger("aether.service.ingestion.replay")

# Events the replay runner publishes carry this source_service so downstream
# consumers can distinguish a replay delivery from a live one. The Bronze
# writer consumer MUST skip these — the event's durable Bronze row already
# exists (it is what the replay is re-delivering).
REPLAY_SOURCE_SERVICE = "ingestion.replay"

_BRONZE_TABLE = "bronze_sdk_events"

# Process-local duplicate suppression only. Tenant and immutable request scope
# are part of the key/record; this is deliberately never used for hosted runs.
_RUN_JOURNAL: dict[tuple[str, str], dict[str, Any]] = {}
_RUN_IN_FLIGHT: set[tuple[str, str]] = set()


def reset_run_journal() -> None:
    """Test helper: clear the in-memory replay run journal."""
    _RUN_JOURNAL.clear()
    _RUN_IN_FLIGHT.clear()


async def _require_local_live_replay(producer: Any) -> None:
    """Refuse publishing unless both storage and the actual bus are local.

    Require the environment to be set explicitly. A missing ``AETHER_ENV``
    otherwise defaults to local in repository helpers and could silently turn
    a misconfigured hosted process into an in-memory publisher. The producer's
    resolved backend is authoritative here: a local app can still be connected
    to SQS/SNS or Kafka.
    """
    if os.environ.get("AETHER_ENV", "").strip().lower() != "local":
        raise ServiceUnavailableError("durable ingestion replay")
    if os.environ.get("DATABASE_URL"):
        raise ServiceUnavailableError("durable ingestion replay")
    if getattr(producer, "mode", None) != "in-memory":
        raise ServiceUnavailableError("durable ingestion replay")
    from repositories.repos import get_pool

    if await get_pool() is not None:
        raise ServiceUnavailableError("durable ingestion replay")


def _request_scope(
    *,
    event_types: Optional[Sequence[str]],
    families: Optional[Sequence[str]],
    occurred_from: Optional[str],
    occurred_to: Optional[str],
    limit: Optional[int],
) -> tuple[Any, ...]:
    start, end = _window_bounds(occurred_from, occurred_to)
    return (
        tuple(sorted(set(event_types or ()))),
        tuple(sorted(set(families or ()))),
        start,
        end,
        limit,
    )


# ── Bronze scan / canonical projection ──────────────────────────────────────

def _payload_of(row: dict[str, Any]) -> dict[str, Any]:
    payload = row.get("payload")
    if isinstance(payload, dict):
        return dict(payload)
    if isinstance(payload, str):
        try:
            parsed = json.loads(payload)
            if isinstance(parsed, dict):
                return parsed
        except (ValueError, TypeError):
            pass
    return {}


def _parse_instant(value: Any) -> Optional[datetime]:
    """Parse an ISO occurrence instant without inventing one for bad Bronze rows."""
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str) or "T" not in value:
        return None
    try:
        return datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None


def _norm_iso(value: Any) -> Optional[str]:
    """Normalize a Bronze instant to UTC; malformed legacy values stay unknown."""
    instant = _parse_instant(value)
    if instant is None:
        return None
    # Older Bronze rows can contain naive timestamps. Treat them as UTC for
    # replay filtering while preserving the original bytes in the payload.
    instant = coerce_utc_lenient(instant)
    if instant is None:
        return None
    return instant.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _window_bounds(
    occurred_from: Optional[str], occurred_to: Optional[str],
) -> tuple[Optional[str], Optional[str]]:
    """Validate requested instants before selecting or publishing any row."""
    bounds: list[Optional[str]] = []
    for name, value in (("occurred_from", occurred_from), ("occurred_to", occurred_to)):
        if value is None:
            bounds.append(None)
            continue
        instant = _parse_instant(value)
        if instant is None or instant.tzinfo is None or instant.utcoffset() is None:
            raise BadRequestError(f"{name} must be an ISO-8601 instant with a timezone")
        bounds.append(instant.astimezone(timezone.utc).isoformat(timespec="microseconds"))
    start, end = bounds
    if start is not None and end is not None and start > end:
        raise BadRequestError("occurred_from must be at or before occurred_to")
    return start, end


def _project_row(row: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Project a durable Bronze row (V1 or V2 shape) onto a canonical replay row.

    The durable Bronze row is the source of truth; the flat payload it carries
    is the original normalized SDK dict. ``event_type``/``event_family`` fall
    back to the V2 typed columns when the payload does not carry them, and the
    ORIGINAL occurrence instant is read from the payload ``timestamp`` (or the
    V2 ``event_timestamp`` column).
    """
    payload = _payload_of(row)
    event_id = payload.get("event_id") or row.get("event_id") or row.get("provider_record_id")
    tenant_id = row.get("tenant_id")
    if not event_id or not tenant_id:
        return None
    flat = dict(payload)
    for col in ("event_type", "event_family"):
        if not flat.get(col) and row.get(col):
            flat[col] = row[col]
    occurred = _norm_iso(flat.get("timestamp") or row.get("event_timestamp"))
    return {
        "tenant_id": str(tenant_id),
        "event_id": str(event_id),
        "event_type": str(flat.get("event_type") or ""),
        "event_family": flat.get("event_family"),
        "occurred_at": occurred,
        "flat": flat,
        "bronze_ref": str(row.get("id") or row.get("provider_record_id") or event_id),
    }


def _matches(
    proj: dict[str, Any],
    *,
    event_types: Optional[Sequence[str]] = None,
    families: Optional[Sequence[str]] = None,
    occurred_from: Optional[str] = None,
    occurred_to: Optional[str] = None,
) -> bool:
    if event_types and proj["event_type"] not in event_types:
        return False
    if families and proj.get("event_family") not in families:
        return False
    # Occurrence-window filters compare the ORIGINAL occurrence instant
    # (Invariant #15) — never the replay receipt stamp.
    occurred = proj.get("occurred_at")
    if occurred_from or occurred_to:
        if occurred is None:
            return False
        if occurred_from and occurred < occurred_from:
            return False
        if occurred_to and occurred > occurred_to:
            return False
    return True


def _sort_key(proj: dict[str, Any]) -> tuple[str, str]:
    return (str(proj["flat"].get("received_at") or ""), proj["event_id"])


async def iter_bronze_observations(
    tenant_id: str,
    *,
    event_types: Optional[Sequence[str]] = None,
    families: Optional[Sequence[str]] = None,
    occurred_from: Optional[str] = None,
    occurred_to: Optional[str] = None,
    limit: Optional[int] = None,
) -> list[dict[str, Any]]:
    """Scan the tenant's durable Bronze SDK rows (stable order, filtered).

    Local mode reads the shared ``bronze_sdk_events`` in-memory store; when a
    real pool is present it mirrors the semantic replay reader's SQL scan of
    the ``bronze_sdk_events`` table. Rows are projected canonically and
    returned in ``(received_at, event_id)`` order — the same stable order the
    semantic replay runner uses — so a later durable-cursor slice can resume
    deterministically.
    """
    from repositories.repos import _IN_MEMORY_STORES, get_pool

    start, end = _window_bounds(occurred_from, occurred_to)
    filters = {
        "event_types": event_types,
        "families": families,
        "occurred_from": start,
        "occurred_to": end,
    }
    pool = await get_pool()
    if pool is None:
        store = _IN_MEMORY_STORES.setdefault(_BRONZE_TABLE, {})
        projected = [
            proj
            for row in store.values()
            if str(row.get("tenant_id", "")) == tenant_id
            for proj in [(_project_row(row) or {})]
            if proj and _matches(proj, **filters)
        ]
    else:
        async with pool.acquire() as conn:
            db_rows = await conn.fetch(
                f"SELECT tenant_id, event_id, event_type, event_family, event_timestamp, "
                f"received_at, payload FROM {_BRONZE_TABLE} WHERE tenant_id = $1 "
                "ORDER BY received_at ASC, event_id ASC",
                tenant_id,
            )
        projected = []
        for r in db_rows:
            row = dict(r)
            payload = row.get("payload")
            row["payload"] = payload if isinstance(payload, dict) else (
                json.loads(payload) if payload else {}
            )
            proj = _project_row(row)
            if proj and _matches(proj, **filters):
                projected.append(proj)
    projected.sort(key=_sort_key)
    if limit is not None and limit > 0:
        projected = projected[:limit]
    return projected


# ── One row ──────────────────────────────────────────────────────────────────

REPLAYED, REJECTED, SKIPPED = "replayed", "rejected", "skipped"
ERASED_ROW, REFUSED = "erased", "refused"


def replay_delivery_id(run_id: str, event_id: str) -> str:
    """The outbox key of one replayed event: the same run never queues it twice.

    Both ids may hold colons, so the pair is hashed rather than joined.
    """
    return "replay:" + hashlib.sha256(json.dumps([run_id, event_id]).encode()).hexdigest()


async def prepare_replay(
    tenant_id: str,
    proj: dict[str, Any],
    *,
    run_id: str,
    run_stamp: str,
    adapter: ReplayIngressAdapter,
) -> tuple[str, Optional[dict[str, Any]]]:
    """What happens to one Bronze row in a replay, and the payload to deliver if any.

    The local and the hosted runner share this, so they cannot disagree on which
    rows may be replayed or on what a replayed event looks like. Raises
    :class:`ReadmissionUnavailable` or a store error when the decision could not
    be made.
    """
    from ingestion.ingestion.readmission import ERASED, replay_refusal

    flat = dict(proj["flat"])
    flat.pop(REPLAY_CONTEXT_KEY, None)  # never trust a stored context
    # Judged by the ORIGINAL receipt time, before the replay restamps it.
    original_received_at = (
        flat.get("received_at") or flat.get("observed_at") or flat.get("timestamp")
    )
    refusal = await replay_refusal(tenant_id, flat, path="ingestion_replay")
    if refusal is not None:
        outcome = ERASED_ROW if refusal == ERASED else REFUSED
        metrics.increment("ingestion_replay_skipped_total", labels={"tenant_id": tenant_id})
        return outcome, None
    flat[REPLAY_CONTEXT_KEY] = {
        "original_event_id": proj["event_id"],
        "replay_received_at": run_stamp,
        "replay_ingested_at": run_stamp,
        "bronze_ref": proj["bronze_ref"],
        "replay_run_id": run_id,
    }
    envelope = adapter.build_observation_envelope(flat)
    if envelope is None:
        metrics.increment("ingestion_replay_skipped_total", labels={"tenant_id": tenant_id})
        return SKIPPED, None
    result = validate_and_stamp(
        envelope.to_bronze_additive(), adapter=adapter, tenant_id=tenant_id
    )
    if not result.accepted:
        metrics.increment("ingestion_replay_rejected_total", labels={"tenant_id": tenant_id})
        return REJECTED, None
    metrics.increment("ingestion_replay_replayed_total", labels={"tenant_id": tenant_id})
    out_payload = dict(flat)
    out_payload.pop(REPLAY_CONTEXT_KEY, None)
    # Replay receipt stamps on the flat surface; timestamp stays ORIGINAL.
    out_payload["received_at"] = run_stamp
    out_payload["ingested_at"] = run_stamp
    # Kept so a downstream erasure check judges the row by when it first
    # arrived, not by when it was replayed.
    out_payload["original_received_at"] = original_received_at
    out_payload["observation_envelope"] = result.envelope or {}
    out_payload["replayed_from_event_id"] = proj["event_id"]
    out_payload["replay_run_id"] = run_id
    return REPLAYED, out_payload


# ── Replay run ───────────────────────────────────────────────────────────────

async def replay_events(
    tenant_id: str,
    *,
    event_types: Optional[Sequence[str]] = None,
    families: Optional[Sequence[str]] = None,
    occurred_from: Optional[str] = None,
    occurred_to: Optional[str] = None,
    limit: Optional[int] = None,
    dry_run: bool = False,
    producer: Any = None,
    replay_run_id: Optional[str] = None,
) -> dict[str, Any]:
    """Re-deliver the tenant's matching durable Bronze SDK events.

    Each row is copied, given a fresh replay context (run-level stamps), run
    through the replay adapter + universal gateway, and — when accepted and not
    a dry run — published to ``Topic.SDK_EVENTS_VALIDATED`` with
    ``source_service == REPLAY_SOURCE_SERVICE``. ``event_id``/``timestamp`` and
    the envelope ``occurred_at`` stay ORIGINAL (Invariant #15).

    Returns a summary dict (never raises mid-run; per-row failures are
    collected in ``errors``):

        scanned / replayed / rejected / skipped / published,
        status ("completed" | "partial" | "dry_run"), dry_run, replay_run_id,
        replayed_event_ids, rejected_event_ids, errors

    A repeated local run id with the same tenant and immutable filters is a
    process-local no-op, including after a partial publish failure. Reusing it
    with a different scope is a conflict. The journal is not durable across
    process restarts.
    """
    run_id = replay_run_id or uuid.uuid4().hex
    scope = _request_scope(
        event_types=event_types,
        families=families,
        occurred_from=occurred_from,
        occurred_to=occurred_to,
        limit=limit,
    )
    key = (str(tenant_id), run_id)
    if not dry_run:
        if producer is None:
            from dependencies.providers import get_producer

            producer = get_producer()
        await _require_local_live_replay(producer)
    prior = _RUN_JOURNAL.get(key)
    if prior is not None:
        if prior["scope"] != scope or prior["dry_run"] != dry_run:
            raise ConflictError("replay_run_id already used with a different request scope")
        logger.info("replay run %s already recorded — no-op", run_id)
        return dict(prior["summary"])
    if key in _RUN_IN_FLIGHT:
        raise ConflictError("replay_run_id is already in flight")
    _RUN_IN_FLIGHT.add(key)

    try:
        return await _run_replay(
            tenant_id,
            run_id=run_id,
            scope=scope,
            event_types=event_types,
            families=families,
            occurred_from=occurred_from,
            occurred_to=occurred_to,
            limit=limit,
            dry_run=dry_run,
            producer=producer,
        )
    finally:
        _RUN_IN_FLIGHT.discard(key)


async def _run_replay(
    tenant_id: str,
    *,
    run_id: str,
    scope: tuple[Any, ...],
    event_types: Optional[Sequence[str]],
    families: Optional[Sequence[str]],
    occurred_from: Optional[str],
    occurred_to: Optional[str],
    limit: Optional[int],
    dry_run: bool,
    producer: Any,
) -> dict[str, Any]:
    key = (str(tenant_id), run_id)

    rows = await iter_bronze_observations(
        tenant_id,
        event_types=event_types,
        families=families,
        occurred_from=occurred_from,
        occurred_to=occurred_to,
        limit=limit,
    )

    summary: dict[str, Any] = {
        "scanned": len(rows),
        "replayed": 0,
        "rejected": 0,
        "skipped": 0,
        # Rows of a subject whose erasure covers them: never replayed (PC-06).
        "erased": 0,
        # Rows whose consent or source rights no longer allow processing.
        "refused": 0,
        "published": 0,
        # A publish failure can occur after earlier rows were delivered. Do
        # not describe that outcome as complete; the process-local journal
        # will return this partial result for a repeated run id rather than
        # silently replaying already-published rows.
        "status": "dry_run" if dry_run else "completed",
        "dry_run": dry_run,
        "replay_run_id": run_id,
        "replayed_event_ids": [],
        "rejected_event_ids": [],
        "errors": [],
    }

    if producer is None:
        from dependencies.providers import get_producer

        producer = get_producer()

    adapter = ReplayIngressAdapter()
    run_stamp = utc_now().isoformat()  # ONE fresh replay instant for the run
    if summary["scanned"]:
        metrics.increment(
            "ingestion_replay_scanned_total",
            value=summary["scanned"],
            labels={"tenant_id": tenant_id},
        )

    for proj in rows:
        event_id = proj["event_id"]
        try:
            outcome, out_payload = await prepare_replay(
                tenant_id, proj, run_id=run_id, run_stamp=run_stamp, adapter=adapter
            )
            if outcome != REPLAYED:
                summary[outcome] += 1
                if outcome == REJECTED:
                    summary["rejected_event_ids"].append(event_id)
                continue
            summary["replayed"] += 1
            summary["replayed_event_ids"].append(event_id)
            if dry_run:
                continue

            await producer.publish(
                Event(
                    topic=Topic.SDK_EVENTS_VALIDATED,
                    payload=out_payload,
                    tenant_id=tenant_id,
                    event_id=event_id,
                    source_service=REPLAY_SOURCE_SERVICE,
                    correlation_id=run_id,
                )
            )
            summary["published"] += 1
        except Exception as exc:  # per-row isolation: never take the run down
            summary["errors"].append(f"{event_id}: {type(exc).__name__}: {exc}")
            logger.error("replay run %s failed for event %s: %s", run_id, event_id, exc)

    if summary["published"]:
        metrics.increment(
            "ingestion_replay_published_total",
            value=summary["published"],
            labels={"tenant_id": tenant_id},
        )
    if not dry_run and summary["errors"]:
        summary["status"] = "partial"
    _RUN_JOURNAL[key] = {"scope": scope, "dry_run": dry_run, "summary": summary}
    return dict(summary)
