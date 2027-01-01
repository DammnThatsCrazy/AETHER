"""Journey CRUD, version history, steps, transitions, and explain endpoints."""

from __future__ import annotations

import base64
import json
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator

from shared.common.common import APIResponse, BadRequestError, ConflictError, NotFoundError
from shared.logger.logger import get_logger
from shared.temporal.instant import TemporalError, parse_instant_strict
from journeys.measurement.repositories.activity_repo import ActivityRepository
from journeys.measurement.repositories.journey_repo import JourneyRepository
from journeys.measurement.repositories.journey_step_repo import JourneyStepRepository
from journeys.measurement.engine.journey_compiler import JourneyCompiler
from journeys.measurement.contracts import ActivityStatus
from journeys.measurement.row_values import next_page_cursor

logger = get_logger("aether.measurement.routes.journeys")
router = APIRouter(prefix="/v1/journeys", tags=["Journeys"])

_journey_repo = JourneyRepository()
_step_repo = JourneyStepRepository()
_activity_repo = ActivityRepository()
_compiler = JourneyCompiler()

_MAX_STEPS_PAGE = 200
_DEFAULT_STEPS_PAGE = 50


def _require_tenant(request: Request):
    tenant = getattr(request.state, "tenant", None)
    if tenant is None:
        from shared.common.common import UnauthorizedError
        raise UnauthorizedError("Authentication required")
    return tenant


def _encode_cursor(journey_version_id: str, step_position: int) -> str:
    raw = json.dumps({"jvid": journey_version_id, "pos": step_position})
    return base64.urlsafe_b64encode(raw.encode()).decode()


def _decode_step_cursor(cursor: str, journey_version_id: str) -> int:
    """The step position a cursor resumes after.

    An unreadable cursor is a 400 and a cursor from another journey version a
    409: neither silently restarts at the first page, which would repeat steps.
    """
    try:
        raw = base64.urlsafe_b64decode(cursor.encode()).decode()
        data = json.loads(raw)
        position = int(data["pos"])
        version = str(data.get("jvid") or "")
    except Exception as exc:  # noqa: BLE001 - any unreadable cursor is the caller's error
        raise BadRequestError("the page cursor cannot be read") from exc
    if version and version != journey_version_id:
        raise ConflictError("the journey was rebuilt since this page was read; start from the first page")
    return position


def _strict_bound(value: Optional[datetime], name: str) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        raise BadRequestError(f"{name} needs a time zone offset (for example Z or +02:00)")
    return value.astimezone(timezone.utc)


class RebuildRequest(BaseModel):
    trigger_reason: str = "manual"


# ── Tenant-declared journey stages ────────────────────────────────────────────

@router.put("/stage-definitions")
async def declare_stage_definition(request: Request, body: dict):
    """Declare the tenant's ordered journey stages (a new immutable version).

    Each stage lists the step activity types and/or typed source roles that
    enter it; a value may belong to one stage only. Journey360 ``stages`` maps
    each journey's exact current-version steps onto the current version.
    """
    from pydantic import ValidationError
    from journeys.stages.definitions import (
        JourneyStageDefinitionInput, JourneyStageDefinitionRepository,
    )

    tenant = _require_tenant(request)
    tenant.require_permission("write")
    try:
        definition = JourneyStageDefinitionInput.model_validate(body)
    except ValidationError as exc:
        raise BadRequestError(
            "; ".join(str(error.get("msg")) for error in exc.errors()[:5])
        ) from exc
    declared_by = str(getattr(tenant, "user_id", None) or getattr(tenant, "api_key_id", None)
                      or "tenant")
    from journeys.stages.definitions import StageDefinitionConflict

    try:
        record = await JourneyStageDefinitionRepository().record(
            tenant.tenant_id, definition, declared_by=declared_by,
        )
    except StageDefinitionConflict as exc:
        raise ConflictError(str(exc)) from exc
    return APIResponse(data={
        "version_id": record.get("version_id"), "version": record.get("version"),
        "stages": record.get("stages"), "declared_at": record.get("declared_at"),
    }).to_dict()


@router.get("/stage-definitions/current")
async def current_stage_definition(request: Request):
    """The tenant's current declared journey stages."""
    from journeys.stages.definitions import JourneyStageDefinitionRepository

    tenant = _require_tenant(request)
    record = await JourneyStageDefinitionRepository().current(tenant.tenant_id)
    if record is None:
        raise NotFoundError("Journey stage definition")
    return APIResponse(data={
        "version_id": record.get("version_id"), "version": record.get("version"),
        "stages": record.get("stages"), "declared_at": record.get("declared_at"),
    }).to_dict()


# ── Journey list and detail ───────────────────────────────────────────────────

@router.get("")
async def list_journeys(
    request: Request,
    profile_id: Optional[str] = Query(None),
    journey_state: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    cursor: Optional[str] = Query(None),
):
    """List current journey versions for a tenant, optionally filtered by profile."""
    tenant = _require_tenant(request)
    if profile_id:
        journeys = await _journey_repo.find_current_for_profile(tenant.tenant_id, profile_id)
    else:
        journeys = await _journey_repo.list_current(
            tenant.tenant_id,
            journey_state=journey_state,
            limit=limit,
            cursor=cursor,
        )

    # One profile's journeys are all returned at once: there is no next page.
    next_cursor = None if profile_id else next_page_cursor(journeys, limit, "computed_at", "journey_version_id")
    return {
        "data": journeys,
        "pagination": {
            "limit": limit,
            "next_cursor": next_cursor,
            "has_more": next_cursor is not None,
        },
    }


@router.get("/{journey_id}")
async def get_journey(journey_id: str, request: Request):
    """Get the current journey version for a journey_id."""
    tenant = _require_tenant(request)
    journey = await _journey_repo.get_current(tenant.tenant_id, journey_id)
    if journey is None:
        raise NotFoundError("Journey")
    return APIResponse(data=journey).to_dict()


@router.get("/{journey_id}/versions")
async def list_journey_versions(journey_id: str, request: Request):
    """List all versions of a journey, newest first."""
    tenant = _require_tenant(request)
    versions = await _journey_repo.list_versions(tenant.tenant_id, journey_id)
    if not versions:
        raise NotFoundError("Journey")
    return APIResponse(data=versions, meta={"version_count": len(versions)}).to_dict()


# ── Journey steps ─────────────────────────────────────────────────────────────

@router.get("/{journey_id}/steps")
async def list_journey_steps(
    journey_id: str,
    request: Request,
    limit: int = Query(_DEFAULT_STEPS_PAGE, ge=1, le=_MAX_STEPS_PAGE),
    cursor: Optional[str] = Query(None, description="Opaque cursor from previous page"),
    family: Optional[str] = Query(None, description="Filter by activity family: web2,web3,campaign,commerce,agent,x402,outcome"),
    status: Optional[str] = Query(None, description="Filter by activity status"),
    session_id: Optional[str] = Query(None),
    wallet_id: Optional[str] = Query(None),
    chain_id: Optional[str] = Query(None),
    campaign_id: Optional[str] = Query(None),
    after: Optional[datetime] = Query(None),
    before: Optional[datetime] = Query(None),
    risk_tier: Optional[str] = Query(None, description="Filter by risk tier: low,medium,high,critical"),
    fraud_disposition: Optional[str] = Query(None, description="Filter by fraud disposition: allow,monitor,review,hold,block"),
):
    """List ordered journey steps for the current journey version.

    Steps are sorted by step_position (chronological order). Use the cursor
    for keyset pagination through long journeys.
    """
    tenant = _require_tenant(request)
    journey = await _journey_repo.get_current(tenant.tenant_id, journey_id)
    if journey is None:
        raise NotFoundError("Journey")

    journey_version_id = str(journey.get("journey_version_id"))
    families = [family] if family else None
    statuses = [status] if status else None
    pos_cursor = _decode_step_cursor(cursor, journey_version_id) if cursor else None
    after = _strict_bound(after, "after")
    before = _strict_bound(before, "before")

    # One row past the page says whether another page exists; the cursor
    # comes from the page read, before the in-process risk filters.
    steps = await _step_repo.list_by_version(
        tenant.tenant_id,
        journey_version_id,
        limit=limit + 1,
        cursor=str(pos_cursor) if pos_cursor is not None else None,
        families=families,
        statuses=statuses,
        session_id=session_id,
        wallet_id=wallet_id,
        chain_id=chain_id,
        campaign_id=campaign_id,
        after=after,
        before=before,
    )

    has_more = len(steps) > limit
    steps = steps[:limit]
    next_cursor = (
        _encode_cursor(journey_version_id, steps[-1].get("step_position", 0))
        if has_more and steps else None
    )

    # Apply risk-layer filters in-process (no additional DB query). A filtered
    # page can hold fewer than ``limit`` steps while more pages remain.
    if risk_tier:
        steps = [s for s in steps if s.get("risk_tier") == risk_tier]
    if fraud_disposition:
        steps = [s for s in steps if s.get("fraud_disposition") == fraud_disposition]

    return {
        "data": steps,
        "meta": {
            "journey_id": journey_id,
            "journey_version_id": journey_version_id,
            "step_count": journey.get("step_count", 0),
            "compiler_version": journey.get("compiler_version"),
        },
        "pagination": {
            "limit": limit,
            "next_cursor": next_cursor,
            "has_more": next_cursor is not None,
        },
    }


@router.get("/{journey_id}/steps/{step_id}")
async def get_journey_step(
    journey_id: str,
    step_id: str,
    request: Request,
    include_activity: bool = Query(True, description="Expand the full canonical_activity record"),
):
    """Get a single journey step with optional full activity expansion."""
    tenant = _require_tenant(request)

    # Verify journey ownership before returning step
    journey = await _journey_repo.get_current(tenant.tenant_id, journey_id)
    if journey is None:
        raise NotFoundError("Journey")

    step = await _step_repo.get_step(tenant.tenant_id, step_id)
    if step is None:
        raise NotFoundError("JourneyStep")

    # Verify the step belongs to this tenant's journey
    if str(step.get("journey_id")) != str(journey.get("journey_id")):
        raise NotFoundError("JourneyStep")

    adjacent = await _step_repo.get_adjacent(tenant.tenant_id, step_id)

    activity = None
    if include_activity and step.get("activity_id"):
        acts = await _activity_repo.list_by_profile(
            tenant.tenant_id,
            step.get("profile_id") or "",
            limit=1,
        )
        # Fetch specific activity by ID
        activity = next(
            (a for a in acts if str(a.get("activity_id")) == str(step.get("activity_id"))),
            None,
        )

    return APIResponse(
        data={
            "step": step,
            "adjacent": adjacent,
            "activity": activity,
        },
        meta={"journey_id": journey_id},
    ).to_dict()


@router.get("/{journey_id}/economic-operations")
async def get_journey_economic_operations(
    journey_id: str,
    request: Request,
    as_of: Optional[str] = Query(
        None,
        description="Optional knowledge-time cutoff for evidence reconstruction",
    ),
):
    """Return source-linked commerce operation evidence attached to a journey.

    The join is permitted only for explicit ``commerce_order_ref`` values in
    persisted journey-step evidence summaries. It does not join by amount,
    timestamp, identity, order ID, or payment ID and returns no copied value.
    """
    tenant = _require_tenant(request)
    # Provider order/payment/refund references keep the commerce read boundary.
    tenant.require_permission("commerce:read")
    journey = await _journey_repo.get_current(tenant.tenant_id, journey_id)
    if journey is None:
        raise NotFoundError("Journey")

    from value.economic.journey_operation_evidence import (
        journey_commerce_operation_evidence,
    )

    try:
        cutoff = parse_instant_strict(as_of).isoformat() if as_of else None
    except TemporalError as exc:
        raise HTTPException(
            status_code=422,
            detail="as_of must be an ISO-8601 timestamp with an explicit timezone",
        ) from exc
    evidence = await journey_commerce_operation_evidence(
        tenant.tenant_id, journey_id, as_of=cutoff
    )
    return APIResponse(
        data=evidence,
        meta={
            "as_of": cutoff,
            "join_basis": "explicit_journey_step_commerce_order_ref",
            "amounts_included": False,
            "unlinked_evidence": "not_inferred",
        },
    ).to_dict()


# ── Transitions ───────────────────────────────────────────────────────────────

@router.get("/{journey_id}/transitions")
async def get_journey_transitions(journey_id: str, request: Request):
    """Summarize cross-rail transition types in this journey."""
    tenant = _require_tenant(request)
    journey = await _journey_repo.get_current(tenant.tenant_id, journey_id)
    if journey is None:
        raise NotFoundError("Journey")

    journey_version_id = str(journey.get("journey_version_id"))
    # Load all steps to compute transition summary (bounded by step_count)
    steps = await _step_repo.list_by_version(
        tenant.tenant_id, journey_version_id, limit=_MAX_STEPS_PAGE
    )

    transition_counts: dict[str, int] = {}
    for step in steps:
        t = step.get("transition_type")
        if t:
            transition_counts[t] = transition_counts.get(t, 0) + 1

    link_basis_counts: dict[str, int] = {}
    for step in steps:
        evidence = step.get("transition_evidence")
        basis = evidence.get("link_basis") if isinstance(evidence, dict) else None
        if basis:
            link_basis_counts[basis] = link_basis_counts.get(basis, 0) + 1

    family_counts: dict[str, int] = {}
    for step in steps:
        f = step.get("activity_family", "unknown")
        family_counts[f] = family_counts.get(f, 0) + 1

    return APIResponse(
        data={
            "transitions": transition_counts,
            "link_basis": link_basis_counts,
            "families": family_counts,
            "total_steps": len(steps),
            "has_web3": bool(journey.get("web3_activity_ids")),
            "has_agent": bool(journey.get("agent_activity_ids")),
            "has_x402": bool(journey.get("x402_activity_ids")),
        },
    ).to_dict()


# ── Explain ───────────────────────────────────────────────────────────────────

@router.get("/{journey_id}/explain")
async def explain_journey(journey_id: str, request: Request):
    """Return identity explanation and data-quality state for this journey."""
    tenant = _require_tenant(request)
    journey = await _journey_repo.get_current(tenant.tenant_id, journey_id)
    if journey is None:
        raise NotFoundError("Journey")

    steps = await _step_repo.list_by_version(
        tenant.tenant_id,
        str(journey.get("journey_version_id")),
        limit=100,
    )

    # Collect identity methods and confidence distribution
    methods: dict[str, int] = {}
    confidences: list[float] = []
    for step in steps:
        m = step.get("identity_method")
        if m:
            methods[m] = methods.get(m, 0) + 1
        c = step.get("identity_confidence")
        if c is not None:
            confidences.append(float(c))

    avg_confidence = sum(confidences) / len(confidences) if confidences else None
    min_confidence = min(confidences) if confidences else None

    # Data quality state
    step_count = journey.get("step_count", 0)
    quality_status = "complete"
    if step_count == 0:
        quality_status = "empty"
    elif journey.get("compiler_version") != "2.0":
        quality_status = "partial"

    return APIResponse(
        data={
            "journey_id": journey_id,
            "profile_id": journey.get("profile_id"),
            "compiler_version": journey.get("compiler_version"),
            "rebuild_reason": journey.get("rebuild_reason"),
            "computed_at": str(journey.get("computed_at")),
            "step_count": step_count,
            "identity": {
                "methods": methods,
                "avg_confidence": avg_confidence,
                "min_confidence": min_confidence,
            },
            "rails": {
                "web3_steps": len(journey.get("web3_activity_ids") or []),
                "agent_steps": len(journey.get("agent_activity_ids") or []),
                "x402_steps": len(journey.get("x402_activity_ids") or []),
            },
            "data_quality": {
                "status": quality_status,
                "message": None if quality_status == "complete" else
                "Journey compiled with an older compiler version; rebuild for full cross-rail coverage.",
            },
        },
    ).to_dict()


# ── Rebuild ───────────────────────────────────────────────────────────────────

@router.post("/{journey_id}/rebuild")
async def rebuild_journey(journey_id: str, request: Request, body: RebuildRequest):
    """Manually trigger a journey rebuild for a profile."""
    tenant = _require_tenant(request)
    current = await _journey_repo.get_current(tenant.tenant_id, journey_id)
    if current is None:
        raise NotFoundError("Journey")

    if current.get("journey_type") == "anonymous":
        identity_type, profile_id = "anonymous", current.get("profile_id")
    elif current.get("profile_id"):
        identity_type, profile_id = "profile", current.get("profile_id")
    else:
        identity_type, profile_id = "cluster", current.get("cluster_id")
    if not profile_id:
        return APIResponse(data=None, meta={"reason": "no_profile_id"}).to_dict()

    # Rebuild the journey's own typed identity: an anonymous or cluster journey
    # compiled as a profile would start a different lineage.
    new_version = await _compiler.compile_for_profile(
        tenant.tenant_id, profile_id, identity_type=identity_type,
        trigger_reason=body.trigger_reason,
    )
    return APIResponse(data=new_version, meta={"rebuilt": True}).to_dict()


class ActionIntentRequest(BaseModel):
    """A proposed, non-executable action on the journey's current version."""

    recommendation_id: str = Field(min_length=1, max_length=256)
    action_key: str = Field(min_length=1, max_length=128)
    action_type: str = Field(min_length=1, max_length=128)
    label: str = Field(min_length=1, max_length=256)
    step_ids: list[str] = Field(min_length=1, max_length=20)
    policy_decision_ref: Optional[str] = Field(default=None, max_length=256)
    occurred_at: Optional[str] = None


@router.post("/{journey_id}/action-intents")
async def record_action_intent(journey_id: str, request: Request, body: ActionIntentRequest):
    """Record a governed action recommendation bound to the current version.

    The intent is non-executable: it cannot authorize or dispatch an action.
    The version, step evidence and actor are server-derived; every cited step
    must belong to the current version.
    """
    from journeys.measurement.episodes.related_authorities import (
        EpisodeJourneyAuthorityWriter, JourneyActionIntentRecord,
        _JOURNEY_STEP_SOURCE, _stable_record_id,
    )
    from graph.operational_intelligence.models import EvidenceRef

    tenant = _require_tenant(request)
    tenant.require_permission("write")
    current = await _journey_repo.get_current(tenant.tenant_id, journey_id)
    if current is None or current.get("is_current") is not True:
        raise NotFoundError("Journey")
    version_id = str(current.get("journey_version_id") or "")
    steps = await _step_repo.list_by_version(tenant.tenant_id, version_id, limit=201)
    version_steps = {str(step.get("step_id")) for step in steps or []
                     if str(step.get("journey_id") or "") == str(journey_id)}
    cited = list(dict.fromkeys(body.step_ids))
    if not version_id or len(steps or []) > 200 or not set(cited) <= version_steps:
        raise BadRequestError("every cited step must belong to the journey's current version")
    now = datetime.now(timezone.utc)
    try:
        occurred_at = parse_instant_strict(body.occurred_at) if body.occurred_at else now
    except TemporalError as exc:
        raise BadRequestError("occurred_at must be an RFC 3339 instant") from exc
    record_id = _stable_record_id(
        tenant.tenant_id, "journey_action_intent", version_id,
        f"{body.recommendation_id}\0{body.action_key}",
    )
    record = JourneyActionIntentRecord(
        record_id=record_id, tenant_id=tenant.tenant_id, journey_id=journey_id,
        journey_version_id=version_id, action_intent_id=record_id,
        recommendation_id=body.recommendation_id, action_key=body.action_key,
        action_type=body.action_type, label=body.label,
        actor_ref=f"user:{tenant.user_id}" if tenant.user_id else f"tenant:{tenant.tenant_id}",
        policy_decision_ref=body.policy_decision_ref,
        occurred_at=occurred_at, recorded_at=now,
        evidence_refs=[
            EvidenceRef(id=version_id, type="entity", source="journey_versions",
                        uri=f"store://journey_versions/{version_id}"),
            *[EvidenceRef(id=step_id, type="event", source=_JOURNEY_STEP_SOURCE,
                          uri=f"store://journey_steps/{step_id}") for step_id in cited],
        ],
    )
    try:
        stored = await EpisodeJourneyAuthorityWriter().record_action_intent(record)
    except ValueError as exc:
        if "append_only" in str(exc):
            raise ConflictError("action intent already recorded") from exc
        raise BadRequestError("action intent lacks exact current-version evidence") from exc
    return APIResponse(data=stored.model_dump(mode="json")).to_dict()


# ---------------------------------------------------------------------------
# Web3 reorg / status-change webhook
# ---------------------------------------------------------------------------

_WEB3_ALLOWED_STATUSES = {
    ActivityStatus.confirmed,
    ActivityStatus.finalized,
    ActivityStatus.reverted,
    ActivityStatus.reorged,
    ActivityStatus.failed,
}


class Web3StatusChangeRequest(BaseModel):
    tx_hash: str
    new_status: ActivityStatus

    @field_validator("new_status")
    @classmethod
    def must_be_web3_status(cls, v: ActivityStatus) -> ActivityStatus:
        if v not in _WEB3_ALLOWED_STATUSES:
            raise ValueError(f"new_status must be one of {[s.value for s in _WEB3_ALLOWED_STATUSES]}")
        return v


web3_router = APIRouter(prefix="/v1/web3", tags=["Journeys"])


@web3_router.post("/status-change")
async def web3_status_change(request: Request, body: Web3StatusChangeRequest):
    """Receive a Web3 transaction status update from the chain indexer.

    Updates canonical_activity rows and triggers journey rebuilds for all
    profiles that have a step referencing this transaction.
    """
    tenant = _require_tenant(request)
    tenant.require_permission("write")
    affected = await _compiler.rebuild_affected_by_web3_status_change(
        tenant.tenant_id, body.tx_hash, body.new_status
    )
    return APIResponse(
        data=None,
        meta={"tx_hash": body.tx_hash, "new_status": body.new_status, "profiles_rebuilt": affected},
    ).to_dict()


# ── Journey risk endpoints ─────────────────────────────────────────────────────

from repositories.repos import FraudDecisionRepository as _FraudDecisionRepo

_fraud_decision_repo = _FraudDecisionRepo()


@router.get("/{journey_id}/risk")
async def get_journey_risk(journey_id: str, request: Request):
    """Return a risk summary for the current journey version.

    Aggregates risk_score, risk_tier, fraud_disposition, and fraud signal coverage
    across all journey steps.  Uses batched repository queries — no per-step calls.
    """
    tenant = _require_tenant(request)
    journey = await _journey_repo.get_current(tenant.tenant_id, journey_id)
    if journey is None:
        raise NotFoundError("Journey")

    journey_version_id = str(journey.get("journey_version_id"))
    steps = await _step_repo.list_by_version(
        tenant.tenant_id,
        journey_version_id,
        limit=_MAX_STEPS_PAGE,
    )

    evaluated_steps = [s for s in steps if s.get("risk_evaluation_state") == "evaluated"]
    scores = [s["risk_score"] for s in evaluated_steps if s.get("risk_score") is not None]
    max_score = max(scores, default=None)
    avg_score = round(sum(scores) / len(scores), 2) if scores else None

    all_signals: set[str] = set()
    all_network_ids: set[str] = set()
    all_dispositions: set[str] = set()
    decision_ids: set[str] = set()

    for s in evaluated_steps:
        for sig in (s.get("fraud_signal_types") or []):
            all_signals.add(sig)
        for nid in (s.get("fraud_network_ids") or []):
            all_network_ids.add(nid)
        if s.get("fraud_disposition"):
            all_dispositions.add(s["fraud_disposition"])
        if s.get("fraud_decision_id"):
            decision_ids.add(s["fraud_decision_id"])

    from intelligence.fraud.models import risk_tier_from_score

    return APIResponse(data={
        "journey_id": journey_id,
        "journey_version_id": journey_version_id,
        "step_count": len(steps),
        "evaluated_step_count": len(evaluated_steps),
        "coverage_pct": round(len(evaluated_steps) / max(len(steps), 1) * 100, 1),
        "max_risk_score": max_score,
        "avg_risk_score": avg_score,
        "risk_tier": risk_tier_from_score(max_score) if max_score is not None else None,
        "signal_types": sorted(all_signals),
        "fraud_network_ids": sorted(all_network_ids),
        "dispositions": sorted(all_dispositions),
        "fraud_decision_ids": sorted(decision_ids),
        "evaluation_state": "evaluated" if evaluated_steps else "not_evaluated",
        "evaluated_at": max(
            (s.get("risk_evaluated_at", "") for s in evaluated_steps),
            default=None,
        ) or None,
    }).to_dict()


@router.get("/{journey_id}/fraud-decisions")
async def list_journey_fraud_decisions(
    journey_id: str,
    request: Request,
    limit: int = Query(50, ge=1, le=200),
):
    """List all fraud decisions linked to a journey, newest first."""
    tenant = _require_tenant(request)
    journey = await _journey_repo.get_current(tenant.tenant_id, journey_id)
    if journey is None:
        raise NotFoundError("Journey")

    decisions = await _fraud_decision_repo.list_for_journey(
        tenant.tenant_id, journey_id, limit=limit
    )
    return APIResponse(data=decisions, meta={"count": len(decisions)}).to_dict()


@router.get("/{journey_id}/fraud-networks")
async def list_journey_fraud_networks(journey_id: str, request: Request):
    """List fraud network IDs referenced in this journey's fraud decisions."""
    tenant = _require_tenant(request)
    journey = await _journey_repo.get_current(tenant.tenant_id, journey_id)
    if journey is None:
        raise NotFoundError("Journey")

    decisions = await _fraud_decision_repo.list_for_journey(
        tenant.tenant_id, journey_id, limit=200
    )
    network_ids: set[str] = set()
    for d in decisions:
        for nid in (d.get("fraud_network_ids") or []):
            network_ids.add(nid)

    return APIResponse(data=sorted(network_ids), meta={"count": len(network_ids)}).to_dict()


@router.get("/{journey_id}/risk-explain")
async def explain_journey_risk(journey_id: str, request: Request):
    """Return the most recent fraud decision explanation for this journey."""
    tenant = _require_tenant(request)
    journey = await _journey_repo.get_current(tenant.tenant_id, journey_id)
    if journey is None:
        raise NotFoundError("Journey")

    decisions = await _fraud_decision_repo.list_for_journey(
        tenant.tenant_id, journey_id, limit=1
    )
    if not decisions:
        return APIResponse(data={
            "journey_id": journey_id,
            "evaluation_state": "not_evaluated",
            "explanation": None,
        }).to_dict()

    latest = decisions[0]
    return APIResponse(data={
        "journey_id": journey_id,
        "decision_id": latest.get("decision_id"),
        "decision": latest.get("decision"),
        "risk_score": latest.get("risk_score"),
        "risk_tier": latest.get("risk_tier"),
        "signal_types": latest.get("signal_types", []),
        "reason_codes": latest.get("reason_codes", []),
        "machine_explanation": latest.get("machine_explanation"),
        "human_explanation": latest.get("human_explanation"),
        "evaluation_state": latest.get("evaluation_state"),
        "evaluated_at": latest.get("evaluated_at"),
        "policy_version": latest.get("policy_version"),
        "detector_versions": latest.get("detector_versions", {}),
    }).to_dict()


@router.post("/{journey_id}/risk/recalculate")
async def recalculate_journey_risk(journey_id: str, request: Request):
    """Trigger a forced fraud re-evaluation for this journey.

    Evaluates the journey's primary subject, persists a new FraudDecision,
    and propagates the risk annotation to all journey steps.
    """
    tenant = _require_tenant(request)
    journey = await _journey_repo.get_current(tenant.tenant_id, journey_id)
    if journey is None:
        raise NotFoundError("Journey")

    from intelligence.fraud.evaluation import FraudEvaluationService
    evaluator = FraudEvaluationService()
    profile_id = journey.get("profile_id") or journey.get("cluster_id")
    if not profile_id:
        return APIResponse(data={"status": "skipped", "reason": "no profile_id on journey"}).to_dict()

    decision = await evaluator.evaluate_subject(
        tenant_id=tenant.tenant_id,
        subject_type="entity",
        subject_id=profile_id,
        profile_id=profile_id,
        journey_id=journey_id,
        journey_version_id=str(journey.get("journey_version_id")),
        force=True,
    )
    return APIResponse(data={
        "journey_id": journey_id,
        "decision_id": decision.decision_id,
        "decision": decision.decision,
        "risk_score": decision.risk_score,
        "risk_tier": decision.risk_tier,
        "signal_types": decision.signal_types,
        "evaluated_at": decision.evaluated_at,
    }).to_dict()
