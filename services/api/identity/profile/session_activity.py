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


def _count(row: dict, key: str) -> int:
    value = row.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def non_person_event_count(row: dict) -> int:
    """Events in a session that are not verifiably the person's.

    Those a validated agent performed (``automated_event_count``) and those a
    client attributed to an agent the registry did not validate
    (``unknown_actor_event_count``, ``shared.activity.actor``).
    """
    return _count(row, "automated_event_count") + _count(row, "unknown_actor_event_count")


def person_event_weight(row: dict) -> int:
    """Events in a session that the person did: all events less the others.

    A session filled entirely by agents (validated or only claimed) weighs 0;
    a session from before the counts existed weighs its whole ``event_count``
    (at least 1), as before.
    """
    weight = row.get("event_count")
    weight = weight if isinstance(weight, int) and not isinstance(weight, bool) and weight > 0 else 1
    others = non_person_event_count(row)
    return max(weight - others, 0) if others else weight


def person_session_start_and_zone(row: dict) -> tuple[Optional[datetime], Optional[str]]:
    """When the person's own activity in a session began, and its zone.

    In a session an agent also acted in (or claimed to), ``first_seen_at``
    and ``device_timezone`` may be the agent's, so the person-only
    ``person_first_seen_at`` / ``person_device_timezone`` are read instead.
    A session without them (or from before those fields existed) reads its
    plain fields, as before.
    """
    if non_person_event_count(row):
        return _instant(row.get("person_first_seen_at")), row.get("person_device_timezone")
    return _instant(row.get("first_seen_at")), row.get("device_timezone")


def person_last_activity(row: dict) -> Optional[datetime]:
    """When the person's own activity in a session last happened.

    ``person_last_seen_at`` for a session agents also acted in; a session
    that holds only person events reads ``last_seen_at``. A session with
    agent events but no person-only field (written before it existed) has no
    known last person activity, and returns its ``last_seen_at`` so a check
    for inactivity never treats it as quiet.
    """
    if non_person_event_count(row):
        return _instant(row.get("person_last_seen_at")) or _instant(row.get("last_seen_at"))
    return _instant(row.get("last_seen_at")) or _instant(row.get("first_seen_at"))


def person_events_since(rows: list[dict], cutoff: datetime) -> int:
    """The person's own events in sessions whose person activity reached ``cutoff``.

    A session counts by its last person event, not its start, so a session
    that began before the cutoff cannot hide recent human activity.
    """
    return sum(person_event_weight(row) for row in rows
               if (at := person_last_activity(row)) is not None and at >= cutoff)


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
    total = located = automated_sessions = 0
    automated_events = unknown_actor_events = 0
    for row in sessions:
        unknown_actor_events += _count(row, "unknown_actor_event_count")
        automated = row.get("automated_event_count")
        if isinstance(automated, int) and not isinstance(automated, bool) and automated > 0:
            automated_events += automated
        weight = person_event_weight(row)
        if weight == 0:
            if _instant(row.get("first_seen_at")) is not None:
                automated_sessions += 1
            continue
        first, zone_id = person_session_start_and_zone(row)
        if first is None:
            continue
        total += weight
        utc_cells[(WEEKDAYS[first.weekday()], first.hour)] += weight
        utc_hours[first.hour] += weight
        zone = _zone(zone_id)
        if zone is None:
            continue
        local = first.astimezone(zone)
        located += weight
        zones[zone_id] += weight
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
        # Agent-performed events are left out of the person's pattern.
        "excluded_automated_events": automated_events,
        "excluded_automated_sessions": automated_sessions,
        # Events a client attributed to an agent the registry did not
        # validate: neither the person's nor a known agent's, so left out too.
        "excluded_unknown_actor_events": unknown_actor_events,
        "actor_basis": "person_events_only",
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
        # Of those, events a validated agent performed (actor block); the
        # person's own are the difference.
        "automated_events_30d": sum(int(row.get("automated_event_count") or 0) for row, _ in in30),
        "unknown_actor_events_30d": sum(_count(row, "unknown_actor_event_count") for row, _ in in30),
        "avg_session_duration_ms": (sum(durations) / len(durations) * 1000.0) if durations else None,
        "first_seen_at": min(seen).isoformat() if seen and not read.truncated else None,
        "last_seen_at": max(last).isoformat() if last else None,
        "basis": "session_rollups",
        "active_day_zone": "UTC",
        "complete": not read.truncated,
    }


#: Routine reading: an earlier baseline compared with the most recent days.
ROUTINE_BASELINE_DAYS = 90
ROUTINE_RECENT_DAYS = 14
#: A local slot is routine when the person was active in it in this many
#: distinct weeks of the baseline.
ROUTINE_MIN_WEEKS = 3
#: Recent share inside the routine has to fall by this much to be a shift.
ROUTINE_SHIFT_DROP = 0.3


def routine_profile(sessions: list[dict], *, now: Optional[datetime] = None) -> dict[str, Any]:
    """The person's established local routine and whether recent activity left it.

    Only the person's own events count (``person_event_weight``), each in its
    session's own device zone; sessions without a zone are left out. A slot is
    (weekday or weekend, local hour). It is routine when it held activity in
    at least ``ROUTINE_MIN_WEEKS`` distinct weeks of the baseline (the days
    before the recent window). The change compares how much of the person's
    activity falls inside routine slots, baseline against recent.
    """
    from datetime import timedelta, timezone as _tz

    now = (now or datetime.now(_tz.utc)).astimezone(_tz.utc)
    recent_from = now - timedelta(days=ROUTINE_RECENT_DAYS)
    baseline_from = now - timedelta(days=ROUTINE_BASELINE_DAYS)
    slot_weeks: dict[tuple[str, int], set] = {}
    baseline_slots: Counter = Counter()
    recent_slots: Counter = Counter()
    baseline_weeks: set = set()
    for row in sessions:
        first, zone_id = person_session_start_and_zone(row)
        zone = _zone(zone_id)
        weight = person_event_weight(row)
        if first is None or zone is None or weight == 0 or first < baseline_from or first > now:
            continue
        local = first.astimezone(zone)
        slot = ("weekend" if local.weekday() >= 5 else "weekday", local.hour)
        if first >= recent_from:
            recent_slots[slot] += weight
        else:
            week = local.isocalendar()[:2]
            baseline_weeks.add(week)
            slot_weeks.setdefault(slot, set()).add(week)
            baseline_slots[slot] += weight
    routine = sorted(
        (slot for slot, weeks in slot_weeks.items() if len(weeks) >= ROUTINE_MIN_WEEKS),
        key=lambda s: (s[0], s[1]),
    )
    base: dict[str, Any] = {
        "basis": "person_events_in_device_local_time",
        "engagement_windows": [],
        "baseline_days": ROUTINE_BASELINE_DAYS - ROUTINE_RECENT_DAYS,
        "recent_days": ROUTINE_RECENT_DAYS,
        "baseline_weeks_observed": len(baseline_weeks),
        "routine_slots": [{"day_type": d, "hour_local": h, "weeks_active": len(slot_weeks[(d, h)])}
                          for d, h in routine],
        "evaluated_at": now.isoformat(),
    }
    if len(baseline_weeks) < ROUTINE_MIN_WEEKS or not routine:
        return {**base, "state": "insufficient_history", "change": None,
                "baseline_in_routine_share": None, "recent_in_routine_share": None}
    in_routine = set(routine)

    def _share(counter: Counter) -> Optional[float]:
        total = sum(counter.values())
        return round(sum(v for k, v in counter.items() if k in in_routine) / total, 4) if total else None

    baseline_share, recent_share = _share(baseline_slots), _share(recent_slots)
    if recent_share is None:
        change = "no_recent_activity"
    elif baseline_share is not None and baseline_share - recent_share >= ROUTINE_SHIFT_DROP:
        change = "shifted"
    else:
        change = "consistent"
    # Forecast the next recurring hour by distinct active weeks. A burst
    # within a single week cannot establish a weekly pattern.
    if change == "consistent":
        ranked = sorted(in_routine.intersection(recent_slots),
                        key=lambda slot: (-len(slot_weeks[slot]), -recent_slots[slot], slot))
        base["engagement_windows"] = [
            {"day_type": slot[0], "start_hour_local": slot[1], "duration_minutes": 60,
             "method": "weekly_recurrence", "claim_state": "inferred",
             "active_week_share": round(len(slot_weeks[slot]) / len(baseline_weeks), 4)}
            for slot in ranked[:3]
        ]
    return {**base, "state": "established", "change": change,
            "baseline_in_routine_share": baseline_share, "recent_in_routine_share": recent_share}
