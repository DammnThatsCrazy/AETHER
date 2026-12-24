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

A tenant may exempt more (``quiet_hours_exemptions``: ``{"severities":
[...], "channels": [...]}``), for example ``P1`` or a paging channel. The two
defaults are a floor: no setting can hold a ``P0`` or a webhook.

The digest (``digest``: ``{"enabled", "frequency": "daily"|"weekly",
"send_time": "HH:MM", "day"}``) holds non-urgent notifications (``P3`` and
``info``) to a person until the next send time after they were queued, in
the same zone, so they arrive together. Weekly digests go out on ``day``
(a weekday name, default Monday). The same exemptions apply.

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
DIGEST_SEVERITIES = frozenset({"P3", "INFO"})
DEFAULT_ZONE = "UTC"
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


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


def exemptions(config: Any) -> tuple[frozenset[str], frozenset[str]]:
    """(severities, channels) that pass quiet hours and the digest: the floor plus the tenant's own."""
    extra = _field(config, "quiet_hours_exemptions") or {}
    severities, channels = set(QUIET_HOURS_EXEMPT_SEVERITIES), set(MACHINE_CHANNELS)
    if isinstance(extra, Mapping):
        severities |= {str(v).upper() for v in extra.get("severities") or () if isinstance(v, str)}
        channels |= {str(v).lower() for v in extra.get("channels") or () if isinstance(v, str)}
    return frozenset(severities), frozenset(channels)


def _zone(config: Any, own: Mapping) -> Any:
    return own.get("timezone") or _field(config, "timezone") or DEFAULT_ZONE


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
    exempt_severities, exempt_channels = exemptions(config)
    if str(severity).upper() in exempt_severities:
        return QuietHoursDecision(reason="exempt_severity")
    if str(channel).lower() in exempt_channels:
        return QuietHoursDecision(reason="machine_channel" if str(channel).lower() in MACHINE_CHANNELS else "exempt_channel")

    start, end = _parse_hhmm(window.get("start")), _parse_hhmm(window.get("end"))
    zone_id = _zone(config, window)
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


def evaluate_digest(
    config: Any,
    *,
    severity: str,
    channel: str,
    queued_at: Any,
    now: datetime,
) -> QuietHoursDecision:
    """Hold a non-urgent notification to the first digest send time at or after it was queued.

    Measured from ``queued_at``, so a job is held once and released at its
    digest time, not pushed on to the following one when it is looked at
    again. Unreadable settings, or an unknown queue time, deliver now.
    """
    digest = _field(config, "digest") or {}
    if not isinstance(digest, Mapping) or not digest.get("enabled"):
        return QuietHoursDecision(reason="no_digest")
    if str(severity).upper() not in DIGEST_SEVERITIES:
        return QuietHoursDecision(reason="not_digested_severity")
    exempt_severities, exempt_channels = exemptions(config)
    if str(severity).upper() in exempt_severities:
        return QuietHoursDecision(reason="exempt_severity")
    if str(channel).lower() in exempt_channels:
        return QuietHoursDecision(reason="machine_channel" if str(channel).lower() in MACHINE_CHANNELS else "exempt_channel")

    send_at = _parse_hhmm(digest.get("send_time"))
    zone_id = _zone(config, digest)
    frequency = str(digest.get("frequency") or "daily").lower()
    day = str(digest.get("day") or "monday").lower()
    if send_at is None or not is_valid_iana_zone(zone_id) or frequency not in ("daily", "weekly") or day not in WEEKDAYS:
        return QuietHoursDecision(reason="invalid_config", zone=zone_id if isinstance(zone_id, str) else None)
    try:
        queued = ensure_aware_utc(datetime.fromisoformat(str(queued_at).replace("Z", "+00:00")))
    except (TypeError, ValueError, TemporalError):
        return QuietHoursDecision(reason="unknown_queue_time", zone=zone_id)

    local_day = queued.astimezone(require_valid_zone(zone_id)).date()
    send_time_at: Optional[datetime] = None
    for offset in range(0, 9):
        day_ = local_day + timedelta(days=offset)
        if frequency == "weekly" and WEEKDAYS[day_.weekday()] != day:
            continue
        try:
            candidate = resolve_local_datetime(datetime.combine(day_, send_at), zone_id)
        except TemporalError:
            return QuietHoursDecision(reason="invalid_config", zone=zone_id)
        if candidate >= queued:
            send_time_at = candidate
            break
    if send_time_at is None:
        return QuietHoursDecision(reason="invalid_config", zone=zone_id)
    if ensure_aware_utc(now) >= send_time_at:
        return QuietHoursDecision(reason="digest_due", zone=zone_id)
    return QuietHoursDecision(reason="digest", hold_until=send_time_at, zone=zone_id)
