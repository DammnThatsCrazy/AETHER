"""Values read from managed-integration rows."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Optional

from shared.temporal.instant import coerce_utc_lenient


def parse_ts(raw: Any) -> Optional[datetime]:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, datetime):
        return coerce_utc_lenient(raw) or raw
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def iso(raw: Any) -> Optional[str]:
    dt = parse_ts(raw)
    return dt.isoformat() if dt is not None else None


def parse_json(value: Any, *, unreadable: Any) -> Any:
    """A stored JSON value: a list when absent, ``unreadable`` when it is not JSON."""
    if value is None:
        return []
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return unreadable
    return value


def rowcount(result: Any) -> int:
    """asyncpg's ``execute`` answers with a status string; its last word is the count."""
    try:
        return int(str(result).split()[-1])
    except (ValueError, IndexError):
        return 0
