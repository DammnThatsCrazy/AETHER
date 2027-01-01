"""Consent PolicyDecision evidence surface and tenant data-boundary fences."""
from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from governance.policy import signal_use_matrix as matrix
from governance.policy.engine import consent_policy_engine
from governance.policy.fences import (
    FENCE_PERMITS,
    FenceError,
    category_floor,
    fence_resolver,
    stricter,
)
from governance.security.audit_ledger import audit_ledger
from governance.security.contracts import sanitize_metadata
from governance.security.request_context import tenant_actor
from shared.common.common import BadRequestError

router = APIRouter(prefix="/v1/policy", tags=["Policy"])

#: Raising or clearing a fence changes how a tenant's data may be used, so it
#: needs the same permission as managing consent (admins hold every permission).
_FENCE_MANAGE_PERMISSION = "consent:manage"


@router.get("/decisions")
async def list_policy_decisions(request: Request, limit: int = 100) -> dict:
    """List consent policy decisions for the calling tenant (evidence trail)."""
    actor = tenant_actor(request)
    decisions = await consent_policy_engine.list_decisions(actor.tenant_id, limit=limit)
    return {"decisions": decisions, "count": len(decisions)}


class FenceOverrideBody(BaseModel):
    fence: Literal["vault", "electric", "wrought_iron", "picket"]
    tenant_surface_id: Optional[str] = Field(
        default=None, description="Raise the fence for one tenant surface only."
    )
    reason: Optional[str] = Field(default=None, max_length=500)


@router.get("/fences")
async def list_fences(request: Request) -> dict:
    """Each data category's floor, the tenant's raises, and the effective fence."""
    actor = tenant_actor(request)
    request.state.tenant.require_permission("read")
    rows = await _fence_rows(actor.tenant_id)
    return {"fences": rows, "count": len(rows)}


@router.get("/posture")
async def privacy_posture(request: Request) -> dict:
    """The calling tenant's privacy posture (PC-15): its data boundaries, the
    purposes and retention governing its data, whether a revocation has touched
    its exports, Aether's subprocessors and the honest framework states."""
    from governance.policy.posture import tenant_posture

    actor = tenant_actor(request)
    request.state.tenant.require_permission("read")
    return await tenant_posture(actor.tenant_id, fence_rows=await _fence_rows(actor.tenant_id))


async def _fence_rows(tenant_id: str) -> list[dict]:
    overrides = await fence_resolver.list_overrides(tenant_id)
    categories = sorted({s.get("data_category") for s in matrix._index().values()})
    rows = []
    for cat in categories:
        floor = category_floor(cat)
        raises = [o for o in overrides if o.get("data_category") == cat]
        tenant_wide = [o.get("fence") for o in raises if not o.get("tenant_surface_id")]
        effective = stricter(floor, *tenant_wide)
        rows.append({
            "data_category": cat,
            "floor": floor,
            "effective_fence": effective,
            "permitted_uses": sorted(FENCE_PERMITS[effective]),
            "overrides": [
                {k: o.get(k) for k in ("fence", "tenant_surface_id", "reason", "set_by", "set_at")}
                for o in raises
            ],
        })
    return rows


@router.put("/fences/{data_category}")
async def raise_fence(data_category: str, body: FenceOverrideBody, request: Request) -> dict:
    """Raise a data category's fence. Lowering below the floor is refused."""
    actor = tenant_actor(request)
    request.state.tenant.require_permission(_FENCE_MANAGE_PERMISSION)
    try:
        record = await fence_resolver.set_override(
            tenant_id=actor.tenant_id,
            data_category=data_category,
            fence=body.fence,
            actor_id=actor.actor_id,
            tenant_surface_id=body.tenant_surface_id,
            reason=body.reason,
        )
    except FenceError as exc:
        await _audit(actor, "raise", data_category, "blocked", body.fence,
                     body.tenant_surface_id, str(exc))
        raise BadRequestError(str(exc)) from None
    await _audit(actor, "raise", data_category, "allowed", body.fence, body.tenant_surface_id)
    return {"override": record}


@router.delete("/fences/{data_category}")
async def clear_fence(
    data_category: str,
    request: Request,
    tenant_surface_id: Optional[str] = Query(default=None),
) -> dict:
    """Remove a tenant raise; the category returns to its floor, never below."""
    actor = tenant_actor(request)
    request.state.tenant.require_permission(_FENCE_MANAGE_PERMISSION)
    if category_floor(data_category) is None:
        raise BadRequestError(f"unknown data category {data_category!r}")
    cleared = await fence_resolver.clear_override(
        tenant_id=actor.tenant_id, data_category=data_category,
        tenant_surface_id=tenant_surface_id,
    )
    await _audit(actor, "clear", data_category, "allowed", None, tenant_surface_id)
    return {"cleared": cleared, "floor": category_floor(data_category)}


async def _audit(actor, op: str, category: str, outcome: str, fence: Optional[str],  # noqa: ANN001
                 surface: Optional[str], error: Optional[str] = None) -> None:
    await audit_ledger.record(
        actor_id=actor.actor_id,
        actor_type=actor.actor_type,
        event_type=f"data_boundary.fence_{op}",
        resource_type="data_boundary_fence",
        action=f"fence_{op}",
        outcome=outcome,
        tenant_id=actor.tenant_id,
        resource_id=category,
        ip_address=actor.ip_address,
        user_agent=actor.user_agent,
        metadata=sanitize_metadata({"fence": fence, "tenant_surface_id": surface, "error": error}),
    )


# ── per-viewer views (PC-07) ──────────────────────────────────────────────

class ViewerRuleBody(BaseModel):
    full_permission: str = Field(
        description="Viewers holding this permission see the category in full (admins always do).",
        max_length=64,
    )
    others_see: Literal["redacted", "existence", "none"]
    reason: Optional[str] = Field(default=None, max_length=500)


@router.get("/viewer-rules")
async def list_viewer_rules(request: Request) -> dict:
    """The tenant's per-category viewer rules and what the calling viewer gets."""
    from governance.policy.viewer_rules import viewer_rules

    actor = tenant_actor(request)
    tenant = request.state.tenant
    tenant.require_permission("read")
    rules = await viewer_rules.list_rules(actor.tenant_id)
    rows = []
    for rule in sorted(rules, key=lambda r: r.get("data_category") or ""):
        category = rule.get("data_category")
        rows.append({
            **{k: rule.get(k) for k in ("data_category", "full_permission", "others_see",
                                        "reason", "set_by", "set_at")},
            "your_view": await viewer_rules.view_for(actor.tenant_id, category, tenant),
        })
    return {"viewer_rules": rows, "count": len(rows)}


@router.put("/viewer-rules/{data_category}")
async def set_viewer_rule(data_category: str, body: ViewerRuleBody, request: Request) -> dict:
    """Choose who sees a category in full and what everyone else sees."""
    from governance.policy.viewer_rules import ViewerRuleError, viewer_rules

    actor = tenant_actor(request)
    request.state.tenant.require_permission(_FENCE_MANAGE_PERMISSION)
    try:
        record = await viewer_rules.set_rule(
            tenant_id=actor.tenant_id, data_category=data_category,
            full_permission=body.full_permission, others_see=body.others_see,
            actor_id=actor.actor_id, reason=body.reason,
        )
    except ViewerRuleError as exc:
        await _audit_viewer_rule(actor, "set", data_category, "blocked", body.others_see, str(exc))
        raise BadRequestError(str(exc)) from None
    await _audit_viewer_rule(actor, "set", data_category, "allowed", body.others_see)
    return {"viewer_rule": record}


@router.delete("/viewer-rules/{data_category}")
async def clear_viewer_rule(data_category: str, request: Request) -> dict:
    """Remove a category's viewer rule: every viewer sees it in full again."""
    from governance.policy.viewer_rules import viewer_rules

    actor = tenant_actor(request)
    request.state.tenant.require_permission(_FENCE_MANAGE_PERMISSION)
    if category_floor(data_category) is None:
        raise BadRequestError(f"unknown data category {data_category!r}")
    cleared = await viewer_rules.clear_rule(tenant_id=actor.tenant_id, data_category=data_category)
    await _audit_viewer_rule(actor, "clear", data_category, "allowed", None)
    return {"cleared": cleared}


async def _audit_viewer_rule(actor, op: str, category: str, outcome: str,  # noqa: ANN001
                             others_see: Optional[str], error: Optional[str] = None) -> None:
    await audit_ledger.record(
        actor_id=actor.actor_id,
        actor_type=actor.actor_type,
        event_type=f"data_boundary.viewer_rule_{op}",
        resource_type="data_boundary_viewer_rule",
        action=f"viewer_rule_{op}",
        outcome=outcome,
        tenant_id=actor.tenant_id,
        resource_id=category,
        ip_address=actor.ip_address,
        user_agent=actor.user_agent,
        metadata=sanitize_metadata({"others_see": others_see, "error": error}),
    )
