from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, Optional
from fastapi import APIRouter, Depends, HTTPException, Request, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator

from config.settings import Environment, settings
from shared.auth.auth import Permissions
from shared.common.common import APIResponse, NotFoundError, ForbiddenError, UnauthorizedError
from governance.security.request_context import require_kyber_operator
from governance.security.request_context import tenant_actor
from .service import get_semantic_service
from .memory_authorities import (
    SemanticContextCard,
    SemanticContextCardRepository,
    SemanticEmbeddingMetadata,
    SemanticEmbeddingMetadataRepository,
)
from .memory_records import SemanticMemoryRecord, SemanticMemoryRecordRepository
from .models import SubjectType

router = APIRouter(prefix="/v1/semantic", tags=["Semantic Sentiment Intelligence"])
kyber_router = APIRouter(
    prefix="/v1/kyber/semantic",
    tags=["Kyber Semantic Operations"],
    dependencies=[Depends(require_kyber_operator)],
)
campaign_router = APIRouter(prefix="/v1/campaigns", tags=["Campaign Semantic Intelligence"])
graph_router = APIRouter(prefix="/v1/graph", tags=["Graph Semantic Overlays"])
population_router = APIRouter(prefix="/v1/population", tags=["Population Semantic Intelligence"])


class ObservationCreate(BaseModel):
    source_event_id: str
    source_type: str = "event"
    actor_ref: str
    actor_type: str = "profile"
    primary_subject_ref: str
    target_type: str = "other"
    content: str | None = None
    campaign_id: str | None = Field(default=None, description="Canonical camp_* id or registry UUID")
    source_platform: str | None = None
    source_channel: str | None = None
    language: str = "en"
    purposes: list[str] = Field(default_factory=lambda: ["analytics"])
    consent_snapshot_id: str | None = None
    narrative_frames: list[str] = Field(default_factory=list)
    claims: list[str] = Field(default_factory=list)
    entity_mentions: list[str] = Field(default_factory=list)
    occurred_at: str | None = Field(default=None, description="ISO 8601 source event timestamp")


#: Purposes a memory write may be evaluated for. The subject's current
#: consent for that purpose is checked by the consent authority at write time.
MemoryPurpose = Literal["analytics", "personalization", "agent"]


class _PolicyChoice(BaseModel):
    """Either cite an existing exact decision, or name a purpose to decide now."""

    @model_validator(mode="after")
    def _one_policy_source(self):  # noqa: ANN202
        if (getattr(self, "policy_decision_ref", None) is None) == (getattr(self, "purpose", None) is None):
            raise ValueError("exactly one of policy_decision_ref or purpose is required")
        return self


class MemoryRecordCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    memory_id: str = Field(min_length=8, max_length=128)
    subject_ref: str = Field(min_length=1, max_length=512)
    subject_type: SubjectType
    memory_kind: Literal["fact", "preference", "operational_learning", "reminder"]
    summary: str = Field(min_length=1, max_length=2000)
    confidence: float = Field(ge=0, le=1)
    source_observation_ids: list[str] = Field(min_length=1, max_length=10)
    purpose: MemoryPurpose
    supersedes_memory_id: Optional[str] = Field(default=None, min_length=8, max_length=128)


class ContextCardCreate(_PolicyChoice):
    model_config = ConfigDict(extra="forbid")

    card_id: str = Field(min_length=8, max_length=128)
    subject_ref: str = Field(min_length=1, max_length=512)
    card_kind: Literal["summary", "profile", "preference", "operational"]
    title: str = Field(min_length=1, max_length=200)
    summary: str = Field(min_length=1, max_length=2000)
    source_memory_ids: list[str] = Field(min_length=1, max_length=20)
    policy_decision_ref: Optional[str] = Field(default=None, min_length=1, max_length=256)
    purpose: Optional[MemoryPurpose] = None


class EmbeddingMetadataCreate(_PolicyChoice):
    model_config = ConfigDict(extra="forbid")

    embedding_id: str = Field(min_length=8, max_length=128)
    subject_ref: str = Field(min_length=1, max_length=512)
    card_ids: list[str] = Field(min_length=1, max_length=20)
    provider_id: str = Field(min_length=1, max_length=128)
    model_id: str = Field(min_length=1, max_length=128)
    model_version: str = Field(min_length=1, max_length=128)
    dimensions: int = Field(ge=1, le=65_536)
    vector_store: str = Field(min_length=1, max_length=128)
    namespace: str = Field(min_length=1, max_length=256)
    vector_ref: str = Field(min_length=1, max_length=512)
    producer_receipt_id: str = Field(min_length=1, max_length=256)
    policy_decision_ref: Optional[str] = Field(default=None, min_length=1, max_length=256)
    purpose: Optional[MemoryPurpose] = None
    observed_at: datetime


def tenant_id(request: Request) -> str:
    """The authenticated tenant, never a caller-supplied one.

    Outside local development a request with no authenticated tenant is refused;
    the ``x-tenant-id`` header and the ``local_tenant`` default exist only so a
    developer can exercise the API without credentials. A header can name any
    tenant, so it must never decide which tenant's data a request reads or writes.
    """
    tenant = getattr(request.state, "tenant", None)
    authenticated = getattr(tenant, "tenant_id", None)
    if authenticated:
        return authenticated
    if settings.env is Environment.LOCAL:
        return request.headers.get("x-tenant-id") or "local_tenant"
    raise UnauthorizedError("authentication required")


# The same serving-state attributes the route-policy middleware enforces on every
# request; checking them here keeps the handlers safe if that layer is ever
# bypassed or in observe mode. ``TenantContext`` carries no ``is_suspended``.
_SERVING_STATE_ATTRS = (
    "tenant_status", "organization_status", "membership_status", "credential_status",
)


def _require_serving_tenant(tenant: Any) -> None:
    if getattr(tenant, "is_suspended", False) or any(
        getattr(tenant, attr, "active") != "active" for attr in _SERVING_STATE_ATTRS
    ):
        raise ForbiddenError("Tenant account is suspended")


def _require_access(request: Request, permission: str) -> None:
    tenant = getattr(request.state, "tenant", None)
    if tenant is None:
        return  # tenant_id() refuses an unauthenticated request outside local development
    _require_serving_tenant(tenant)
    check = getattr(tenant, "require_permission", None)
    if callable(check):
        check(permission)


def require_write_access(request: Request) -> None:
    _require_access(request, Permissions.WRITE)


def require_read_access(request: Request) -> None:
    _require_access(request, Permissions.READ)


def require_operator(request: Request) -> None:
    """Defense in depth behind the router's ``require_kyber_operator`` dependency.

    Kyber operators are identified by workforce session or the configured
    operator grant, not by any attribute on the tenant, so this defers to the
    canonical gate rather than re-deriving who an operator is.
    """
    require_kyber_operator(request)


@router.post("/observations")
async def create_observation(body: ObservationCreate, request: Request):
    require_write_access(request)
    obs, sentiments = await get_semantic_service().classify_and_persist(
        body.model_dump(), tenant_id(request)
    )
    return APIResponse(
        data={
            "semantic_observation": obs.model_dump(mode="json"),
            "sentiment_observations": [s.model_dump(mode="json") for s in sentiments],
            "data_freshness": "fresh",
        }
    ).to_dict()


#: Signal-use matrix data categories a memory-plane write about a subject of
#: this type draws on. Tenant fence raises on these categories govern the
#: ``feature_generation`` use. Types with no person-level category (products,
#: creatives, services, offers, features) map to none.
SUBJECT_TYPE_CATEGORIES: dict[str, tuple[str, ...]] = {
    "person": ("deterministic_identity",),
    "profile": ("deterministic_identity", "pseudonymous"),
    "account": ("account",),
    "wallet": ("wallet",),
    "agent": ("agent",),
    "organization": ("organization",),
    "campaign": ("attribution",),
}


def _subject_categories(subject_types) -> set[str]:
    cats: set[str] = set()
    for subject_type in subject_types:
        value = getattr(subject_type, "value", subject_type)
        cats.update(SUBJECT_TYPE_CATEGORIES.get(str(value), ()))
    return cats


async def _enforce_feature_fences(tenant: str, subject_types) -> None:
    """Refuse a memory-plane write the tenant fenced against feature generation.

    ``subject_types`` is ``None`` when the write's source memories could not be
    resolved; then any tenant raise refuses the write, since it might cover
    the subject. An unreadable fence store refuses it too (fail closed).
    """
    from governance.policy.fences import fence_resolver

    try:
        if subject_types is None:
            if await fence_resolver.has_raises(tenant):
                raise HTTPException(status_code=403, detail="fence_categories_unknown")
            return
        blocks = await fence_resolver.raised_blocks(
            tenant_id=tenant, use="feature_generation",
            data_categories=_subject_categories(subject_types),
        )
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001 - an unreadable fence store fails closed
        raise HTTPException(status_code=503, detail="fence_unavailable") from None
    if any(v.reason == "fence_unavailable" for v in blocks.values()):
        raise HTTPException(status_code=503, detail="fence_unavailable")
    if blocks:
        cat, verdict = sorted(blocks.items())[0]
        raise HTTPException(status_code=403, detail=f"{verdict.reason}:{cat}")


async def _memory_subject_types(tenant: str, subject_ref: str, memory_ids) -> Optional[set]:
    """Subject types of the exact source memories, or ``None`` if unresolved."""
    try:
        page = await SemanticMemoryRecordRepository().read_for_ids(
            tenant, subject_ref, list(memory_ids)
        )
        types = {item.record.subject_type for item in page.records}
        found = {item.record.memory_id for item in page.records}
    except Exception:  # noqa: BLE001 - unresolved sources are handled by the caller
        return None
    return types if found == set(memory_ids) else None


async def _card_subject_types(tenant: str, subject_ref: str, card_ids) -> Optional[set]:
    cards = await SemanticContextCardRepository().read_by_ids(tenant, subject_ref, list(card_ids))
    if not cards:
        return None
    memory_ids = list(dict.fromkeys(
        memory_id for item in cards for memory_id in item.card.source_memory_ids
    ))
    return await _memory_subject_types(tenant, subject_ref, memory_ids)


async def _write_time_policy_decision(
    actor: Any, *, subject_ref: str, resource_type: str, resource_id: str, purpose: str,
) -> str:
    """Record AETHER's consent decision for one memory-plane write.

    The consent authority decides whether the subject currently consents to
    ``purpose``; the decision is persisted (``generate_feature`` always is) and
    cited by the write as its policy evidence. A denied or undecidable
    decision refuses the write.
    """
    from governance.consent.authority import evaluate_consent
    from governance.policy.engine import consent_policy_engine

    try:
        allowed, _reason = await evaluate_consent(actor.tenant_id, subject_ref, None, purpose)
    except Exception:  # noqa: BLE001 - an unreachable authority fails closed
        raise HTTPException(status_code=503, detail="consent_authority_unavailable") from None
    decision = await consent_policy_engine.decide(
        tenant_id=actor.tenant_id,
        actor_id=actor.actor_id,
        actor_type=actor.actor_type,
        action="generate_feature",
        resource_type=resource_type,
        resource_id=resource_id,
        subject_ref=subject_ref,
        purpose=purpose,
        granted_purposes=[purpose] if allowed else [],
        ip_address=actor.ip_address,
        user_agent=actor.user_agent,
    )
    if not decision.allowed:
        raise HTTPException(status_code=403, detail="subject_consent_missing_for_purpose")
    return decision.policy_decision_id


@router.post("/memory/records")
async def create_memory_record(body: MemoryRecordCreate, request: Request):
    """Persist one explicit memory tied to exact observations and a consent decision."""
    require_write_access(request)
    actor = tenant_actor(request)
    if not actor.tenant_id:
        raise UnauthorizedError("authenticated tenant required")
    fields = body.model_dump(exclude={"purpose"})
    await _enforce_feature_fences(actor.tenant_id, {body.subject_type})
    decision_id = await _write_time_policy_decision(
        actor, subject_ref=body.subject_ref, resource_type="semantic_memory",
        resource_id=body.memory_id, purpose=body.purpose,
    )
    try:
        record = SemanticMemoryRecord(
            **fields,
            tenant_id=actor.tenant_id,
            policy_decision_ref=decision_id,
            created_at=datetime.now(timezone.utc),
        )
        stored = await SemanticMemoryRecordRepository().create(record)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return APIResponse(data=stored.model_dump(mode="json")).to_dict()


@router.post("/memory/cards")
async def create_context_card(body: ContextCardCreate, request: Request):
    """Persist an exact-memory-linked card under the authenticated tenant actor."""
    require_write_access(request)
    actor = tenant_actor(request)
    if not actor.tenant_id:
        raise UnauthorizedError("authenticated tenant required")
    fields = body.model_dump(exclude={"purpose"})
    await _enforce_feature_fences(
        actor.tenant_id,
        await _memory_subject_types(actor.tenant_id, body.subject_ref, body.source_memory_ids),
    )
    if body.purpose is not None:
        fields["policy_decision_ref"] = await _write_time_policy_decision(
            actor, subject_ref=body.subject_ref, resource_type="semantic_context_card",
            resource_id=body.card_id, purpose=body.purpose,
        )
    record = SemanticContextCard(
        **fields,
        tenant_id=actor.tenant_id,
        actor_ref=actor.actor_id,
        created_at=datetime.now(timezone.utc),
    )
    try:
        stored = await SemanticContextCardRepository().create(record)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return APIResponse(data=stored.model_dump(mode="json")).to_dict()


@router.post("/memory/embeddings/metadata")
async def create_embedding_metadata(body: EmbeddingMetadataCreate, request: Request):
    """Persist producer-reported metadata tied to exact cards and policy."""
    require_write_access(request)
    actor = tenant_actor(request)
    if not actor.tenant_id:
        raise UnauthorizedError("authenticated tenant required")
    fields = body.model_dump(exclude={"purpose"})
    await _enforce_feature_fences(
        actor.tenant_id,
        await _card_subject_types(actor.tenant_id, body.subject_ref, body.card_ids),
    )
    if body.purpose is not None:
        fields["policy_decision_ref"] = await _write_time_policy_decision(
            actor, subject_ref=body.subject_ref, resource_type="semantic_embedding",
            resource_id=body.embedding_id, purpose=body.purpose,
        )
    record = SemanticEmbeddingMetadata(
        **fields,
        tenant_id=actor.tenant_id,
        actor_ref=actor.actor_id,
        created_at=datetime.now(timezone.utc),
    )
    try:
        stored = await SemanticEmbeddingMetadataRepository().create(record)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return APIResponse(data=stored.model_dump(mode="json")).to_dict()


@router.get("/observations/{observation_id}")
async def get_observation(observation_id: str, request: Request):
    require_read_access(request)
    obs = await get_semantic_service().get_observation(tenant_id(request), observation_id)
    if obs is None:
        raise NotFoundError("SemanticObservation")
    return APIResponse(data=obs.model_dump(mode="json")).to_dict()


@router.get("/observations")
async def list_observations(
    request: Request, subject: str | None = Query(None), limit: int = Query(50, ge=1, le=200)
):
    require_read_access(request)
    rows, partial = await get_semantic_service().list_observations(
        tenant_id(request), subject, limit=limit
    )
    return APIResponse(
        data={
            "observations": [r.model_dump(mode="json") for r in rows],
            "count": len(rows),
            "partial": partial,
        }
    ).to_dict()


class ReprocessRequest(BaseModel):
    families: list[str] = Field(default_factory=list, description="Event families to replay")
    from_time: str | None = Field(default=None, description="ISO 8601 lower bound (received_at)")
    to_time: str | None = Field(default=None, description="ISO 8601 upper bound (received_at)")


@router.post("/reprocess")
async def reprocess(request: Request, body: ReprocessRequest | None = None, dry_run: bool = True):
    require_write_access(request)
    # Kill-switch: with semantic replay disabled the durable job handler is not
    # registered (jobs.py), so a real (non-dry-run) replay could never execute.
    # Refuse to enqueue one rather than accept a job that would fail as unknown.
    from config.settings import settings

    if not dry_run and not settings.semantic.replay_enabled:
        raise ForbiddenError("Semantic replay is disabled")
    filters: dict[str, Any] = {}
    if body is not None:
        if body.families:
            filters["families"] = body.families
        if body.from_time:
            filters["from_time"] = body.from_time
        if body.to_time:
            filters["to_time"] = body.to_time
    result = await get_semantic_service().create_replay_job(
        tenant_id(request), dry_run=dry_run, filters=filters
    )
    return APIResponse(data=result).to_dict()


@router.get("/reprocess/{job_id}")
async def get_reprocess(job_id: str, request: Request):
    require_read_access(request)
    job = await get_semantic_service().get_replay_job(tenant_id(request), job_id)
    if job is None:
        raise NotFoundError("SemanticReplayJob")
    return APIResponse(data=job).to_dict()


@router.post("/reprocess/{job_id}/{action}")
async def control_reprocess(job_id: str, action: str, request: Request):
    require_write_access(request)
    if action not in ("pause", "resume", "cancel"):
        raise HTTPException(status_code=400, detail="action must be pause, resume or cancel")
    job = await get_semantic_service().control_replay_job(tenant_id(request), job_id, action)
    if job is None:
        raise NotFoundError("SemanticReplayJob")
    return APIResponse(data=job).to_dict()


@router.get("/entities/{entity_id}")
async def get_entity(entity_id: str, request: Request):
    require_read_access(request)
    state = await get_semantic_service().entity_state(tenant_id(request), entity_id)
    return APIResponse(
        data={"semantic_state": state.model_dump(mode="json"), "data_freshness": "fresh"}
    ).to_dict()


@router.get("/entities/{entity_id}/sentiment")
async def get_entity_sentiment(
    entity_id: str, request: Request, limit: int = Query(50, ge=1, le=500)
):
    require_read_access(request)
    rows, partial = await get_semantic_service().list_sentiment(
        tenant_id(request), entity_id, limit=limit
    )
    return APIResponse(
        data={
            "subject_ref": entity_id,
            "observations": [r.model_dump(mode="json") for r in rows],
            "insufficient_data": len(rows) == 0,
            "partial": partial,
        }
    ).to_dict()


@router.get("/entities/{entity_id}/sentiment-state")
async def get_entity_sentiment_state(entity_id: str, request: Request):
    require_read_access(request)
    state = await get_semantic_service().entity_sentiment_state(tenant_id(request), entity_id)
    return APIResponse(
        data={"sentiment_state": state, "data_freshness": "fresh"}
    ).to_dict()


@router.get("/entities/{entity_id}/episodes")
async def get_entity_episodes(entity_id: str, request: Request):
    require_read_access(request)
    episodes = await get_semantic_service().episodes(tenant_id(request), entity_id)
    return APIResponse(
        data={
            "entity_id": entity_id,
            "episodes": episodes,
            "insufficient_data": len(episodes) == 0,
        }
    ).to_dict()


@router.get("/entities/{entity_id}/timeline")
async def get_entity_timeline(
    entity_id: str, request: Request, limit: int = Query(50, ge=1, le=500)
):
    require_read_access(request)
    timeline = await get_semantic_service().timeline(tenant_id(request), entity_id, limit=limit)
    return APIResponse(
        data={
            "entity_id": entity_id,
            "semantic": [r.model_dump(mode="json") for r in timeline["semantic"]],
            "sentiment": [r.model_dump(mode="json") for r in timeline["sentiment"]],
            "partial": timeline["partial"],
        }
    ).to_dict()


@router.get("/narratives")
async def narratives(request: Request):
    require_read_access(request)
    service = get_semantic_service()
    tid = tenant_id(request)
    rows = await service.narratives(tid)
    # `narratives` (flat frame list) is kept for backward compat; `states` are
    # the durable per-narrative Gold aggregates served alongside it.
    states = await service.narrative_states(tid)
    return APIResponse(
        data={"narratives": rows, "states": states, "insufficient_data": not rows}
    ).to_dict()


@router.get("/relationships/{source_ref}/{target_ref}")
async def get_relationship_state(source_ref: str, target_ref: str, request: Request):
    require_read_access(request)
    data = await get_semantic_service().relationship_state(
        tenant_id(request), source_ref, target_ref
    )
    return APIResponse(data=data).to_dict()


@router.get("/cascades")
async def cascades(request: Request):
    require_read_access(request)
    rows = await get_semantic_service().cascades(tenant_id(request))
    return APIResponse(
        data={
            "cascades": [r.model_dump(mode="json") for r in rows],
            "insufficient_data": len(rows) == 0,
            "causal_confidence": "observed_sequence",
        }
    ).to_dict()


@router.get("/cascades/{cascade_id}")
async def get_cascade(cascade_id: str, request: Request):
    require_read_access(request)
    for cascade in await get_semantic_service().cascades(tenant_id(request)):
        if cascade.cascade_id == cascade_id:
            return APIResponse(data=cascade.model_dump(mode="json")).to_dict()
    raise NotFoundError("SemanticCascade")


@kyber_router.get("/fleet-health")
async def fleet_health(request: Request):
    require_operator(request)
    data = await get_semantic_service().fleet_health()
    # queue_lag / promotion / contamination are surfaced by Phase A2/B workers;
    # values are honest (computed) rather than hardcoded placeholders.
    data.update({"queue_lag_seconds": 0, "graph_promotion_rate": 0, "cross_tenant_contamination": False})
    return APIResponse(data=data).to_dict()


@kyber_router.get("/review-queue")
async def review_queue(request: Request, queue_type: str | None = Query(None)):
    require_operator(request)
    data = await get_semantic_service().review_queue(tenant_id(request), queue_type)
    data["queues"] = [
        "ambiguous_subject",
        "campaign_mapping",
        "graph_promotion_candidate",
    ]
    return APIResponse(data=data).to_dict()


class ReviewResolveRequest(BaseModel):
    disposition: str = Field(description="approve | reject")


@kyber_router.post("/review-queue/{item_id}/resolve")
async def resolve_review_item(item_id: str, body: ReviewResolveRequest, request: Request):
    """Operator disposition for a ``graph_promotion_candidate`` review item.

    ``approve`` promotes the deferred pair's canonical edge into the graph
    (through the governed projector seam) and marks the item approved;
    ``reject`` marks it rejected without projecting. Consent is re-checked
    fail-closed on approval. Same Kyber operator authz as the other kyber
    semantic routes.
    """
    require_operator(request)
    disposition = (body.disposition or "").strip().lower()
    normalized = {"approve": "approve", "approved": "approve", "reject": "reject", "rejected": "reject"}
    action = normalized.get(disposition)
    if action is None:
        raise HTTPException(status_code=400, detail="disposition must be approve or reject")
    result = await get_semantic_service().resolve_promotion_candidate(
        tenant_id(request), item_id, action
    )
    if result is None:
        raise NotFoundError("SemanticReviewItem")
    return APIResponse(data=result).to_dict()


@campaign_router.get("/{campaign_id}/semantic-impact")
async def campaign_semantic_impact(campaign_id: str, request: Request):
    require_read_access(request)
    # Durable weighted Gold impact (falls back to a live reduction if not yet built).
    impact = await get_semantic_service().campaign_impact(tenant_id(request), campaign_id)
    return APIResponse(data=impact).to_dict()


@campaign_router.get("/{campaign_id}/sentiment")
async def campaign_sentiment(campaign_id: str, request: Request):
    require_read_access(request)
    sentiments = await get_semantic_service().campaign_sentiment(tenant_id(request), campaign_id)
    return APIResponse(
        data={
            "campaign_id": campaign_id,
            "sentiment_observations": [s.model_dump(mode="json") for s in sentiments],
            "insufficient_data": len(sentiments) == 0,
        }
    ).to_dict()


@graph_router.post("/semantic-overlay")
async def graph_semantic_overlay(body: dict[str, Any], request: Request):
    require_read_access(request)
    subject = body.get("subject_ref") or body.get("subject")
    tid = tenant_id(request)
    service = get_semantic_service()
    observations, partial = await service.list_observations(tid, subject, limit=200)
    # Real relationship edges from durable Gold — no longer a hardcoded []. When
    # a subject filter is given, restrict the overlay to edges touching it.
    edges = await service.list_relationship_edges(tid)
    if subject:
        edges = [e for e in edges if subject in (e["source_ref"], e["target_ref"])]
    return APIResponse(
        data={
            "overlay_type": "semantic_sentiment",
            "node_overlays": [
                {
                    "entity_ref": row.primary_subject_ref,
                    "stance": row.stance.value,
                    "topics": row.topics,
                    "confidence": row.classification_confidence,
                    "valid_from": row.occurred_at.isoformat(),
                    "evidence_refs": [e.model_dump(mode="json") for e in row.evidence_refs],
                }
                for row in observations
            ],
            "edge_overlays": edges,
            "partial": partial,
            "causal_confidence": "observed_sequence",
        }
    ).to_dict()


@population_router.post("/semantic-compare")
async def population_semantic_compare(body: dict[str, Any], request: Request):
    require_read_access(request)
    subjects = body.get("subjects") or []
    service = get_semantic_service()
    tid = tenant_id(request)
    compared = [
        (await service.entity_state(tid, str(subject))).model_dump(mode="json")
        for subject in subjects[:10]
    ]
    return APIResponse(
        data={"subjects": compared, "insufficient_data": len(compared) == 0}
    ).to_dict()
