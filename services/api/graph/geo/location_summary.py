"""Tenant place summary over governed location facts, with suppression (C3).

Serves ``/v1/geo/summary`` and ``/v1/geo/entities`` from the location store
(the read model the location authority writes) instead of the old
"not provisioned" stub. Every count is distinct subjects. A bucket below the
minimum group size reads ``suppressed``, never zero, and its members are never
listed. When several roles are mixed, the strictest role floor applies.

A count is of subjects with an eligible location association, in the roles
the response lists; it never asserts where anyone is now. One subject can
hold associations in several places, so bucket counts can add up to more
than the distinct subjects in scope. ``basis`` says which records count:
``current`` (active associations last recorded in the window) or
``observed_in_window`` (every association recorded in the window, including
ones a later record superseded). Conversion and anomaly figures are not
computed here, and say so rather than reading zero.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from shared.temporal.instant import coerce_utc_lenient
from typing import Any, Optional

from graph.geo.location_basis import (
    ROLE_PERSPECTIVE,
    SELECTION_ALL_ASSOCIATIONS,
    SELECTION_ROLE_FILTER,
    SOURCE_LOCATION_FACTS,
    location_basis,
    perspective_roles,
)
from graph.geo.location_authority import freshness_state
from graph.geo.location_facts import (
    LOCATION_FACT_ACTIVE,
    LOCATION_FACT_REVOKED,
    LOCATION_FACT_SUPERSEDED,
    LocationFactRepository,
    location_fact_repo,
)
from graph.geo.location_policy import (
    TenantLocationPolicy,
    TenantLocationPolicyRepository,
    suppression_threshold,
)
from shared.common.common import utc_now

LEVELS = ("global", "country", "admin_region", "metro", "city")
# A metro area is its own level: it is never a city. A metro bucket holds only
# associations recorded at metro precision; cities are not rolled up into
# metros because no city-to-metro membership is recorded.
_LEVEL_ALIASES = {"state": "admin_region", "region": "admin_region", "metro_area": "metro"}
BASES = ("current", "observed_in_window")


def normalize_level(level: Optional[str], geo_id: Optional[str] = None) -> str:
    value = _LEVEL_ALIASES.get(level or "global", level or "global")
    if value not in LEVELS:
        raise ValueError("level must be one of global, country, state, metro, city")
    if value == "metro" and (geo_id or "").startswith("geo:city:"):
        return "city"  # a city id reached through an older metro drill link
    return value


def normalize_basis(basis: Optional[str]) -> str:
    value = basis or "current"
    if value not in BASES:
        raise ValueError("basis must be current or observed_in_window")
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
    return coerce_utc_lenient(raw)


def _region_chain(region: dict) -> dict[str, Optional[str]]:
    """country / admin_region / city ids a stored region sits under."""
    rid = region.get("region_id") or ""
    rtype = region.get("region_type")
    country = region.get("country_code")
    parent = region.get("parent_region_id")
    chain: dict[str, Optional[str]] = {
        "country": f"geo:country:{country}" if country else None,
        "admin_region": None,
        "metro": None,
        "city": None,
    }
    if rtype == "admin_region":
        chain["admin_region"] = rid
    elif rtype in ("city", "metro_area"):
        chain["city" if rtype == "city" else "metro"] = rid
        if parent and parent.startswith("geo:admin_region:"):
            chain["admin_region"] = parent
        elif parent and parent.startswith("geo:metro"):
            chain["metro"] = parent
    return chain


def _in_scope(chain: dict, level: str, geo_id: Optional[str]) -> bool:
    if level == "global":
        return True
    return chain.get(level) == geo_id


def _child_key(chain: dict, level: str, geo_id: Optional[str]) -> Optional[tuple[str, str]]:
    """The child bucket a record falls in below ``level``, with that child's level."""
    if level == "global":
        return (chain["country"], "country") if chain["country"] else None
    if level == "country":
        if chain["country"] != geo_id:
            return None
        if chain["admin_region"]:
            return chain["admin_region"], "admin_region"
        if chain["metro"]:
            return chain["metro"], "metro"
        return (chain["city"], "city") if chain["city"] else None
    if level == "admin_region":
        if chain["admin_region"] != geo_id:
            return None
        if chain["metro"]:
            return chain["metro"], "metro"
        return (chain["city"], "city") if chain["city"] else None
    if level == "metro":
        return (chain["city"], "city") if chain["metro"] == geo_id and chain["city"] else None
    return None


async def _active_rows(store: LocationFactRepository, tenant_id: str, role: Optional[str],
                       window: Optional[str], basis: str = "current") -> tuple[list[dict], bool]:
    """Records that count under ``basis``.

    ``current``: active associations last recorded in the window. ``observed_in
    _window``: active and superseded associations recorded in the window, so a
    person seen in Miami, then London, then Dubai counts in all three. Revoked
    records never count. A record with no recorded time counts only without a
    window.
    """
    states = (LOCATION_FACT_ACTIVE,) if basis == "current" else (LOCATION_FACT_ACTIVE, LOCATION_FACT_SUPERSEDED)
    rows: list[dict] = []
    truncated = False
    for state in states:
        filters: dict[str, Any] = {"tenant_id": tenant_id, "lifecycle_state": state}
        if role:
            filters["role"] = role
        found = await store.find_many(filters=filters, limit=_SCAN_LIMIT)
        truncated = truncated or len(found) >= _SCAN_LIMIT
        rows.extend(found)
    if basis != "current":
        erased, erased_truncated = await _erased_before(store, tenant_id)
        truncated = truncated or erased_truncated
        rows = [r for r in rows if not _erased_history(r, erased)]
    since = _since(window)
    if since is not None:
        rows = [r for r in rows if (seen := _seen_at(r)) is not None and seen >= since]
    return rows, truncated


async def _erased_before(store: LocationFactRepository, tenant_id: str) -> tuple[dict[tuple, datetime], bool]:
    """Latest DSR erasure instant per subject.

    Erasure now revokes superseded rows too; an erasure that ran before it did
    left them superseded. Those rows were superseded before the erasure, so a
    history read drops a superseded row whose subject was erased at or after
    the moment it was superseded. Later places of the same subject still count.
    """
    from governance.consent.erasure_jobs import LOCATION_FACT_ERASURE_REASON

    found = await store.find_many(
        filters={"tenant_id": tenant_id, "lifecycle_state": LOCATION_FACT_REVOKED,
                 "revoke_reason": LOCATION_FACT_ERASURE_REASON},
        limit=_SCAN_LIMIT,
    )
    erased: dict[tuple, datetime] = {}
    for row in found:
        key = (row.get("subject_type") or "entity", row.get("subject_id"))
        at = coerce_utc_lenient(row.get("revoked_at"))
        if at is not None and (key not in erased or at > erased[key]):
            erased[key] = at
    return erased, len(found) >= _SCAN_LIMIT


def _erased_history(row: dict, erased: dict[tuple, datetime]) -> bool:
    if row.get("lifecycle_state") != LOCATION_FACT_SUPERSEDED:
        return False
    at = erased.get((row.get("subject_type") or "entity", row.get("subject_id")))
    if at is None:
        return False
    superseded_at = coerce_utc_lenient(row.get("superseded_at"))
    # No supersession instant: it cannot be shown to postdate the erasure.
    return superseded_at is None or superseded_at <= at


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
    basis: Optional[str] = None,
    perspective: Optional[str] = None,
    store: Optional[LocationFactRepository] = None,
    policies: Optional[TenantLocationPolicyRepository] = None,
) -> dict[str, Any]:
    level = normalize_level(level, geo_id)
    basis = normalize_basis(basis)
    allowed = perspective_roles(perspective) if perspective else None
    if allowed is not None and role and role not in allowed:
        raise ValueError(f"role {role!r} is not in the {perspective!r} perspective")
    store = store or location_fact_repo
    policy = await (policies or TenantLocationPolicyRepository()).for_tenant(tenant_id)
    rows, truncated = await _active_rows(store, tenant_id, role, window, basis)
    if allowed is not None:
        rows = [r for r in rows if r.get("role") in allowed]

    tenant_subjects = len({r.get("subject_id") for r in rows if r.get("subject_id")})
    members: dict[str, set[str]] = defaultdict(set)
    child_levels: dict[str, str] = {}
    names: dict[str, str] = {}
    scope_subjects: set[str] = set()
    roles: set[str] = set()
    perspective_members: dict[str, set[str]] = defaultdict(set)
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
        perspective_members[ROLE_PERSPECTIVE.get(str(row.get("role") or ""), "unknown")].add(subject)
        child = _child_key(chain, level, geo_id)
        if child:
            key, child_levels[child[0]] = child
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
                         "geo_level": child_levels.get(key),
                         "entity_count": n, "conversion_rate": None, "anomaly_flags": None})
    # A subject with associations in several child places is in each bucket.
    bucket_count: dict[str, int] = defaultdict(int)
    for key, subjects in members.items():
        for subject in subjects:
            bucket_count[subject] += 1
    multi = sum(1 for n in bucket_count.values() if n > 1)
    role_list = sorted(r for r in roles if r)
    return {
        "level": level,
        "geo_id": geo_id,
        "geo_name": names.get(geo_id or "") if geo_id else None,
        "entity_count": scope_count,
        "measure": "distinct_subjects_with_location_association",
        "basis": basis,
        "window_basis": ("active_association_last_recorded_in_window" if basis == "current"
                         else "association_recorded_in_window_including_superseded"),
        "roles": role_list,
        "roles_mixed": len(role_list) > 1,
        "current_presence_asserted": False,
        "perspective": perspective,
        # Distinct subjects per kind of "where" in this scope; one person can
        # be in several (a network place and a shipping address).
        "perspective_subject_counts": {
            p: (len(subjects) if len(subjects) >= k else "suppressed")
            for p, subjects in sorted(perspective_members.items())
        },
        "location_basis": location_basis(
            SOURCE_LOCATION_FACTS,
            selection=SELECTION_ROLE_FILTER if role else SELECTION_ALL_ASSOCIATIONS,
            roles=role_list,
        ),
        # Subjects counted in more than one child bucket (so shares of the
        # distinct total can add up to more than 100%).
        "subjects_in_multiple_children": multi if (multi == 0 or multi >= k) else "suppressed",
        "tier_distribution": {},
        "avg_edges_per_entity": None,
        "conversion_rate": None,
        "anomaly_flags": None,
        "unavailable_metrics": {
            "conversion_rate": "not_computed_for_places",
            "anomaly_flags": "not_evaluated_for_places",
        },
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
    basis: Optional[str] = None,
    store: Optional[LocationFactRepository] = None,
    policies: Optional[TenantLocationPolicyRepository] = None,
) -> dict[str, Any]:
    """Subjects with an association in one place; nobody is listed below k."""
    level = normalize_level(level, geo_id)
    basis = normalize_basis(basis)
    store = store or location_fact_repo
    policy = await (policies or TenantLocationPolicyRepository()).for_tenant(tenant_id)
    rows, truncated = await _active_rows(store, tenant_id, role, window, basis)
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
        role_name = str(row.get("role") or "")
        if prev is None or (seen and (prev["last_recorded_at"] or "") < seen.isoformat()):
            found[subject] = {"entity_id": subject, "display_name": None, "tier": None,
                              "ltv": None, "risk_score": None,
                              # When the association was last recorded, not
                              # when the subject was last active.
                              "last_recorded_at": seen.isoformat() if seen else None,
                              "last_active_at": seen.isoformat() if seen else None,
                              "association_roles": sorted({role_name, *(prev or {}).get("association_roles", [])} - {""}),
                              "freshness": freshness_state(row)}
        elif role_name:
            prev["association_roles"] = sorted({role_name, *prev["association_roles"]})
    k = _strictest_k(roles, tenant_subjects, policy)
    meta = {"suppression": {"k": k}, "truncated": truncated, "basis": basis,
            "roles": sorted(r for r in roles if r), "current_presence_asserted": False}
    if len(found) < k:
        # The roles of a hidden group would say something about the people in it.
        return {"entities": [], "total": "suppressed", **meta, "roles": []}
    ordered = sorted(found.values(), key=lambda e: e["entity_id"])
    return {"entities": ordered[offset: offset + limit], "total": len(ordered), **meta}


__all__ = ["BASES", "LEVELS", "normalize_basis", "normalize_level", "place_entities", "place_summary"]
