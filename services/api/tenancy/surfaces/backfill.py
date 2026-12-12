"""WO-15 tenant surface backfill: re-assign stored SDK events across full retention.

Bronze is immutable, so the stamp an event got at ingestion (or its absence)
stays as recorded. When the current registry assigns an event differently,
the backfill writes a **correction** for it: one row per corrected event, whose
``current`` is the assignment now in force and whose ``history`` keeps every
earlier value with the transaction time it was recorded. Readers take the
correction when present, else the ingestion stamp (``effective_assignment``).

The job is per tenant and resumable. It reads ``bronze_sdk_events`` in keyset
pages (``id > cursor``), checkpoints the cursor and counts after every page in
``tenant_surface_backfills``, and is tied to the registry's
``mapping_version``. When the registry changes, the next run starts again from
the beginning under the new version. A completed run for the current version
is not repeated.

Identifiers are recovered from the stored payload the same way ingestion read
them: the bound site from ``context.identity_namespace`` (``site:<key>``) and
the host of ``context.page.url``. An event with no stamp that the registry
still cannot place (``unresolved`` or ``unknown``) is left alone. Payloads externalized by
compaction are counted, not read.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Iterable, Optional

from repositories.repos import BaseRepository, get_pool
from shared.logger.logger import get_logger, metrics
from shared.tenant_surfaces.contracts import TenantSurfaceError, assign_tenant_surface
from tenancy.surfaces.assignment import observed_identifiers
from tenancy.surfaces.registry import SurfaceRegistry, TenantSurfaceStore

logger = get_logger("aether.tenant_surfaces.backfill")

JOB_TYPE = "tenant_surfaces.backfill"
PAGE = 1000
MAX_HISTORY = 20
#: Results that place nothing: on an event with no stamp they are not worth a correction.
_UNPLACED = frozenset({"unresolved", "unknown"})

BronzeReader = Callable[[str, str, int], Awaitable[list[dict[str, Any]]]]


class TenantSurfaceCorrectionRepository(BaseRepository):
    """One row per corrected event: ``current`` plus dated ``history``."""

    def __init__(self) -> None:
        super().__init__("tenant_surface_assignment_corrections")

    @staticmethod
    def key(tenant_id: str, event_id: str) -> str:
        return f"{tenant_id}:{event_id}"

    async def find_by_ids(self, ids: list[str]) -> dict[str, dict[str, Any]]:
        if not ids:
            return {}
        pool = await self._ensure_pool()
        if pool is None:
            return {i: dict(self._store[i]) for i in ids if i in self._store}
        await self._ensure_table()
        rows = await pool.fetch(f"SELECT id, data FROM {self.table_name} WHERE id = ANY($1::text[])", ids)
        return {row["id"]: (json.loads(row["data"]) if isinstance(row["data"], str) else dict(row["data"]))
                for row in rows}


class TenantSurfaceBackfillStateRepository(BaseRepository):
    """One checkpoint row per tenant."""

    def __init__(self) -> None:
        super().__init__("tenant_surface_backfills")


def _parse(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else None


def _declared_site(context: dict[str, Any]) -> Optional[str]:
    namespace = context.get("identity_namespace")
    if isinstance(namespace, str) and namespace.startswith("site:"):
        return namespace[len("site:"):] or None
    return None


def effective_assignment(payload: dict[str, Any], correction: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """The assignment in force for one stored event: its correction, else its ingestion stamp."""
    if correction and isinstance(correction.get("current"), dict):
        return correction["current"]
    context = payload.get("context") if isinstance(payload.get("context"), dict) else {}
    stamp = context.get("tenant_surface")
    return stamp if isinstance(stamp, dict) else None


def _same(a: Optional[dict[str, Any]], b: Optional[dict[str, Any]]) -> bool:
    if a is None or b is None:
        return a is b
    return (a.get("id"), a.get("status")) == (b.get("id"), b.get("status"))


async def bronze_page(tenant_id: str, after: str, limit: int) -> list[dict[str, Any]]:
    """``bronze_sdk_events`` rows for one tenant with ``id > after``, in id order."""
    pool = await get_pool()
    if pool is None:
        from repositories.lake import BronzeRepository

        rows = [r for r in BronzeRepository("sdk_events")._store.values()
                if r.get("tenant_id") == tenant_id and str(r.get("id")) > after]
        return sorted(rows, key=lambda r: str(r["id"]))[:limit]
    rows = await pool.fetch(
        "SELECT id, payload, payload_externalized FROM bronze_sdk_events "
        "WHERE tenant_id = $1 AND id > $2 ORDER BY id LIMIT $3", tenant_id, after, limit)
    return [dict(row) for row in rows]


async def correct_page(
    tenant_id: str,
    registry: SurfaceRegistry,
    rows: Iterable[dict[str, Any]],
    corrections: TenantSurfaceCorrectionRepository,
    *,
    now: datetime,
) -> dict[str, int]:
    """Assign one page of stored events and write a correction wherever the result changed."""
    counts = {"rows": 0, "corrected": 0, "unchanged": 0, "resynced": 0, "unplaced": 0, "externalized": 0,
              "undated": 0}
    pending: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
    for row in rows:
        counts["rows"] += 1
        if row.get("payload_externalized"):
            counts["externalized"] += 1
            continue
        payload = row.get("payload")
        payload = json.loads(payload) if isinstance(payload, str) else (payload or {})
        event_id = str(payload.get("event_id") or row.get("id"))
        at = _parse(payload.get("received_at"))
        if at is None:
            counts["undated"] += 1
            continue
        context = payload.get("context") if isinstance(payload.get("context"), dict) else {}
        try:
            assigned = assign_tenant_surface(
                registry.surfaces, observed_identifiers(payload, declared_site=_declared_site(context)),
                at=at, mapping_version=registry.mapping_version).as_context()
        except TenantSurfaceError:
            counts["undated"] += 1
            continue
        pending.append((event_id, payload, assigned))
    existing = await corrections.find_by_ids([corrections.key(tenant_id, e) for e, _, _ in pending])
    recorded_at = now.isoformat()
    for event_id, payload, assigned in pending:
        key = corrections.key(tenant_id, event_id)
        prior_row = existing.get(key)
        prior = effective_assignment(payload, prior_row)
        if prior is None and assigned["status"] in _UNPLACED:
            counts["unplaced"] += 1
            continue
        if _same(prior, assigned):
            counts["unchanged"] += 1
            if prior_row:
                # A correction written by an earlier attempt whose analytics sync
                # failed: finish the sync now (a no-op when the row already matches).
                if await sync_analytics_row(tenant_id, event_id, assigned, only_if_changed=True):
                    counts["resynced"] += 1
            continue
        history = list((prior_row or {}).get("history") or [])
        if prior is not None:
            history.append({**prior, "recorded_at": (prior_row or {}).get("recorded_at")
                            or payload.get("received_at"),
                            "source": "correction" if prior_row else "ingestion"})
        row = {"tenant_id": tenant_id, "event_id": event_id, "current": assigned,
               "recorded_at": recorded_at, "source": "backfill", "history": history[-MAX_HISTORY:]}
        if prior_row:
            await corrections.update(key, row)
        else:
            await corrections.insert(key, row)
        await sync_analytics_row(tenant_id, event_id, assigned)
        counts["corrected"] += 1
    if counts["corrected"] or counts["resynced"]:
        await _invalidate_analytics_cache(tenant_id)
    return counts


async def sync_analytics_row(tenant_id: str, event_id: str, assigned: dict[str, Any], *,
                             only_if_changed: bool = False) -> bool:
    """Point the event's analytics row at its corrected surface (a derived read model).

    Bronze and the correction history are untouched; the row only mirrors the
    effective assignment so scope filters (``tenant_surface_id``) need no join.
    An unplaced assignment writes ``tenant_surface_id: null`` explicitly, because
    the update merges fields and a dropped key would keep the old surface.
    Returns False when the event has no analytics row, or, with
    ``only_if_changed``, when the row already matches.
    """
    from repositories.repos import _EventStore, analytics_event_record_id

    store = _EventStore()
    record_id = analytics_event_record_id(tenant_id, event_id)
    row = await store.find_by_id(record_id)
    if row is None or row.get("tenant_id") != tenant_id:
        return False
    target_id = assigned.get("id") or None
    if only_if_changed and row.get("tenant_surface_id") == target_id \
            and row.get("tenant_surface_status") == assigned.get("status"):
        return False
    updated = {**row, "tenant_surface_status": assigned.get("status"), "tenant_surface_source": "correction",
               "tenant_surface_id": target_id}
    await store.update(record_id, updated)
    return True


async def apply_existing_correction(tenant_id: str, event_id: str) -> bool:
    """Point a just-recorded analytics row at the event's persisted correction.

    Backfill writes the correction before it syncs the analytics row, and the
    recorder writes the row before calling this, so whichever runs second sees
    the other's write: a correction made before the row existed is never lost.
    Returns True when the row was changed.
    """
    repo = TenantSurfaceCorrectionRepository()
    key = repo.key(tenant_id, event_id)
    correction = (await repo.find_by_ids([key])).get(key)
    current = correction.get("current") if correction and correction.get("tenant_id") == tenant_id else None
    if not isinstance(current, dict) or not isinstance(current.get("status"), str):
        return False
    if not await sync_analytics_row(tenant_id, event_id, current, only_if_changed=True):
        return False
    await _invalidate_analytics_cache(tenant_id)
    return True


async def _invalidate_analytics_cache(tenant_id: str) -> None:
    try:
        from dependencies.providers import get_cache
        from repositories.repos import AnalyticsRepository

        await AnalyticsRepository(get_cache())._invalidate_after_write(tenant_id)  # noqa: SLF001
    except Exception:  # noqa: BLE001 - staleness is bounded by the cache TTL
        logger.warning("tenant surface backfill could not invalidate analytics cache tenant=%s", tenant_id)


def _add(total: dict[str, int], part: dict[str, int]) -> dict[str, int]:
    return {k: total.get(k, 0) + part.get(k, 0) for k in {*total, *part}}


async def run_backfill(
    tenant_id: str,
    *,
    reader: BronzeReader = bronze_page,
    store_factory: Callable[[], Any] = TenantSurfaceStore,
    corrections: Optional[TenantSurfaceCorrectionRepository] = None,
    states: Optional[TenantSurfaceBackfillStateRepository] = None,
    page: int = PAGE,
    max_pages: Optional[int] = None,
    heartbeat: Optional[Callable[[], Awaitable[Any]]] = None,
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> dict[str, Any]:
    """Run (or resume) the tenant's backfill under the current mapping version; returns the checkpoint."""
    corrections = corrections or TenantSurfaceCorrectionRepository()
    states = states or TenantSurfaceBackfillStateRepository()
    registry = await store_factory().load(tenant_id)
    version = registry.mapping_version
    state = await states.find_by_id(tenant_id)
    if state and state.get("mapping_version") == version and state.get("state") == "complete":
        return state
    started = clock().isoformat()
    if not state or state.get("mapping_version") != version:
        fresh = {"tenant_id": tenant_id, "mapping_version": version, "cursor": "", "counts": {},
                 "state": "running", "started_at": started, "updated_at": started, "completed_at": None}
        if state:
            fresh["superseded_version"] = state.get("mapping_version")
            state = await states.update(tenant_id, fresh) or fresh
        else:
            state = await states.insert(tenant_id, fresh) or fresh
    cursor, counts, pages = str(state.get("cursor") or ""), dict(state.get("counts") or {}), 0
    while max_pages is None or pages < max_pages:
        if heartbeat:
            await heartbeat()
        rows = await reader(tenant_id, cursor, page)
        part = await correct_page(tenant_id, registry, rows, corrections, now=clock())
        counts = _add(counts, part)
        pages += 1
        done = len(rows) < page
        if rows:
            cursor = str(rows[-1]["id"])
        now = clock().isoformat()
        state = {**state, "cursor": cursor, "counts": counts, "updated_at": now,
                 "state": "complete" if done else "running", "completed_at": now if done else None}
        await states.update(tenant_id, state)
        if part["corrected"]:
            metrics.increment("tenant_surface_backfill_corrected_total", value=part["corrected"],
                              labels={"tenant_id": tenant_id})
        if done:
            break
    return state


async def backfill_status(tenant_id: str, *, store_factory: Callable[[], Any] = TenantSurfaceStore,
                          states: Optional[TenantSurfaceBackfillStateRepository] = None) -> dict[str, Any]:
    states = states or TenantSurfaceBackfillStateRepository()
    registry = await store_factory().load(tenant_id)
    state = await states.find_by_id(tenant_id)
    current = bool(state and state.get("mapping_version") == registry.mapping_version
                   and state.get("state") == "complete")
    return {"mapping_version": registry.mapping_version, "current": current, "checkpoint": state}


async def enqueue_backfill(tenant_id: str, *, requested_by: Optional[str] = None,
                           store_factory: Callable[[], Any] = TenantSurfaceStore, jobs: Any = None) -> dict:
    """Enqueue the tenant's backfill; one job per mapping version (replays return the same job)."""
    if jobs is None:
        from workers.jobs.service import get_jobs_service

        jobs = get_jobs_service()
    registry = await store_factory().load(tenant_id)
    return await jobs.enqueue(tenant_id, JOB_TYPE, {"mapping_version": registry.mapping_version},
                              idempotency_key=f"tenant_surfaces_backfill:{tenant_id}:{registry.mapping_version}",
                              requested_by=requested_by)


async def backfill_job(payload: dict, ctx: Any) -> Any:
    from workers.jobs.handlers import JobOutcome

    try:
        state = await run_backfill(ctx.tenant_id, heartbeat=ctx.heartbeat)
    except Exception as exc:  # noqa: BLE001 - the checkpoint lets a retry resume
        logger.warning("tenant surface backfill failed tenant=%s error=%s", ctx.tenant_id, type(exc).__name__)
        return JobOutcome(status="failed", result={}, error=type(exc).__name__)
    return JobOutcome(status="succeeded", result={"mapping_version": state.get("mapping_version"),
                                                  "counts": state.get("counts"), "state": state.get("state")})


def register_tenant_surface_backfill_handler() -> None:
    """Register the internal-only backfill job (idempotent)."""
    from workers.jobs.handlers import HANDLER_REGISTRY, register_handler

    if JOB_TYPE not in HANDLER_REGISTRY:
        register_handler(JOB_TYPE)(backfill_job)


__all__ = [
    "JOB_TYPE", "TenantSurfaceBackfillStateRepository", "TenantSurfaceCorrectionRepository", "backfill_job",
    "backfill_status", "bronze_page", "correct_page", "effective_assignment", "enqueue_backfill",
    "register_tenant_surface_backfill_handler", "run_backfill",
]
