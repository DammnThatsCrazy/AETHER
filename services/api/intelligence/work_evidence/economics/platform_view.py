"""A fourth reader: a wallet or agent platform checking its own records (EC-09).

It asks one thing of each source. Do the permission, the limit and the ending of
that permission all survive where the money is? A permission that ended in one
place and still opens an account in another is worth a look.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any, Iterable, Mapping, Optional

from ..contracts import iso, parse_time
from .accounts import SPEND_ROLES
from .contracts import SUPPORTED, Mandate
from .engine import Cut
from .lenses import scope_keys
from .limits import limits


def platform(cut: Cut, scope: str, *, now: datetime,
             feeds: Optional[Mapping[str, Mapping[str, Any]]] = None) -> dict[str, Any]:
    keys, feeds = scope_keys(cut, scope), feeds or {}
    mandates = {k: cut.mandates[k] for k in sorted(keys)}
    ruled = {r["mandate"]: r for r in limits(cut, now=now)}
    links = [x for x in cut.account_links if x.mandate in keys]
    of: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for kind, rows in (("permissions", mandates.values()), ("accounts", links),
                       ("payments", (x.record for x in cut.lines if x.record.mandate in keys)),
                       ("decisions", _decisions(cut, keys))):
        for row in rows:
            of[row.source_system][kind] += 1
            of[row.source_system]["only_claimed"] += row.verification not in SUPPORTED
    permissions = [_permission(cut, key, m, ruled.get(key), now) for key, m in mandates.items()]
    return {
        "scope": scope, "mandates": sorted(keys), "unit": cut.unit, "decimals": cut.decimals, "now": iso(now),
        "sources": [{"source_system": s, **{k: n[k] for k in ("permissions", "accounts", "payments", "decisions",
                                                             "only_claimed")},
                     "last_seen": feeds.get(s, {}).get("last_seen"), "recent": feeds.get(s, {}).get("healthy")}
                    for s, n in sorted(of.items())],
        "permissions": permissions,
        "totals": {"permissions": len(permissions),
                   "with_a_rule_version": sum(p["policy_version"] is not None for p in permissions),
                   "with_a_limit": sum(p["has_limit"] for p in permissions),
                   "ended": sum(p["ended_at"] is not None for p in permissions),
                   "ended_and_still_open_elsewhere": sum(bool(p["still_open"]) for p in permissions)},
    }


def _decisions(cut: Cut, keys: Iterable[str]) -> list[Any]:
    mine = {x.operation for x in cut.lines if x.record.mandate in set(keys)}
    return [d for d in cut.decisions if d.operation in mine]


def _permission(cut: Cut, key: str, m: Mandate, rule: Optional[Mapping[str, Any]], now: datetime) -> dict[str, Any]:
    ends = [parse_time(t, "end") for t in (m.valid_to, m.revoked_at) if t]
    ended = min(ends, default=None)
    if ended and ended > now:
        ended = None
    still = [{"account_ref": x.account_ref, "network": x.network, "role": x.role, "source_system": x.source_system}
             for x in cut.account_links if ended and x.mandate == key and x.verification in SUPPORTED
             and x.role in SPEND_ROLES and all(now < parse_time(t, "end") for t in (x.valid_to, x.withdrawn_at) if t)]
    delays = [parse_time(x.withdrawn_at, "withdrawn") - ended for x in cut.account_links
              if ended and x.mandate == key and x.withdrawn_at]
    return {
        "mandate": key, "actor_ref": m.actor_ref, "source_system": m.source_system, "policy_version": m.policy_version,
        "has_limit": rule is not None, "breaches": len(rule["breaches"]) if rule else 0,
        "ended_at": iso(ended) if ended else None, "still_open": still,
        "slowest_close_minutes": max(max(delays, default=timedelta(0)) // timedelta(minutes=1), 0) if delays else None,
        "text": "This permission ended, and an account still lists it as open." if still
        else "This permission ended, and no account lists it as open." if ended else "This permission is running."
        if parse_time(m.valid_from, "from") <= now else "This permission has not started.",
    }


__all__ = ["platform"]
