"""Response deadlines for data subject requests.

Each request gets a deadline when it is submitted, from the law the tenant
names for it:

- GDPR and UK GDPR: one calendar month (Art. 12(3)), extendable once by up to
  two further months when the request is complex or numerous, with the
  subject told why within the first month;
- CCPA/CPRA: 45 days, extendable once by 45 more;
- LGPD: 15 days for access requests (Art. 19(II)); other LGPD request types
  use the GDPR month, which is the shortest general deadline here.

A request with no jurisdiction gets the shortest applicable deadline (one
calendar month), so an unknown law never makes a request look less urgent
than it is. This module does not decide what the law requires of a tenant;
it keeps the clock honest so no request is forgotten.
"""
from __future__ import annotations

import calendar
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

#: Answered requests. A ``failed`` erasure attempt is not among them: the job is
#: retried (or waits for an operator), so the request stays on the clock.
TERMINAL_STATUSES = frozenset({"completed", "rejected"})

#: jurisdiction -> (base rule, extension rule). A rule is ("months", n) or ("days", n).
_RULES: dict[str, tuple[tuple[str, int], tuple[str, int]]] = {
    "GDPR": (("months", 1), ("months", 2)),
    "UK_GDPR": (("months", 1), ("months", 2)),
    "CCPA": (("days", 45), ("days", 45)),
    "CPRA": (("days", 45), ("days", 45)),
    "LGPD": (("months", 1), ("months", 0)),
}
_DEFAULT = "GDPR"


def normalize_jurisdiction(value: Optional[str]) -> str:
    key = (value or "").strip().upper().replace(" ", "_").replace("-", "_")
    if key in ("CCPA/CPRA", "CCPA_CPRA"):
        key = "CCPA"
    return key if key in _RULES else _DEFAULT


def _add(start: datetime, rule: tuple[str, int]) -> datetime:
    unit, n = rule
    if unit == "days":
        return start + timedelta(days=n)
    month = start.month - 1 + n
    year = start.year + month // 12
    month = month % 12 + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return start.replace(year=year, month=month, day=day)


def _parse(value: str) -> datetime:
    """A stored DSR instant as aware UTC (naive legacy values are UTC).

    Uses the temporal kernel's sanctioned lenient rule; an unreadable value
    still raises, as before, rather than silently moving a legal deadline.
    """
    from shared.temporal.instant import coerce_utc_lenient

    at = coerce_utc_lenient(value)
    if at is None:
        raise ValueError(f"invalid DSR instant: {value!r}")
    return at


def initial_deadline(submitted_at: str, jurisdiction: Optional[str], request_type: str) -> dict[str, Any]:
    law = normalize_jurisdiction(jurisdiction)
    rule = _RULES[law][0]
    if law == "LGPD" and request_type == "access":
        rule = ("days", 15)
    deadline = _add(_parse(submitted_at), rule)
    return {
        "deadline": deadline.isoformat(),
        "deadline_basis": {
            "jurisdiction": law,
            "stated_jurisdiction": jurisdiction,
            "rule": f"{rule[1]} {rule[0]}",
            "extended": False,
        },
    }


def extension(dsr: dict[str, Any]) -> dict[str, Any]:
    """The extended deadline, or ValueError when no extension is allowed."""
    basis = dsr.get("deadline_basis") or {}
    if basis.get("extended"):
        raise ValueError("the deadline was already extended once")
    if dsr.get("status") in TERMINAL_STATUSES:
        raise ValueError("the request is already closed")
    law = normalize_jurisdiction(basis.get("jurisdiction"))
    rule = _RULES[law][1]
    if rule[1] == 0:
        raise ValueError(f"{law} allows no extension")
    if not dsr.get("deadline"):
        raise ValueError("the request has no deadline to extend")
    if _parse(dsr["deadline"]) < datetime.now(timezone.utc):
        raise ValueError("the deadline has passed; an extension must be given before it")
    new = _add(_parse(dsr["deadline"]), rule)
    return {
        "deadline": new.isoformat(),
        "deadline_basis": {**basis, "extended": True, "extension_rule": f"{rule[1]} {rule[0]}"},
    }


def annotate(dsr: dict[str, Any], now: Optional[datetime] = None) -> dict[str, Any]:
    """Add ``overdue`` and ``days_remaining`` for a reader; the row is not changed."""
    now = now or datetime.now(timezone.utc)
    out = dict(dsr)
    deadline = dsr.get("deadline")
    if not deadline:
        # Requests from before deadlines existed: the clock is unknown, which is
        # itself a finding, so it is shown rather than hidden.
        out["overdue"] = None
        out["days_remaining"] = None
        return out
    remaining = _parse(deadline) - now
    closed = dsr.get("status") in TERMINAL_STATUSES
    out["days_remaining"] = None if closed else remaining.days
    out["overdue"] = False if closed else remaining.total_seconds() < 0
    return out
