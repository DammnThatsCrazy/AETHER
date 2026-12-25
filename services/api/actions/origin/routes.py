"""Origin attribution routes.

    POST /v1/observability/agent/origins/records                     one origin record (write)
    PUT  /v1/observability/agent/origins/account-mappings/{ref}      declare an account mapping (admin)
    GET  /v1/observability/agent/origins/account-mappings            list account mappings (admin)
    DELETE /v1/observability/agent/origins/account-mappings/{ref}    revoke an account mapping (admin)
    GET  /v1/observability/agent/origins/requests/{ref}/explain      one request's graded origin chain (read)
    GET  /v1/observability/agent/origins/coverage?from=&to=          origin coverage for a window (read)

Observation only (ADR-012): nothing here gates a request.
"""

from __future__ import annotations

import logging
from shared.agents.pause import refuse_when_paused
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from actions.agentic_observability.foundation import active_tenant_id, require_permission
from actions.origin.ingest import OriginConflict, ingest_origin_record
from actions.origin.repository import OriginAccountMappingRepository, OriginRecordRepository
from shared.common.common import APIResponse
from shared.integration_contracts.origin import parse_origin_record

logger = logging.getLogger(__name__)

PREFIX = "/v1/observability/agent/origins"
router = APIRouter(prefix=PREFIX, tags=["Origin Attribution"])


def get_correlation_service():
    from actions.agent_correlation.routes import get_service

    return get_service()


def origin_keyring():
    from actions.agent_correlation.keys import configured_keyring

    return configured_keyring()


class AccountMappingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    principal_entity_id: str = Field(min_length=1, max_length=256)
    issuer: str = Field(min_length=1, max_length=256)
    external_subject: str = Field(min_length=1, max_length=256)


def _ok(data: Any) -> dict[str, Any]:
    return APIResponse(data=data).to_dict()


@router.post("/records", status_code=201)
async def post_origin_record(request: Request, body: dict = Body(...)) -> dict[str, Any]:
    require_permission(request, "write")
    refuse_when_paused("collection")
    tenant_id = active_tenant_id(request)
    try:
        record = parse_origin_record(body)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors(include_url=False, include_context=False)) from exc
    try:
        result = await ingest_origin_record(tenant_id, record, service=get_correlation_service(),
                                            records_repo=OriginRecordRepository(), keyring=origin_keyring())
    except OriginConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _ok(result)


@router.put("/account-mappings/{mapping_ref}")
async def put_account_mapping(
    request: Request,
    req: AccountMappingRequest,
    mapping_ref: str = Path(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$"),
) -> dict[str, Any]:
    require_permission(request, "admin")
    tenant_id = active_tenant_id(request)
    actor = getattr(getattr(request.state, "tenant", None), "user_id", None)
    row = await OriginAccountMappingRepository().put(
        tenant_id, mapping_ref, principal_entity_id=req.principal_entity_id, issuer=req.issuer,
        external_subject=req.external_subject, declared_by=str(actor) if actor else None,
    )
    return _ok({k: row.get(k) for k in ("mapping_ref", "principal_entity_id", "issuer", "external_subject",
                                       "declared_by", "declared_at")})


@router.get("/account-mappings")
async def list_account_mappings(request: Request) -> dict[str, Any]:
    require_permission(request, "admin")
    rows = await OriginAccountMappingRepository().list(active_tenant_id(request))
    return _ok({"mappings": [{k: r.get(k) for k in ("mapping_ref", "principal_entity_id", "issuer",
                                                     "external_subject", "declared_at")} for r in rows]})


@router.delete("/account-mappings/{mapping_ref}")
async def delete_account_mapping(
    request: Request,
    mapping_ref: str = Path(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$"),
) -> dict[str, Any]:
    """Revoke a mapping. Every initiation that named it stops binding a person
    on its next read; nothing graded earlier is stored to undo."""
    require_permission(request, "admin")
    tenant_id = active_tenant_id(request)
    if not await OriginAccountMappingRepository().delete_mapping(tenant_id, mapping_ref):
        raise HTTPException(status_code=404, detail="No account mapping with this reference in this workspace.")
    try:
        from governance.security.audit_ledger import AuditLedger
        from governance.security.request_context import tenant_actor

        actor = tenant_actor(request)
        await AuditLedger().record(
            actor_id=actor.actor_id, actor_type=actor.actor_type, tenant_id=tenant_id,
            event_type="origin.account_mapping.revoked", resource_type="origin_account_mapping",
            resource_id=mapping_ref, action="revoke", outcome="allowed", metadata={"mapping_ref": mapping_ref},
        )
    except Exception as exc:  # the revocation stands even if the audit write fails
        logger.warning("origin account mapping revoke audit failed (%s)", type(exc).__name__)
    return _ok({"mapping_ref": mapping_ref, "deleted": True})


def _is_admin(request: Request) -> bool:
    tenant = getattr(request.state, "tenant", None)
    try:
        return bool(tenant is not None and hasattr(tenant, "has_permission") and tenant.has_permission("admin"))
    except Exception:  # a permission adapter that raises means "no"
        return False


@router.get("/requests/{request_ref:path}/explain")
async def explain_request(
    request: Request,
    request_ref: str = Path(min_length=1, max_length=256),
) -> dict[str, Any]:
    from actions.origin.resolver import resolve_chain
    from shared.agents.gap_owners import with_owners

    require_permission(request, "read")
    chain = await resolve_chain(active_tenant_id(request), request_ref, caller_is_admin=_is_admin(request))
    if chain is None:
        raise HTTPException(status_code=404, detail="No origin record matches this request in this workspace.")
    return _ok(with_owners(chain.to_dict()))


@router.get("/coverage")
async def coverage(
    request: Request,
    start: str | None = Query(default=None, alias="from", max_length=40),
    end: str | None = Query(default=None, alias="to", max_length=40),
) -> dict[str, Any]:
    from actions.origin.coverage import origin_coverage, parse_window

    require_permission(request, "read")
    try:
        frm, to = parse_window(start, end)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _ok(await origin_coverage(active_tenant_id(request), start=frm, end=to,
                                     caller_is_admin=_is_admin(request)))
