"""Tenant-scoped API for composing catalogued product 360 frames.

This route is the single backend entry point for all 19 product surfaces. It
derives tenant scope from authenticated request state, evaluates policy before
projection reads, and delegates the frame to the projection plane. Until the
application installs an alternate policy evaluator, requests use the central
AccessControlService through a request-bound adapter. Malformed policy wiring
or unclassified catalog authorities fail closed before any provider reads.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Any, Literal, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from graph.operational_intelligence.models import PageRequest, TimeRangeFilter
from shared.measurement.context import projection_context
from shared.intelligence_projections.contracts import (
    Experience360FrameRequest,
    Experience360PolicyDisposition,
    Experience360PolicyEvaluation,
    Experience360SurfaceId,
    ProjectionSubject,
)
from shared.intelligence_projections.errors import ProjectionError, ProjectionNotFound
from shared.intelligence_projections.frame_runtime import build_experience360_frame
from shared.intelligence_projections.generated_registry import (
    INTELLIGENCE_PROJECTION_DEFINITIONS,
    PRODUCT_360_SURFACE_CATALOG_VERSION,
    PRODUCT_360_SURFACE_DEFINITIONS,
    PRODUCT_360_SURFACE_IDS,
)
from shared.intelligence_projections.policy import RequestAccessPolicyEvaluator
from shared.intelligence_projections.registry import projection_registry

router = APIRouter(prefix="/v1/experience360", tags=["Experience 360"])


_MAX_REQUESTED_SLOTS = 64
_MAX_LENS_IDS = 16
_MAX_SUBJECT_ID_LENGTH = 256


class Experience360FrameBody(BaseModel):
    """Caller-controlled request fields; tenant identity is auth-derived."""

    model_config = ConfigDict(extra="forbid")

    surfaceId: Experience360SurfaceId
    subject: ProjectionSubject
    # Bounds are enforced before any provider read so an oversized request is
    # rejected as a 422 without touching a slot, policy decision, or provider.
    requestedSlotIds: Optional[list[Annotated[str, Field(min_length=1, max_length=128)]]] = Field(
        default=None, max_length=_MAX_REQUESTED_SLOTS
    )
    asOf: Optional[str] = Field(default=None, max_length=64)
    timeRange: Optional[TimeRangeFilter] = None
    includeEvidence: bool = True
    lensIds: Optional[list[Annotated[str, Field(min_length=1, max_length=128)]]] = Field(
        default=None, max_length=_MAX_LENS_IDS
    )
    page: Optional[PageRequest] = None
    purpose: Optional[str] = Field(default=None, max_length=256)
    authorizationContextRef: Optional[str] = Field(default=None, max_length=256)

    @field_validator("subject")
    @classmethod
    def _bound_subject_id(cls, value: ProjectionSubject) -> ProjectionSubject:
        if not value.id or len(value.id) > _MAX_SUBJECT_ID_LENGTH:
            raise ValueError("subject id must be 1 to 256 characters")
        return value


class _UnavailablePolicyEvaluator:
    """Fail-closed adapter used when the configured evaluator is malformed."""

    async def evaluate(self, request: Experience360FrameRequest) -> Experience360PolicyEvaluation:
        evaluated_at = datetime.now(timezone.utc).isoformat()
        return Experience360PolicyEvaluation(
            surfaceId=request.surfaceId,
            tenantId=request.tenantId,
            evaluatedAt=evaluated_at,
            frameDisposition=Experience360PolicyDisposition(
                state="unknown",
                evaluatedAt=evaluated_at,
                reasonCodes=["policy_evaluator_unavailable"],
            ),
        )


_unavailable_policy_evaluator = _UnavailablePolicyEvaluator()


def _tenant_id_for_read(request: Request) -> str:
    tenant = request.state.tenant
    tenant.require_permission("read")
    return str(tenant.tenant_id)


def _surface_is_off(surface_id: str) -> bool:
    """A registered surface whose own flag is off is not offered."""
    from config.settings import settings

    return surface_id == "choice360" and not settings.choice360.enabled


def _assert_surface_bindings_are_declared(surface_id: str) -> None:
    """Reject catalog drift where a bound projection is absent from the registry."""

    surface = PRODUCT_360_SURFACE_DEFINITIONS.get(surface_id)
    if not isinstance(surface, dict):
        raise ProjectionNotFound("unknown product 360 surface", context={"surfaceId": surface_id})
    known_projections = {
        binding.get("projectionId")
        for slot in surface.get("domainSlots", [])
        if isinstance(slot, dict)
        for binding in slot.get("projectionBindings", [])
        if isinstance(binding, dict)
    }
    unknown_projections = sorted(
        projection_id
        for projection_id in known_projections
        if projection_id not in INTELLIGENCE_PROJECTION_DEFINITIONS
    )
    if unknown_projections:
        raise ProjectionError(
            "360 catalog binds a projection missing from the technical registry",
            context={"surfaceId": surface_id, "projectionIds": unknown_projections},
        )


@router.post("/frames", summary="Compose a governed product 360 frame")
async def post_experience360_frame(
    body: Experience360FrameBody,
    request: Request,
    explain: bool = False,
) -> dict[str, Any]:
    """Build any catalogued 360 surface for the authenticated tenant."""

    frame = await _compose_governed_frame(body, request)
    if explain:
        return _explain_frame(frame, body)
    return frame.model_dump(mode="json", exclude_none=True)


def _explain_frame(frame: Any, body: Experience360FrameBody) -> dict[str, Any]:
    from shared.intelligence_projections.action_eligibility import slot_use

    scope = body.model_dump(mode="json", by_alias=True, exclude_none=True, exclude={"authorizationContextRef"})
    if frame.policyDisposition.state == "allowed":
        scope["measurementContextHash"] = projection_context(Experience360FrameRequest(
            surfaceId=body.surfaceId, tenantId=frame.tenantId, subject=body.subject,
            asOf=body.asOf, timeRange=body.timeRange,
        )).context_hash()
    slots = []
    for slot in frame.slots:
        allowed = (frame.policyDisposition.state == "allowed" and slot.policyDisposition.state == "allowed"
                   and slot.state != "suppressed")
        detail = {
            "id": slot.id, "state": slot.state, "policy": slot.policyDisposition.state,
            "use": slot_use(slot) if allowed else "do_not_use",
            "reasons": slot.reasonCodes if allowed else ["policy_suppressed"],
        }
        if allowed:
            detail.update({
                "quality": slot.quality.state if slot.quality else "unknown",
                "freshness": slot.freshness.state if slot.freshness else "unknown",
                "limitations": slot.limitations,
                "sources": [{"projectionId": p.projectionId, "sectionId": p.sectionId} for p in slot.provenance],
            })
            if body.includeEvidence:
                detail["claims"] = [
                    {"id": claim.id, "kind": claim.kind, "state": claim.claimState or "unclassified",
                     "confidence": claim.confidence, "evidenceIds": [r.id for r in claim.evidenceRefs]}
                    for claim in slot.claims
                ]
                detail["evidence"] = [ref.model_dump(mode="json", by_alias=True, exclude_none=True)
                                      for ref in slot.evidenceRefs]
        slots.append(detail)
    return {"version": "1", "scope": scope, "tenantId": frame.tenantId,
            "generatedAt": frame.generatedAt, "catalogVersion": frame.surfaceCatalogVersion,
            "state": frame.state, "slots": slots}


class Experience360ActionActor(BaseModel):
    """Who would act: a human operator, or an agent acting for a principal."""

    kind: Literal["human", "agent"] = "human"
    entityId: Optional[str] = Field(default=None, min_length=1, max_length=256)
    principalEntityId: Optional[str] = Field(default=None, min_length=1, max_length=256)


class Experience360EligibilityBody(Experience360FrameBody):
    """A frame request plus the action an agent intends to take with it."""

    action: str = Field(min_length=1, max_length=128)
    consequential: bool = True
    actionSlotIds: Optional[list[Annotated[str, Field(min_length=1, max_length=128)]]] = Field(
        default=None, max_length=_MAX_LENS_IDS * 8
    )
    actor: Optional[Experience360ActionActor] = None


@router.post(
    "/frames/eligibility",
    summary="Whether a governed 360 frame supports an intended agent action",
)
async def post_experience360_frame_eligibility(
    body: Experience360EligibilityBody,
    request: Request,
) -> dict[str, Any]:
    """Compose the frame through the same governed path, then judge the action.

    Availability is not permission to act: each slot the action depends on
    (``actionSlotIds``, default every required slot) is reported with what an
    agent may do with it, and a consequential action is eligible only when all
    of them are usable.
    """
    from shared.intelligence_projections.action_eligibility import evaluate_action_eligibility

    if body.actionSlotIds is not None:
        surface = PRODUCT_360_SURFACE_DEFINITIONS.get(str(body.surfaceId)) or {}
        known = {slot.get("id") for slot in surface.get("domainSlots", []) if isinstance(slot, dict)}
        if set(body.actionSlotIds) - known:
            raise HTTPException(status_code=422, detail="action names an unknown 360 slot")
    frame = await _compose_governed_frame(body, request)
    from shared.intelligence_projections.action_requirements import ACTION_PRESETS

    # A known action's own classification is the floor: a caller may treat an
    # action as consequential, never relax one the preset calls consequential
    # (outreach without consent must not read as eligible).
    preset = ACTION_PRESETS.get(str(body.action)) or {}
    consequential = bool(body.consequential) or bool(preset.get("consequential"))
    required = body.actionSlotIds
    if preset.get("consequential"):
        # Both requestedSlotIds and actionSlotIds are caller-controlled. Missing
        # catalog requirements must remain visible as blockers on a narrow read.
        surface = PRODUCT_360_SURFACE_DEFINITIONS[str(body.surfaceId)]
        floor = [slot["id"] for slot in surface["domainSlots"] if slot.get("requirement") == "required"]
        required = list(dict.fromkeys([*floor, *(required or [])]))
    decision = evaluate_action_eligibility(
        frame, action=body.action, required_slot_ids=required,
        consequential=consequential,
    )
    if consequential and not body.consequential:
        decision["consequential_source"] = "action_preset"
    # Usable data is not enough: the action's own prerequisites (timezone,
    # consent, the principal's delegation in force now) are checked too.
    from shared.intelligence_projections.action_requirements import (
        ActionActor,
        evaluate_action_requirements,
    )

    # The prerequisites read the subject's timezone, consent, activity and
    # delegations, so they are read only when the frame's own read was allowed:
    # a suppressed or policy-denied frame must not leak them through
    # ``requirements``.
    from shared.intelligence_projections.action_eligibility import _field

    frame_policy = _field(_field(frame, "policyDisposition") or {}, "state")
    denied_slots = [sid for sid, entry in (decision.get("slots") or {}).items()
                    if isinstance(entry, dict) and entry.get("use") == "do_not_use"]
    if _field(frame, "state") == "suppressed" or frame_policy != "allowed" or denied_slots:
        requirements = {
            "preset": None, "evaluated": False, "met": False, "unmet": [], "requirements": [],
            "reason": "frame_read_not_allowed",
        }
    elif preset.get("consequential") and (
        body.asOf or body.subject.kind != ("campaign" if body.action == "adjust_spend" else "entity")
    ):
        requirements = {
            "preset": body.action, "evaluated": False, "met": False, "unmet": ["current_action_subject"],
            "requirements": [], "reason": "incompatible_subject_or_as_of",
        }
    else:
        actor = body.actor or Experience360ActionActor()
        requirements = await evaluate_action_requirements(
            tenant_id=_tenant_id_for_read(request), subject_id=str(body.subject.id), action=body.action,
            subject_kind=str(body.subject.kind),
            actor=ActionActor(kind=actor.kind, entity_id=actor.entityId, principal_entity_id=actor.principalEntityId),
        )
        requirements["evaluated"] = True
    if body.action == "adjust_spend" and requirements["met"]:
        comparison = await _spend_comparison(body, request, frame)
        requirements["requirements"].append(comparison)
        if not comparison["met"]:
            requirements["met"] = False
            requirements["unmet"].append(comparison["requirement"])
    decision["requirements"] = requirements
    if consequential and not requirements["met"]:
        decision["eligible"] = False
    return decision


async def _spend_comparison(body: Experience360EligibilityBody, request: Request, frame: Any) -> dict:
    """Compare adjacent equal-duration windows through the same governed reader."""
    from shared.intelligence_projections.action_eligibility import comparable_spend_currency
    from shared.temporal.windows import resolve_filter_bound

    check = {"requirement": "comparable_priced_attribution", "met": False}
    window = body.timeRange
    if body.asOf or not window or not window.from_ or not window.to or body.subject.kind != "campaign":
        return {**check, "reason": "bounded_campaign_window_required"}
    currency = comparable_spend_currency(frame)
    if not currency:
        return {**check, "reason": "priced_revenue_or_attribution_coverage_incomplete"}
    try:
        start = resolve_filter_bound(window.from_, zone_id=window.timezone)
        end = resolve_filter_bound(window.to, zone_id=window.timezone, end=True)
        if start is None or end is None:
            return {**check, "reason": "bounded_campaign_window_required"}
        if start >= end or end > datetime.now(timezone.utc):
            return {**check, "reason": "incomplete_window"}
        previous = window.model_copy(update={"from_": (start - (end - start)).isoformat(), "to": start.isoformat()})
    except (ValueError, OverflowError):
        return {**check, "reason": "invalid_window"}
    try:
        prior = await _compose_governed_frame(body.model_copy(update={"timeRange": previous}), request)
    except Exception:
        return {**check, "reason": "prior_period_unavailable"}
    if comparable_spend_currency(prior) != currency:
        return {**check, "reason": "prior_period_incomplete_or_different_currency"}
    return {**check, "met": True, "currency": currency, "comparisonWindow": previous.model_dump(by_alias=True)}


async def _compose_governed_frame(body: Experience360FrameBody, request: Request) -> Any:
    tenant_id = _tenant_id_for_read(request)
    surface_id = str(body.surfaceId)
    surface = PRODUCT_360_SURFACE_DEFINITIONS.get(surface_id)
    if not isinstance(surface, dict) or _surface_is_off(surface_id):
        raise HTTPException(status_code=404, detail="unknown 360 surface")
    supported_subject_kinds = surface.get("subjectKinds", [])
    if supported_subject_kinds and body.subject.kind not in supported_subject_kinds:
        raise HTTPException(
            status_code=422, detail="subject kind is not supported by this 360 surface"
        )
    known_slot_ids = {
        slot.get("id")
        for slot in surface.get("domainSlots", [])
        if isinstance(slot, dict) and isinstance(slot.get("id"), str)
    }
    if body.requestedSlotIds is not None and set(body.requestedSlotIds) - known_slot_ids:
        raise HTTPException(status_code=422, detail="request names an unknown 360 slot")
    _assert_surface_bindings_are_declared(surface_id)
    try:
        frame_request = Experience360FrameRequest(
            surfaceId=body.surfaceId,
            tenantId=tenant_id,
            subject=body.subject,
            requestedSlotIds=body.requestedSlotIds,
            asOf=body.asOf,
            timeRange=body.timeRange,
            includeEvidence=body.includeEvidence,
            lensIds=body.lensIds,
            page=body.page,
            purpose=body.purpose,
            authorizationContextRef=body.authorizationContextRef,
        )
        projection_context(frame_request)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="invalid 360 frame request") from exc
    policy_evaluator = getattr(request.app.state, "experience360_policy_evaluator", None)
    if policy_evaluator is None:
        # Reuse the repository's central role/domain/scope authorization
        # authority. It evaluates every catalog authority domain before the
        # frame runtime begins any projection read.
        policy_evaluator = RequestAccessPolicyEvaluator(request)
    if not callable(getattr(policy_evaluator, "evaluate", None)):
        # A malformed or untrusted app-state value must not open a read path.
        policy_evaluator = _unavailable_policy_evaluator

    # WO-01: with RIGHTS_PROJECTION_READ_ROLLOUT=enforce the rights decision is
    # taken before the frame is built; a restricted read never runs.
    from tenancy.rights_authority.projection_shadow import RightsRestricted, enforce_frame_read

    try:
        await enforce_frame_read(request, frame_request)
    except RightsRestricted as exc:
        raise HTTPException(status_code=403, detail=exc.detail()) from exc

    try:
        frame = await build_experience360_frame(
            frame_request,
            policy_evaluator=policy_evaluator,
            projection_runtime=getattr(request.app.state, "experience360_projection_runtime", None),
            account360_provider=getattr(
                request.app.state, "experience360_account360_provider", None
            ),
            identity360_provider=getattr(
                request.app.state, "experience360_identity360_provider", None
            ),
            freshness_by_slot=getattr(request.app.state, "experience360_freshness_by_slot", None),
            quality_by_slot=getattr(request.app.state, "experience360_quality_by_slot", None),
            actor_attribution_by_slot=getattr(
                request.app.state, "experience360_actor_attribution_by_slot", None
            ),
        )
    except ProjectionNotFound as exc:
        raise HTTPException(status_code=404, detail="360 surface or provider not found") from exc
    except ProjectionError as exc:
        raise HTTPException(status_code=503, detail="360 frame unavailable") from exc
    # WO-01: record the rights decision beside the read, in shadow (changes nothing).
    from tenancy.rights_authority.projection_shadow import shadow_frame_read

    shadow_frame_read(request, frame_request)
    return frame


@router.get("/catalog", summary="List the registered product 360 surfaces")
async def get_experience360_catalog(request: Request) -> dict[str, Any]:
    """Expose catalog contracts alongside actual provider registration state."""

    _tenant_id_for_read(request)
    availability = projection_registry.availability()
    from identity.records.service import record_catalog

    return {
        "catalogVersion": PRODUCT_360_SURFACE_CATALOG_VERSION,
        "records": record_catalog(),
        "surfaces": [
            {
                "id": surface_id,
                "definition": PRODUCT_360_SURFACE_DEFINITIONS[surface_id],
                "providerAvailability": {
                    projection_id: availability.get(
                        projection_id,
                        {"registered": False, "contractCompatible": False},
                    )
                    for projection_id in sorted(
                        {
                            binding["projectionId"]
                            for slot in PRODUCT_360_SURFACE_DEFINITIONS[surface_id].get(
                                "domainSlots", []
                            )
                            for binding in slot.get("projectionBindings", [])
                        }
                    )
                },
            }
            for surface_id in PRODUCT_360_SURFACE_IDS if not _surface_is_off(surface_id)
        ],
    }


__all__ = ["Experience360FrameBody", "post_experience360_frame", "router"]
