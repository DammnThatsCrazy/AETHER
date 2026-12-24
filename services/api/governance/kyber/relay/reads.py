"""What a Kyber page reads that only an Aether route answers.

    GET  /v1/kyber/tenants                          the tenants an operator may open
    GET  /v1/kyber/tenants/{tenant_id}/read/{path}  one read, as that tenant
    POST /v1/kyber/tenants/{tenant_id}/ask/{path}   the same, for a read that takes a body
    GET  /v1/kyber/platform/read/{path}             one platform-wide read

A Kyber session is never admitted to a tenant's own routes, so a page asks here.
``{path}`` is the Aether path without ``/v1``. Aether's own route answers it,
inside the process and past the customer controls (rate limit, quota, metering):
an operator's look is not the tenant's use.

Which routes may be asked is a closed list, below, of the *matched route*, not of
the text in the URL. A route that is not listed does not exist here, and nothing
listed changes a tenant's data. A tenant read needs an active scope for that
tenant and runs under a context that holds the tenant and the one permission
listed with the route; a query or body that names another tenant is refused.
"""
from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Path, Query, Request, Response

from governance.admin.routes import _repo as tenants
from shared.common.common import APIResponse, BadRequestError, ForbiddenError, NotFoundError

from ..access.capabilities import ACTION_CLASS_READ
from ..access.dependencies import KyberAccessContext, require_kyber_access
from ..access.disclosure import DisclosureLevel
from .inside import (
    TENANT_NAMES, as_platform, as_tenant, dispatch, inner_scope, json_body, matched, only_this_tenant,
)

router = APIRouter(prefix="/v1/kyber", tags=["Kyber Reads"])

TenantId = Path(min_length=1, max_length=128)

#: Permission -> the tenant reads that need it.
_TENANT_READS: dict[str, tuple[str, ...]] = {
    "read": (
        "/v1/analytics/dashboard/summary",
        "/v1/attribution/journey/{user_id}",
        "/v1/attribution/runs",
        "/v1/automation/insights",
        "/v1/behavioral/entity/{entity_id}",
        "/v1/behavioral/entity/{entity_id}/signals",
        "/v1/cis/drift",
        "/v1/cis/forensics/{node_id}",
        "/v1/conversions",
        "/v1/demo-seed/status",
        "/v1/diagnostics/sdk/drift/incidents",
        "/v1/diagnostics/sdk/health",
        "/v1/diagnostics/sdk/health/{sdk_id}",
        "/v1/entities",
        "/v1/entities/{entity_id}",
        "/v1/fraud360/health",
        "/v1/fraud360/{subject_kind}/{subject_id}",
        "/v1/intelligence/alerts",
        "/v1/intelligence/entity/{entity_id}/cluster",
        "/v1/journeys",
        "/v1/journeys/{journey_id}/explain",
        "/v1/journeys/{journey_id}/steps",
        "/v1/journeys/{journey_id}/transitions",
        "/v1/measurement/health",
        "/v1/measurement/overview",
        "/v1/measurement/quality",
        "/v1/noesis/capabilities",
        "/v1/notifications/alerts",
        "/v1/notifications/intelligence",
        "/v1/profile/{user_id}",
        "/v1/profile/{user_id}/agents",
        "/v1/profile/{user_id}/attribution",
        "/v1/profile/{user_id}/cluster",
        "/v1/profile/{user_id}/clusters",
        "/v1/profile/{user_id}/consent",
        "/v1/profile/{user_id}/devices",
        "/v1/profile/{user_id}/graph",
        "/v1/profile/{user_id}/journeys",
        "/v1/profile/{user_id}/outcomes",
        "/v1/profile/{user_id}/provenance",
        "/v1/profile/{user_id}/quality",
        "/v1/profile/{user_id}/recommendations",
        "/v1/profile/{user_id}/sessions",
        "/v1/profile/{user_id}/social-intelligence",
        "/v1/profile/{user_id}/timeline",
        "/v1/profile/{user_id}/wallets",
        "/v1/profile360/{entity_type}/{entity_id}",
        "/v1/profile360/{entity_type}/{entity_id}/graph",
        "/v1/profile360/{entity_type}/{entity_id}/timeline",
        "/v1/risk360/health",
        "/v1/risk360/{subject_kind}/{subject_id}",
        "/v1/spend",
        "/v1/spend/reconciliation",
        "/v1/suggestions",
        "/v1/suggestions/review-queue",
        "/v1/suggestions/summary",
    ),
    "campaign:read": (
        "/v1/campaigns/{campaign_id}",
        "/v1/campaigns/{campaign_id}/clusters",
        "/v1/campaigns/{campaign_id}/conversions",
        "/v1/campaigns/{campaign_id}/entities",
        "/v1/campaigns/{campaign_id}/journeys",
        "/v1/campaigns/{campaign_id}/overview",
        "/v1/campaigns/{campaign_id}/population",
    ),
    "agent:manage": (
        "/v1/agent/briefings",
        "/v1/agent/health",
        "/v1/agent/objectives",
        "/v1/agent/ops/alerts",
        "/v1/agent/runs",
        "/v1/agent/runs/stuck",
        "/v1/agent/status",
    ),
    "admin": ("/v1/config/sdk/rollout",),
    "analytics": ("/v1/work-evidence/economics/diagnostics",),
}

#: Permission -> the tenant reads that take a body. Each only answers a question.
_TENANT_QUESTIONS: dict[str, tuple[str, ...]] = {
    "read": ("/v1/analytics/events/query", "/v1/noesis/query"),
    "campaign:read": ("/v1/campaigns/{campaign_id}/graph",),
}

#: Tenant reads that ask for a Kyber operator, not for a tenant permission.
_OPERATOR_READS = frozenset({"/v1/comms/admin/health", "/v1/comms/admin/sync-runs"})

#: The same, but these take the tenant from the operator's open tenant.
_OPEN_TENANT_READS = frozenset({"/v1/model-runtime/entitlements", "/v1/model-runtime/traces"})

#: Platform-wide reads that hold no tenant's detail.
_PLATFORM_READS = frozenset({
    "/v1/config/sdk/versions",
    "/v1/diagnostics/circuit-breakers",
    "/v1/diagnostics/health",
    "/v1/health/pipeline",
    "/v1/ml/models",
    "/v1/model-runtime/health",
    "/v1/model-runtime/registry",
    "/v1/model-runtime/usage",
})

#: Platform-wide reads that name tenants, or quote an error that might.
_PLATFORM_DETAIL_READS = frozenset({
    "/v1/cis/health/global",
    "/v1/comms/admin/health",
    "/v1/diagnostics/errors",
    "/v1/diagnostics/report",
})

#: Held by every role that may open a tenant, and by no role that may not.
_SEES_TENANTS = "kyber.graph.entities.cross_tenant.read"


def _by_template(listed: dict[str, tuple[str, ...]]) -> dict[str, str]:
    return {template: permission for permission, templates in listed.items() for template in templates}


_READ_PERMISSION = _by_template(_TENANT_READS)
_QUESTION_PERMISSION = _by_template(_TENANT_QUESTIONS)

_READ = Depends(require_kyber_access(
    "kyber.tenant.mirror.read", disclosure=DisclosureLevel.D3_TENANT_VISIBLE,
    action_class=ACTION_CLASS_READ, tenant_scope="required",
))
_PLATFORM = Depends(require_kyber_access(
    "kyber.platform.health.read", disclosure=DisclosureLevel.D1_FLEET_AGGREGATE, action_class=ACTION_CLASS_READ,
))
_LIST = Depends(require_kyber_access(
    _SEES_TENANTS, disclosure=DisclosureLevel.D2_TENANT_MASKED, action_class=ACTION_CLASS_READ,
))


@router.get("/tenants")
async def list_tenants(
    limit: int = Query(default=25, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    context: KyberAccessContext = _LIST,
) -> dict[str, Any]:
    """Which tenants there are, so that one can be opened. No contact, key or bill."""
    rows = await tenants.find_many(filters={}, limit=limit, offset=offset)
    return APIResponse(data={
        "tenants": [{k: row.get(k) for k in ("id", "name", "plan", "status", "created_at")} for row in rows],
        "total": await tenants.count({}),
    }).to_dict()


@router.get("/tenants/{tenant_id}/read/{path:path}")
async def read_as_tenant(
    path: str, request: Request, tenant_id: str = TenantId, context: KyberAccessContext = _READ,
) -> Response:
    scope = inner_scope(request, "GET", path)
    template = matched(request, scope)
    permission = _READ_PERMISSION.get(template)
    if permission is None and template not in _OPERATOR_READS | _OPEN_TENANT_READS:
        raise NotFoundError("Tenant read")
    only_this_tenant(tenant_id, request)
    if permission is None:
        if template in _OPERATOR_READS:
            # Without a tenant under this exact name, the route would answer for all of them.
            asked = [(k, v) for k, v in request.query_params.multi_items() if k not in TENANT_NAMES]
            scope["query_string"] = urlencode([*asked, ("tenant_id", tenant_id)]).encode()
        return await dispatch(request, scope, as_tenant(tenant_id, "read", context),
                               operator=context)
    return await dispatch(request, scope, as_tenant(tenant_id, permission, context))


@router.post("/tenants/{tenant_id}/ask/{path:path}")
async def ask_as_tenant(
    path: str, request: Request, tenant_id: str = TenantId, context: KyberAccessContext = _READ,
) -> Response:
    scope = inner_scope(request, "POST", path)
    permission = _QUESTION_PERMISSION.get(matched(request, scope))
    if permission is None:
        raise NotFoundError("Tenant read")
    body = await json_body(request)
    only_this_tenant(tenant_id, request, body)
    return await dispatch(request, scope, as_tenant(tenant_id, permission, context), body=body)


@router.get("/platform/read/{path:path}")
async def read_platform(
    path: str, request: Request, context: KyberAccessContext = _PLATFORM,
) -> Response:
    scope = inner_scope(request, "GET", path)
    template = matched(request, scope)
    if template not in _PLATFORM_READS | _PLATFORM_DETAIL_READS:
        raise NotFoundError("Platform read")
    if template in _PLATFORM_DETAIL_READS and _SEES_TENANTS not in context.capabilities:
        raise ForbiddenError("Your Kyber role does not allow this", details={"denial_reason": "capability_missing"})
    if any(name in request.query_params for name in TENANT_NAMES):
        raise BadRequestError("A platform read names no tenant")
    return await dispatch(request, scope, as_platform(context), operator=context)
