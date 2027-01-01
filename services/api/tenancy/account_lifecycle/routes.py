"""Authenticated account-lifecycle routes (mounted in ``main.py``)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from tenancy.account_lifecycle.service import account_lifecycle_service
from shared.common.common import APIResponse, ForbiddenError, UnauthorizedError

router = APIRouter(prefix="/v1/account-lifecycle", tags=["Account Lifecycle"])


class DeletionRequest(BaseModel):
    idempotency_key: str = Field(min_length=1, max_length=256)


async def recent_sign_in(request: Request) -> dict[str, Any]:
    """Proof of a sign-in just now, read from the caller's own session record.

    The server decides this, never the request body: anyone holding a key could
    otherwise claim it. A key or service credential proves no person is present.
    """
    from tenancy.auth.sessions import session_service
    from tenancy.auth.sessions.service import SESSION_COOKIE_NAME, SessionValidationError

    bearer = request.headers.get("Authorization", "").removeprefix("Bearer ")
    token = request.cookies.get(SESSION_COOKIE_NAME) or request.headers.get("X-Session-Token") or bearer
    try:
        session = await session_service.validate_session(token)
    except SessionValidationError as exc:
        raise ForbiddenError("Sign in to delete or restore a workspace; an API key cannot do it.") from exc
    if session.get("tenant_id") != _tenant(request).tenant_id:
        raise ForbiddenError("The session belongs to another workspace.")
    return {
        "verified": True, "method": "session", "assurance_level": "step_up", "provider": "aether",
        "evidence_id": session["id"], "verified_at": session.get("created_at"),
    }


def _tenant(request: Request):
    tenant = getattr(request.state, "tenant", None)
    if tenant is None:
        raise UnauthorizedError("authentication required")
    tenant.require_permission("admin")
    return tenant


def _actor_id(tenant) -> str:
    return str(getattr(tenant, "user_id", None) or getattr(tenant, "tenant_id", ""))


@router.post("/deletion")
async def request_deletion(body: DeletionRequest, request: Request) -> dict:
    tenant = _tenant(request)
    result = await account_lifecycle_service.request_deletion(
        tenant_id=tenant.tenant_id,
        actor_id=_actor_id(tenant),
        idempotency_key=body.idempotency_key,
        reauth_evidence=await recent_sign_in(request),
    )
    return APIResponse(data=result).to_dict()


@router.get("/deletion/{workflow_id}")
async def get_deletion_status(workflow_id: str, request: Request) -> dict:
    tenant = _tenant(request)
    result = await account_lifecycle_service.get_status(
        workflow_id, tenant_id=tenant.tenant_id
    )
    return APIResponse(data=result).to_dict()


@router.post("/deletion/{workflow_id}/cancel")
async def cancel_deletion(
    workflow_id: str, request: Request
) -> dict:
    tenant = _tenant(request)
    result = await account_lifecycle_service.cancel_during_window(
        workflow_id,
        tenant_id=tenant.tenant_id,
        actor_id=_actor_id(tenant),
        reauth_evidence=await recent_sign_in(request),
    )
    return APIResponse(data=result).to_dict()


@router.post("/deletion/{workflow_id}/process-retry")
async def process_retry(workflow_id: str, request: Request) -> dict:
    tenant = _tenant(request)
    result = await account_lifecycle_service.process_retry(
        workflow_id, tenant_id=tenant.tenant_id
    )
    return APIResponse(data=result).to_dict()
