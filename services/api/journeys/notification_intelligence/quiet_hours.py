"""Quiet hours: when a notification may reach a person.

A tenant's ``quiet_hours`` (``{"start": "HH:MM", "end": "HH:MM"}``, optionally
with its own ``timezone``) is a daily local wall-clock window in the tenant's
IANA zone (``quiet_hours.timezone``, else ``config.timezone``, else ``UTC`` —
the zone the settings page shows by default). A window whose end is not after
its start crosses midnight (22:00-07:00). Local times resolve through
``shared.temporal`` so DST gaps and overlaps land on exact instants.

The delivery worker asks this module just before it dispatches a notification
job, so the tenant's current settings decide, not the ones in force when the
job was queued. Inside the window the job is held until the window ends;
nothing is dropped.

Two things pass through a quiet window on purpose:

- ``P0`` notifications (the emergency tier), and
- machine channels (``webhook``): an integration endpoint, not a person.

A window that cannot be read (malformed times, an invalid zone) does not hold
anything: holding on a setting nobody can interpret could delay a notification
forever. The decision says ``invalid_config`` so the caller can log it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Any, Mapping, Optional

from shared.temporal.instant import TemporalError, ensure_aware_utc
from shared.temporal.windows import resolve_local_datetime
from shared.temporal.zones import is_valid_iana_zone, require_valid_zone

QUIET_HOURS_EXEMPT_SEVERITIES = frozenset({"P0"})
MACHINE_CHANNELS = frozenset({"webhook"})
DEFAULT_ZONE = "UTC"


@dataclass(frozen=True)
class QuietHoursDecision:
    """``hold_until`` is the UTC instant the window ends, or None to deliver now."""

    reason: str
    hold_until: Optional[datetime] = None
    zone: Optional[str] = None

    @property
    def held(self) -> bool:
        return self.hold_until is not None


def _parse_hhmm(value: Any) -> Optional[time]:
    if not isinstance(value, str):
        return None
    parts = value.strip().split(":")
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        return None
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return time(hour, minute)


def _field(config: Any, name: str) -> Any:
    if isinstance(config, Mapping):
        return config.get(name)
    return getattr(config, name, None)


def evaluate_quiet_hours(
    config: Any,
    *,
    severity: str,
    channel: str,
    now: datetime,
) -> QuietHoursDecision:
    """Decide whether a notification for ``channel`` may be delivered at ``now``."""
    window = _field(config, "quiet_hours") or {}
    if not isinstance(window, Mapping) or not window.get("start") or not window.get("end"):
        return QuietHoursDecision(reason="no_quiet_hours")
    if str(severity).upper() in QUIET_HOURS_EXEMPT_SEVERITIES:
        return QuietHoursDecision(reason="exempt_severity")
    if str(channel).lower() in MACHINE_CHANNELS:
        return QuietHoursDecision(reason="machine_channel")

    start, end = _parse_hhmm(window.get("start")), _parse_hhmm(window.get("end"))
    zone_id = window.get("timezone") or _field(config, "timezone") or DEFAULT_ZONE
    if start is None or end is None or not is_valid_iana_zone(zone_id):
        return QuietHoursDecision(reason="invalid_config", zone=zone_id if isinstance(zone_id, str) else None)
    if start == end:
        return QuietHoursDecision(reason="no_quiet_hours", zone=zone_id)

    instant = ensure_aware_utc(now)
    local_day = instant.astimezone(require_valid_zone(zone_id)).date()
    crosses_midnight = end <= start
    # The window that contains ``now`` started today or, if it crosses
    # midnight, possibly yesterday.
    for day in (local_day - timedelta(days=1), local_day):
        end_day = day + timedelta(days=1) if crosses_midnight else day
        try:
            opens = resolve_local_datetime(datetime.combine(day, start), zone_id)
            closes = resolve_local_datetime(datetime.combine(end_day, end), zone_id)
        except TemporalError:
            return QuietHoursDecision(reason="invalid_config", zone=zone_id)
        if opens <= instant < closes:
            return QuietHoursDecision(reason="quiet_hours", hold_until=closes, zone=zone_id)
    return QuietHoursDecision(reason="outside_quiet_hours", zone=zone_id)
