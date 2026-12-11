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
from typing import Any, Callable, Optional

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


async def analytics_rows_for_events(tenant_id: str, event_ids: list[str]) -> list[dict[str, Any]]:
    """The tenant's analytics rows for exact event ids (one bulk read)."""
    import json

    from repositories.repos import _EventStore, analytics_event_record_id

    store = _EventStore()
    ids = [analytics_event_record_id(tenant_id, e) for e in dict.fromkeys(event_ids)]
    if not ids:
        return []
    pool = await store._ensure_pool()  # noqa: SLF001 - bulk id read, as the repositories do
    if pool is None:
        rows = [dict(store._store[i]) for i in ids if i in store._store]  # noqa: SLF001
    else:
        await store._ensure_table()  # noqa: SLF001
        fetched = await pool.fetch(f"SELECT data FROM {store.table_name} WHERE id = ANY($1::text[])", ids)
        rows = [json.loads(r["data"]) if isinstance(r["data"], str) else dict(r["data"]) for r in fetched]
    return [r for r in rows if r.get("tenant_id") == tenant_id]


def surface_transitions(ordered: list[tuple[str, Optional[dict[str, Any]]]], registry: Any) -> dict[str, Any]:
    """Surfaces an ordered event stream visits, and each change with its ``journey`` pair result."""
    from tenancy.surfaces.identity_gate import current_surface_id, pair_allowed

    visited: list[str] = []
    transitions: list[dict[str, Any]] = []
    previous: Optional[str] = None
    for event_id, assignment in ordered:
        if not assignment or assignment.get("status") not in PLACED or not assignment.get("id"):
            continue
        sid = current_surface_id(registry, str(assignment["id"])) or str(assignment["id"])
        if sid not in visited:
            visited.append(sid)
        if previous is not None and sid != previous:
            allowed = pair_allowed(registry, previous, sid, "journey")
            transitions.append({"from": previous, "to": sid, "atEventId": event_id,
                                "journey": "allowed" if allowed else "blocked"})
        previous = sid
    return {"tenantSurfaces": visited, "surfaceTransitions": transitions,
            "crossSurfaceRestricted": any(t["journey"] == "blocked" for t in transitions)}


async def with_episode_surfaces(result: Any, tenant_id: str) -> Any:
    """Episode 360: each timeline episode names the surfaces it crosses (unchanged when off)."""
    from tenancy.surfaces.assignment import registry_for_ingestion

    registry = await registry_for_ingestion(tenant_id)
    if registry is None:
        return result
    timeline_section = next((s for s in result.sections if s.id == "timeline"), None)
    content = timeline_section.content if timeline_section is not None else None
    items = content.get("timeline") if isinstance(content, dict) else None
    if not isinstance(items, list) or not items:
        return result
    per_item: list[list[str]] = []
    for item in items:
        refs = item.get("evidenceRefs") if isinstance(item, dict) else None
        ordered = sorted((r for r in refs or [] if isinstance(r, dict) and r.get("type") == "event" and r.get("id")),
                         key=lambda r: str(r.get("observedAt") or ""))
        per_item.append([str(r["id"]) for r in ordered])
    try:
        rows = await analytics_rows_for_events(tenant_id, [e for ids in per_item for e in ids])
        effective = await effective_surfaces(tenant_id, rows)
    except Exception:  # noqa: BLE001 - the episode read stands; the surface view is marked unknown
        metrics.increment("tenant_surface_projection_read_failed_total")
        effective = None
    new_items = []
    for item, ids in zip(items, per_item):
        if effective is None:
            extra = {"tenantSurfaces": None, "surfaceTransitions": None, "crossSurfaceRestricted": None,
                     "tenantSurfaceReason": "assignments_unavailable"}
        else:
            extra = surface_transitions([(e, effective.get(e)) for e in ids], registry)
        new_items.append({**item, **extra} if isinstance(item, dict) else item)
    new_content = {**content, "timeline": new_items, "tenantSurfacePolicyVersion": registry.policy.policy_version}
    sections = [s.model_copy(update={"content": new_content}) if s is timeline_section else s
                for s in result.sections]
    return result.model_copy(update={"sections": sections})


async def cite_item_surfaces(sections: list[Any], tenant_id: str, *, section_id: str, list_key: str,
                             event_key: str, only: Optional[Callable[[dict[str, Any]], bool]] = None,
                             ) -> list[Any]:
    """Add the effective surface to each item of one section that names a source event.

    Used where a projection cites observations by event id (Relationship 360's
    ledger timeline, Risk 360's event evidence). Items without an event id get
    ``tenantSurfaceId: null``. With ``only``, items it rejects are left as they
    are. Unchanged when the feature is off.
    """
    from tenancy.surfaces.assignment import surfaces_enabled

    if not surfaces_enabled():
        return sections
    target = next((s for s in sections if s.id == section_id), None)
    content = target.content if target is not None else None
    items = content.get(list_key) if isinstance(content, dict) else None
    if not isinstance(items, list) or not items:
        return sections
    def cited(item: Any) -> bool:
        return isinstance(item, dict) and (only is None or only(item))

    ids = [str(i[event_key]) for i in items if cited(i) and i.get(event_key)]
    if only is not None and not ids:
        return sections
    try:
        effective = await effective_surfaces(tenant_id, await analytics_rows_for_events(tenant_id, ids))
    except Exception:  # noqa: BLE001 - the read stands; the citation is marked unavailable
        metrics.increment("tenant_surface_projection_read_failed_total")
        effective = None
    new_items = []
    for item in items:
        if not cited(item):
            new_items.append(item)
            continue
        if effective is None:
            new_items.append({**item, "tenantSurfaceId": None, "tenantSurfaceReason": "assignments_unavailable"})
            continue
        assignment = effective.get(str(item.get(event_key))) if item.get(event_key) else None
        new_items.append({**item, "tenantSurfaceId": (assignment or {}).get("id"),
                          "tenantSurfaceStatus": (assignment or {}).get("status")})
    new_content = {**content, list_key: new_items}
    return [s.model_copy(update={"content": new_content}) if s is target else s for s in sections]
