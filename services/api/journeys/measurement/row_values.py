"""Values read from measurement rows, and how a list of them is paged."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Iterable, Mapping, Optional, Union
from uuid import UUID

from shared.common.common import BadRequestError

_EARLIEST = datetime.min.replace(tzinfo=timezone.utc)


def to_decimal(value: Any) -> Optional[Decimal]:
    """Read through ``str``, so a float never brings its binary rounding along."""
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except ArithmeticError:
        return None


def parse_ts(value: Any) -> Optional[datetime]:
    """An instant, or None when there is none to read. Never a made-up one."""
    if value is None:
        return None
    if not isinstance(value, datetime):
        try:
            value = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def query_ts(name: str, value: Optional[str]) -> Optional[datetime]:
    """A time a caller asked for. An unreadable one is their error, not "no filter"."""
    if not value:
        return None
    parsed = parse_ts(value)
    if parsed is None:
        raise BadRequestError(f"{name} is not an ISO date or time")
    return parsed


def uuid_or_none(value: Any) -> Optional[UUID]:
    try:
        return UUID(str(value))
    except ValueError:
        return None


# ── Paging ───────────────────────────────────────────────────────────────────
# A page ends at a time and a record ID. The time alone is not enough: every
# other record that shares it would be skipped.


TimeColumn = Union[str, tuple[str, ...]]  # several: the first that has a value


def _position_time(row: Mapping[str, Any], column: TimeColumn) -> Optional[datetime]:
    columns = (column,) if isinstance(column, str) else column
    return next((at for name in columns if (at := parse_ts(row.get(name)))), None)


def page_cursor(row: Mapping[str, Any], time_column: TimeColumn, id_column: str) -> str:
    at = _position_time(row, time_column)
    if at is None:
        raise ValueError(f"a listed record has no {time_column}")
    return f"{at.isoformat()}|{row[id_column]}"


def next_page_cursor(rows: list[dict[str, Any]], limit: int, time_column: TimeColumn, id_column: str) -> Optional[str]:
    """Where the next page starts, or None when this one was not full."""
    return page_cursor(rows[-1], time_column, id_column) if rows and len(rows) >= limit else None


def read_page_cursor(cursor: str) -> tuple[datetime, UUID]:
    raw_at, _, raw_id = cursor.partition("|")
    at, record_id = parse_ts(raw_at), uuid_or_none(raw_id)
    if at is None or record_id is None:
        raise BadRequestError("the page cursor cannot be read")
    return at, record_id


def local_page(
    rows: Iterable[dict[str, Any]], time_column: TimeColumn, id_column: str, *,
    limit: int, cursor: Optional[str], newest_first: bool = False,
) -> list[dict[str, Any]]:
    """The in-memory stores' page, in the same order and with the same cursor as SQL."""
    def position(row: dict[str, Any]) -> tuple[datetime, str]:
        return _position_time(row, time_column) or _EARLIEST, str(row.get(id_column, ""))

    ordered = sorted(rows, key=position, reverse=newest_first)
    if cursor:
        at, record_id = read_page_cursor(cursor)
        after = (at, str(record_id))
        ordered = [r for r in ordered if (position(r) < after if newest_first else position(r) > after)]
    return ordered[:limit]
