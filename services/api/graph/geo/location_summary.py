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
from datetime import datetime, timedelta
from statistics import fmean, pvariance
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

LEVELS = ("global", "continent", "subregion", "country", "admin_region", "admin_subregion", "metro", "city")
# A metro area is its own level: it is never a city. A metro bucket holds only
# associations recorded at metro precision; cities are not rolled up into
# metros because no city-to-metro membership is recorded.
_LEVEL_ALIASES = {"county": "admin_subregion", "state": "admin_region", "region": "admin_region", "metro_area": "metro"}
BASES = ("current", "observed_in_window")


def normalize_level(level: Optional[str], geo_id: Optional[str] = None) -> str:
    value = _LEVEL_ALIASES.get(level or "global", level or "global")
    if value not in LEVELS:
        raise ValueError("level must be one of " + ", ".join(LEVELS))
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


def _since(window: Optional[str], now: datetime) -> Optional[datetime]:
    match = _WINDOW.match(window or "")
    if not window or window in {"all", "lifetime"}:
        return None
    if not match or not int(match.group(1)):
        raise ValueError("window must be a positive number of days, such as 30d")
    return now - timedelta(days=int(match.group(1)))


def _seen_at(row: dict) -> Optional[datetime]:
    raw = row.get("last_recorded_at") or row.get("observed_at") or row.get("first_recorded_at")
    if not raw:
        return None
    return coerce_utc_lenient(raw)


Subject = tuple[str, str]


def _subject(row: dict) -> Subject:
    return row.get("subject_type") or "entity", row["subject_id"]


def _parent_index(rows: list[dict]) -> dict[str, str | None]:
    """Only links from eligible facts. Conflicting parents block further traversal."""
    links: dict[str, str | None] = {}
    for row in rows:
        region = row.get("region") or {}
        rid, parent = region.get("region_id"), region.get("parent_region_id")
        if not rid or not parent or not row.get("subject_id"):
            continue
        if links.setdefault(rid, parent) != parent:
            links[rid] = None
    return links


def _region_chain(region: dict, links: dict[str, str | None] | None = None) -> dict[str, Optional[str]]:
    """Follow explicit links only toward coarser levels, bounded by the level count."""
    rid = region.get("region_id")
    kind = region.get("region_type")
    level = _LEVEL_ALIASES.get(kind, kind)
    chain: dict[str, Optional[str]] = dict.fromkeys(LEVELS[1:])
    if level in chain:
        chain[level] = rid
    country = region.get("country_code")
    if country and level in LEVELS[3:]:
        chain["country"] = f"geo:country:{country}"
    if level not in chain:
        return chain
    direct = chain.copy()
    links = links if links is not None else {rid: region.get("parent_region_id")}
    while rid:
        parent = links.get(rid)
        if not parent and LEVELS.index(level) > LEVELS.index("country"):
            parent = chain["country"]
        if not parent:
            break
        parts = parent.split(":", 2)
        if len(parts) != 3 or parts[0] != "geo" or not parts[2]:
            break
        ancestor = _LEVEL_ALIASES.get(parts[1], parts[1])
        if ancestor not in chain:
            break
        if LEVELS.index(ancestor) >= LEVELS.index(level) or (chain[ancestor] and chain[ancestor] != parent):
            return direct
        chain[ancestor] = parent
        rid, level = parent, ancestor
    return chain


def _in_scope(chain: dict, level: str, geo_id: Optional[str]) -> bool:
    return level == "global" or bool(geo_id and chain.get(level) == geo_id)


def _child_key(chain: dict, level: str, geo_id: Optional[str]) -> Optional[tuple[str, str]]:
    if not _in_scope(chain, level, geo_id):
        return None
    for child in LEVELS[LEVELS.index(level) + 1:]:
        if chain.get(child):
            return chain[child], child
    return None


def _current_evidence(row: dict, now: datetime) -> bool:
    """Exclude stale observations and malformed, future or expired validity intervals."""
    if (row.get("lifecycle_state") != LOCATION_FACT_ACTIVE or row.get("conflict_state") not in (None, "none")
            or freshness_state(row, now=now) != "fresh" or (_seen_at(row) or now) > now):
        return False
    for key in ("valid_from", "valid_to", "observed_at"):
        if row.get(key) is not None:
            instant = coerce_utc_lenient(row[key])
            if instant is None or (instant <= now if key == "valid_to" else instant > now):
                return False
    return True


async def _authority_coverage(tenant_id: str, rows: list[dict], k: int,
                              links: dict[str, str | None], now: datetime) -> dict:
    """Current, explicitly referenced policy and deployment facts only."""
    jurisdictions = defaultdict(lambda: defaultdict(set))
    jurisdiction_totals, country_totals = defaultdict(set), defaultdict(set)
    agents = defaultdict(set)
    for row in rows:
        if row.get("tenant_id") != tenant_id:
            continue
        subject = _subject(row)
        authority = row.get("jurisdiction") or {}
        jid, kind, ref = (authority.get(key) for key in ("jurisdiction_id", "kind", "policy_scope_ref"))
        country = _region_chain(row.get("region") or {}, links)["country"]
        if jid:
            jurisdiction_totals[jid].add(subject)
        if country and row.get("role") == "agent_execution_region":
            country_totals[country].add(subject)
        if not _current_evidence(row, now):
            continue
        if all(isinstance(s, str) and s.strip() for s in (jid, kind, ref)):
            jurisdictions[jid][kind, ref].add(subject)

        rights = row.get("rights_ref")
        evidence = row.get("evidence_refs")
        if (row.get("role") != "agent_execution_region" or row.get("subject_type") != "agent"
                or not row.get("validation_version") or not isinstance(rights, str)
                or not rights.startswith("agent_deployment:") or not isinstance(evidence, (list, tuple))
                or rights not in evidence):
            continue
        deployment_id = rights.removeprefix("agent_deployment:")
        if deployment_id and country:
            agents[deployment_id].add((subject, country))

    def publishable(group, total):
        # The existing marginal counts must not reveal a small remainder.
        return len(group) >= k and (group == total or len(total - group) >= k)

    # A policy id can be sensitive. Report only a single unambiguous scope per authority.
    scopes = [{"jurisdiction_id": jid, "kind": kind, "subjects": len(group)}
              for jid, variants in sorted(jurisdictions.items()) if len(variants) == 1
              for (kind, _), group in variants.items() if publishable(group, jurisdiction_totals[jid])]
    result = {"jurisdiction_policy_scopes": scopes, "registered_deployments": []}
    if len(agents) < k:
        return result

    from actions.agent.deployments import AgentDeploymentEnvironment, ExternalPlatform, get_deployment_repository
    from intelligence.risk360.assessment_producer import canonical_agent_subject

    groups = defaultdict(set)
    try:
        records = await get_deployment_repository().list(tenant_id, status="active")
        for record in records:
            key = record.get("id")
            if (key not in agents or record.get("tenant_id") != tenant_id or record.get("status") != "active"
                    or len(agents[key]) != 1):
                continue
            (subject, country), = agents[key]
            agent = await canonical_agent_subject(tenant_id, {**record, "deployment_id": key})
            if not agent or agent != subject[1]:
                continue
            platform = ExternalPlatform(record["external_platform"]).value
            environment = AgentDeploymentEnvironment(record["environment"]).value
            countries = record.get("authorized_execution_countries")
            territory = "undeclared"
            if isinstance(countries, list) and countries:
                territory = "declared" if country.removeprefix("geo:country:") in countries else "outside_declaration"
            groups[country, platform, environment, territory].add(subject)
    except Exception:
        # An unavailable registry cannot establish tenant control over any deployment.
        return {**result, "registered_deployments": None}
    result["registered_deployments"] = [
        {"country": country, "platform": platform, "environment": environment,
         "territory": territory, "subjects": len(group)}
        for (country, platform, environment, territory), group in sorted(groups.items())
        if publishable(group, country_totals[country])
    ]
    return result


def _associations(rows: list[dict], k: int, historical: bool, links: dict[str, str | None],
                  since: datetime | None, now: datetime) -> dict:
    """Count recorded associations only. Never treat network egress as movement."""
    jurisdictions, infrastructure, transitions = defaultdict(set), defaultdict(set), defaultdict(set)
    infrastructure_jurisdictions = defaultdict(set)
    observations = defaultdict(lambda: defaultdict(set))
    for row in rows:
        subject = _subject(row)
        role = row.get("role")
        jurisdiction = (row.get("jurisdiction") or {}).get("jurisdiction_id")
        if jurisdiction:
            jurisdictions[jurisdiction].add(subject)
        country = _region_chain(row.get("region") or {}, links)["country"]
        if not country:
            continue
        if role in {"agent_execution_region", "network_egress"}:
            infrastructure[role, country].add(subject)
            # Require both dimensions on the same fact. A person's address or
            # another deployment's jurisdiction cannot supply this association.
            if jurisdiction:
                infrastructure_jurisdictions[role, country, jurisdiction].add(subject)
        instant = coerce_utc_lenient(row.get("observed_at"))
        if role and instant and (since is None or since <= instant < now):
            observations[subject, role][instant].add(country)

    conflicts = set()
    for (subject, role), times in observations.items():
        previous = None
        for _, countries in sorted(times.items()):
            if len(countries) > 1:
                conflicts.add(subject)
                previous = None
                continue
            current = next(iter(countries))
            if historical and role == "observed_presence" and previous and previous != current:
                transitions[previous, current].add(subject)
            previous = current

    return {
        "jurisdictions": [{"jurisdiction_id": key, "subjects": len(group)}
                          for key, group in sorted(jurisdictions.items()) if len(group) >= k],
        "infrastructure": [{"role": role, "country": country, "subjects": len(group)}
                           for (role, country), group in sorted(infrastructure.items()) if len(group) >= k],
        "infrastructure_jurisdictions": [
            {"role": role, "country": country, "jurisdiction_id": jurisdiction, "subjects": len(group)}
            for (role, country, jurisdiction), group in sorted(infrastructure_jurisdictions.items())
            if len(group) >= k
        ],
        "simultaneous_role_conflicts": len(conflicts) if len(conflicts) >= k else "suppressed",
        "observed_presence_transitions": [
            {"from": origin, "to": destination, "subjects": len(group)}
            for (origin, destination), group in sorted(transitions.items()) if len(group) >= k
        ] if historical else None,
        "suppression_applied": True,
    }


async def _active_rows(store: LocationFactRepository, tenant_id: str, role: Optional[str],
                       since: datetime | None, now: datetime, basis: str = "current") -> tuple[list[dict], bool]:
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
        if erased_truncated:
            # Without a complete erasure index we cannot clear superseded facts.
            rows = [r for r in rows if r.get("lifecycle_state") == LOCATION_FACT_ACTIVE]
        else:
            rows = [r for r in rows if not _erased_history(r, erased)]
    if since is not None:
        rows = [r for r in rows if (seen := _seen_at(r)) is not None and since <= seen < now]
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


def _share_history(
    periods: list[dict[str | None, set[Subject]]], k: int, since: datetime, now: datetime,
) -> dict[str, Any] | None:
    """Compare the latest quarter of the selected window with the preceding three."""
    counts = [len(period.get(None, ())) for period in periods]
    if min(counts) < k:
        return None
    regions = {}
    for key in sorted(key for key in periods[-1] if key is not None):
        totals = [len(period.get(key, ())) for period in periods]
        # Withhold the whole series if either side would reveal a small group.
        if any(n < k or 0 < size - n < k for n, size in zip(totals, counts)):
            continue
        shares = [n / size for n, size in zip(totals, counts)]
        reference = fmean(shares[:-1])
        regions[key] = {
            "shares": shares,
            "prior_mean": reference,
            "prior_variance": pvariance(shares[:-1]),
            "change": shares[-1] - reference,
        }
    if not regions:
        return None
    return {
        "measure": "distinct_observed_presence_share_by_last_recorded_at",
        "bounds": [(since + (now - since) * i / 4).isoformat() for i in range(5)],
        "regions": regions,
    }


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
    now = utc_now()
    since = _since(window, now)
    rows, truncated = await _active_rows(store, tenant_id, role, since, now, basis)
    if allowed is not None:
        rows = [r for r in rows if r.get("role") in allowed]

    links = _parent_index(rows) if not truncated else {}
    tenant_subjects = len({_subject(r) for r in rows if r.get("subject_id")})
    members: dict[str, set[Subject]] = defaultdict(set)
    child_levels: dict[str, str] = {}
    names: dict[str, str] = {}
    scope_subjects: set[Subject] = set()
    scoped_rows = []
    periods: list[dict[str | None, set[Subject]]] = [defaultdict(set) for _ in range(4)]
    compare = basis == "observed_in_window" and not truncated
    roles: set[str] = set()
    perspective_members: dict[str, set[Subject]] = defaultdict(set)
    for row in rows:
        region = row.get("region") or {}
        if not row.get("subject_id") or not (region or (row.get("jurisdiction") or {}).get("jurisdiction_id")):
            continue
        subject = _subject(row)
        chain = _region_chain(region, links)
        if not _in_scope(chain, level, geo_id):
            continue
        scoped_rows.append(row)
        scope_subjects.add(subject)
        roles.add(str(row.get("role") or ""))
        perspective_members[ROLE_PERSPECTIVE.get(str(row.get("role") or ""), "unknown")].add(subject)
        child = _child_key(chain, level, geo_id)
        if compare and since and region and row.get("role") == "observed_presence":
            seen = _seen_at(row)
            if seen is not None:
                bucket = periods[(seen - since) // ((now - since) / 4)]
                bucket[None].add(subject)
                if child:
                    bucket[child[0]].add(subject)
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
    bucket_count: dict[Subject, int] = defaultdict(int)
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
        "current_authority_coverage": await _authority_coverage(tenant_id, scoped_rows, k, links, now)
        if not truncated and basis == "current" else None,
        "association_evidence": _associations(
            scoped_rows, k, basis == "observed_in_window", links, since, now,
        ) if not truncated else None,
        "regional_baseline": {
            "measure": "share_of_distinct_subjects_in_scope",
            "observed_history": _share_history(periods, k, since, now) if compare and since else None,
            "shares": {child["geo_id"]: child["entity_count"] / len(scope_subjects) for child in children},
        } if not truncated and len(scope_subjects) >= k else None,
        "suppression": {"k": k, "suppressed_buckets": suppressed,
                        "rule": "role floor, rising with tenant size, tenant may raise"},
        "truncated": truncated,
        "source": "location_facts",
        "computed_at": now.isoformat(),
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
    now = utc_now()
    since = _since(window, now)
    rows, truncated = await _active_rows(store, tenant_id, role, since, now, basis)
    links = _parent_index(rows) if not truncated else {}
    tenant_subjects = len({_subject(r) for r in rows if r.get("subject_id")})
    found: dict[Subject, dict] = {}
    roles: set[str] = set()
    for row in rows:
        region = row.get("region") or {}
        if not row.get("subject_id") or not (region or (row.get("jurisdiction") or {}).get("jurisdiction_id")):
            continue
        subject = _subject(row)
        chain = _region_chain(region, links)
        if level != "global" and not _in_scope(chain, level, geo_id):
            continue
        roles.add(str(row.get("role") or ""))
        seen = _seen_at(row)
        prev = found.get(subject)
        role_name = str(row.get("role") or "")
        if prev is None or (seen and (prev["last_recorded_at"] or "") < seen.isoformat()):
            found[subject] = {"entity_id": subject[1], "subject_type": subject[0],
                              "display_name": None, "tier": None,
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
    ordered = sorted(found.values(), key=lambda e: (e["entity_id"], e["subject_type"]))
    return {"entities": ordered[offset: offset + limit], "total": len(ordered), **meta}


__all__ = ["BASES", "LEVELS", "normalize_basis", "normalize_level", "place_entities", "place_summary"]
