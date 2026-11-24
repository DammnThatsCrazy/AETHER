"""Rights decisions beside governed projection reads, in shadow (WO-01).

Decision 2026-11-24: rights on projection reads start in **shadow**. Every
governed 360 frame read asks the Effective Rights Resolver whether each of the
tenant's active sources may be rendered as tenant insights for that subject
(``render_insights`` to the tenant-internal destination). The decision is
recorded and changes nothing: the frame is returned exactly as before.
Enforcement follows once shadow decisions match expected access.

Two properties keep the shadow safe on the read path:

* **No added latency or failure.** :func:`schedule_projection_read_shadow` runs
  the evaluation off the request; any error is logged and dropped.
* **Bounded writes.** A decision for the same tenant, source, governing grant
  and subject is reused for :data:`DECISION_TTL_SECONDS`, so a busy frame does
  not insert one decision row per read per source.

The gate is ``RIGHTS_PROJECTION_READ_ROLLOUT`` (``off`` | ``shadow``; default
``off``). ``warn`` and ``enforce`` are not implemented for projection reads yet
and run as ``shadow``. Decisions carry ``artifact_class`` ``tenant_projection_read``
and each fresh evaluation is counted in ``rights_projection_read_shadow`` (one
row per tenant, surface and source; no subject references), so a reviewer can
see which reads enforcement would restrict (:func:`projection_shadow_summary`,
``GET /v1/rights/projection-shadow``).
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any, Awaitable, Callable, Iterable, Optional

from repositories.repos import BaseRepository

logger = logging.getLogger("aether.rights_irrl.projection_shadow")

ROLLOUT_ENV_VAR = "RIGHTS_PROJECTION_READ_ROLLOUT"
ARTIFACT_CLASS = "tenant_projection_read"
REQUESTED_USE = "render_insights"
DESTINATION = "tenant_internal"
PURPOSE = "tenant_projection_read"
DECISION_TTL_SECONDS = 300.0
MAX_SOURCES = 50
MAX_CACHE_ENTRIES = 20_000

_cache: dict[tuple[str, str, str, str, str], tuple[float, dict[str, Any]]] = {}


class ProjectionShadowRepository(BaseRepository):
    """One aggregate row per tenant, surface and source (no subject refs)."""

    def __init__(self) -> None:
        super().__init__("rights_projection_read_shadow")


def _repository() -> ProjectionShadowRepository:
    return ProjectionShadowRepository()


async def _aggregate(repo: Any, tenant_id: str, surface_id: str, summary: dict[str, Any]) -> None:
    """Count one fresh evaluation. Increments are best effort (shadow evidence)."""
    from datetime import datetime, timezone

    key = f"{tenant_id}:{surface_id}:{summary['source_id']}"
    existing = await repo.find_by_id(key) or {}
    denied = summary.get("allowed") is False
    row = {
        "id": key, "tenant_id": tenant_id, "surface_id": surface_id,
        "source_id": summary["source_id"],
        "evaluations": int(existing.get("evaluations") or 0) + 1,
        "would_restrict": int(existing.get("would_restrict") or 0) + (1 if denied else 0),
        "last_decision_id": summary.get("decision_id"),
        "last_allowed": summary.get("allowed"),
        "reason_codes": sorted(set(existing.get("reason_codes") or []) | set(summary.get("reason_codes") or [])),
        "last_evaluated_at": datetime.now(timezone.utc).isoformat(),
    }
    await (repo.update(key, row) if existing else repo.insert(key, row))
_pending: set[asyncio.Task] = set()


def rollout_mode() -> str:
    """``off`` or ``shadow``; anything else that is set runs as ``shadow``."""
    value = (os.getenv(ROLLOUT_ENV_VAR) or "off").strip().lower()
    if value in ("", "off"):
        return "off"
    if value != "shadow":
        logger.warning("%s=%s is not implemented for projection reads; running shadow",
                       ROLLOUT_ENV_VAR, value)
    return "shadow"


def _artifact_ref(surface_id: str, subject_kind: str, subject_id: str) -> str:
    return f"projection:{surface_id}:{subject_kind}:{subject_id}"


async def _active_source_ids(tenant_id: str) -> list[str]:
    from connectors.integrations.data_rights.service import data_rights_service

    grants = await data_rights_service.list_grants(tenant_id=tenant_id)
    sources = sorted({str(g.source_id) for g in grants
                      if g.source_id and str(getattr(g.status, "value", g.status)).lower() == "active"})
    return sources[:MAX_SOURCES]


def _summary(decision: Any, source_id: str) -> dict[str, Any]:
    return {
        "source_id": source_id,
        "decision_id": getattr(decision, "decision_id", None),
        "allowed": bool(getattr(decision, "allowed", False)),
        "reason_codes": list(getattr(decision, "reason_codes", []) or []),
        "grant_refs": list(getattr(decision, "source_grant_refs", []) or []),
    }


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
    """Resolve and record the read's rights decisions; never raises."""
    if rollout_mode() == "off":
        return {"mode": "off", "decisions": [], "would_restrict": []}
    from tenancy.rights_authority.contracts import RightsDecisionRequest

    if resolver is None:
        from tenancy.rights_authority.resolver import effective_rights_resolver as resolver
    subject_ref = f"{subject_kind}:{subject_id}"
    artifact = _artifact_ref(surface_id, subject_kind, subject_id)
    decisions: list[dict[str, Any]] = []
    try:
        sources = list(await (source_ids or _active_source_ids)(tenant_id))
    except Exception as exc:  # noqa: BLE001 - shadow never fails a read
        logger.warning("projection rights shadow: sources unavailable tenant=%s: %s",
                       tenant_id, type(exc).__name__)
        return {"mode": "shadow", "decisions": [], "would_restrict": [],
                "error": f"sources_unavailable:{type(exc).__name__}"}
    now = clock()
    for source_id in sources:
        try:
            grant = await resolver.governing_grant(tenant_id, source_id)
            grant_ref = str(getattr(grant, "data_rights_grant_id", "") or "")
            key = (tenant_id, surface_id, source_id, grant_ref, subject_ref)
            cached = _cache.get(key)
            if cached and now - cached[0] < DECISION_TTL_SECONDS:
                decisions.append({**cached[1], "reused": True})
                continue
            decision = await resolver.resolve_request(RightsDecisionRequest(
                tenant_id=tenant_id, source_id=source_id, artifact_ref=artifact,
                artifact_class=ARTIFACT_CLASS, actor=actor or "tenant_reader",
                actor_role="tenant_reader", requested_use=REQUESTED_USE,
                purpose=PURPOSE, destination=DESTINATION, subject_ref=subject_ref,
            ))
            summary = _summary(decision, source_id)
            if len(_cache) >= MAX_CACHE_ENTRIES:
                _cache.clear()
            _cache[key] = (now, summary)
            decisions.append(summary)
            try:
                await _aggregate(repo or _repository(), tenant_id, surface_id, summary)
            except Exception as exc:  # noqa: BLE001 - the decision itself is recorded
                logger.warning("projection rights shadow: aggregate not written: %s", type(exc).__name__)
        except Exception as exc:  # noqa: BLE001
            decisions.append({"source_id": source_id, "decision_id": None, "allowed": None,
                              "reason_codes": [f"resolver_unavailable:{type(exc).__name__}"]})
    would_restrict = sorted(d["source_id"] for d in decisions if d.get("allowed") is False)
    if would_restrict:
        logger.info("projection rights shadow: tenant=%s surface=%s would restrict %d source(s)",
                    tenant_id, surface_id, len(would_restrict))
    return {"mode": "shadow", "decisions": decisions, "would_restrict": would_restrict}


def schedule_projection_read_shadow(**kwargs: Any) -> Optional[asyncio.Task]:
    """Run :func:`evaluate_projection_read` off the request path."""
    if rollout_mode() == "off":
        return None
    try:
        task = asyncio.get_running_loop().create_task(evaluate_projection_read(**kwargs))
    except RuntimeError:
        return None
    _pending.add(task)
    task.add_done_callback(_pending.discard)
    return task


def shadow_frame_read(request: Any, frame_request: Any) -> Optional[asyncio.Task]:
    """Schedule the shadow for one governed frame read from its HTTP request."""
    tenant = getattr(getattr(request, "state", None), "tenant", None)
    actor = (getattr(tenant, "user_id", None) or getattr(tenant, "credential_class", None)
             or "tenant_reader")
    subject = frame_request.subject
    return schedule_projection_read_shadow(
        tenant_id=frame_request.tenantId, surface_id=frame_request.surfaceId,
        subject_kind=subject.kind, subject_id=subject.id, actor=str(actor))


async def projection_shadow_summary(tenant_id: str, *, repo: Any = None, limit: int = 1000) -> dict[str, Any]:
    """Recorded projection-read evaluations for a tenant, per surface and source."""
    repo = repo or _repository()
    rows = await repo.find_many(filters={"tenant_id": tenant_id}, limit=limit)
    rows = [r for r in rows if r.get("tenant_id") == tenant_id]
    restricted = [r for r in rows if int(r.get("would_restrict") or 0) > 0]
    return {
        "mode": rollout_mode(),
        "evaluations": sum(int(r.get("evaluations") or 0) for r in rows),
        "would_restrict": sum(int(r.get("would_restrict") or 0) for r in rows),
        "sources": sorted(({"surface_id": r.get("surface_id"), "source_id": r.get("source_id"),
                            "evaluations": int(r.get("evaluations") or 0),
                            "would_restrict": int(r.get("would_restrict") or 0),
                            "last_allowed": r.get("last_allowed"),
                            "last_decision_id": r.get("last_decision_id"),
                            "reason_codes": r.get("reason_codes") or []} for r in rows),
                          key=lambda r: (str(r["surface_id"]), str(r["source_id"]))),
        "restricted_reason_codes": sorted({c for r in restricted for c in (r.get("reason_codes") or [])}),
    }


def reset_cache() -> None:
    _cache.clear()


__all__ = [
    "ARTIFACT_CLASS",
    "ProjectionShadowRepository",
    "ROLLOUT_ENV_VAR",
    "evaluate_projection_read",
    "projection_shadow_summary",
    "reset_cache",
    "rollout_mode",
    "schedule_projection_read_shadow",
    "shadow_frame_read",
]
