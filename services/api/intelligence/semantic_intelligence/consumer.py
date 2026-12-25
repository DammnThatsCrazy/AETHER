"""Semantic projection worker.

Subscribes to ``SDK_EVENTS_VALIDATED`` and runs semantic classification IN-PROCESS
(never over HTTP) via :class:`SemanticIntelligenceService`. Eligibility routes
each event: skip (telemetry), structured, text, quarantine or abstain. This is
the wiring that makes semantics flow automatically from validated ingestion
instead of only on a manual API call.
"""

from __future__ import annotations

import re
from typing import Any

from governance.consent.erasure_fence import holds_back_erased
from graph.operational_intelligence.models import EntityRef
from shared.events.events import Event, Topic
from shared.logger.logger import get_logger
from ingestion.ingestion.spine import normalization_spine_enabled, to_observation_view

from .eligibility import Eligibility, classify_eligibility
from .resolution import SemanticActorResolver, SemanticSubjectResolver
from .service import get_semantic_service

logger = get_logger("aether.semantic.consumer")

_CANONICAL_CAMPAIGN_RE = re.compile(
    r"^(camp_|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$)", re.I
)
_NAMESPACE_STAMPED_SOURCES = frozenset(
    {"ingestion.batch", "ingestion.outbox_relay", "ingestion.replay", "semantic.replay"}
)
_EPISODE_SUBJECT_KINDS = frozenset(
    {"agent", "wallet", "service", "campaign", "user", "org", "token", "contract", "protocol"}
)

# SDK event properties that commonly carry the semantic subject, in precedence
# order. A full SemanticSubjectResolver (cross-tenant validation, review queue)
# is a follow-up; this is deterministic best-effort extraction.
_SUBJECT_PROPERTY_KEYS = (
    "subject_ref",
    "product_id",
    "cart_id",
    "content_id",
    "offer_id",
    "agent_id",
    "wallet_id",
    "campaign_id",
)


def _first(payload: dict, props: dict, *keys: str) -> Any:
    for key in keys:
        if payload.get(key) is not None:
            return payload[key]
        if props.get(key) is not None:
            return props[key]
    return None


def _trusted_source_namespace(event: Event, payload: dict[str, Any]) -> str | None:
    """Carry only a namespace stamped by the authenticated SDK ingestion path."""
    if (
        event.source_service not in _NAMESPACE_STAMPED_SOURCES
        or not event.tenant_id
        or payload.get("tenant_id") not in (None, "", event.tenant_id)
    ):
        return None
    context = payload.get("context")
    if not isinstance(context, dict):
        return None
    namespace = context.get("identity_namespace")
    if not isinstance(namespace, str) or not namespace.strip():
        return None
    namespace = namespace.strip()
    if namespace == f"tenant:{event.tenant_id}":
        return namespace
    if namespace.startswith("site:") and namespace[5:].strip():
        return namespace
    return None


def _to_semantic_payload(event: Event) -> dict[str, Any]:
    payload = event.payload or {}
    props = payload.get("properties") or {}
    subject = _first(payload, props, *_SUBJECT_PROPERTY_KEYS)
    campaign_id = payload.get("campaign_id") or props.get("campaign_id")
    if campaign_id is not None and not _CANONICAL_CAMPAIGN_RE.match(str(campaign_id)):
        campaign_id = None  # non-canonical → drop (avoids invalid linkage)

    # WS-B5: identity / occurrence reads fall back to the spine view when the
    # normalization-spine flag is ON, so an additive envelope user subject or an
    # AetherEvent subject_id becomes reachable. Flag OFF = the legacy flat reads.
    user_id = payload.get("user_id")
    anonymous_id = payload.get("anonymous_id")
    occurred_at = payload.get("timestamp")
    session_id = payload.get("session_id")
    view = to_observation_view(payload) if normalization_spine_enabled() else None
    if view is not None:
        if view.user_id is not None:
            user_id = view.user_id
        if view.anonymous_id is not None:
            anonymous_id = view.anonymous_id
        if view.occurred_at is not None:
            occurred_at = view.occurred_at
        if view.session_id is not None:
            session_id = view.session_id
    actor = user_id or anonymous_id or "anonymous"

    return {
        "source_event_id": payload.get("event_id") or event.event_id,
        "source_namespace": _trusted_source_namespace(event, payload),
        "source_type": payload.get("event_type", "event"),
        "source_platform": (payload.get("context") or {}).get("platform"),
        "actor_ref": actor,
        "actor_type": "profile",
        "user_id": user_id,
        "anonymous_id": anonymous_id,
        "primary_subject_ref": str(subject) if subject is not None else "unknown_subject",
        "content": props.get("content") or props.get("text") or payload.get("content"),
        "language": props.get("language", "en"),
        "campaign_id": campaign_id,
        "purposes": payload.get("purposes") or ["analytics"],
        "consent_snapshot_id": (payload.get("context") or {}).get("consent_snapshot_id"),
        "occurred_at": occurred_at,
        "session_id": session_id,
        "narrative_frames": props.get("narrative_frames", []),
    }


class SemanticEventConsumer:
    """Consumes validated SDK events and persists semantic observations."""

    def __init__(self, producer: Any = None) -> None:
        self._producer = producer
        self._subject_resolver = SemanticSubjectResolver()
        self._actor_resolver = SemanticActorResolver()

    async def _emit(
        self,
        topic: Topic,
        tenant_id: str,
        payload: dict[str, Any],
        *,
        correlation_id: str = "",
    ) -> None:
        """Best-effort outbound domain-event emission.

        A missing producer (e.g. the replay path constructs the consumer without
        one) is a no-op, and a producer failure is caught + logged — an emission
        must NEVER break the classification pipeline or trigger a DLQ. Payloads
        carry only identifiers and model/reducer versions, never raw content.
        """
        if self._producer is None:
            return
        try:
            await self._producer.publish(
                Event(
                    topic=topic,
                    tenant_id=tenant_id,
                    source_service="semantic_intelligence",
                    correlation_id=correlation_id,
                    payload=payload,
                )
            )
        except Exception:
            logger.exception("semantic event emit failed topic=%s", topic.value)

    async def _produce_episode_observation(self, tenant_id: str, observation: Any) -> None:
        from shared.backend_interpretation.flags import episode_engine_enabled

        if (
            not episode_engine_enabled()
            or observation.tenant_id != tenant_id
            or observation.status.value != "classified"
            or observation.primary_subject_ref in {"", "unknown_subject"}
            or observation.target_type is None
            or observation.target_type.value not in _EPISODE_SUBJECT_KINDS
            or not observation.source_namespace
            or not observation.source_type
            or not observation.source_event_id
            or observation.occurred_at.tzinfo is None
            or not observation.evidence_refs
        ):
            return
        from journeys.measurement.episodes.engine import EpisodeEngine

        record = await EpisodeEngine().ingest_observation(
            tenant_id=tenant_id,
            subject=EntityRef(
                kind=observation.target_type.value,
                id=observation.primary_subject_ref,
            ),
            kind="semantic_observation_stream",
            observation_id=observation.observation_id,
            observation_authority="semantic_intelligence.silver_semantic_observations",
            event_time=observation.occurred_at.isoformat(),
            source_event_id=observation.source_event_id,
            # Opened with an explicit empty inventory (None would read as a
            # legacy record whose reference list is unavailable); the exact
            # touchpoint and journey links are added by the linker below.
            journey_touchpoint_ids=[],
        )
        # Exact cross-domain links: the touchpoint and current journey that the
        # same source event produced (never a subject or time join).
        from journeys.measurement.episodes.reference_linker import link_episode_source_event

        await link_episode_source_event(tenant_id, record.episode_id, observation.source_event_id)
        if record.subject.kind == "agent":
            # Executions this agent's event triggered (exact trigger event id).
            from journeys.measurement.episodes.handoff_linker import link_episode_executions

            await link_episode_executions(tenant_id, record.episode_id, observation.source_event_id)

    @holds_back_erased
    async def on_validated_event(self, event: Event) -> None:
        payload = event.payload or {}
        tenant_id = event.tenant_id or payload.get("tenant_id", "")
        if not tenant_id:
            return
        event_type = payload.get("event_type", "")
        eligibility, _reason = classify_eligibility(
            event_type, {**payload, **(payload.get("properties") or {})}
        )
        if eligibility is Eligibility.SKIP:
            return
        try:
            sem_payload = _to_semantic_payload(event)
            service = get_semantic_service()

            # Backend-owned subject/actor resolution over the RAW event payload
            # (SDKs never assign identity; the resolver, not the mapper, owns it).
            subject = await self._subject_resolver.resolve(payload, tenant_id)
            actor = await self._actor_resolver.resolve(payload, tenant_id)
            sem_payload["primary_subject_ref"] = subject.ref
            sem_payload["target_type"] = subject.type.value
            sem_payload["actor_ref"] = actor.ref
            sem_payload["subject_resolution_confidence"] = subject.confidence

            if subject.needs_review and subject.review_queue:
                review_item = await service.enqueue_review(
                    tenant_id,
                    subject.review_queue,
                    subject_ref=subject.ref,
                    source_event_id=sem_payload.get("source_event_id"),
                    payload={"method": subject.method, "event_type": event_type},
                )
                await self._emit(
                    Topic.SEMANTIC_REVIEW_ENQUEUED,
                    tenant_id,
                    {
                        "tenant_id": tenant_id,
                        "review_item_id": review_item.get("id"),
                        "queue_type": subject.review_queue,
                        "subject_ref": subject.ref,
                        "source_event_id": sem_payload.get("source_event_id"),
                        "resolution_method": subject.method,
                        "event_type": event_type,
                    },
                    correlation_id=event.correlation_id,
                )
            # A cross-tenant reference is quarantined, never classified against.
            if subject.review_queue == "cross_tenant_reference":
                eligibility = Eligibility.QUARANTINE

            obs, sentiments = await service.classify_and_persist(
                sem_payload, tenant_id, eligibility=eligibility
            )
            await self._produce_episode_observation(tenant_id, obs)

            # An observation was persisted (classified / abstained / quarantined /
            # consent-restricted — all terminal states carry a status, never raw
            # content).
            await self._emit(
                Topic.SEMANTIC_OBSERVED,
                tenant_id,
                {
                    "tenant_id": tenant_id,
                    "observation_id": obs.observation_id,
                    "source_event_id": obs.source_event_id,
                    "subject_ref": obs.primary_subject_ref,
                    "actor_ref": obs.actor_ref,
                    "status": obs.status.value,
                    "stance": obs.stance.value,
                    "confidence": obs.classification_confidence,
                    "model_id": obs.model_id,
                    "model_version": obs.model_version,
                    "sentiment_count": len(sentiments),
                },
                correlation_id=event.correlation_id,
            )

            # Refresh durable Gold state (weighted reducer).
            if subject.ref != "unknown_subject" and eligibility is not Eligibility.QUARANTINE:
                from .reducers import (
                    REDUCER_VERSION,
                    recompute_campaign_impact,
                    recompute_entity_sentiment,
                    recompute_entity_state,
                )

                await recompute_entity_state(tenant_id, subject.ref)
                await recompute_entity_sentiment(tenant_id, subject.ref)
                campaign_id = sem_payload.get("campaign_id")
                if campaign_id:
                    await recompute_campaign_impact(tenant_id, campaign_id)

                # Gold semantic + sentiment state was recomputed for the subject.
                await self._emit(
                    Topic.SEMANTIC_STATE_RECOMPUTED,
                    tenant_id,
                    {
                        "tenant_id": tenant_id,
                        "subject_ref": subject.ref,
                        "source_event_id": obs.source_event_id,
                        "campaign_id": campaign_id,
                        "reducer_version": REDUCER_VERSION,
                        "model_id": obs.model_id,
                        "model_version": obs.model_version,
                    },
                    correlation_id=event.correlation_id,
                )
        except Exception:
            logger.exception("semantic classification failed for event %s", payload.get("event_id"))
            raise  # triggers DLQ in EventConsumer; persistence is idempotent on retry

    async def on_consent_updated(self, event: Event) -> None:
        """Consent revocation → restrict the subject's semantic data (fail-safe)."""
        payload = event.payload or {}
        tenant_id = event.tenant_id or payload.get("tenant_id", "")
        user_id = payload.get("user_id")
        if not tenant_id or not user_id:
            return
        # `granted` falsy (False / empty) is a revocation.
        if payload.get("granted"):
            return
        try:
            from .privacy import SemanticPrivacyHandler

            await SemanticPrivacyHandler().handle_restriction(tenant_id, str(user_id))
        except Exception:
            logger.exception("semantic consent restriction failed for %s", user_id)
            raise

    def register(self, consumer: Any) -> None:
        consumer.subscribe(Topic.SDK_EVENTS_VALIDATED, self.on_validated_event)
        consumer.subscribe(Topic.CONSENT_UPDATED, self.on_consent_updated)
