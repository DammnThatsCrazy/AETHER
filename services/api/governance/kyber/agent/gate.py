"""Admission: who is calling Kyber, and may the agent make this request.

The request middleware asks this module first. It answers two questions the
tenant API-key gate cannot:

* A person signed in to Kyber has no Aether API key. Their workforce session is
  the credential on Kyber routes and, for the owner, on the platform's admin
  routes, where a change needs a fresh sign-in.
* The platform agent has one permanent key. It may read. Any request that could
  change something must match an action approved exactly, once: by the owner, or
  under the owner's standing permission for that type of change.

There is no list of "dangerous" routes to keep up to date: every method that is
not a read is refused unless it is one of the few in :data:`PREPARING_ROUTES`,
which only describe a change, or it carries an approval.
"""
from __future__ import annotations

import json
import re
from typing import Any, Optional

from shared.auth.auth import Role, TenantContext
from shared.auth.platform_operator import platform_operator_tenant_id
from shared.common.common import BadRequestError, ForbiddenError, UnauthorizedError
from shared.logger.logger import get_logger

from ..access.capabilities import ACTION_CLASS_HIGH_IMPACT, get_capability
from ..access.contracts import WorkforceSession
from ..access.roles import max_action_class_for
from ..sessions.cookies import read_session_token
from ..sessions.validation import is_safe_method
from .contracts import PLATFORM_TENANT, AgentAction, AgentCaller, AgentKey
from .service import AGENT_KEY_PREFIX, agent_service, approval_required, request_digest

logger = get_logger("aether.kyber.gate")

AGENT_KEY_HEADER = "X-Kyber-Agent-Key"
APPROVAL_HEADER = "X-Kyber-Approval"

#: Routes that establish a Kyber identity, so nothing can be presented yet.
#: Exact method and path; pinned to tests/security/test_kyber_boundary.py.
PREAUTH_ROUTES: frozenset[tuple[str, str]] = frozenset({
    ("GET", "/v1/kyber/auth/login"),
    ("GET", "/v1/kyber/auth/callback"),
    ("POST", "/v1/kyber/workforce/invitations/accept"),
    ("POST", "/v1/kyber/auth/bootstrap"),
})

#: What the agent may send without an approval: entering a tenant to look,
#: drafting and dry-running a command, re-checking one that ran, and its own
#: requests. None of them changes the platform or a customer's data.
PREPARING_ROUTES: frozenset[tuple[str, str]] = frozenset({
    ("POST", "/v1/kyber/scopes"),
    ("DELETE", "/v1/kyber/scopes/{scope_id}"),
    ("POST", "/v1/kyber/graph/blast-radius"),
    ("POST", "/v1/kyber/ops/commands"),
    ("POST", "/v1/kyber/ops/commands/{command_id}/dry-run"),
    ("POST", "/v1/kyber/ops/commands/{command_id}/verify"),
    ("POST", "/v1/kyber/agent/actions"),
    ("POST", "/v1/kyber/agent/actions/{action_id}/cancel"),
    ("POST", "/v1/kyber/agent/actions/{action_id}/claim"),
    ("POST", "/v1/kyber/agent/actions/{action_id}/result"),
})

#: Where an approved change may go. Anything else is somebody's own account.
_CHANGEABLE = ("/v1/kyber/", "/v1/admin/")

#: Never, even with an approval: who the agent is, what it may do, and who
#: approves. An agent that could reach these could stop needing the owner.
_NEVER = re.compile(
    r"^/v1/kyber/(auth|workforce|devices|emergency|agent)(/|$)"
    r"|^/v1/kyber/ops/commands/[^/]+/approve$"
    r"|^/v1/kyber/tenants/[^/]+/(agent-reviews|held-changes)/[^/]+/approve$"
    r"|api-keys?(/|$)|proof-keys?(/|$)|break-glass|credential|/webhook$"
    r"|/roles?(/|$)|/members?(/|$)"
)


def never_allowed(path: str) -> bool:
    plain = path.split("?", 1)[0]
    return not plain.startswith(_CHANGEABLE) or bool(_NEVER.search(plain))


async def admit(request: Any, route: str) -> Optional[TenantContext]:
    """Admit a Kyber caller, or return ``None`` for the ordinary gate to decide."""
    from config.settings import settings

    if not settings.kyber_workforce.workforce_identity_enabled:
        return None
    raw_key = request.headers.get(AGENT_KEY_HEADER)
    if raw_key is not None:
        return await _admit_agent(request, route, raw_key)
    kyber_route = "/kyber" in route
    if (kyber_route or route.startswith("/v1/admin/")) and read_session_token(request):
        return await _admit_person(request, route, kyber_route=kyber_route)
    return None


async def _admit_person(request: Any, route: str, *, kyber_route: bool) -> Optional[TenantContext]:
    from config.settings import settings

    from ..access.dependencies import resolve_boundary_context

    authorization = request.headers.get("Authorization", "")
    other = bool(request.headers.get("X-API-Key")) or (
        authorization.startswith("Bearer ") and not authorization[7:].startswith("kses_")
    )
    try:
        context = await resolve_boundary_context(request)
    except (UnauthorizedError, ForbiddenError):
        if other:
            return None
        raise
    high_impact = max_action_class_for(context.role_template_ids) >= ACTION_CLASS_HIGH_IMPACT
    if not kyber_route:
        if other:
            return None
        if "founder_operator" not in context.role_template_ids:
            raise ForbiddenError("Your Kyber role does not allow this",
                                 details={"denial_reason": "capability_missing"})
        if (not is_safe_method(request.method) and settings.kyber_workforce.step_up_required
                and not context.stepped_up):
            raise ForbiddenError("A fresh step-up is required for this change",
                                 details={"denial_reason": "step_up_required"})
    _check_declaration(request, route, context)
    request.state.kyber_context = context
    if other:
        return None
    # Never a tenant route, and no tenant is implied. Handlers that still ask
    # for an operator permission find it only on a high-impact role.
    return TenantContext(
        tenant_id=PLATFORM_TENANT, user_id=context.operator_id,
        role=Role.ADMIN if high_impact else Role.VIEWER,
        permissions=["read", "write"], credential_class="kyber_workforce",
    )


def _check_declaration(request: Any, route: str, context: Any) -> None:
    """Hold a session to the route's declared authority before any handler.

    Older handlers only ask "is this an operator?". With sessions now admitted,
    an observer must not reach a changing route through one of them.
    """
    from governance.security.request_context import context_max_action_class
    from governance.security.route_registry import classify

    policy = classify(route, request.method)
    capability = getattr(policy, "required_capability", None)
    ceiling = context_max_action_class(context)
    if capability:
        if capability not in context.capabilities or int(policy.action_class or 0) > ceiling:
            raise ForbiddenError("Your Kyber role does not allow this",
                                 details={"denial_reason": "capability_missing"})
    elif not is_safe_method(request.method) and ceiling < ACTION_CLASS_HIGH_IMPACT:
        raise ForbiddenError("Your Kyber role does not allow this",
                             details={"denial_reason": "action_class_exceeded"})


async def _admit_agent(request: Any, route: str, raw_key: str) -> TenantContext:
    from ..access.dependencies import resolve_boundary_context

    if not raw_key.startswith(AGENT_KEY_PREFIX):
        raise UnauthorizedError("This agent key is not known")
    key = await agent_service.authenticate(raw_key)
    caller = AgentCaller(key=key, session=_session(key))
    method = request.method.upper()
    path = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    approval_id = request.headers.get(APPROVAL_HEADER)

    if approval_id:
        caller.approval = await agent_service.match(
            approval_id, key=key,
            digest=request_digest(method, path, request.headers.get("X-Kyber-Tenant"), await _body(request)),
        )
    elif (method, route) in PREPARING_ROUTES:
        caller.preparing = True
    elif not is_safe_method(method):
        raise approval_required("The owner must approve this change first")
    elif _reads_raw_evidence(route, method):
        raise approval_required("The owner must approve reading raw customer data first")
    if not is_safe_method(method) and not caller.preparing and (never_allowed(path) or never_allowed(route)):
        raise ForbiddenError("The agent may never make this change",
                             details={"denial_reason": "capability_missing"})

    request.state.kyber_agent = caller
    request.state.kyber_context = await resolve_boundary_context(request)
    return TenantContext(
        tenant_id=await platform_operator_tenant_id() or PLATFORM_TENANT,
        user_id=key.operator_id, role=Role.ADMIN, permissions=["read", "write", "admin", "billing"],
        credential_class="kyber_agent",
    )


def _reads_raw_evidence(route: str, method: str) -> bool:
    """Whether the route is declared as raw customer data.

    Asked here because a handler may check only that its caller is an operator.
    """
    from governance.security.route_registry import classify

    from ..access.disclosure import DisclosureLevel

    declared = getattr(classify(route, method), "minimum_disclosure", None)
    return declared is not None and DisclosureLevel.parse(declared) >= DisclosureLevel.D5_RAW_EVIDENCE


async def _body(request: Any) -> Any:
    raw = await request.body()
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise BadRequestError("An approved change must have a JSON body") from exc


def _session(key: AgentKey) -> WorkforceSession:
    """The key seen as a session, so scopes and records name it. Never stored."""
    return WorkforceSession(
        session_id=key.key_id, token_hash=key.token_hash, operator_id=key.operator_id,
        status="active", authentication_methods=["agent_key"], environment=key.environment,
    )


async def begin(request: Any) -> None:
    """Use the approval, as late as possible and before the handler runs."""
    caller = getattr(request.state, "kyber_agent", None)
    if isinstance(caller, AgentCaller) and caller.approval is not None:
        caller.approval = await agent_service.start(caller.approval)


def note_command(request: Any, command: dict[str, Any]) -> None:
    """Remember where a command ended: a 200 only says it was dispatched."""
    caller = getattr(request.state, "kyber_agent", None)
    if isinstance(caller, AgentCaller):
        caller.command_status = command["status"]
        caller.failed_checks = command["metadata"].get("failed_checks") or []


async def finish(request: Any, status_code: Optional[int]) -> None:
    """Record what the approved request came to, in Aether's own words."""
    caller = getattr(request.state, "kyber_agent", None)
    if not isinstance(caller, AgentCaller) or caller.approval is None or caller.approval.status != "running":
        return
    if status_code is None or status_code >= 500:
        status = "unknown"  # it may have happened; never retried on this approval
    elif status_code >= 400:
        status = "failed"
    elif caller.command_status is None:
        status = "succeeded"
    else:
        status = {"verified": "succeeded", "failed": "failed"}.get(caller.command_status, "unverified")
    outcome: dict[str, Any] = {"http_status": status_code}
    if caller.command_status is not None:
        outcome |= {"command_status": caller.command_status, "failed_checks": caller.failed_checks}
    try:
        caller.approval = await agent_service.finish(caller.approval, status, outcome)
    except Exception as exc:  # the response must still reach the caller
        logger.error(f"kyber: agent action outcome not recorded {caller.approval.action_id}: {exc}")


async def describe_request(app: Any, method: str, path: str, tenant_id: Optional[str]) -> dict[str, Any]:
    """What a requested change really is: its route, its class, and its target."""
    from governance.security.route_registry import classify
    from middleware.middleware import _matched_route_template

    plain = path.split("?", 1)[0]
    if is_safe_method(method) and not plain.startswith("/v1/"):
        raise BadRequestError("Name a /v1 route")
    route = _matched_route_template(app, {
        "type": "http", "method": method, "path": plain, "root_path": "", "headers": [], "path_params": {},
    })
    if route is None:
        raise BadRequestError("There is no such route")
    if not is_safe_method(method) and (never_allowed(plain) or never_allowed(route)):
        raise ForbiddenError("The agent may never make this change",
                             details={"denial_reason": "capability_missing"})
    policy = classify(route, method)
    action_class = int(getattr(policy, "action_class", 0) or 0)
    capability = get_capability(getattr(policy, "required_capability", None) or "")
    if capability is not None:
        action_class = max(action_class, capability.action_class)
    elif not is_safe_method(method):
        # Nobody has classified this route, so it counts as high impact.
        action_class = ACTION_CLASS_HIGH_IMPACT
    evidence: dict[str, Any] = {"route": f"{method} {route}"}
    # Raw customer data is asked for every time, and so is a route that takes any
    # path: one yes to it would cover changes the owner never saw.
    change_type = None if is_safe_method(method) or ":path}" in route else f"{method} {route}"
    if route == "/v1/kyber/ops/commands/{command_id}/execute":
        from ..ops.commands import command_service

        command = await command_service.require(plain.split("/")[-2])
        if command.tenant_ids and tenant_id not in command.tenant_ids:
            raise BadRequestError("Name the tenant this command is for")
        action_class = command.action_class
        evidence["command"] = command_evidence(command)
        change_type = f"command {command.command_type}"
    # The only read that needs an approval at all is raw customer data.
    return {"evidence": evidence, "action_class": action_class, "change_type": change_type,
            "needs_confirmation": is_safe_method(method) or action_class >= ACTION_CLASS_HIGH_IMPACT}


def command_evidence(command: Any) -> dict[str, Any]:
    """What a command will do, as the owner is shown it and as execution re-checks it."""
    return json.loads(json.dumps({
        "command_id": command.command_id, "command_type": command.command_type,
        "tenant_ids": command.tenant_ids, "resource_ids": command.resource_ids,
        "reason": command.reason, "rollback_plan": command.rollback_plan,
        "blast_radius": command.blast_radius,
        "metadata": {k: v for k, v in command.metadata.items() if k != "approval_gaps"},
    }, default=str))


def require_same_command(approval: AgentAction, command: Any) -> None:
    """Refuse a command that is no longer the one the owner approved."""
    if approval.evidence.get("command") != command_evidence(command):
        raise approval_required("This command changed after the owner approved it")


__all__ = [
    "AGENT_KEY_HEADER", "APPROVAL_HEADER", "PREAUTH_ROUTES", "PREPARING_ROUTES",
    "AgentAction", "admit", "begin", "describe_request", "finish", "never_allowed", "note_command",
    "require_same_command",
]
