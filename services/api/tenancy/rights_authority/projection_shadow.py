"""Rights decisions beside governed reads and exports, in shadow (WO-01).

Decision 2026-11-24: rights on projection reads start in **shadow**; exports
follow the same ladder. The Effective Rights Resolver decides, per source the
read or export draws on, whether the use is allowed. The decision is recorded
and changes nothing. Enforcement follows once shadow decisions match expected
access.

Each use is a :class:`ShadowUse` with its own gate (blueprint §16: rollout per
gate, no global flip):

* **projection reads** (``RIGHTS_PROJECTION_READ_ROLLOUT``): every governed 360
  frame read, every financial evidence answer, lake read and raw-record read
  (:func:`govern_read`), per source the tenant holds or held a grant for, ``render_insights`` to
  ``tenant_internal`` for that subject. Scheduled off the request path
  (:func:`shadow_frame_read`) so the read gains no latency or failure.
* **exports** (``RIGHTS_EXPORT_ROLLOUT``): every generated export artifact and
  every route that hands data out (:func:`govern_export`), per source the tenant
  holds or held a grant for, ``export`` to ``tenant_export``. An exporter's
  ``per_source`` breakdown counts rows under its own labels (``rows``,
  ``consent``); those are not rights sources and are never decided on.

Gates are ``off`` (default), ``shadow`` or ``enforce``; ``warn`` runs as
``shadow``. In ``enforce`` the same decisions are taken before the data leaves:

* a governed frame read is decided synchronously before the frame is built
  (:func:`enforce_frame_read`). Frames do not carry per-source provenance, so
  enforcement is at frame granularity: when any source the tenant holds is
  denied the use, or its decision is unavailable (fail closed), the read raises
  :class:`RightsRestricted` and the route answers 403 ``rights_restricted``
  naming the sources and reason codes. Every source is decided in
  ``enforce`` (up to :data:`MAX_ENFORCED_SOURCES`; a larger set is refused);
  ``shadow`` evaluates the first :data:`MAX_SOURCES` and reports ``truncated``;
* an export job is decided after the artifact is generated and before it is
  written (:func:`enforce_export`); a restricted export fails the job and no
  artifact is stored;
* a route that hands data out is decided before it answers
  (:func:`govern_export`), downloads included: an artifact made while a grant
  was active is refused once the grant no longer allows the use.

A tenant that never held a grant has nothing to restrict and is allowed. A decision for the same tenant, use,
scope, source, grant and subject is reused for :data:`DECISION_TTL_SECONDS`, so
busy reads do not insert a decision row per read per source. Fresh evaluations
are counted in ``rights_projection_read_shadow``: one row per tenant, use scope
and source, holding no subject reference. ``GET /v1/rights/projection-shadow``
summarizes them (:func:`projection_shadow_summary`).

Retention has its own gate (``RIGHTS_RETENTION_ROLLOUT``) and its own authority:
:mod:`tenancy.rights_authority.retention_authority`.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Coroutine, Iterable, Optional

from repositories.repos import BaseRepository

logger = logging.getLogger("aether.rights_irrl.projection_shadow")

DECISION_TTL_SECONDS = 300.0
MAX_SOURCES = 50
#: In ``enforce`` every source is decided (a skipped source could let its data
#: out). Past this bound the use is refused rather than partially evaluated.
MAX_ENFORCED_SOURCES = 1000
MAX_CACHE_ENTRIES = 20_000


@dataclass(frozen=True)
class ShadowUse:
    name: str
    env_var: str
    requested_use: str
    destination: str
    purpose: str
    artifact_class: str
    actor_role: str


PROJECTION_READ = ShadowUse("projection_read", "RIGHTS_PROJECTION_READ_ROLLOUT", "render_insights",
                            "tenant_internal", "tenant_projection_read", "tenant_projection_read",
                            "tenant_reader")
EXPORT = ShadowUse("export", "RIGHTS_EXPORT_ROLLOUT", "export", "tenant_export", "tenant_export",
                   "tenant_export", "tenant_exporter")

# Backwards-compatible names for the projection gate.
ROLLOUT_ENV_VAR = PROJECTION_READ.env_var
ARTIFACT_CLASS = PROJECTION_READ.artifact_class

_cache: dict[tuple[str, ...], tuple[float, dict[str, Any]]] = {}
_pending: set[asyncio.Task] = set()


class ProjectionShadowRepository(BaseRepository):
    """One aggregate row per tenant, use scope and source (no subject refs)."""

    def __init__(self) -> None:
        super().__init__("rights_projection_read_shadow")


def _repository() -> ProjectionShadowRepository:
    return ProjectionShadowRepository()


def rollout_mode(use: ShadowUse = PROJECTION_READ) -> str:
    """``off``, ``shadow`` or ``enforce``; any other set value runs as ``shadow``."""
    value = (os.getenv(use.env_var) or "off").strip().lower()
    if value in ("", "off"):
        return "off"
    if value == "enforce":
        return "enforce"
    if value != "shadow":
        logger.warning("%s=%s is not implemented for %s; running shadow", use.env_var, value, use.name)
    return "shadow"


class RightsRestricted(Exception):
    """An enforced use was denied for at least one source."""

    def __init__(self, use: str, restricted: list[str], reason_codes: list[str]) -> None:
        super().__init__(f"{use} restricted for {len(restricted)} source(s)")
        self.use = use
        self.restricted = restricted
        self.reason_codes = reason_codes

    def detail(self) -> dict[str, Any]:
        return {"code": "rights_restricted", "use": self.use,
                "restricted_sources": self.restricted, "reason_codes": self.reason_codes}


async def _active_source_ids(tenant_id: str) -> list[str]:
    """Every source the tenant has ever held a grant for, whatever its status.

    A revoked, expired or suspended grant does not remove that source's data
    from what reads and exports draw on, so the source is still decided: the
    resolver denies it (``grant_revoked``, ``no_grant`` ...). Listing only active
    grants would drop exactly the sources that must be restricted.
    """
    from connectors.integrations.data_rights.service import data_rights_service

    grants = await data_rights_service.list_grants(tenant_id=tenant_id)
    return sorted({str(g.source_id) for g in grants if g.source_id})


def _summary(decision: Any, source_id: str) -> dict[str, Any]:
    return {
        "source_id": source_id,
        "decision_id": getattr(decision, "decision_id", None),
        "allowed": bool(getattr(decision, "allowed", False)),
        "reason_codes": list(getattr(decision, "reason_codes", []) or []),
        "grant_refs": list(getattr(decision, "source_grant_refs", []) or []),
    }


async def _aggregate(repo: Any, use: ShadowUse, tenant_id: str, scope_id: str,
                     summary: dict[str, Any]) -> None:
    """Count one fresh evaluation. Increments are best effort (shadow evidence)."""
    from datetime import datetime, timezone

    key = f"{tenant_id}:{scope_id}:{summary['source_id']}"
    existing = await repo.find_by_id(key) or {}
    denied = summary.get("allowed") is False
    row = {
        "id": key, "tenant_id": tenant_id, "use": use.name, "surface_id": scope_id,
        "source_id": summary["source_id"],
        "evaluations": int(existing.get("evaluations") or 0) + 1,
        "would_restrict": int(existing.get("would_restrict") or 0) + (1 if denied else 0),
        "last_decision_id": summary.get("decision_id"),
        "last_allowed": summary.get("allowed"),
        "reason_codes": sorted(set(existing.get("reason_codes") or []) | set(summary.get("reason_codes") or [])),
        "last_evaluated_at": datetime.now(timezone.utc).isoformat(),
    }
    await (repo.update(key, row) if existing else repo.insert(key, row))


async def evaluate_shadow(
    use: ShadowUse,
    *,
    tenant_id: str,
    scope_id: str,
    artifact_ref: str,
    actor: str,
    subject_ref: Optional[str] = None,
    resolver: Any = None,
    source_ids: Optional[Callable[[str], Awaitable[Iterable[str]]]] = None,
    repo: Any = None,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Resolve and record one use's rights decisions per source; never raises."""
    mode = rollout_mode(use)
    if mode == "off":
        return {"mode": "off", "decisions": [], "would_restrict": []}
    from tenancy.rights_authority.contracts import RightsDecisionRequest

    if resolver is None:
        from tenancy.rights_authority.resolver import effective_rights_resolver as resolver
    decisions: list[dict[str, Any]] = []
    try:
        sources = list(await (source_ids or _active_source_ids)(tenant_id))
    except Exception as exc:  # noqa: BLE001 - shadow never fails the caller
        logger.warning("%s rights shadow: sources unavailable tenant=%s: %s",
                       use.name, tenant_id, type(exc).__name__)
        return {"mode": mode, "decisions": [], "would_restrict": [],
                "error": f"sources_unavailable:{type(exc).__name__}"}
    total = len(sources)
    if mode == "enforce" and total > MAX_ENFORCED_SOURCES:
        # Fail closed: a partial evaluation cannot allow the use.
        return {"mode": mode, "decisions": [], "would_restrict": [], "sources_total": total,
                "error": f"source_set_exceeds_evaluation_limit:{total}"}
    limit = MAX_ENFORCED_SOURCES if mode == "enforce" else MAX_SOURCES
    now = clock()
    for source_id in sources[:limit]:
        try:
            grant = await resolver.governing_grant(tenant_id, source_id)
            grant_ref = str(getattr(grant, "data_rights_grant_id", "") or "")
            key = (use.name, tenant_id, scope_id, source_id, grant_ref, subject_ref or "")
            cached = _cache.get(key)
            if cached and now - cached[0] < DECISION_TTL_SECONDS:
                decisions.append({**cached[1], "reused": True})
                continue
            decision = await resolver.resolve_request(RightsDecisionRequest(
                tenant_id=tenant_id, source_id=source_id, artifact_ref=artifact_ref,
                artifact_class=use.artifact_class, actor=actor or use.actor_role,
                actor_role=use.actor_role, requested_use=use.requested_use,
                purpose=use.purpose, destination=use.destination, subject_ref=subject_ref,
            ))
            summary = _summary(decision, source_id)
            if len(_cache) >= MAX_CACHE_ENTRIES:
                _cache.clear()
            _cache[key] = (now, summary)
            decisions.append(summary)
            try:
                await _aggregate(repo or _repository(), use, tenant_id, scope_id, summary)
            except Exception as exc:  # noqa: BLE001 - the decision itself is recorded
                logger.warning("%s rights shadow: aggregate not written: %s", use.name, type(exc).__name__)
        except Exception as exc:  # noqa: BLE001
            decisions.append({"source_id": source_id, "decision_id": None, "allowed": None,
                              "reason_codes": [f"resolver_unavailable:{type(exc).__name__}"]})
    would_restrict = sorted(d["source_id"] for d in decisions if d.get("allowed") is False)
    if would_restrict:
        logger.info("%s rights shadow: tenant=%s scope=%s would restrict %d source(s)",
                    use.name, tenant_id, scope_id, len(would_restrict))
    result = {"mode": mode, "decisions": decisions, "would_restrict": would_restrict,
              "sources_total": total}
    if total > limit:  # shadow only: enforce refused above
        result["truncated"] = True
    return result


def _raise_if_restricted(use: ShadowUse, result: dict[str, Any]) -> None:
    """Fail closed: a denied or undecidable source restricts an enforced use."""
    if result.get("error"):
        raise RightsRestricted(use.name, [], [str(result["error"])])
    blocked = [d for d in result.get("decisions") or [] if d.get("allowed") is not True]
    if blocked:
        raise RightsRestricted(use.name, sorted(str(d.get("source_id")) for d in blocked),
                               sorted({c for d in blocked for c in (d.get("reason_codes") or [])}))


# ── Projection reads ───────────────────────────────────────────────────────────

async def evaluate_projection_read(
    *,
    tenant_id: str,
    surface_id: str,
    subject_kind: str,
    subject_id: str,
    actor: str,
    resolver: Any = None,
    source_ids: Optional[Callable[[str], Awaitable[Iterable[str]]]] = None,
    repo: Any = None,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    return await evaluate_shadow(
        PROJECTION_READ, tenant_id=tenant_id, scope_id=surface_id,
        artifact_ref=f"projection:{surface_id}:{subject_kind}:{subject_id}",
        actor=actor, subject_ref=f"{subject_kind}:{subject_id}", resolver=resolver,
        source_ids=source_ids, repo=repo, clock=clock)


def _schedule(evaluation: Coroutine[Any, Any, Any]) -> Optional[asyncio.Task]:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        evaluation.close()
        return None
    task = loop.create_task(evaluation)
    _pending.add(task)
    task.add_done_callback(_pending.discard)
    return task


def schedule_projection_read_shadow(**kwargs: Any) -> Optional[asyncio.Task]:
    """Run :func:`evaluate_projection_read` off the request path."""
    if rollout_mode(PROJECTION_READ) == "off":
        return None
    return _schedule(evaluate_projection_read(**kwargs))


def _frame_read_args(request: Any, frame_request: Any) -> dict[str, Any]:
    tenant = getattr(getattr(request, "state", None), "tenant", None)
    actor = (getattr(tenant, "user_id", None) or getattr(tenant, "credential_class", None)
             or "tenant_reader")
    subject = frame_request.subject
    return {"tenant_id": frame_request.tenantId, "surface_id": frame_request.surfaceId,
            "subject_kind": subject.kind, "subject_id": subject.id, "actor": str(actor)}


def shadow_frame_read(request: Any, frame_request: Any) -> Optional[asyncio.Task]:
    """Schedule the shadow for one governed frame read from its HTTP request.

    In ``enforce`` the decision was already taken by :func:`enforce_frame_read`.
    """
    if rollout_mode(PROJECTION_READ) != "shadow":
        return None
    return schedule_projection_read_shadow(**_frame_read_args(request, frame_request))


async def enforce_frame_read(request: Any, frame_request: Any, **kwargs: Any) -> None:
    """In ``enforce``, decide the read before the frame is built; else no-op."""
    if rollout_mode(PROJECTION_READ) != "enforce":
        return
    result = await evaluate_projection_read(**_frame_read_args(request, frame_request), **kwargs)
    _raise_if_restricted(PROJECTION_READ, result)


def sources_named(*prefixes: str) -> Callable[[str], Awaitable[Iterable[str]]]:
    """Only the tenant's sources under these names, for a read that knows what it draws on."""
    async def held(tenant_id: str) -> Iterable[str]:
        return [source for source in await _active_source_ids(tenant_id) if source.startswith(prefixes)]
    return held


async def govern_read(request: Any, *, scope_id: str, subject_kind: str, subject_id: str,
                      **kwargs: Any) -> None:
    """The WO-01 rights decision for a governed read other than a 360 frame.

    Same gate as frames (``RIGHTS_PROJECTION_READ_ROLLOUT``): ``shadow``
    schedules the decision off the request path; ``enforce`` decides before
    the read and raises :class:`RightsRestricted`; ``off`` does nothing. Pass
    ``source_ids`` when the read knows its sources, so that a withdrawn grant
    does not close reads that never touch that source.
    """
    mode = rollout_mode(PROJECTION_READ)
    if mode == "off":
        return
    tenant = getattr(getattr(request, "state", None), "tenant", None)
    args = {"tenant_id": str(getattr(tenant, "tenant_id", "") or ""), "surface_id": scope_id,
            "subject_kind": subject_kind, "subject_id": subject_id,
            "actor": str(getattr(tenant, "user_id", None) or getattr(tenant, "credential_class", None)
                         or "tenant_reader")}
    if mode == "enforce":
        _raise_if_restricted(PROJECTION_READ, await evaluate_projection_read(**args, **kwargs))
    else:
        schedule_projection_read_shadow(**args, **kwargs)


async def require_governed_read(request: Any, *, scope_id: str, subject_kind: str, subject_id: str,
                                **kwargs: Any) -> None:
    """:func:`govern_read` for a route: a refused read answers 403 ``rights_restricted``."""
    from fastapi import HTTPException

    try:
        await govern_read(request, scope_id=scope_id, subject_kind=subject_kind, subject_id=subject_id, **kwargs)
    except RightsRestricted as exc:
        raise HTTPException(status_code=403, detail=exc.detail()) from exc


# ── Exports ────────────────────────────────────────────────────────────────────

async def shadow_export(
    *,
    tenant_id: str,
    export_type: str,
    artifact_id: str,
    actor: Optional[str],
    resolver: Any = None,
    source_ids: Optional[Callable[[str], Awaitable[Iterable[str]]]] = None,
    repo: Any = None,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Decide ``export`` for each source the tenant holds or held; never raises."""
    return await evaluate_shadow(
        EXPORT, tenant_id=tenant_id, scope_id=f"export:{export_type}",
        artifact_ref=f"export:{artifact_id}", actor=actor or EXPORT.actor_role,
        resolver=resolver, source_ids=source_ids, repo=repo, clock=clock)


async def enforce_export(*, job_id: str, **kwargs: Any) -> None:
    """In ``enforce``, decide an export before its artifact is written; else no-op."""
    if rollout_mode(EXPORT) != "enforce":
        return
    _raise_if_restricted(EXPORT, await shadow_export(artifact_id=f"job:{job_id}", **kwargs))


async def govern_export(request: Any, export_type: str, *, tenant_id: Optional[str] = None,
                        artifact_id: Optional[str] = None, **kwargs: Any) -> None:
    """The export decision for a route that hands data out.

    Call it after the route's own permission check and before any data is read.
    ``off`` does nothing, ``shadow`` schedules the decision off the request path,
    ``enforce`` decides first and answers 403 ``rights_restricted``.
    """
    mode = rollout_mode(EXPORT)
    if mode == "off":
        return
    state = getattr(request, "state", None)
    tenant = getattr(state, "tenant", None)
    args = {"tenant_id": str(tenant_id or getattr(tenant, "tenant_id", "") or ""),
            "export_type": export_type,
            "artifact_id": str(artifact_id or f"request:{getattr(state, 'request_id', None) or 'unidentified'}"),
            "actor": getattr(tenant, "user_id", None) or getattr(tenant, "credential_class", None)}
    if mode == "shadow":
        _schedule(shadow_export(**args, **kwargs))
        return
    try:
        _raise_if_restricted(EXPORT, await shadow_export(**args, **kwargs))
    except RightsRestricted as exc:
        from fastapi import HTTPException

        logger.info("export refused tenant=%s type=%s sources=%d", args["tenant_id"], export_type,
                    len(exc.restricted))
        raise HTTPException(status_code=403, detail=exc.detail()) from exc


async def may_release(tenant_id: str, export_type: str, artifact_id: str) -> bool:
    """Whether ``tenant_id`` may hand this to someone outside its workspace.

    For a reader who is not the owner: the caller answers as if the item were
    not there, because the restricted sources are the owner's business.
    """
    mode = rollout_mode(EXPORT)
    if mode == "off":
        return True
    evaluation = shadow_export(tenant_id=tenant_id, export_type=export_type,
                               artifact_id=artifact_id, actor=None)
    if mode == "shadow":
        _schedule(evaluation)
        return True
    try:
        _raise_if_restricted(EXPORT, await evaluation)
    except RightsRestricted as exc:
        logger.info("release refused tenant=%s type=%s sources=%d", tenant_id, export_type,
                    len(exc.restricted))
        return False
    return True


# ── Review ─────────────────────────────────────────────────────────────────────

async def projection_shadow_summary(tenant_id: str, *, repo: Any = None, limit: int = 1000) -> dict[str, Any]:
    """Recorded shadow evaluations for a tenant, per use scope and source."""
    repo = repo or _repository()
    rows = await repo.find_many(filters={"tenant_id": tenant_id}, limit=limit)
    rows = [r for r in rows if r.get("tenant_id") == tenant_id]
    restricted = [r for r in rows if int(r.get("would_restrict") or 0) > 0]
    by_use: dict[str, dict[str, int]] = {}
    for r in rows:
        bucket = by_use.setdefault(str(r.get("use") or PROJECTION_READ.name), {"evaluations": 0, "would_restrict": 0})
        bucket["evaluations"] += int(r.get("evaluations") or 0)
        bucket["would_restrict"] += int(r.get("would_restrict") or 0)
    return {
        "mode": rollout_mode(PROJECTION_READ),
        "modes": {use.name: rollout_mode(use) for use in (PROJECTION_READ, EXPORT)},
        "evaluations": sum(int(r.get("evaluations") or 0) for r in rows),
        "would_restrict": sum(int(r.get("would_restrict") or 0) for r in rows),
        "by_use": by_use,
        "sources": sorted(({"use": r.get("use") or PROJECTION_READ.name,
                            "surface_id": r.get("surface_id"), "source_id": r.get("source_id"),
                            "evaluations": int(r.get("evaluations") or 0),
                            "would_restrict": int(r.get("would_restrict") or 0),
                            "last_allowed": r.get("last_allowed"),
                            "last_decision_id": r.get("last_decision_id"),
                            "reason_codes": r.get("reason_codes") or []} for r in rows),
                          key=lambda r: (str(r["use"]), str(r["surface_id"]), str(r["source_id"]))),
        "restricted_reason_codes": sorted({c for r in restricted for c in (r.get("reason_codes") or [])}),
    }


def reset_cache() -> None:
    _cache.clear()


__all__ = [
    "ARTIFACT_CLASS",
    "EXPORT",
    "PROJECTION_READ",
    "ProjectionShadowRepository",
    "ROLLOUT_ENV_VAR",
    "RightsRestricted",
    "require_governed_read",
    "ShadowUse",
    "evaluate_projection_read",
    "enforce_export",
    "enforce_frame_read",
    "evaluate_shadow",
    "govern_export",
    "govern_read",
    "may_release",
    "projection_shadow_summary",
    "reset_cache",
    "rollout_mode",
    "schedule_projection_read_shadow",
    "shadow_export",
    "shadow_frame_read",
]
