"""What an operator may change from a Kyber page through an Aether route.

    POST /v1/kyber/tenants/{tenant_id}/suggestions/{suggestion_id}/{approve,reject,suppress}
    POST /v1/kyber/tenants/{tenant_id}/delivery/jobs/{job_id}/replay
    POST /v1/kyber/tenants/{tenant_id}/attribution/backfills
    POST /v1/kyber/tenants/{tenant_id}/journeys/{journey_id}/rebuild
    POST /v1/kyber/tenants/{tenant_id}/web3/transactions/verify
    POST /v1/kyber/tenants/{tenant_id}/comms/admin/{state/rebuild,graph/reproject,suppressions/reconcile}
    POST /v1/kyber/tenants/{tenant_id}/agent/briefings/generate
    POST /v1/kyber/platform/diagnostics/errors/{fingerprint}/suppress

One route per change, so that each asks for its own capability; there is no
general way to write. Aether's own route does the work and keeps its own rules.
The author is always the signed-in operator: a body that names one is refused.

Erasing a customer's communications has no route here. No Kyber capability
covers it, and it cannot be undone.
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, Path, Request, Response

from shared.common.common import BadRequestError, NotFoundError

from ..access.capabilities import ACTION_CLASS_ANNOTATE, ACTION_CLASS_RECOMPUTE
from ..access.dependencies import KyberAccessContext, require_kyber_access
from ..access.disclosure import DisclosureLevel
from .inside import as_platform, as_tenant, dispatch, inner_scope, json_body, matched, only_this_tenant

router = APIRouter(prefix="/v1/kyber", tags=["Kyber Changes"])

TenantId = Path(min_length=1, max_length=128)

_AUTHOR_NAMES = ("actor", "actor_id", "approved_by", "created_by", "operator_id", "user_id")


def _access(capability: str, action_class: int) -> Any:
    return Depends(require_kyber_access(
        capability, disclosure=DisclosureLevel.D3_TENANT_VISIBLE,
        action_class=action_class, tenant_scope="required",
    ))


_MANAGE = _access("kyber.incident.manage", ACTION_CLASS_ANNOTATE)
_REPLAY = _access("kyber.command.replay", ACTION_CLASS_RECOMPUTE)
_RECOMPUTE = _access("kyber.command.recompute", ACTION_CLASS_RECOMPUTE)
_REBUILD = _access("kyber.command.rebuild", ACTION_CLASS_RECOMPUTE)
_QUIET = Depends(require_kyber_access(
    "kyber.incident.manage", disclosure=DisclosureLevel.D1_FLEET_AGGREGATE, action_class=ACTION_CLASS_ANNOTATE,
))


async def _change(
    request: Request, tenant_id: str, context: KyberAccessContext, template: str, *,
    permission: str = "write", query: Optional[dict[str, str]] = None, as_operator: bool = False,
) -> Response:
    """Ask ``template`` to make one change in ``tenant_id``, for ``context``'s operator."""
    body = await json_body(request)
    only_this_tenant(tenant_id, request, body)
    if any(name in body for name in _AUTHOR_NAMES):
        raise BadRequestError("The author is the signed-in operator; the body must not name one")
    if as_operator:
        body["tenant_id"] = tenant_id
    scope = inner_scope(request, "POST", template.format(**request.path_params), query or {})
    # The id is part of the path: it must not turn this into another route.
    if matched(request, scope) != f"/v1/{template}":
        raise NotFoundError("Tenant change")
    tenant = as_tenant(tenant_id, permission, context)
    tenant.permissions.append("read")
    return await dispatch(request, scope, tenant, operator=context if as_operator else None, body=body)


# The registry declares this one D4, which is what makes the boundary ask for the
# step-up: an approved suggestion can be sent to the customer's own channels.
@router.post("/tenants/{tenant_id}/suggestions/{suggestion_id}/approve")
async def approve_suggestion(
    suggestion_id: str, request: Request, tenant_id: str = TenantId, context: KyberAccessContext = _REBUILD,
) -> Response:
    return await _change(request, tenant_id, context, "suggestions/{suggestion_id}/approve")


@router.post("/tenants/{tenant_id}/suggestions/{suggestion_id}/reject")
async def reject_suggestion(
    suggestion_id: str, request: Request, tenant_id: str = TenantId, context: KyberAccessContext = _MANAGE,
) -> Response:
    return await _change(request, tenant_id, context, "suggestions/{suggestion_id}/reject")


@router.post("/tenants/{tenant_id}/suggestions/{suggestion_id}/suppress")
async def suppress_suggestion(
    suggestion_id: str, request: Request, tenant_id: str = TenantId, context: KyberAccessContext = _MANAGE,
) -> Response:
    return await _change(request, tenant_id, context, "suggestions/{suggestion_id}/suppress")


@router.post("/tenants/{tenant_id}/delivery/jobs/{job_id}/replay")
async def replay_delivery_job(
    job_id: str, request: Request, tenant_id: str = TenantId, context: KyberAccessContext = _REPLAY,
) -> Response:
    return await _change(request, tenant_id, context, "delivery/jobs/{job_id}/replay", query={"tenantId": tenant_id})


@router.post("/tenants/{tenant_id}/attribution/backfills")
async def backfill_attribution(
    request: Request, tenant_id: str = TenantId, context: KyberAccessContext = _RECOMPUTE,
) -> Response:
    return await _change(request, tenant_id, context, "attribution/backfills")


@router.post("/tenants/{tenant_id}/journeys/{journey_id}/rebuild")
async def rebuild_journey(
    journey_id: str, request: Request, tenant_id: str = TenantId, context: KyberAccessContext = _REBUILD,
) -> Response:
    return await _change(request, tenant_id, context, "journeys/{journey_id}/rebuild")


@router.post("/tenants/{tenant_id}/web3/transactions/verify")
async def verify_transaction(
    request: Request, tenant_id: str = TenantId, context: KyberAccessContext = _RECOMPUTE,
) -> Response:
    return await _change(request, tenant_id, context, "web3/transactions/verify")


@router.post("/tenants/{tenant_id}/comms/admin/state/rebuild")
async def rebuild_comms_state(
    request: Request, tenant_id: str = TenantId, context: KyberAccessContext = _REBUILD,
) -> Response:
    return await _change(request, tenant_id, context, "comms/admin/state/rebuild", as_operator=True)


@router.post("/tenants/{tenant_id}/comms/admin/graph/reproject")
async def reproject_comms_graph(
    request: Request, tenant_id: str = TenantId, context: KyberAccessContext = _REBUILD,
) -> Response:
    return await _change(request, tenant_id, context, "comms/admin/graph/reproject", as_operator=True)


@router.post("/tenants/{tenant_id}/comms/admin/suppressions/reconcile")
async def reconcile_suppressions(
    request: Request, tenant_id: str = TenantId, context: KyberAccessContext = _RECOMPUTE,
) -> Response:
    return await _change(request, tenant_id, context, "comms/admin/suppressions/reconcile", as_operator=True)


@router.post("/tenants/{tenant_id}/agent/briefings/generate")
async def generate_briefing(
    request: Request, tenant_id: str = TenantId, context: KyberAccessContext = _MANAGE,
) -> Response:
    return await _change(request, tenant_id, context, "agent/briefings/generate", permission="agent:manage")


@router.post("/platform/diagnostics/errors/{fingerprint}/suppress")
async def suppress_platform_error(
    fingerprint: str, request: Request, context: KyberAccessContext = _QUIET,
) -> Response:
    """Stop alerting on one known platform error."""
    scope = inner_scope(request, "POST", f"diagnostics/errors/{fingerprint}/suppress", {})
    if matched(request, scope) != "/v1/diagnostics/errors/{fingerprint}/suppress":
        raise NotFoundError("Platform error")
    return await dispatch(request, scope, as_platform(context), operator=context)
