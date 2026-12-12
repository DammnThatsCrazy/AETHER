"""One readiness chain: the single contract the frontend reads for "is it working".

``GET /v1/activation/readiness`` composes evidence that already exists. It
adds no new source of truth:

* activation status (keys, first real SDK event, first value)
* the SDK fleet (installations, heartbeats, health)
* the durable spine (Bronze → outbox → Silver projection backlog)
* per-authority presence in the canonical stores the 360 surfaces declare

It returns three things:

``stages``
    The ordered tenant chain (credentials → sdk_installed → sdk_healthy →
    first_event → silver_projected → identity → graph). Each stage has a state,
    evidence and, when it is not ready, one blocking reason.
``apps``
    One entry per installed SDK: platform, version, health and last heartbeat,
    and its own stage.
``surfaces``
    One entry per product 360 surface with exactly one of
    ``not_configured``, ``configured_not_observed``, ``observed_not_projected``,
    ``partial``, ``ready`` or ``degraded``.

A surface state is computed only from authorities that can be measured. Any
authority that cannot be measured is listed in ``unmeasured_authorities``, so
"ready" never means "assumed". Every source is injected, so the composition is
pure and testable. A source that fails becomes a ``source_unavailable``
blocking reason and does not fail the response.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from shared.temporal.instant import coerce_utc_lenient
from typing import Any, Awaitable, Callable, Iterable, Mapping, Optional

SURFACE_STATES = (
    "not_configured",
    "configured_not_observed",
    "observed_not_projected",
    "partial",
    "ready",
    "degraded",
)
STAGE_STATES = ("ready", "waiting", "blocked", "degraded", "unknown")
STAGE_ORDER = (
    "credentials",
    "sdk_installed",
    "sdk_healthy",
    "first_event",
    "silver_projected",
    "identity",
    "graph",
)

# Projection lag beyond this is reported as degraded, not as waiting.
PROJECTION_LAG_DEGRADED_SECONDS = 15 * 60
BACKLOG_COUNT_CAP = 10_000

# Logical authority refs that are not table names, mapped to the canonical
# store that holds them. Refs that equal a tenant-scoped table name are
# measured directly. Anything else is reported as unmeasured.
AUTHORITY_TABLE_ALIASES: dict[str, tuple[str, ...]] = {
    "identity": ("identity_subjects", "identity_clusters_v2"),
    "entity_identity": ("identity_subjects",),
    "entity_registry": ("identity_subjects",),
    "entities": ("identity_subjects",),
    "identity_source_identities": ("identity_aliases",),
    "graph": ("graph_edges",),
    "entity_graph": ("graph_edges",),
    "relationship_facts": ("graph_edges",),
    "agent_executions": ("silver_agent_execution_facts",),
    "execution_facts": ("silver_agent_execution_facts",),
    "agent_entities": ("agent_deployments",),
    "agent_entity": ("agent_deployments",),
    "agent_access": ("agent_deployments",),
    "events": ("bronze_sdk_events",),
    "analytics_events": ("bronze_sdk_events",),
    "observations": ("bronze_sdk_events",),
    "communication_facts": ("communication360_facts",),
    "communication": ("communication360_facts",),
    "locations": ("location_facts",),
    "geo_observations": ("location_facts",),
    "silver_semantic_observations": ("semantic_facts",),
    "computation": ("computed_results",),
    "campaign_facts": ("campaigns",),
    "campaign_touchpoints": ("campaign_links",),
    "commerce": ("commerce_receipts",),
    "provider_connections": ("managed_integrations",),
}

ActivationSource = Callable[[str], Awaitable[Mapping[str, Any]]]
InstallationsSource = Callable[[str], Awaitable[list[Mapping[str, Any]]]]
PipelineSource = Callable[[str], Awaitable[Mapping[str, Any]]]
PresenceSource = Callable[[str, Iterable[str]], Awaitable[Mapping[str, bool]]]
LaunchSource = Callable[[str], Awaitable[Optional[Mapping[str, Any]]]]

# Launch checks the chain measures directly. Measured evidence decides these;
# the recorded launch snapshot fills every other check (and these, when the
# chain could not measure them).
_MEASURED_CHECKS: dict[str, tuple[str, str]] = {
    "api_key_issued": ("stage", "credentials"),
    "sdk_or_connector_configured": ("stage", "sdk_installed"),
    "events_received": ("stage", "first_event"),
    "bronze_write_verified": ("stage", "first_event"),
    "identity_resolution_verified": ("stage", "identity"),
    "graph_projection_verified": ("stage", "graph"),
    "profile360_verified": ("surface", "profile360"),
}
# A connector can satisfy this check, which the chain does not measure, so an
# unmet measurement never overrides a recorded pass.
_PASS_ONLY_CHECKS = frozenset({"sdk_or_connector_configured"})
_SATISFIED = frozenset({"passed", "not_applicable"})


@dataclass(frozen=True)
class ReadinessSources:
    activation: ActivationSource
    installations: InstallationsSource
    pipeline: PipelineSource
    presence: PresenceSource
    surfaces: tuple[Mapping[str, Any], ...] = ()
    now: Callable[[], datetime] = field(default=lambda: datetime.now(timezone.utc))
    launch: Optional[LaunchSource] = None
    #: WO-15: returns the tenant-surfaces block, or None when the feature is off.
    tenant_surfaces: Optional[Callable[[str], Awaitable[Optional[Mapping[str, Any]]]]] = None


def _stage(stage_id: str, state: str, evidence: Mapping[str, Any] | None = None,
           blocking_reason: Optional[str] = None) -> dict[str, Any]:
    return {"id": stage_id, "state": state, "evidence": dict(evidence or {}),
            "blocking_reason": None if state == "ready" else blocking_reason}


def _parse_ts(value: Any) -> Optional[datetime]:
    if not value:
        return None
    return coerce_utc_lenient(value)


async def _safe(name: str, coro: Awaitable[Any], failures: list[str]) -> Any:
    try:
        return await coro
    except Exception as exc:  # a failing source degrades its stages, never the response
        failures.append(f"source_unavailable:{name}:{type(exc).__name__}")
        return None


def surface_authorities(surface: Mapping[str, Any]) -> list[tuple[str, str, tuple[str, ...]]]:
    """(slot id, requirement, authority refs) for every domain slot of a surface."""
    return [
        (str(slot.get("id")), str(slot.get("requirement") or "optional"),
         tuple(slot.get("canonicalAuthorityRefs") or ()))
        for slot in surface.get("domainSlots") or ()
    ]


def authority_tables(ref: str, known_tables: Iterable[str]) -> tuple[str, ...]:
    known = set(known_tables)
    if ref in AUTHORITY_TABLE_ALIASES:
        return tuple(t for t in AUTHORITY_TABLE_ALIASES[ref] if t in known)
    return (ref,) if ref in known else ()


def _app_entry(installation: Mapping[str, Any], now: datetime, silent_after: float) -> dict[str, Any]:
    health = installation.get("health_summary") or {}
    last_seen = _parse_ts(installation.get("last_seen"))
    if installation.get("uninstalled"):
        status = "uninstalled"
    elif installation.get("disabled"):
        status = "disabled"
    elif last_seen is None or (now - last_seen).total_seconds() > silent_after:
        status = "silent"
    else:
        status = str(health.get("status") or "healthy")
    if status == "healthy":
        stage = _stage("app", "ready", {"last_heartbeat_at": installation.get("last_seen")})
    elif status in {"degraded", "unhealthy"}:
        stage = _stage("app", "degraded", {"composite": health.get("composite")}, f"sdk_{status}")
    elif status == "silent":
        stage = _stage("app", "waiting" if last_seen is None else "degraded",
                       {"last_heartbeat_at": installation.get("last_seen")},
                       "no_heartbeat_yet" if last_seen is None else "sdk_silent")
    else:
        stage = _stage("app", "blocked", {}, f"sdk_{status}")
    return {
        "sdk_id": installation.get("installation_id") or installation.get("sdk_id"),
        "platform": installation.get("platform", "unknown"),
        "sdk_version": installation.get("sdk_version", "unknown"),
        "app_version": installation.get("app_version"),
        "status": status,
        "health_score": health.get("composite"),
        "last_heartbeat_at": installation.get("last_seen"),
        "stage": stage,
    }


def _surface_state(slots: list[dict[str, Any]], *, configured: bool, observed: bool,
                   pipeline_degraded: bool) -> str:
    required = [s for s in slots if s["requirement"] == "required"] or slots
    measured = [s for s in required if s["measured"]]
    projected = [s for s in measured if s["present"]]
    if not configured:
        return "not_configured"
    if not observed:
        return "configured_not_observed"
    if not projected:
        return "observed_not_projected"
    if pipeline_degraded:
        return "degraded"
    if len(projected) == len(required):
        return "ready"
    return "partial"


async def build_readiness(tenant_id: str, sources: ReadinessSources) -> dict[str, Any]:
    failures: list[str] = []
    now = sources.now()
    from ingestion.sdk_health.service import _SILENT_THRESHOLD_SECONDS as silent_after

    activation = await _safe("activation", sources.activation(tenant_id), failures) or {}
    installations = await _safe("sdk_fleet", sources.installations(tenant_id), failures)
    pipeline = await _safe("pipeline", sources.pipeline(tenant_id), failures) or {}

    stages: list[dict[str, Any]] = []
    # credentials
    key_ids = list(activation.get("created_key_ids") or [])
    has_keys = bool(key_ids) or bool(pipeline.get("api_keys"))
    stages.append(_stage("credentials", "ready" if has_keys else ("unknown" if not activation and not pipeline else "waiting"),
                         {"key_count": len(key_ids) or pipeline.get("api_keys") or 0},
                         "no_api_key_created"))

    # sdk_installed / sdk_healthy
    apps = [_app_entry(i, now, silent_after) for i in (installations or [])]
    active = [a for a in apps if a["status"] not in {"uninstalled", "disabled"}]
    if installations is None:
        stages.append(_stage("sdk_installed", "unknown", {}, "sdk_fleet_unavailable"))
        stages.append(_stage("sdk_healthy", "unknown", {}, "sdk_fleet_unavailable"))
    else:
        stages.append(_stage("sdk_installed", "ready" if active else "waiting",
                             {"installed": len(active), "platforms": sorted({a["platform"] for a in active})},
                             "no_sdk_installed"))
        healthy = [a for a in active if a["status"] == "healthy"]
        unhealthy = [a for a in active if a["status"] != "healthy"]
        if not active:
            stages.append(_stage("sdk_healthy", "waiting", {}, "no_sdk_installed"))
        elif unhealthy:
            stages.append(_stage("sdk_healthy", "degraded" if healthy else "blocked",
                                 {"healthy": len(healthy), "not_healthy": [a["sdk_id"] for a in unhealthy]},
                                 "sdk_not_healthy"))
        else:
            stages.append(_stage("sdk_healthy", "ready", {"healthy": len(healthy)}))

    # first_event: the first real SDK event (dashboard test events do not count)
    first_event = activation.get("first_sdk_event") or None
    bronze = int(pipeline.get("bronze_events") or 0)
    observed = bool(first_event) or bronze > 0
    stages.append(_stage("first_event", "ready" if observed else ("unknown" if not activation and not pipeline else "waiting"),
                         {"first_sdk_event": first_event, "bronze_events": bronze},
                         activation.get("waiting_reason") or "no_events_received_yet"))

    # silver_projected: the durable spine has caught up
    pending = int(pipeline.get("outbox_pending") or 0)
    lag = pipeline.get("oldest_pending_age_seconds")
    pipeline_degraded = bool(lag is not None and lag > PROJECTION_LAG_DEGRADED_SECONDS)
    projected_any = int(pipeline.get("silver_projected") or 0) > 0
    if not pipeline:
        stages.append(_stage("silver_projected", "unknown", {}, "pipeline_evidence_unavailable"))
    elif not observed:
        stages.append(_stage("silver_projected", "waiting", {}, "no_events_received_yet"))
    elif pipeline_degraded:
        stages.append(_stage("silver_projected", "degraded",
                             {"outbox_pending": pending, "oldest_pending_age_seconds": lag},
                             "projection_lagging"))
    elif not projected_any:
        stages.append(_stage("silver_projected", "waiting", {"outbox_pending": pending},
                             "awaiting_first_projection"))
    else:
        stages.append(_stage("silver_projected", "ready",
                             {"outbox_pending": pending, "oldest_pending_age_seconds": lag}))

    # per-authority presence for identity, graph and every 360 surface
    refs: set[str] = {"identity", "graph"}
    for surface in sources.surfaces:
        for _slot, _req, authority_refs in surface_authorities(surface):
            refs.update(authority_refs)
    presence = await _safe("canonical_presence", sources.presence(tenant_id, sorted(refs)), failures) or {}

    for stage_id, ref, reason in (("identity", "identity", "no_resolved_identities"),
                                  ("graph", "graph", "no_graph_edges")):
        if ref not in presence:
            stages.append(_stage(stage_id, "unknown", {}, f"{ref}_unmeasured"))
        elif presence[ref]:
            stages.append(_stage(stage_id, "ready", {"present": True}))
        else:
            stages.append(_stage(stage_id, "waiting", {"present": False},
                                 reason if observed else "no_events_received_yet"))

    configured = has_keys or bool(active)
    surfaces_out = []
    for surface in sources.surfaces:
        slots = []
        unmeasured: set[str] = set()
        for slot_id, requirement, authority_refs in surface_authorities(surface):
            measured_refs = [r for r in authority_refs if r in presence]
            unmeasured.update(r for r in authority_refs if r not in presence)
            slots.append({"id": slot_id, "requirement": requirement, "measured": bool(measured_refs),
                          "present": any(presence.get(r) for r in measured_refs)})
        state = _surface_state(slots, configured=configured, observed=observed,
                               pipeline_degraded=pipeline_degraded)
        missing = [s["id"] for s in slots if s["requirement"] == "required" and not s["present"]]
        reason = {
            "not_configured": "no_api_key_or_sdk",
            "configured_not_observed": "no_events_received_yet",
            "observed_not_projected": "no_canonical_rows_for_required_slots",
            "degraded": "projection_lagging",
            "partial": "required_slots_missing",
        }.get(state)
        surfaces_out.append({
            "id": surface.get("id"), "display_name": surface.get("displayName"), "state": state,
            "required_slots_ready": sum(1 for s in slots if s["requirement"] == "required" and s["present"]),
            "required_slots_total": sum(1 for s in slots if s["requirement"] == "required"),
            "missing_required_slots": missing,
            "unmeasured_authorities": sorted(unmeasured),
            "blocking_reason": reason,
        })

    blocking = [f"{s['id']}:{s['blocking_reason']}" for s in stages
                if s["state"] in {"waiting", "blocked", "degraded"} and s["blocking_reason"]]
    blocking.extend(failures)
    if failures or any(s["state"] == "unknown" for s in stages):
        overall = "unknown" if not any(s["state"] == "ready" for s in stages) else "partial"
    elif all(s["state"] == "ready" for s in stages):
        overall = "ready"
    elif any(s["state"] in {"blocked", "degraded"} for s in stages):
        overall = "degraded" if any(s["state"] == "degraded" for s in stages) else "blocked"
    else:
        overall = "in_progress"
    launch = await _safe("launch_checks", sources.launch(tenant_id), failures) if sources.launch else None
    checks = compose_launch_checks(launch, stages, surfaces_out)
    if failures and not any(b.startswith("source_unavailable:launch_checks") for b in blocking):
        blocking.extend(f for f in failures if f.startswith("source_unavailable:launch_checks"))
    surfaces_block = None
    if sources.tenant_surfaces is not None:
        surfaces_failures: list[str] = []
        surfaces_block = await _safe("tenant_surfaces", sources.tenant_surfaces(tenant_id), surfaces_failures)
        blocking.extend(surfaces_failures)
        if surfaces_block:
            blocking.extend(f"tenant_surfaces:{b['code']}" for b in surfaces_block.get("blockers") or [])
    out = {
        "tenant_id": tenant_id,
        "computed_at": now.isoformat(),
        "overall": overall,
        # Launch-check view of the same chain (the shape /v1/tenant/readiness used).
        "checks": checks,
        "ready": all(c["status"] in _SATISFIED for c in checks) if checks else False,
        "blocking": [c["name"] for c in checks if c["status"] not in _SATISFIED],
        "activation_state": activation.get("state"),
        "stages": stages,
        "apps": apps,
        "surfaces": surfaces_out,
        "blocking_reasons": blocking,
    }
    if surfaces_block is not None:
        out["tenant_surfaces"] = dict(surfaces_block)
    return out


def compose_launch_checks(launch: Optional[Mapping[str, Any]], stages: list[dict[str, Any]],
                          surfaces: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Recorded launch checks, with the checks the chain measures decided by evidence."""
    stage_state = {s["id"]: s["state"] for s in stages}
    surface_state = {s["id"]: s["state"] for s in surfaces}
    recorded = list((launch or {}).get("checks") or [])
    names = [c.get("name") for c in recorded if c.get("name")] or list(_MEASURED_CHECKS)
    by_name = {c.get("name"): c for c in recorded}
    out = []
    for name in names:
        base = dict(by_name.get(name) or {"name": name, "status": "pending"})
        base["source"] = "recorded" if name in by_name else "default"
        kind_target = _MEASURED_CHECKS.get(name)
        if kind_target:
            kind, target = kind_target
            state = (stage_state if kind == "stage" else surface_state).get(target)
            if state in ("ready",):
                base.update(status="passed", source="measured", evidence={kind: target, "state": state})
            elif state not in (None, "unknown") and name not in _PASS_ONLY_CHECKS:
                base.update(status="pending", source="measured", evidence={kind: target, "state": state})
        out.append(base)
    return out


# ─── default (production) sources ────────────────────────────────────────────

_TENANT_TABLES: Optional[frozenset[str]] = None


async def _tenant_tables(conn: Any) -> frozenset[str]:
    global _TENANT_TABLES
    if _TENANT_TABLES is None:
        rows = await conn.fetch(
            "SELECT table_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND column_name = 'tenant_id'")
        _TENANT_TABLES = frozenset(r["table_name"] for r in rows)
    return _TENANT_TABLES


async def postgres_pipeline(tenant_id: str, *, pool: Any = None) -> dict[str, Any]:
    if pool is None:
        from repositories.repos import get_pool
        pool = await get_pool()
    if pool is None:
        return {}
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            f"""
            SELECT
              (SELECT count(*) FROM (SELECT 1 FROM bronze_sdk_events WHERE tenant_id = $1
                                     LIMIT {BACKLOG_COUNT_CAP}) b) AS bronze_events,
              (SELECT count(*) FROM (SELECT 1 FROM event_outbox WHERE tenant_id = $1
                                     AND silver_projected_at IS NULL AND status <> 'dead_letter'
                                     LIMIT {BACKLOG_COUNT_CAP}) p) AS outbox_pending,
              (SELECT min(created_at) FROM event_outbox WHERE tenant_id = $1
                                     AND silver_projected_at IS NULL AND status <> 'dead_letter') AS oldest_pending,
              EXISTS (SELECT 1 FROM event_outbox WHERE tenant_id = $1
                      AND silver_projected_at IS NOT NULL) AS silver_projected,
              (SELECT count(*) FROM api_keys WHERE tenant_id = $1) AS api_keys
            """, tenant_id)
    oldest = row["oldest_pending"]
    age = (datetime.now(timezone.utc) - oldest).total_seconds() if oldest else None
    return {"bronze_events": row["bronze_events"], "outbox_pending": row["outbox_pending"],
            "oldest_pending_age_seconds": age, "silver_projected": int(bool(row["silver_projected"])),
            "api_keys": row["api_keys"]}


async def postgres_presence(tenant_id: str, refs: Iterable[str], *, pool: Any = None) -> dict[str, bool]:
    if pool is None:
        from repositories.repos import get_pool
        pool = await get_pool()
    if pool is None:
        return {}
    async with pool.acquire() as conn:
        known = await _tenant_tables(conn)
        tables_by_ref = {ref: authority_tables(ref, known) for ref in refs}
        tables = sorted({t for ts in tables_by_ref.values() for t in ts})
        if not tables:
            return {}
        # Identifiers come only from information_schema, never from input.
        sql = " UNION ALL ".join(
            f"SELECT '{t}' AS t, EXISTS (SELECT 1 FROM \"{t}\" WHERE tenant_id = $1) AS present"
            for t in tables)
        rows = await conn.fetch(sql, tenant_id)
    present = {r["t"]: bool(r["present"]) for r in rows}
    return {ref: any(present.get(t, False) for t in ts) for ref, ts in tables_by_ref.items() if ts}


def default_sources() -> ReadinessSources:
    from repositories.sdk_repos import SDKInstallationRepository
    from shared.intelligence_projections.generated_registry import PRODUCT_360_SURFACE_DEFINITIONS
    from tenancy.activation.service import ActivationService

    activation = ActivationService()
    installs = SDKInstallationRepository()

    async def _activation(tenant_id: str) -> Mapping[str, Any]:
        return await activation.get_status(tenant_id)

    return ReadinessSources(
        activation=_activation,
        installations=installs.list_fleet_for_tenant,
        pipeline=postgres_pipeline,
        presence=postgres_presence,
        surfaces=tuple(PRODUCT_360_SURFACE_DEFINITIONS.values()),
        launch=_recorded_launch_checks,
        tenant_surfaces=_tenant_surfaces,
    )


async def _tenant_surfaces(tenant_id: str) -> Optional[Mapping[str, Any]]:
    from tenancy.surfaces.readiness import tenant_surfaces_readiness

    return await tenant_surfaces_readiness(tenant_id)


async def _recorded_launch_checks(tenant_id: str) -> Mapping[str, Any]:
    from tenancy.tenant_readiness.service import TenantLaunchReadiness

    readiness = TenantLaunchReadiness()
    return await readiness.get(tenant_id) or readiness.evaluate(tenant_id, {})
