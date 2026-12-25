"""Stored BehaviorSnapshots and drift over stored windows (WO-100, WO-101).

Snapshots are derived caches (ADR-AB-002): the row key is a hash of
(tenant, agent, window, snapshot version), so recomputing the same window from
the same facts overwrites the same row with identical content. Deleting rows
loses no evidence. Every read is tenant-scoped.

A delete first writes down up to when the agent's days are deleted. Days before
that are never read or stored again, so a job that is still running, or a later
one, cannot bring them back, and a delete that stops halfway hides them all.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from itertools import count
from typing import Any, Iterable, Optional

from intelligence.agent_behavior.dynamics import SNAPSHOT_VERSION, detect_drift, snapshot
from intelligence.agent_behavior.facts import AgentFact
from intelligence.agent_behavior.model import build_behavior_model
from repositories.repos import BaseRepository
from shared.temporal.instant import coerce_utc_lenient

TABLE = "agent_behavior_snapshots"
WINDOW_READ_PAGE = 200
WINDOW_READ_MAX_PAGES = 25  # 5,000 windows: over 13 years of daily snapshots


def snapshot_id(tenant_id: str, agent_ref: str, window: tuple[str, str]) -> str:
    material = json.dumps([tenant_id, agent_ref, list(window), SNAPSHOT_VERSION], separators=(",", ":"))
    return "abs_" + hashlib.sha256(material.encode()).hexdigest()[:40]


def _ended_before(row: dict[str, Any], cutoff: Optional[datetime]) -> bool:
    end = coerce_utc_lenient(row["window_end"])
    return cutoff is not None and end is not None and end < cutoff


class BehaviorSnapshotRepository(BaseRepository):
    """Tenant-scoped store of window snapshots (table ``agent_behavior_snapshots``)."""

    def __init__(self) -> None:
        super().__init__(TABLE)

    async def deleted_before(self, tenant_id: str, agent_ref: str) -> Optional[datetime]:
        """Days that ended before this instant were deleted."""
        row = await self.find_by_id(snapshot_id(tenant_id, agent_ref, ("deleted", "")))
        return coerce_utc_lenient(row["deleted_before"]) if row and row.get("tenant_id") == tenant_id else None

    async def _delete_before(self, tenant_id: str, agent_ref: str, cutoff: datetime) -> int:
        """The rows are listed before any is deleted, because deleting while paging would shift the later pages."""
        known = await self.deleted_before(tenant_id, agent_ref)
        if known is None or known < cutoff:
            mark = snapshot_id(tenant_id, agent_ref, ("deleted", ""))
            await self.insert(mark, {"tenant_id": tenant_id, "agent_ref": agent_ref, "deleted_before": cutoff.isoformat()})
        deleted = 0
        for row in await self._stored(tenant_id, agent_ref):
            if _ended_before(row, cutoff):
                deleted += bool(await self.delete(row["id"]))
        return deleted

    async def put(self, tenant_id: str, agent_ref: str, snap: dict[str, Any], *,
                  facts_seen: Optional[int] = None) -> Optional[dict[str, Any]]:
        """Store one window, or None when it was deleted. ``facts_seen``: how many facts its day held when read."""
        window = tuple(snap["window"])
        sid = snapshot_id(tenant_id, agent_ref, window)
        row = {
            "id": sid, "tenant_id": tenant_id, "agent_ref": agent_ref,
            "window_start": window[0], "window_end": window[1],
            "snapshot_version": SNAPSHOT_VERSION, "snapshot": snap, "facts_seen": facts_seen,
        }
        if _ended_before(row, await self.deleted_before(tenant_id, agent_ref)):
            return None
        existing = await self.find_by_id(sid)
        if existing and existing.get("tenant_id") == tenant_id:
            stored = await self.update(sid, row)
        else:
            stored = await self.insert(sid, row)
        # A delete may have listed its rows between the check and the write.
        if _ended_before(row, await self.deleted_before(tenant_id, agent_ref)):
            await self.delete(sid)
            return None
        return stored

    async def _stored(self, tenant_id: str, agent_ref: str, *,
                      max_pages: Optional[int] = None) -> list[dict[str, Any]]:
        """The agent's rows, read page by page: all of them unless ``max_pages`` is given."""
        filters = {"tenant_id": tenant_id, "agent_ref": agent_ref}
        rows: list[dict[str, Any]] = []
        for page in count() if max_pages is None else range(max_pages):
            batch = await self.find_many(filters=filters, limit=WINDOW_READ_PAGE, offset=page * WINDOW_READ_PAGE)
            rows.extend(r for r in batch if r.get("tenant_id") == tenant_id and "snapshot" in r)
            if len(batch) < WINDOW_READ_PAGE:
                break
        return rows

    async def windows(self, tenant_id: str, agent_ref: str, limit: int = 50) -> list[dict[str, Any]]:
        """The ``limit`` chronologically latest windows, oldest first.

        ``find_many`` orders by insertion time and cannot sort by window
        bounds, so limiting there would drop the real latest windows whenever
        older windows were backfilled after newer ones. The agent's rows are
        read in pages (one row per window, bounded) and ordered by window
        instant before the limit applies."""
        gone = await self.deleted_before(tenant_id, agent_ref)
        rows = [row for row in await self._stored(tenant_id, agent_ref, max_pages=WINDOW_READ_MAX_PAGES)
                if not _ended_before(row, gone)]

        def instant(value: Any) -> float:
            at = coerce_utc_lenient(value)
            return at.timestamp() if at is not None else float("-inf")

        def chronological(r: dict[str, Any]) -> tuple[float, float]:
            return (instant(r["window_end"]), instant(r["window_start"]))

        rows.sort(key=chronological)
        return rows[-max(1, min(limit, 200)):]

    async def delete_by_agent(self, tenant_id: str, agent_ref: str) -> int:
        """Delete every window that has ended."""
        return await self._delete_before(tenant_id, agent_ref, datetime.now(timezone.utc))

    async def purge_before(self, tenant_id: str, agent_ref: str, window_end: str) -> int:
        cutoff = coerce_utc_lenient(window_end)
        if cutoff is None:
            raise ValueError(f"invalid window_end: {window_end!r}")
        return await self._delete_before(tenant_id, agent_ref, cutoff)


def compute_window_snapshot(
    facts: Iterable[AgentFact], agent_ref: str, window: tuple[str, str],
) -> dict[str, Any]:
    """Snapshot of the facts inside ``[window[0], window[1])``.

    Bounds and fact times are compared as parsed UTC instants: as strings,
    ``...Z`` and ``...+00:00`` or a date-only bound order wrongly."""
    start, end = coerce_utc_lenient(window[0]), coerce_utc_lenient(window[1])
    if start is None or end is None:
        raise ValueError(f"invalid behavior window: {window!r}")
    inside = []
    for f in facts:
        at = coerce_utc_lenient(f.occurred_at)
        if at is not None and start <= at < end:
            inside.append(f)
    return snapshot(build_behavior_model(inside, agent_ref), window)


async def record_window(
    repo: BehaviorSnapshotRepository, tenant_id: str, agent_ref: str,
    facts: Iterable[AgentFact], window: tuple[str, str], *, facts_seen: Optional[int] = None,
) -> Optional[dict[str, Any]]:
    """The stored snapshot, or None when this window was deleted."""
    tenant_facts = [f for f in facts if f.tenant_id == tenant_id]
    snap = compute_window_snapshot(tenant_facts, agent_ref, window)
    return snap if await repo.put(tenant_id, agent_ref, snap, facts_seen=facts_seen) else None


async def drift_over_stored_windows(
    repo: BehaviorSnapshotRepository, tenant_id: str, agent_ref: str,
    config_changes: Iterable[dict[str, Any]] = (),
    *, expected_window_end: Optional[str] = None,
) -> dict[str, Any]:
    """Compare the two most recent stored windows; fewer than two means unknown.

    ``expected_window_end``: the end of the window that should be the newest
    (the scheduler's current window). When the newest stored window ends
    earlier, today's snapshot is missing, so the current assessment is
    unavailable; the comparison of the older windows is returned under
    ``historical`` with its own periods, never as the current answer.
    """
    rows = await repo.windows(tenant_id, agent_ref)
    if len(rows) < 2:
        return {"status": "insufficient_windows", "windows": len(rows),
                "note": "drift needs at least two stored windows"}
    baseline, recent = rows[-2]["snapshot"], rows[-1]["snapshot"]
    result = detect_drift(baseline, recent, config_changes)
    if expected_window_end is not None:
        newest = coerce_utc_lenient(rows[-1].get("window_end") or (recent.get("window") or [None, None])[1])
        expected = coerce_utc_lenient(expected_window_end)
        if newest is None or expected is None or newest < expected:
            return {"status": "current_assessment_unavailable",
                    "reason": "current_window_snapshot_missing",
                    "expected_window_end": expected_window_end,
                    "newest_window_end": rows[-1].get("window_end"),
                    "historical": result}
    return result


async def calibration_over_stored_windows(
    repo: BehaviorSnapshotRepository, tenant_id: str, agent_ref: str,
) -> dict[str, Any]:
    """Forward-coverage diagnostic over this agent's stored windows (never calibration)."""
    from intelligence.agent_behavior.calibration import forward_coverage

    rows = await repo.windows(tenant_id, agent_ref)
    return forward_coverage([[r["snapshot"] for r in rows]])
