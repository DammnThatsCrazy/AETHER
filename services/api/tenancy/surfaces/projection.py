"""Tenant surfaces in projection reads (WO-15 step 2f).

Projections read an event's *effective* assignment: its backfill correction
when one exists, otherwise the stamp ingestion wrote. Analytics rows keep the
stamp as flat ``tenant_surface_id`` / ``tenant_surface_status`` keys, so a
read never needs the Bronze payload.

Nothing here runs when ``FEATURE_TENANT_SURFACES`` is off: callers get
``None`` and leave their output unchanged.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Optional

from shared.logger.logger import metrics

#: Statuses that name a surface the event belongs to.
PLACED = frozenset({"resolved", "proposed"})


def analytics_surface_fields(payload: dict[str, Any]) -> dict[str, str]:
    """The flat analytics-row keys for an event's ingestion stamp (empty when unstamped)."""
    context = payload.get("context") if isinstance(payload.get("context"), dict) else {}
    stamp = context.get("tenant_surface")
    if not isinstance(stamp, dict):
        return {}
    out: dict[str, str] = {}
    if isinstance(stamp.get("status"), str) and stamp["status"]:
        out["tenant_surface_status"] = stamp["status"]
    if isinstance(stamp.get("id"), str) and stamp["id"]:
        out["tenant_surface_id"] = stamp["id"]
    return out


def _row_stamp(row: dict[str, Any]) -> Optional[dict[str, Any]]:
    status = row.get("tenant_surface_status")
    if not isinstance(status, str):
        return None
    sid = row.get("tenant_surface_id")
    return {"id": sid if isinstance(sid, str) and sid else None, "status": status, "source": "ingestion"}


async def effective_surfaces(tenant_id: str, rows: list[dict[str, Any]]) -> dict[str, Optional[dict[str, Any]]]:
    """``event_id`` -> effective assignment ``{id, status, source}`` (None when never assigned).

    One bulk read of the tenant's corrections for these events; a correction
    wins over the row's ingestion stamp.
    """
    from tenancy.surfaces.backfill import TenantSurfaceCorrectionRepository

    ids = [str(r["event_id"]) for r in rows if isinstance(r, dict) and r.get("event_id")]
    repo = TenantSurfaceCorrectionRepository()
    corrections = await repo.find_by_ids([repo.key(tenant_id, i) for i in ids])
    out: dict[str, Optional[dict[str, Any]]] = {}
    for row in rows:
        if not isinstance(row, dict) or not row.get("event_id"):
            continue
        event_id = str(row["event_id"])
        correction = corrections.get(repo.key(tenant_id, event_id))
        current = correction.get("current") if correction and correction.get("tenant_id") == tenant_id else None
        if isinstance(current, dict) and isinstance(current.get("status"), str):
            out[event_id] = {"id": current.get("id"), "status": current["status"], "source": "correction"}
        else:
            out[event_id] = _row_stamp(row)
    return out


def surface_activity_dimension(
    effective: dict[str, Optional[dict[str, Any]]], *, truncated: bool = False,
) -> dict[str, Any]:
    """Profile 360's per-surface activity: counts by effective surface, never event content."""
    base = {"id": "tenant_surface_activity", "authority": "tenant_surface_assignments"}
    counts: Counter[str] = Counter()
    unplaced = 0
    corrected = 0
    for assignment in effective.values():
        if assignment and assignment.get("source") == "correction":
            corrected += 1
        if assignment and assignment.get("status") in PLACED and assignment.get("id"):
            counts[str(assignment["id"])] += 1
        else:
            unplaced += 1
    if not effective:
        return {**base, "state": "unknown", "reason": "no_events_in_window"}
    surfaces = [{"tenant_surface_id": sid, "events": n} for sid, n in sorted(counts.items())]
    state = "observed" if surfaces else "unknown"
    out = {**base, "state": state, "surfaces": surfaces, "unplaced_events": unplaced,
           "corrected_events": corrected, "sample_truncated": truncated}
    if not surfaces:
        out["reason"] = "no_event_assigned_to_a_surface"
    return out


async def profile_surface_dimension(
    tenant_id: str, rows: list[dict[str, Any]], *, truncated: bool = False,
) -> tuple[Optional[dict[str, Any]], dict[str, Optional[dict[str, Any]]]]:
    """The Profile 360 dimension and the per-event assignments, or ``(None, {})`` when off."""
    from tenancy.surfaces.assignment import surfaces_enabled

    if not surfaces_enabled():
        return None, {}
    try:
        effective = await effective_surfaces(tenant_id, rows)
    except Exception as exc:  # noqa: BLE001 - a read gap is reported, never hidden
        metrics.increment("tenant_surface_projection_read_failed_total")
        return ({"id": "tenant_surface_activity", "authority": "tenant_surface_assignments",
                 "state": "degraded", "reason": f"corrections_unavailable:{type(exc).__name__}"}, {})
    return surface_activity_dimension(effective, truncated=truncated), effective
