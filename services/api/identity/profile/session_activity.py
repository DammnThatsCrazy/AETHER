"""A profile's activity read from whole analytics sessions.

The analytics pipeline keeps one rollup per SDK session (first and last event
time, event count, and the device's IANA zone when the SDK reported one; see
``AnalyticsRepository.query_sessions``). Reading those rollups, instead of a
capped sample of raw events, gives:

* session lists and counts paged at the session level, so a profile with many
  events per session is not reduced to the two or three sessions its first
  events happen to touch;
* an activity heatmap windowed on when the activity happened (a session's
  first event), counted in event volume, and bucketed in the local time of the
  device at that moment. Each session keeps its own zone, so a person who
  moved or travelled keeps their history in the zone they were in, and DST is
  resolved for the actual instant. A session without a reported zone is
  counted in UTC only and reported as such; a zone is never guessed.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

#: Rollups read per SDK user id. A profile with more sessions than this per
#: user id in the window is reported as truncated, never silently complete.
SESSIONS_PER_USER_READ_LIMIT = 1000


@dataclass
class SessionRead:
    """Session rollups for one profile, with how complete the read was."""

    rows: list[dict] = field(default_factory=list)
    available: bool = True
    truncated: bool = False
    reason: Optional[str] = None
    user_id_count: int = 0


def _instant(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None  # an instant without an offset is not an instant
    return parsed.astimezone(timezone.utc)


async def read_entity_sessions(
    analytics: Any,
    tenant_id: str,
    entity_id: str,
    *,
    since: Optional[datetime] = None,
    per_user_limit: int = SESSIONS_PER_USER_READ_LIMIT,
    resolve_user_ids: Any = None,
) -> SessionRead:
    """Every session rollup of the SDK user ids that resolve to ``entity_id``.

    ``since`` keeps sessions whose first event is at or after it. Rows are
    returned most recently active first. Each user id is read up to
    ``per_user_limit`` rollups; hitting that bound marks the read truncated.
    """
    if analytics is None or not hasattr(analytics, "query_sessions"):
        return SessionRead(available=False, reason="session_rollups_unavailable")
    if resolve_user_ids is None:
        from identity.identity.profile_identity import resolved_sdk_user_ids as resolve_user_ids
    try:
        ids = await resolve_user_ids(tenant_id, entity_id)
    except Exception as exc:  # noqa: BLE001 - typed degradation, never a guess
        return SessionRead(available=False, reason=f"sdk_user_ids_{type(exc).__name__}")
    if not getattr(ids, "available", True):
        return SessionRead(available=False, reason=getattr(ids, "reason", None) or "sdk_user_ids_unavailable")
    user_ids = tuple(getattr(ids, "user_ids", ()) or ())
    read = SessionRead(truncated=bool(getattr(ids, "truncated", False)), user_id_count=len(user_ids))
    seen: set[str] = set()
    for user_id in user_ids:
        try:
            rows = await analytics.query_sessions(
                tenant_id, {"user_id": user_id}, limit=per_user_limit
            )
        except Exception as exc:  # noqa: BLE001
            return SessionRead(available=False, reason=f"session_rollups_{type(exc).__name__}")
        if len(rows) >= per_user_limit:
            read.truncated = True
        for row in rows:
            if not isinstance(row, dict) or row.get("tenant_id") not in (None, tenant_id):
                continue
            key = str(row.get("session_id") or row.get("id") or "")
            if not key or key in seen:
                continue
            first = _instant(row.get("first_seen_at"))
            if since is not None and (first is None or first < since):
                continue
            seen.add(key)
            read.rows.append(row)
    read.rows.sort(key=lambda r: r.get("last_seen_at") or "", reverse=True)
    return read


def _zone(zone_id: Any) -> Optional[ZoneInfo]:
    if not isinstance(zone_id, str) or not zone_id:
        return None
    from shared.temporal.zones import is_valid_iana_zone

    if not is_valid_iana_zone(zone_id):
        return None
    return ZoneInfo(zone_id)


def activity_heatmap(sessions: list[dict]) -> tuple[list[dict], dict]:
    """Weekday x hour activity cells and a summary, local and UTC.

    Each session counts its ``event_count`` (at least 1) at its first event.
    ``local`` cells use each session's own device zone; sessions without one
    are left out of the local cells and counted in ``local_coverage``. Peaks
    are taken from the hour totals summed over weekdays, never from one cell.
    """
    utc_cells: Counter = Counter()
    local_cells: Counter = Counter()
    utc_hours: Counter = Counter()
    local_hours: Counter = Counter()
    local_days: Counter = Counter()
    zones: Counter = Counter()
    sources: Counter = Counter()
    total = located = 0
    for row in sessions:
        first = _instant(row.get("first_seen_at"))
        if first is None:
            continue
        weight = row.get("event_count")
        weight = weight if isinstance(weight, int) and not isinstance(weight, bool) and weight > 0 else 1
        total += weight
        utc_cells[(WEEKDAYS[first.weekday()], first.hour)] += weight
        utc_hours[first.hour] += weight
        zone = _zone(row.get("device_timezone"))
        if zone is None:
            continue
        local = first.astimezone(zone)
        located += weight
        zones[row["device_timezone"]] += weight
        sources["device_reported"] += weight
        day = WEEKDAYS[local.weekday()]
        local_cells[(day, local.hour)] += weight
        local_hours[local.hour] += weight
        local_days[day] += weight

    def _peak(counter: Counter) -> Optional[Any]:
        if not counter:
            return None
        best = max(counter.values())
        return min(k for k, v in counter.items() if v == best)  # deterministic tie-break

    items = [
        {"basis": "utc", "day_of_week": day, "hour": hour, "activity_count": count}
        for (day, hour), count in sorted(utc_cells.items(), key=lambda kv: (WEEKDAYS.index(kv[0][0]), kv[0][1]))
    ] + [
        {"basis": "subject_local", "day_of_week": day, "hour": hour, "activity_count": count}
        for (day, hour), count in sorted(local_cells.items(), key=lambda kv: (WEEKDAYS.index(kv[0][0]), kv[0][1]))
    ]
    dominant = zones.most_common(1)[0][0] if zones else None
    summary = {
        "measure": "session_event_volume",
        "sample_size": total,
        "session_count": sum(1 for r in sessions if _instant(r.get("first_seen_at")) is not None),
        "peak_hour_utc": _peak(utc_hours),
        "peak_hour_local": _peak(local_hours),
        "peak_day_local": _peak(local_days),
        "timezone": dominant,
        "timezone_known": dominant is not None,
        "timezone_source": "device_reported" if dominant else None,
        "timezone_confidence": round(zones[dominant] / located, 4) if dominant else None,
        "timezones_observed": sorted(zones),
        "local_coverage": round(located / total, 4) if total else None,
        "aggregation_basis": "subject_local" if dominant else "utc",
    }
    return items, summary


def activity_totals(read: SessionRead, *, now: Optional[datetime] = None) -> dict[str, Any]:
    """Session-based activity totals for a profile summary.

    Counts come from session rollups: sessions and distinct active days (in
    UTC) whose first event is in the last 7 or 30 days, events in sessions of
    the last 30 days, mean session length, and first and last seen. When the
    rollups cannot be read every count is ``None`` (unknown), never 0; when the
    read was truncated ``complete`` is false and the counts are lower bounds.
    """
    from datetime import timedelta, timezone as _tz

    if not read.available:
        return {"available": False, "reason": read.reason or "session_rollups_unavailable",
                "sessions_7d": None, "sessions_30d": None, "active_days_30d": None,
                "events_30d": None, "avg_session_duration_ms": None,
                "first_seen_at": None, "last_seen_at": None, "basis": "session_rollups",
                "complete": False}
    now = now or datetime.now(_tz.utc)
    d7, d30 = now - timedelta(days=7), now - timedelta(days=30)
    starts = [(row, _instant(row.get("first_seen_at"))) for row in read.rows]
    in30 = [(row, t) for row, t in starts if t is not None and t >= d30]
    durations = [float(row["duration"]) for row in read.rows
                 if isinstance(row.get("duration"), (int, float)) and row["duration"] >= 0]
    seen = [t for _, t in starts if t is not None]
    last = [t for t in (_instant(r.get("last_seen_at")) for r in read.rows) if t is not None]
    return {
        "available": True,
        "sessions_7d": sum(1 for _, t in in30 if t >= d7),
        "sessions_30d": len(in30),
        "active_days_30d": len({t.date() for _, t in in30}),
        "events_30d": sum(int(row.get("event_count") or 0) for row, _ in in30),
        "avg_session_duration_ms": (sum(durations) / len(durations) * 1000.0) if durations else None,
        "first_seen_at": min(seen).isoformat() if seen and not read.truncated else None,
        "last_seen_at": max(last).isoformat() if last else None,
        "basis": "session_rollups",
        "active_day_zone": "UTC",
        "complete": not read.truncated,
    }
