"""Tenant place summary over governed location facts, with suppression (C3).

Serves ``/v1/geo/summary`` and ``/v1/geo/entities`` from the location store
(the read model the location authority writes) instead of the old
"not provisioned" stub. Every count is distinct subjects. A bucket below the
minimum group size reads ``suppressed``, never zero, and its members are never
listed. When several roles are mixed, the strictest role floor applies.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from graph.geo.location_authority import freshness_state
from graph.geo.location_facts import LOCATION_FACT_ACTIVE, LocationFactRepository, location_fact_repo
from graph.geo.location_policy import (
    TenantLocationPolicy,
    TenantLocationPolicyRepository,
    suppression_threshold,
)
from shared.common.common import utc_now

LEVELS = ("global", "country", "admin_region", "city")
# The web geo page drills global -> country -> state -> metro -> city.
_LEVEL_ALIASES = {"state": "admin_region", "region": "admin_region", "metro": "city"}


def normalize_level(level: Optional[str]) -> str:
    value = _LEVEL_ALIASES.get(level or "global", level or "global")
    if value not in LEVELS:
        raise ValueError(f"level must be one of global, country, state, metro, city")
    return value
_SCAN_LIMIT = 100_000
_WINDOW = re.compile(r"^(\d{1,4})d$")


def _since(window: Optional[str]) -> Optional[datetime]:
    match = _WINDOW.match(window or "")
    return utc_now() - timedelta(days=int(match.group(1))) if match else None


def _seen_at(row: dict) -> Optional[datetime]:
    raw = row.get("last_recorded_at") or row.get("observed_at") or row.get("first_recorded_at")
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _region_chain(region: dict) -> dict[str, Optional[str]]:
    """country / admin_region / city ids a stored region sits under."""
    rid = region.get("region_id") or ""
    rtype = region.get("region_type")
    country = region.get("country_code")
    parent = region.get("parent_region_id")
    chain: dict[str, Optional[str]] = {
        "country": f"geo:country:{country}" if country else None,
        "admin_region": None,
        "city": None,
    }
    if rtype == "admin_region":
        chain["admin_region"] = rid
    elif rtype in ("city", "metro_area"):
        chain["city"] = rid
        if parent and parent.startswith("geo:admin_region:"):
            chain["admin_region"] = parent
    return chain


def _in_scope(chain: dict, level: str, geo_id: Optional[str]) -> bool:
    if level == "global":
        return True
    return chain.get(level) == geo_id


def _child_key(chain: dict, level: str, geo_id: Optional[str]) -> Optional[str]:
    if level == "global":
        return chain["country"]
    if level == "country":
        if chain["country"] != geo_id:
            return None
        return chain["admin_region"] or chain["city"]
    if level == "admin_region":
        return chain["city"] if chain["admin_region"] == geo_id else None
    return None


async def _active_rows(store: LocationFactRepository, tenant_id: str, role: Optional[str],
                       window: Optional[str]) -> tuple[list[dict], bool]:
    filters: dict[str, Any] = {"tenant_id": tenant_id, "lifecycle_state": LOCATION_FACT_ACTIVE}
    if role:
        filters["role"] = role
    rows = await store.find_many(filters=filters, limit=_SCAN_LIMIT)
    since = _since(window)
    if since is not None:
        rows = [r for r in rows if (_seen_at(r) or since) >= since]
    return rows, len(rows) >= _SCAN_LIMIT


def _strictest_k(roles: set[str], tenant_subjects: int, policy: TenantLocationPolicy) -> int:
    return max((suppression_threshold(r, tenant_subjects, policy) for r in roles or {None}),
               default=suppression_threshold(None, tenant_subjects, policy))


async def place_summary(
    tenant_id: str,
    *,
    level: str = "global",
    geo_id: Optional[str] = None,
    role: Optional[str] = None,
    window: Optional[str] = None,
    store: Optional[LocationFactRepository] = None,
    policies: Optional[TenantLocationPolicyRepository] = None,
) -> dict[str, Any]:
    level = normalize_level(level)
    store = store or location_fact_repo
    policy = await (policies or TenantLocationPolicyRepository()).for_tenant(tenant_id)
    rows, truncated = await _active_rows(store, tenant_id, role, window)

    tenant_subjects = len({r.get("subject_id") for r in rows if r.get("subject_id")})
    members: dict[str, set[str]] = defaultdict(set)
    names: dict[str, str] = {}
    scope_subjects: set[str] = set()
    roles: set[str] = set()
    for row in rows:
        region = row.get("region") or {}
        subject = row.get("subject_id")
        if not region or not subject:
            continue
        chain = _region_chain(region)
        if not _in_scope(chain, level, geo_id):
            continue
        scope_subjects.add(subject)
        roles.add(str(row.get("role") or ""))
        key = _child_key(chain, level, geo_id)
        if key:
            members[key].add(subject)
            if key == region.get("region_id"):
                names[key] = region.get("name") or key
        if geo_id and region.get("region_id") == geo_id:
            names[geo_id] = region.get("name") or geo_id

    k = _strictest_k(roles, tenant_subjects, policy)
    scope_count: Any = len(scope_subjects) if (level == "global" or len(scope_subjects) >= k) else "suppressed"
    children, suppressed = [], 0
    for key in sorted(members):
        n = len(members[key])
        if n < k:
            suppressed += 1
            continue
        children.append({"geo_id": key, "geo_name": names.get(key) or key.rsplit(":", 1)[-1],
                         "entity_count": n, "conversion_rate": None, "anomaly_flags": 0})
    return {
        "level": level,
        "geo_id": geo_id,
        "geo_name": names.get(geo_id or "") if geo_id else None,
        "entity_count": scope_count,
        "tier_distribution": {},
        "avg_edges_per_entity": None,
        "conversion_rate": None,
        "anomaly_flags": 0,
        "children": children,
        "suppression": {"k": k, "suppressed_buckets": suppressed,
                        "rule": "role floor, rising with tenant size, tenant may raise"},
        "truncated": truncated,
        "source": "location_facts",
        "computed_at": utc_now().isoformat(),
    }


async def place_entities(
    tenant_id: str,
    *,
    level: str,
    geo_id: str,
    role: Optional[str] = None,
    window: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
    store: Optional[LocationFactRepository] = None,
    policies: Optional[TenantLocationPolicyRepository] = None,
) -> dict[str, Any]:
    """Subjects located in one place; nobody is listed when the place is below k."""
    level = normalize_level(level)
    store = store or location_fact_repo
    policy = await (policies or TenantLocationPolicyRepository()).for_tenant(tenant_id)
    rows, truncated = await _active_rows(store, tenant_id, role, window)
    tenant_subjects = len({r.get("subject_id") for r in rows if r.get("subject_id")})
    found: dict[str, dict] = {}
    roles: set[str] = set()
    for row in rows:
        region = row.get("region") or {}
        subject = row.get("subject_id")
        if not subject or not region:
            continue
        chain = _region_chain(region)
        if level != "global" and not _in_scope(chain, level, geo_id):
            continue
        roles.add(str(row.get("role") or ""))
        seen = _seen_at(row)
        prev = found.get(subject)
        if prev is None or (seen and (prev["last_active_at"] or "") < seen.isoformat()):
            found[subject] = {"entity_id": subject, "display_name": None, "tier": None,
                              "ltv": None, "risk_score": None,
                              "last_active_at": seen.isoformat() if seen else None,
                              "freshness": freshness_state(row)}
    k = _strictest_k(roles, tenant_subjects, policy)
    if len(found) < k:
        return {"entities": [], "total": "suppressed", "suppression": {"k": k},
                "truncated": truncated}
    ordered = sorted(found.values(), key=lambda e: e["entity_id"])
    return {"entities": ordered[offset: offset + limit], "total": len(ordered),
            "suppression": {"k": k}, "truncated": truncated}


__all__ = ["LEVELS", "normalize_level", "place_entities", "place_summary"]
