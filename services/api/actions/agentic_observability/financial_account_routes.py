"""Connect, check and disconnect the accounts that Aether reads for a workspace. Reading is all it can do."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute

from actions.agentic_observability import financial_accounts as accounts
from actions.agentic_observability.foundation import active_tenant_id, require_permission
from config.settings import settings
from governance.security.request_context import tenant_actor


class QuietRoute(APIRoute):
    """Say what is wrong with a request without repeating it. The default answer would quote a submitted key."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def quiet(request: Request) -> Response:
            try:
                return await handler(request)
            except RequestValidationError as error:
                raise HTTPException(status_code=422, detail=[
                    {"loc": item["loc"], "msg": item["msg"], "type": item["type"]} for item in error.errors()]) from None

        return quiet


router = APIRouter(prefix="/v1/observability/financial-accounts", route_class=QuietRoute)


def _missing() -> HTTPException:
    return HTTPException(status_code=404, detail="Connection unavailable")


@router.get("")
async def list_financial_accounts(request: Request, response: Response) -> dict:
    """Connected accounts with the state of each source, and the providers that can be connected."""
    require_permission(request, "read")
    response.headers["Cache-Control"] = "private, no-store"
    rows = await accounts.FinancialConnectionRepository().all(active_tenant_id(request))
    return {"connections": [accounts.shown(row) for row in rows], "providers": accounts.catalogue(),
            "schedule_enabled": settings.agentic_observability.financial_account_sync_enabled}


@router.post("", status_code=201)
async def connect_financial_account(body: accounts.ConnectInput, request: Request) -> dict:
    """Connect one account with a key that can only read, or with a public address."""
    require_permission(request, "admin")
    return accounts.shown(await accounts.connect(active_tenant_id(request), body, tenant_actor(request).actor_id))


@router.patch("/{connection_id}")
async def change_financial_account(connection_id: str, body: accounts.ChangeInput, request: Request) -> dict:
    """Pause or resume a connection, or replace its key."""
    require_permission(request, "admin")
    row = await accounts.change(active_tenant_id(request), connection_id, body, tenant_actor(request).actor_id)
    if row is None:
        raise _missing()
    return accounts.shown(row)


@router.post("/{connection_id}/sync")
async def sync_financial_account(connection_id: str, request: Request) -> dict:
    """Read what is new now. A long history continues at the next check."""
    require_permission(request, "admin")
    tenant = active_tenant_id(request)
    row = await accounts.sync(tenant, connection_id)
    if row is None:
        row = await accounts.FinancialConnectionRepository().read(tenant, connection_id)
        if row is None:
            raise _missing()
        raise HTTPException(status_code=409, detail=(
            "This connection is paused." if row["status"] != "active" else "A check is already running."))
    return accounts.shown(row)


@router.delete("/{connection_id}")
async def disconnect_financial_account(connection_id: str, request: Request) -> dict:
    """Remove the stored key and stop reading. Reports already received stay."""
    require_permission(request, "admin")
    if not await accounts.disconnect(active_tenant_id(request), connection_id):
        raise _missing()
    return {"disconnected": True}
