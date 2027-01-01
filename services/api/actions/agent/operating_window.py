"""When a deployed agent is authorized to act: its declared operating window.

A deployment may declare the weekly hours it is expected to run, in one IANA
zone. An execution outside them is not proof of misuse (a backlog drains,
an operator runs it by hand), so it is surfaced as an inferred signal on the
agent, never blocked here. No window declared means the time is not judged.

Shape (normalized)::

    {"timezone": "America/New_York",
     "ranges": [{"days": ["mon", "tue"], "start": "09:00", "end": "17:00"}]}

``end`` at or before ``start`` crosses midnight: the range belongs to the
day it starts on. ``start == end`` is the whole day.
"""

from __future__ import annotations

import re
from datetime import datetime, time, timedelta
from typing import Any, Mapping, Optional
from zoneinfo import ZoneInfo

from shared.temporal.instant import assume_utc

DAYS: tuple[str, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
MAX_RANGES = 14
_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def _hhmm(value: Any, field: str) -> str:
    text = value.strip() if isinstance(value, str) else ""
    if not _HHMM.match(text):
        raise ValueError(f"operating window {field} must be HH:MM (24-hour)")
    return text


def normalize_operating_window(value: Any) -> Optional[dict[str, Any]]:
    """Validate and normalize a declared window; ``None`` stays undeclared."""
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise ValueError("operating window must be an object")
    zone = value.get("timezone")
    if not isinstance(zone, str) or not zone.strip():
        raise ValueError("operating window needs an IANA timezone")
    try:
        ZoneInfo(zone.strip())
    except Exception as exc:  # noqa: BLE001 - unknown or malformed zone
        raise ValueError("operating window timezone must be an IANA zone") from exc
    ranges = value.get("ranges")
    if not isinstance(ranges, list) or not ranges:
        raise ValueError("operating window needs at least one range")
    if len(ranges) > MAX_RANGES:
        raise ValueError(f"operating window allows at most {MAX_RANGES} ranges")
    out: list[dict[str, Any]] = []
    for entry in ranges:
        if not isinstance(entry, Mapping):
            raise ValueError("operating window range must be an object")
        days = entry.get("days")
        if not isinstance(days, list) or not days:
            raise ValueError("operating window range needs days")
        normalized_days = []
        for day in days:
            key = day.strip().lower()[:3] if isinstance(day, str) else ""
            if key not in DAYS:
                raise ValueError("operating window days must be mon..sun")
            if key not in normalized_days:
                normalized_days.append(key)
        out.append({
            "days": sorted(normalized_days, key=DAYS.index),
            "start": _hhmm(entry.get("start"), "start"),
            "end": _hhmm(entry.get("end"), "end"),
        })
    return {"timezone": zone.strip(), "ranges": out}


def _clock(text: str) -> time:
    hour, minute = text.split(":")
    return time(int(hour), int(minute))


def within_operating_window(window: Mapping[str, Any], instant: datetime) -> bool:
    """Whether ``instant`` falls inside the (normalized) window."""
    if instant.tzinfo is None:
        instant = assume_utc(instant)
    zone = ZoneInfo(window["timezone"])
    local = instant.astimezone(zone)
    # A range that crosses midnight belongs to its start day, so also look at
    # yesterday's ranges that run into today.
    for offset in (0, -1):
        day = (local + timedelta(days=offset)).date()
        day_key = DAYS[day.weekday()]
        for entry in window["ranges"]:
            if day_key not in entry["days"]:
                continue
            start, end = _clock(entry["start"]), _clock(entry["end"])
            opened = datetime.combine(day, start, tzinfo=zone)
            if end > start:
                closed = datetime.combine(day, end, tzinfo=zone)
            else:  # crosses midnight, or the whole day when equal
                closed = datetime.combine(day + timedelta(days=1), end, tzinfo=zone)
            if opened <= local < closed:
                return True
    return False


__all__ = ["DAYS", "MAX_RANGES", "normalize_operating_window", "within_operating_window"]
