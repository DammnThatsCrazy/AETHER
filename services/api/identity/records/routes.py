"""Record routes (C5).

    GET /v1/profile/{entity_id}/record          Entity Record (entity or agent)
    GET /v1/relationships/{a}/{b}/record        Relationship Record (directed pair)

Both are reads composed from governed 360 frames; every slot goes through the
same frame runtime and central policy evaluator as ``POST /v1/360/frames``.
"""

from __future__ import annotations

from typing import Any, Literal, Optional

from fastapi import APIRouter, HTTPException, Query, Request

from shared.common.common import APIResponse

profile_records_router = APIRouter(prefix="/v1/profile", tags=["Records"])
relationship_records_router = APIRouter(prefix="/v1/relationships", tags=["Records"])


def _tenant_id(request: Request) -> str:
    tenant = request.state.tenant
    tenant.require_permission("read")
    return str(tenant.tenant_id)


async def _govern_record(request: Request, record: str, subject_kind: str, subject_id: str) -> None:
    """WO-01: decide the whole Record before any section or supplemental read.

    A Record also reads lineage, delegation grants and attribution basis
    directly (not only through frames), so the rights decision gates the
    request itself: in ``enforce`` a denied or undecidable source answers 403
    ``rights_restricted`` and nothing is read.
    """
    from tenancy.rights_authority.projection_shadow import RightsRestricted, govern_read

    try:
        await govern_read(request, scope_id=f"record:{record}", subject_kind=subject_kind,
                          subject_id=subject_id)
    except RightsRestricted as exc:
        raise HTTPException(status_code=403, detail=exc.detail()) from exc


def frame_builder_for(request: Request, tenant_id: str):
    """Build one governed 360 frame for the request's tenant and authorization."""
    from shared.intelligence_projections.contracts import Experience360FrameRequest, ProjectionSubject
    from shared.intelligence_projections.frame_runtime import build_experience360_frame
    from shared.intelligence_projections.generated_registry import PRODUCT_360_SURFACE_DEFINITIONS
    from shared.intelligence_projections.policy import RequestAccessPolicyEvaluator

    async def build(surface_id: str, subject_kind: str, subject_id: str,
                    slot_ids: list[str]) -> Optional[dict[str, Any]]:
        surface = PRODUCT_360_SURFACE_DEFINITIONS.get(surface_id) or {}
        if subject_kind not in (surface.get("subjectKinds") or []):
            return None
        frame_request = Experience360FrameRequest(
            surfaceId=surface_id, tenantId=tenant_id,
            subject=ProjectionSubject(kind=subject_kind, id=subject_id),
            requestedSlotIds=slot_ids, includeEvidence=True, purpose="record",
        )
        evaluator = getattr(request.app.state, "experience360_policy_evaluator", None)
        if evaluator is None or not callable(getattr(evaluator, "evaluate", None)):
            evaluator = RequestAccessPolicyEvaluator(request)
        from tenancy.rights_authority.projection_shadow import RightsRestricted, enforce_frame_read

        try:  # WO-01 enforce: decided before the frame is built
            await enforce_frame_read(request, frame_request)
        except RightsRestricted as exc:
            raise HTTPException(status_code=403, detail=exc.detail()) from exc
        frame = await build_experience360_frame(
            frame_request, policy_evaluator=evaluator,
            projection_runtime=getattr(request.app.state, "experience360_projection_runtime", None),
        )
        from tenancy.rights_authority.projection_shadow import shadow_frame_read

        shadow_frame_read(request, frame_request)  # WO-01 shadow (no-op in enforce)
        return frame.model_dump(mode="json", exclude_none=True)

    return build


# ``:path`` because deployment-scoped agent ids contain "/" (``orch/worker``).
@profile_records_router.get("/{entity_id:path}/record")
async def get_entity_record(
    entity_id: str, request: Request,
    subject_kind: Literal["entity", "agent"] = Query(default="entity"),
):
    """Everything known about one entity or agent, with activity split by actor path."""
    from actions.agent_lineage.service import get_service
    from identity.records.service import entity_record

    tenant_id = _tenant_id(request)
    if not entity_id or len(entity_id) > 512 or entity_id.startswith("/") or "//" in entity_id:
        raise HTTPException(status_code=422, detail="entity id must be 1 to 512 characters")
    await _govern_record(request, "entity_record", subject_kind, entity_id)
    record = await entity_record(
        tenant_id, subject_kind, entity_id,
        frame_builder=frame_builder_for(request, tenant_id), lineage=await get_service())
    return APIResponse(data=record).to_dict()


@relationship_records_router.get("/{source_entity_id}/{target_entity_id}/record")
async def get_relationship_record(source_entity_id: str, target_entity_id: str, request: Request):
    """Everything known about one directed pair: graph, delegation, lineage, influence, risk."""
    from actions.agent_lineage.service import get_service
    from identity.records.service import relationship_record
    from identity.relationship_intelligence.reads import read_relationship_basis
    from repositories.repos import DelegationRepository

    tenant_id = _tenant_id(request)
    if source_entity_id == target_entity_id:
        raise HTTPException(status_code=422, detail="a relationship needs two distinct entities")
    await _govern_record(request, "relationship_record", "relationship",
                         f"{source_entity_id}::{target_entity_id}")
    record = await relationship_record(
        tenant_id, source_entity_id, target_entity_id,
        frame_builder=frame_builder_for(request, tenant_id), lineage=await get_service(),
        delegations=DelegationRepository(), basis_reader=read_relationship_basis)
    return APIResponse(data=record).to_dict()
