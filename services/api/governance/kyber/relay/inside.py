"""Ask one of Aether's own routes a question from inside Kyber.

The app's own router answers, past the customer controls (rate limit, quota,
metering): an operator's look is not the tenant's use. The caller has already
been authorised by a Kyber route; what the inner route sees is a context made
here, with the tenant and the one permission that route needs, and no cookie,
key or Kyber identity.
"""
from __future__ import annotations

import json
from typing import Any, Optional
from urllib.parse import parse_qsl, urlencode

from fastapi import Request, Response

from shared.auth.auth import Role, TenantContext
from shared.common.common import BadRequestError

from ..access.dependencies import KyberAccessContext
from ..agent.contracts import PLATFORM_TENANT

TENANT_NAMES = ("tenant_id", "tenantId")


def inner_scope(request: Request, method: str, path: str, query: Optional[dict[str, str]] = None) -> dict[str, Any]:
    """The same call as Aether's own route would get it, less who is really calling."""
    scope = {k: v for k, v in request.scope.items() if k not in ("route", "endpoint", "path_params")}
    full = f"/v1/{path}"
    scope.update(
        method=method, path=full, raw_path=full.encode(), path_params={},
        headers=[(k, v) for k, v in request.scope["headers"] if k in (b"host", b"accept")]
        + [(b"content-type", b"application/json")],
    )
    if query is not None:
        scope["query_string"] = urlencode(query).encode()
    return scope


def matched(request: Request, scope: dict[str, Any]) -> str:
    from middleware.middleware import _matched_route_template

    return _matched_route_template(request.app, scope) or ""


async def dispatch(request: Request, scope: dict[str, Any], tenant: TenantContext, *,
                   operator: Optional[KyberAccessContext] = None, body: Any = None) -> Response:
    """Let the app's own router answer ``scope`` for ``tenant``.

    ``operator`` is passed only to a route that asks for a Kyber operator itself.
    """
    payload = b"" if body is None else json.dumps(body).encode()
    state = dict(request.scope.get("state") or {})
    state.pop("kyber_context", None)
    state.pop("kyber_agent", None)
    state.update(tenant=tenant, tenant_id=tenant.tenant_id, platform_operator=tenant.tenant_id == PLATFORM_TENANT)
    if operator is not None:
        state["kyber_context"] = operator
    scope["state"] = state
    status, headers, chunks, sent = 500, {}, [], False

    async def receive() -> dict[str, Any]:
        nonlocal sent
        if sent:
            return {"type": "http.disconnect"}
        sent = True
        return {"type": "http.request", "body": payload, "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        nonlocal status, headers
        if message["type"] == "http.response.start":
            status, headers = message["status"], dict(message.get("headers") or [])
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    await request.app.router(scope, receive, send)
    return Response(b"".join(chunks), status, media_type=headers.get(b"content-type", b"application/json").decode())


def only_this_tenant(tenant_id: str, request: Request, body: Any = None) -> None:
    named = [v for k, v in parse_qsl(request.url.query, keep_blank_values=True) if k in TENANT_NAMES]
    if isinstance(body, dict):
        named += [body[k] for k in TENANT_NAMES if body.get(k) is not None]
    if any(value != tenant_id for value in named):
        raise BadRequestError("This request names a tenant that is not the open one")


async def json_body(request: Request) -> dict[str, Any]:
    try:
        body = json.loads(await request.body() or b"{}")
    except ValueError as exc:
        raise BadRequestError("The body must be JSON") from exc
    if not isinstance(body, dict):
        raise BadRequestError("The body must be a JSON object")
    return body


def as_tenant(tenant_id: str, permission: str, context: KyberAccessContext) -> TenantContext:
    return TenantContext(tenant_id=tenant_id, user_id=f"kyber:{context.operator_id}",
                         role=Role.VIEWER, permissions=[permission])


def as_platform(context: KyberAccessContext) -> TenantContext:
    return TenantContext(tenant_id=PLATFORM_TENANT, user_id=context.operator_id, role=Role.ADMIN,
                         permissions=["read", "admin"], credential_class="kyber_workforce")
