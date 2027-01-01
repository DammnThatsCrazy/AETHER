"""Routes for the platform agent and for the owner who approves its work."""
from __future__ import annotations

from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field, model_validator

from shared.common.common import APIResponse, ForbiddenError

from ..access.capabilities import (
    ACTION_CLASS_ANNOTATE,
    ACTION_CLASS_HIGH_IMPACT,
    ACTION_CLASS_READ,
    ACTION_CLASS_RECOMPUTE,
    SELF_CAPABILITY,
)
from ..access.dependencies import KyberAccessContext, require_kyber_access
from ..access.disclosure import DisclosureLevel
from .contracts import OWNER_ROLE_TEMPLATE, AgentAction, AgentCaller, AgentKey
from .gate import describe_request
from .service import agent_service, external_change_type, external_digest, request_digest

router = APIRouter(prefix="/v1/kyber/agent", tags=["Kyber Agent"])

APPROVE = "kyber.agent.approve"
MANAGE = "kyber.agent.manage"
_D1 = DisclosureLevel.D1_FLEET_AGGREGATE


class CreateKey(BaseModel):
    name: str = Field(default="Olympus platform agent", min_length=1, max_length=80)


class ProposedRequest(BaseModel):
    """One Aether API call, exactly as it will be sent."""

    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"]
    path: str = Field(pattern=r"^/v1/[A-Za-z0-9_./~%:@,+=&?-]+$", max_length=2000)
    tenant_id: Optional[str] = Field(default=None, max_length=256)
    body: Optional[Any] = None


class ProposedExternal(BaseModel):
    """One change outside the Aether API, made by the agent's own host."""

    operation: str = Field(pattern=r"^[a-z][a-z0-9_.-]{1,63}$")
    target: str = Field(min_length=1, max_length=500)
    params: dict[str, Any] = Field(default_factory=dict)


class SubmitAction(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    summary: str = Field(default="", max_length=8000)
    reason: str = Field(min_length=10, max_length=2000)
    idempotency_key: str = Field(min_length=8, max_length=200)
    request: Optional[ProposedRequest] = None
    external: Optional[ProposedExternal] = None

    @model_validator(mode="after")
    def _one(self) -> "SubmitAction":
        if (self.request is None) == (self.external is None):
            raise ValueError("give exactly one of request or external")
        return self


class Decision(BaseModel):
    digest: str = Field(min_length=64, max_length=64)
    note: Optional[str] = Field(default=None, max_length=2000)


class GivePermission(BaseModel):
    key_id: str = Field(min_length=1, max_length=64)
    change_type: str = Field(min_length=3, max_length=2000)
    note: str = Field(default="", max_length=2000)


class ExternalResult(BaseModel):
    status: Literal["succeeded", "failed", "unknown"]
    detail: str = Field(default="", max_length=4000)


def _key_body(key: AgentKey) -> dict[str, Any]:
    return key.model_dump(exclude={"token_hash", "tenant_id"})


def _agent(request: Request) -> AgentCaller:
    caller = getattr(request.state, "kyber_agent", None)
    if not isinstance(caller, AgentCaller):
        raise ForbiddenError("Only the platform agent uses this route")
    return caller


def _owner(request: Request, context: KyberAccessContext) -> str:
    if getattr(request.state, "kyber_agent", None) is not None or OWNER_ROLE_TEMPLATE not in context.role_template_ids:
        raise ForbiddenError("Only an owner decides what the agent may do")
    return context.operator_id


def _action(action: AgentAction) -> dict[str, Any]:
    return APIResponse(data=action.model_dump(exclude={"tenant_id"})).to_dict()


# ── Keys: the owner connects the agent once ─────────────────────────────────


@router.post("/keys")
async def create_key(
    request: Request, body: CreateKey,
    context: KyberAccessContext = Depends(
        require_kyber_access(MANAGE, disclosure=_D1, action_class=ACTION_CLASS_HIGH_IMPACT)),
) -> dict:
    """Connect an agent. The key is shown once and works until it is revoked."""
    key, raw = await agent_service.create_key(
        name=body.name, created_by=_owner(request, context), environment=context.environment)
    return APIResponse(data={"key": raw, **_key_body(key)}).to_dict()


@router.get("/keys")
async def list_keys(
    request: Request,
    context: KyberAccessContext = Depends(
        require_kyber_access(APPROVE, disclosure=_D1, action_class=ACTION_CLASS_READ)),
) -> dict:
    return APIResponse(data=[_key_body(k) for k in await agent_service.list_keys()]).to_dict()


@router.post("/keys/{key_id}/revoke")
async def revoke_key(
    request: Request, key_id: str,
    context: KyberAccessContext = Depends(
        require_kyber_access(APPROVE, disclosure=_D1, action_class=ACTION_CLASS_RECOMPUTE)),
) -> dict:
    """Cut the agent off, now. Needs no fresh sign-in: stopping must be easy."""
    return APIResponse(data=_key_body(
        await agent_service.revoke_key(key_id, revoked_by=_owner(request, context)))).to_dict()


# ── Standing permissions: what the agent has earned ─────────────────────────


@router.get("/record")
async def read_record(
    request: Request,
    context: KyberAccessContext = Depends(
        require_kyber_access(APPROVE, disclosure=_D1, action_class=ACTION_CLASS_READ)),
) -> dict:
    """How each type of change has gone, and which the agent may make without asking."""
    _owner(request, context)
    return APIResponse(data=await agent_service.record()).to_dict()


@router.post("/permissions")
async def give_permission(
    request: Request, body: GivePermission,
    context: KyberAccessContext = Depends(
        require_kyber_access(MANAGE, disclosure=_D1, action_class=ACTION_CLASS_HIGH_IMPACT)),
) -> dict:
    """Let the agent make one type of change without asking, until it is withdrawn."""
    grant = await agent_service.give_grant(
        key_id=body.key_id, change_type=body.change_type, owner_id=_owner(request, context), note=body.note)
    return APIResponse(data=grant.model_dump(exclude={"tenant_id"})).to_dict()


@router.post("/permissions/{grant_id}/withdraw")
async def withdraw_permission(
    request: Request, grant_id: str,
    context: KyberAccessContext = Depends(
        require_kyber_access(APPROVE, disclosure=_D1, action_class=ACTION_CLASS_RECOMPUTE)),
) -> dict:
    """Make the agent ask again, now. Needs no fresh sign-in: stopping must be easy."""
    grant = await agent_service.revoke_grant(grant_id, owner_id=_owner(request, context))
    return APIResponse(data=grant.model_dump(exclude={"tenant_id"})).to_dict()


# ── Actions: the agent asks, the owner answers ──────────────────────────────


@router.post("/actions")
async def submit_action(
    request: Request, body: SubmitAction,
    context: KyberAccessContext = Depends(
        require_kyber_access(SELF_CAPABILITY, action_class=ACTION_CLASS_ANNOTATE)),
) -> dict:
    """File one exact change. What the owner is shown comes from Aether, not the agent."""
    caller = _agent(request)
    fields: dict[str, Any] = body.model_dump(include={"title", "summary", "reason", "idempotency_key"})
    if body.request is not None:
        r = body.request
        fields |= {"kind": "request", "request": r.model_dump(),
                   "digest": request_digest(r.method, r.path, r.tenant_id, r.body),
                   **await describe_request(request.app, r.method, r.path, r.tenant_id)}
    else:
        assert body.external is not None
        x = body.external
        fields |= {"kind": "external", "external": x.model_dump(),
                   "digest": external_digest(x.operation, x.target, x.params),
                   "change_type": external_change_type(x.operation, x.target, x.params),
                   # A merge can be reverted. Anything else, such as a deploy,
                   # is confirmed with a fresh sign-in.
                   "needs_confirmation": x.operation != "github.merge"}
    return _action(await agent_service.submit(fields, key=caller.key))


@router.get("/actions")
async def list_actions(
    request: Request, status: Optional[str] = Query(default=None, max_length=32),
    limit: int = Query(default=100, ge=1, le=500),
    context: KyberAccessContext = Depends(require_kyber_access(SELF_CAPABILITY)),
) -> dict:
    """Every request for an owner; the agent sees its own."""
    caller = getattr(request.state, "kyber_agent", None)
    if not isinstance(caller, AgentCaller):
        _owner(request, context)
    key_id = caller.key.key_id if isinstance(caller, AgentCaller) else None
    actions = await agent_service.list(status=status, key_id=key_id, limit=limit)
    return APIResponse(data=[a.model_dump(exclude={"tenant_id"}) for a in actions]).to_dict()


@router.get("/actions/{action_id}")
async def get_action(
    request: Request, action_id: str,
    context: KyberAccessContext = Depends(require_kyber_access(SELF_CAPABILITY)),
) -> dict:
    action = await agent_service.get(action_id)
    caller = getattr(request.state, "kyber_agent", None)
    if isinstance(caller, AgentCaller):
        agent_service._own(action, caller.key)
    else:
        _owner(request, context)
    return _action(action)


async def _decide(request: Request, context: KyberAccessContext, action_id: str, body: Decision,
                  approve: bool) -> dict:
    owner = _owner(request, context)
    if approve and (await agent_service.get(action_id)).needs_confirmation:
        from ..sessions.step_up import step_up_service

        fresh, _ = await step_up_service.require_fresh(context.session.session_id, capability_id=APPROVE)
        if not fresh:
            raise ForbiddenError("A fresh step-up is required: sign in again to approve a change this large",
                                 details={"denial_reason": "step_up_required"})
    return _action(await agent_service.decide(
        action_id, owner_id=owner, digest=body.digest, approve=approve, note=body.note))


@router.post("/actions/{action_id}/approve")
async def approve_action(
    request: Request, action_id: str, body: Decision,
    context: KyberAccessContext = Depends(
        require_kyber_access(APPROVE, disclosure=_D1, action_class=ACTION_CLASS_RECOMPUTE)),
) -> dict:
    """Approve exactly the change shown. It can then happen once, within a day."""
    return await _decide(request, context, action_id, body, True)


@router.post("/actions/{action_id}/reject")
async def reject_action(
    request: Request, action_id: str, body: Decision,
    context: KyberAccessContext = Depends(
        require_kyber_access(APPROVE, disclosure=_D1, action_class=ACTION_CLASS_RECOMPUTE)),
) -> dict:
    return await _decide(request, context, action_id, body, False)


@router.post("/actions/{action_id}/cancel")
async def cancel_action(
    request: Request, action_id: str,
    context: KyberAccessContext = Depends(
        require_kyber_access(SELF_CAPABILITY, action_class=ACTION_CLASS_ANNOTATE)),
) -> dict:
    return _action(await agent_service.cancel(action_id, key=_agent(request).key))


@router.post("/actions/{action_id}/claim")
async def claim_action(
    request: Request, action_id: str,
    context: KyberAccessContext = Depends(
        require_kyber_access(SELF_CAPABILITY, action_class=ACTION_CLASS_ANNOTATE)),
) -> dict:
    """Use the approval of a change made outside Aether, such as a merge."""
    return _action(await agent_service.claim_external(action_id, key=_agent(request).key))


@router.post("/actions/{action_id}/result")
async def report_result(
    request: Request, action_id: str, body: ExternalResult,
    context: KyberAccessContext = Depends(
        require_kyber_access(SELF_CAPABILITY, action_class=ACTION_CLASS_ANNOTATE)),
) -> dict:
    return _action(await agent_service.finish_external(
        action_id, key=_agent(request).key, status=body.status, detail=body.detail))
