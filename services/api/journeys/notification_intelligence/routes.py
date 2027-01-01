"""Aether Service — Notification Intelligence

FastAPI router providing:
  - Intelligence notification CRUD + operator actions
  - Tenant notification config management
  - End-user multi-channel management (Slack OAuth, Discord, Telegram, Webhook)
  - Slack interactive callback handler
  - Telegram callback handler

Prefix: /v1/notifications
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import uuid
from datetime import datetime, timezone, timedelta
from typing import Any, Optional

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from shared.common.all_rows import ALL_ROWS
from shared.common.common import APIResponse, BadRequestError, ForbiddenError, NotFoundError
from shared.logger.logger import get_logger, metrics
from repositories.repos import (
    NotificationIntelligenceRepository,
    OperatorActionRepository,
    TenantNotificationConfigRepository,
    UserNotificationChannelRepository,
    SlackOAuthStateRepository,
)
from repositories.delivery_repos import WebhookInboxRepository as _WebhookInboxRepository
from actions.delivery.security import sanitize_headers as _sanitize_headers
from journeys.notification_intelligence.models import (
    AnnotateRequest,
    EmitNotificationRequest,
    IntelligenceNotificationEvent,
    NotificationLifecycleState,
    NotificationSeverity,
    NotificationClass,
    OperatorAction,
    OperatorActionType,
    RegisterChannelRequest,
    TenantNotificationConfig,
    UpdateChannelRequest,
    UpdateConfigRequest,
    UserNotificationChannel,
    make_dedup_key,
)
from journeys.notification_intelligence.lifecycle import LifecycleEngine
from journeys.notification_intelligence.audit import build_audit_entry
from journeys.notification_intelligence.channel_gateway import (
    get_gateway,
    SlackChannelGateway,
)
from journeys.notification_intelligence.inbox import (
    archive_notification as _inbox_archive,
    list_inbox_notifications as _inbox_list,
    mark_all_notifications_read as _inbox_mark_all_read,
    mark_notification_read as _inbox_mark_read,
    unread_notification_count as _inbox_unread_count,
)
from ingestion.client_sync.emitter import enqueue_sync_change
from shared.auth.auth import signed_in_person

logger = get_logger("aether.service.notification_intelligence")

router = APIRouter(prefix="/v1/notifications", tags=["Notification Intelligence"])

# ── Repositories (module-level, lazy-init pattern) ────────────────────────────
_notif_repo = NotificationIntelligenceRepository()
_action_repo = OperatorActionRepository()
_config_repo = TenantNotificationConfigRepository()
_channel_repo = UserNotificationChannelRepository()
_oauth_state_repo = SlackOAuthStateRepository()
_webhook_inbox_repo = _WebhookInboxRepository()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _require(request: Request, tenant_id: str, permission: str = "read") -> None:
    tenant = request.state.tenant
    tenant.require_permission(permission)
    if tenant_id != tenant.tenant_id:
        raise ForbiddenError("tenantId does not match authenticated tenant")


def _get_lifecycle_engine() -> LifecycleEngine:
    from dependencies.providers import get_producer, get_graph
    try:
        producer = get_producer()
        graph = get_graph()
    except Exception:
        producer, graph = None, None
    return LifecycleEngine(repo=_notif_repo, producer=producer, graph=graph)


async def _enqueue_notification_delivery(notif: Any) -> None:
    """D7: After persisting a notification, create durable DeliveryIntent + DeliveryJobs.

    Awaited by emit_notification() so the jobs are queued before the API
    response is returned. Errors are logged but never raised
    so the API response is always returned to the caller.
    """
    from journeys.notification_intelligence.consumer import _create_notification_delivery_jobs
    try:
        await _create_notification_delivery_jobs(notif)
    except Exception as exc:
        logger.warning(f"_enqueue_notification_delivery failed notif={getattr(notif, 'notification_id', '?')!r}: {exc}")


async def _create_delivery_jobs_for_replay(notif: Any) -> int:
    """D5: Create DeliveryIntent + DeliveryJobs for replay. Returns jobs_queued count."""
    try:
        from repositories.repos import UserNotificationChannelRepository
        from repositories.delivery_repos import DeliveryIntentRepository, DeliveryJobRepository
        from actions.delivery.models import (
            DeliveryChannel, DeliveryIntent, DeliveryJob, DeliveryJobPriority,
            generate_idempotency_key,
        )
        import uuid as _uuid

        tenant_id = notif.tenant_id
        notif_id = notif.notification_id

        ch_repo = UserNotificationChannelRepository()
        channels = await ch_repo.list_for_tenant(tenant_id, active_only=True)
        if not channels:
            return 0

        intent_repo = DeliveryIntentRepository()
        job_repo = DeliveryJobRepository()

        severity = notif.severity.value if hasattr(notif.severity, "value") else str(notif.severity)
        # Replay always gets a fresh intent key so it can re-queue even if one already exists
        intent_key = generate_idempotency_key("notification-replay", notif_id, str(_uuid.uuid4()))

        intent = DeliveryIntent(
            tenant_id=tenant_id,
            source_type="notification",
            source_id=notif_id,
            channels=[ch.get("channel_type", "notification") for ch in channels],
            idempotency_key=intent_key,
            metadata={"severity": severity, "title": notif.title, "replay": True},
        )
        await intent_repo.insert(intent.id, intent.model_dump())

        prio_map = {"P0": DeliveryJobPriority.P0, "P1": DeliveryJobPriority.P1,
                    "P2": DeliveryJobPriority.P2, "P3": DeliveryJobPriority.P3,
                    "INFO": DeliveryJobPriority.INFO}
        job_priority = prio_map.get(severity, DeliveryJobPriority.P3)

        payload = {
            "title": notif.title,
            "body": notif.body or "",
            "summary": notif.body or "",
            "priority": severity,
            "notification_id": notif_id,
            "tenant_id": tenant_id,
            "source": "notification-replay",
        }
        # M1a (decision-log D11): attach the redacted projection so replay dispatch
        # uses the explicit-projection path — a push carries ONLY these derived
        # fields, never raw payload / PII.
        projection_fields = notif.attach_projection().as_payload()
        payload.update(projection_fields)

        count = 0
        for ch in channels:
            channel_type = ch.get("channel_type", "notification")
            try:
                ch_enum = DeliveryChannel(channel_type)
            except ValueError:
                ch_enum = DeliveryChannel.NOTIFICATION

            provider_config = {
                **(ch.get("config") or {}),
                "secret_ref": ch.get("credentials_ref"),
                "channel_id": ch.get("destination") or ch.get("channel_id"),
                "tenant_id": tenant_id,
            }
            job = DeliveryJob(
                intent_id=intent.id,
                tenant_id=tenant_id,
                channel=ch_enum,
                provider_adapter=channel_type,
                priority=job_priority,
                payload=payload,
                provider_config=provider_config,
            )
            await job_repo.insert(job.id, job.model_dump())
            count += 1

        logger.info(f"Replay jobs queued: notification={notif_id!r} count={count}")
        return count
    except Exception as exc:
        logger.error(f"_create_delivery_jobs_for_replay failed: {exc}")
        return 0


# ═══════════════════════════════════════════════════════════════════════════
# INTELLIGENCE NOTIFICATIONS
# ═══════════════════════════════════════════════════════════════════════════

@router.post("/intelligence")
async def emit_notification(body: EmitNotificationRequest, request: Request):
    """Emit a new intelligence notification (usually called by internal services)."""
    _require(request, body.tenant_id, "write")

    dedup_key = make_dedup_key(body.source_topic, body.source_event_id, body.tenant_id)
    notif = IntelligenceNotificationEvent(
        tenant_id=body.tenant_id,
        deduplication_key=dedup_key,
        idempotency_key=dedup_key,
        source_topic=body.source_topic,
        source_event_id=body.source_event_id,
        source_service=body.source_service,
        correlation_id=body.correlation_id,
        severity=body.severity,
        notification_class=body.notification_class,
        title=body.title,
        body=body.body,
        what=body.what,
        why=body.why,
        impact=body.impact,
        recommended_action=body.recommended_action,
        reversible=body.reversible,
        deep_link=body.deep_link,
        operator_context=body.operator_context,
        graph_propagation=body.graph_propagation,
        audit_trail=[build_audit_entry("detected", actor_user_id=request.state.tenant.user_id)],
    )

    notif_dict = notif.model_dump()
    notif_dict["id"] = notif.notification_id
    notif_dict["tenant_id"] = notif.tenant_id
    result = await _notif_repo.create(notif_dict)

    # D7 fix: enqueue durable delivery jobs after persisting the notification
    await _enqueue_notification_delivery(notif)

    metrics.increment("aether_notifications_emitted_total",
                      labels={"tenant_id": body.tenant_id,
                              "severity": body.severity.value,
                              "source_topic": body.source_topic})
    # Producer-coverage heartbeat (additive, never affects emission): stamp the
    # producer's last-emit, keyed by the top-level source_service/topic segment.
    try:
        from journeys.notification_intelligence.coverage import record_producer_emit
        record_producer_emit((body.source_service or body.source_topic or "").split(".")[0])
    except Exception:  # noqa: BLE001 — coverage is observability, never a failure path
        pass
    return APIResponse(data=result).to_dict()


@router.get("/coverage")
async def producer_coverage(request: Request):
    """Producer-coverage report for the notification plane. Honest states — never
    'healthy' without a declared baseline, and a silent producer is surfaced as
    unavailable/unknown rather than read as all-quiet-all-well."""
    request.state.tenant.require_permission("read")
    from journeys.notification_intelligence.coverage import build_coverage_report
    return APIResponse(data=build_coverage_report().to_dict()).to_dict()


@router.get("/intelligence")
async def list_notifications(
    request: Request,
    tenantId: str = Query(...),
    state: Optional[str] = Query(None),
    severity: Optional[str] = Query(None),
    source_topic: Optional[str] = Query(None),
    limit: int = Query(default=50, ge=1, le=500),
):
    """List intelligence notifications for a tenant."""
    _require(request, tenantId, "read")
    filters: dict[str, Any] = {"tenant_id": tenantId}
    if state:
        filters["lifecycle_state"] = state
    if severity:
        filters["severity"] = severity
    if source_topic:
        filters["source_topic"] = source_topic
    rows = await _notif_repo.find_many(filters=filters, limit=limit)
    return APIResponse(data=rows).to_dict()


@router.get("/intelligence/{notification_id}")
async def get_notification(notification_id: str, request: Request, tenantId: str = Query(...)):
    """Get a single notification with full audit trail."""
    _require(request, tenantId, "read")
    row = await _notif_repo.find_by_id(notification_id)
    if not row or row.get("tenant_id") != tenantId:
        raise NotFoundError(f"Notification {notification_id!r} not found")
    return APIResponse(data=row).to_dict()


@router.get("/intelligence/{notification_id}/audit")
async def get_audit_trail(notification_id: str, request: Request, tenantId: str = Query(...)):
    """Return the full immutable audit trail for a notification."""
    _require(request, tenantId, "read")
    row = await _notif_repo.find_by_id(notification_id)
    if not row or row.get("tenant_id") != tenantId:
        raise NotFoundError(f"Notification {notification_id!r} not found")
    trail = row.get("audit_trail") or []
    if isinstance(trail, str):
        trail = json.loads(trail)
    return APIResponse(data=trail).to_dict()


# ── Operator Actions ──────────────────────────────────────────────────────────

async def _operator_action(
    notification_id: str,
    tenant_id: str,
    action_type: OperatorActionType,
    new_state: NotificationLifecycleState,
    request: Request,
    annotation: Optional[str] = None,
) -> dict:
    _require(request, tenant_id, "write")
    request.state.tenant.require_permission("notifications:approve")

    row = await _notif_repo.find_by_id(notification_id)
    if not row or row.get("tenant_id") != tenant_id:
        raise NotFoundError(f"Notification {notification_id!r} not found")

    engine = _get_lifecycle_engine()
    updated = await engine.advance(
        notification_id, new_state,
        actor_user_id=request.state.tenant.user_id,
        actor_role=str(request.state.tenant.role),
        metadata={"annotation": annotation} if annotation else None,
    )

    action = OperatorAction(
        notification_id=notification_id,
        tenant_id=tenant_id,
        action_type=action_type,
        actor_user_id=request.state.tenant.user_id or "",
        annotation=annotation,
    )
    action_dict = action.model_dump()
    action_dict["tenant_id"] = tenant_id
    await _action_repo.create(action_dict)

    metrics.increment("aether_notifications_operator_action_total",
                      labels={"tenant_id": tenant_id, "action_type": action_type.value})

    # On approve: trigger graph propagation
    if action_type == OperatorActionType.APPROVE:
        config_record = await _config_repo.find_by_id(tenant_id)
        from journeys.notification_intelligence.models import TenantNotificationConfig
        config = TenantNotificationConfig(**(config_record or {"tenant_id": tenant_id}))
        await engine.on_approve(
            notification=row,
            actor_user_id=request.state.tenant.user_id or "",
            config=config,
        )
        # Advance to propagated
        try:
            await engine.advance(notification_id, NotificationLifecycleState.PROPAGATED,
                                 actor_user_id=request.state.tenant.user_id)
        except Exception:
            pass  # propagated transition may fail if graph write failed; approved state is set

    return APIResponse(data=updated).to_dict()


@router.patch("/intelligence/{notification_id}/approve")
async def approve_notification(notification_id: str, request: Request, tenantId: str = Query(...)):
    return await _operator_action(
        notification_id, tenantId,
        OperatorActionType.APPROVE, NotificationLifecycleState.APPROVED, request
    )


@router.patch("/intelligence/{notification_id}/suppress")
async def suppress_notification(notification_id: str, request: Request, tenantId: str = Query(...)):
    return await _operator_action(
        notification_id, tenantId,
        OperatorActionType.SUPPRESS, NotificationLifecycleState.SUPPRESSED, request
    )


@router.patch("/intelligence/{notification_id}/escalate")
async def escalate_notification(notification_id: str, request: Request, tenantId: str = Query(...)):
    # Escalate stays in operator_review but advances with escalation metadata
    _require(request, tenantId, "write")
    request.state.tenant.require_permission("notifications:approve")
    row = await _notif_repo.find_by_id(notification_id)
    if not row or row.get("tenant_id") != tenantId:
        raise NotFoundError(f"Notification {notification_id!r} not found")
    engine = _get_lifecycle_engine()
    updated = await engine.advance(
        notification_id, NotificationLifecycleState.OPERATOR_REVIEW,
        actor_user_id=request.state.tenant.user_id,
        actor_role=str(request.state.tenant.role),
        metadata={"escalated": True},
    )
    action = OperatorAction(
        notification_id=notification_id, tenant_id=tenantId,
        action_type=OperatorActionType.ESCALATE,
        actor_user_id=request.state.tenant.user_id or "",
    )
    action_dict = action.model_dump()
    action_dict["tenant_id"] = tenantId
    await _action_repo.create(action_dict)
    metrics.increment("aether_notifications_operator_action_total",
                      labels={"tenant_id": tenantId, "action_type": "escalate"})
    return APIResponse(data=updated).to_dict()


@router.patch("/intelligence/{notification_id}/annotate")
async def annotate_notification(
    notification_id: str, body: AnnotateRequest, request: Request, tenantId: str = Query(...)
):
    _require(request, tenantId, "write")
    row = await _notif_repo.find_by_id(notification_id)
    if not row or row.get("tenant_id") != tenantId:
        raise NotFoundError(f"Notification {notification_id!r} not found")
    engine = _get_lifecycle_engine()
    current_state = NotificationLifecycleState(row.get("lifecycle_state", "detected"))
    updated = await engine.advance(
        notification_id, current_state,
        actor_user_id=request.state.tenant.user_id,
        actor_role=str(request.state.tenant.role),
        metadata={"annotation": body.annotation},
    )
    action = OperatorAction(
        notification_id=notification_id, tenant_id=tenantId,
        action_type=OperatorActionType.ANNOTATE,
        actor_user_id=request.state.tenant.user_id or "",
        annotation=body.annotation,
    )
    action_dict = action.model_dump()
    action_dict["tenant_id"] = tenantId
    await _action_repo.create(action_dict)
    return APIResponse(data=updated).to_dict()


@router.post("/intelligence/{notification_id}/replay", status_code=202)
async def replay_notification(notification_id: str, request: Request, tenantId: str = Query(...)):
    """Re-queue a notification for delivery by creating fresh DeliveryIntent + DeliveryJobs.

    Returns 202 Accepted with jobs_queued count. The DeliveryWorker handles
    actual dispatch asynchronously.
    """
    _require(request, tenantId, "write")
    row = await _notif_repo.find_by_id(notification_id)
    if not row or row.get("tenant_id") != tenantId:
        raise NotFoundError(f"Notification {notification_id!r} not found")

    from journeys.notification_intelligence.models import IntelligenceNotificationEvent
    notif = IntelligenceNotificationEvent(**{k: v for k, v in row.items() if k != "id"})
    notif.notification_id = row.get("id", notification_id)

    # D5 fix: use _create_notification_delivery_jobs() — creates durable DB records
    # instead of fire-and-forget DeliveryRouter instantiated without providers_repo.
    jobs_queued = await _create_delivery_jobs_for_replay(notif)
    return APIResponse(data={"replayed": True, "jobs_queued": jobs_queued}).to_dict()


# ═══════════════════════════════════════════════════════════════════════════
# TENANT IN-APP NOTIFICATION INBOX
# ═══════════════════════════════════════════════════════════════════════════
# Tenant identity comes exclusively from the authenticated request context —
# no tenantId query parameter is accepted on inbox endpoints.

@router.get("/inbox")
async def list_inbox(
    request: Request,
    unread: bool = Query(default=False),
    include_archived: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    """List in-app inbox notifications for the authenticated tenant
    (newest first; ``unread=true`` filters to unread rows,
    ``include_archived=true`` includes archived rows)."""
    request.state.tenant.require_permission("read")
    tenant_id = request.state.tenant.tenant_id
    rows = await _inbox_list(
        tenant_id,
        unread_only=unread,
        include_archived=include_archived,
        limit=limit,
        offset=offset,
        viewer=signed_in_person(request.state.tenant),
    )
    return APIResponse(data=rows).to_dict()


@router.get("/inbox/unread-count")
async def inbox_unread_count(request: Request):
    """Unread (non-archived) inbox notification count for the tenant."""
    request.state.tenant.require_permission("read")
    tenant_id = request.state.tenant.tenant_id
    count = await _inbox_unread_count(tenant_id, viewer=signed_in_person(request.state.tenant))
    return APIResponse(data={"unread": count}).to_dict()


@router.post("/inbox/read-all")
async def inbox_read_all(request: Request):
    """Mark every unread inbox notification read for the tenant."""
    request.state.tenant.require_permission("write")
    tenant_id = request.state.tenant.tenant_id
    count = await _inbox_mark_all_read(tenant_id, viewer=signed_in_person(request.state.tenant))
    await enqueue_sync_change(
        scope_key=f"t:{tenant_id}",
        principal_id=request.state.tenant.user_id or tenant_id,
        change_type="notification_changed",
        resource_kind="notification_inbox",
    )
    return APIResponse(data={"read": count}).to_dict()


@router.post("/inbox/{notification_id}/read")
async def inbox_mark_read(notification_id: str, request: Request):
    """Mark one inbox notification read (tenant-scoped, idempotent)."""
    request.state.tenant.require_permission("write")
    tenant_id = request.state.tenant.tenant_id
    row = await _inbox_mark_read(tenant_id, notification_id, viewer=signed_in_person(request.state.tenant))
    await enqueue_sync_change(
        scope_key=f"t:{tenant_id}",
        principal_id=request.state.tenant.user_id or tenant_id,
        change_type="notification_changed",
        resource_kind="notification_inbox",
        # The feed is shared by the workspace, and an alert to one person is not.
        resource_id=None if row.get("recipient_id") else notification_id,
    )
    return APIResponse(data=row).to_dict()


@router.post("/inbox/{notification_id}/archive")
async def inbox_archive(notification_id: str, request: Request):
    """Archive one inbox notification (tenant-scoped, idempotent)."""
    request.state.tenant.require_permission("write")
    tenant_id = request.state.tenant.tenant_id
    row = await _inbox_archive(tenant_id, notification_id, viewer=signed_in_person(request.state.tenant))
    await enqueue_sync_change(
        scope_key=f"t:{tenant_id}",
        principal_id=request.state.tenant.user_id or tenant_id,
        change_type="notification_changed",
        resource_kind="notification_inbox",
        # The feed is shared by the workspace, and an alert to one person is not.
        resource_id=None if row.get("recipient_id") else notification_id,
    )
    return APIResponse(data=row).to_dict()


# ═══════════════════════════════════════════════════════════════════════════
# TENANT NOTIFICATION CONFIG
# ═══════════════════════════════════════════════════════════════════════════

@router.get("/config")
async def get_config(request: Request, tenantId: str = Query(...)):
    _require(request, tenantId, "read")
    record = await _config_repo.find_by_id(tenantId)
    if not record:
        record = TenantNotificationConfig(tenant_id=tenantId).model_dump()
    # Never return token refs in plaintext
    record.pop("slack_bot_token_ref", None)
    return APIResponse(data=record).to_dict()


@router.put("/config")
async def update_config(body: UpdateConfigRequest, request: Request, tenantId: str = Query(...)):
    _require(request, tenantId, "write")
    request.state.tenant.require_permission("notifications:manage")

    existing_record = await _config_repo.find_by_id(tenantId)
    if existing_record:
        config = TenantNotificationConfig(**existing_record)
    else:
        config = TenantNotificationConfig(tenant_id=tenantId)

    update_data = body.model_dump(exclude_none=True)

    # Handle Slack bot token separately — store in vault
    slack_token = update_data.pop("slack_bot_token", None)
    if slack_token:
        from repositories.repos import ProvidersRepository
        providers_repo = ProvidersRepository()
        token_ref = f"slack_bot_token:{tenantId}"
        await providers_repo.upsert(token_ref, {"api_key": slack_token, "provider": "slack", "tenant_id": tenantId})
        update_data["slack_bot_token_ref"] = token_ref

    config_dict = config.model_dump()
    config_dict.update(update_data)
    # An explicit null clears a setting; an omitted field keeps it.
    # (exclude_none above cannot tell the two apart.)
    for cleared in ("quiet_hours", "digest", "quiet_hours_exemptions"):
        if cleared in body.model_fields_set and getattr(body, cleared) is None:
            config_dict[cleared] = None
    config_dict["id"] = tenantId
    config_dict["tenant_id"] = tenantId
    result = await _config_repo.upsert(tenantId, config_dict)
    result.pop("slack_bot_token_ref", None)
    await enqueue_sync_change(
        scope_key=f"t:{tenantId}",
        principal_id=request.state.tenant.user_id or tenantId,
        change_type="preference_changed",
        resource_kind="notification_config",
        resource_id=tenantId,
    )
    return APIResponse(data=result).to_dict()


# ═══════════════════════════════════════════════════════════════════════════
# END-USER NOTIFICATION CHANNELS
# ═══════════════════════════════════════════════════════════════════════════

@router.get("/channels")
async def list_channels(request: Request):
    """List notification channels for the authenticated tenant/user."""
    tenant_id = request.state.tenant.tenant_id
    user_id = request.state.tenant.user_id
    filters: dict[str, Any] = {"tenant_id": tenant_id}
    if user_id:
        # Return both user-specific and tenant-wide channels
        rows = await _channel_repo.find_many(filters=filters, limit=ALL_ROWS)
    else:
        rows = await _channel_repo.find_many(filters=filters, limit=ALL_ROWS)
    # Strip credentials_ref from response
    for row in rows:
        row.pop("credentials_ref", None)
    return APIResponse(data=rows).to_dict()


@router.post("/channels")
async def register_channel(body: RegisterChannelRequest, request: Request):
    """Register a new notification channel (Discord, Telegram, or Webhook).
    For Slack, use the OAuth flow at /channels/slack/connect instead.
    """
    request.state.tenant.require_permission("notifications:channels:write")
    tenant_id = request.state.tenant.tenant_id
    user_id = request.state.tenant.user_id

    # For non-Slack channels, the credential lives in channel_config
    # We store it encrypted via a vault ref
    raw_credential = body.channel_config.pop("token", None) or \
                     body.channel_config.pop("webhook_url", None) or \
                     body.channel_config.pop("bot_token", None) or \
                     json.dumps(body.channel_config)

    channel_id = str(uuid.uuid4())
    credentials_ref = f"notif_channel:{channel_id}"

    from repositories.repos import ProvidersRepository
    providers_repo = ProvidersRepository()
    await providers_repo.upsert(credentials_ref, {
        "api_key": raw_credential,
        "provider": body.channel_type.value,
        "tenant_id": tenant_id,
    })

    channel = UserNotificationChannel(
        id=channel_id,
        tenant_id=tenant_id,
        user_id=user_id,
        channel_type=body.channel_type,
        channel_name=body.channel_name,
        credentials_ref=credentials_ref,
        channel_config=body.channel_config,
        severity_filter=body.severity_filter,
        event_type_filter=body.event_type_filter,
        active=False,  # inactive until test passes
    )
    channel_dict = channel.model_dump()
    channel_dict["id"] = channel_id
    channel_dict["tenant_id"] = tenant_id
    result = await _channel_repo.create(channel_dict)
    result.pop("credentials_ref", None)

    metrics.increment("aether_notification_channels_connected_total",
                      labels={"tenant_id": tenant_id, "channel_type": body.channel_type.value})
    return APIResponse(data=result).to_dict()


@router.patch("/channels/{channel_id}")
async def update_channel(channel_id: str, body: UpdateChannelRequest, request: Request):
    request.state.tenant.require_permission("notifications:channels:write")
    tenant_id = request.state.tenant.tenant_id
    row = await _channel_repo.find_by_id(channel_id)
    if not row or row.get("tenant_id") != tenant_id:
        raise NotFoundError(f"Channel {channel_id!r} not found")
    update_data = body.model_dump(exclude_none=True)
    update_data["updated_at"] = _utc_now()
    updated = await _channel_repo.update(channel_id, update_data)
    updated.pop("credentials_ref", None)
    return APIResponse(data=updated).to_dict()


@router.delete("/channels/{channel_id}")
async def delete_channel(channel_id: str, request: Request):
    request.state.tenant.require_permission("notifications:channels:write")
    tenant_id = request.state.tenant.tenant_id
    row = await _channel_repo.find_by_id(channel_id)
    if not row or row.get("tenant_id") != tenant_id:
        raise NotFoundError(f"Channel {channel_id!r} not found")
    await _channel_repo.delete(channel_id)

    from shared.events.events import Event, Topic
    from dependencies.providers import get_producer
    try:
        producer = get_producer()
        await producer.publish(Event(
            topic=Topic.NOTIFICATION_CHANNEL_DISCONNECTED,
            tenant_id=tenant_id,
            payload={"channel_id": channel_id, "channel_type": row.get("channel_type")},
        ))
    except Exception:
        pass

    return APIResponse(data={"deleted": True, "channel_id": channel_id}).to_dict()


@router.post("/channels/{channel_id}/test")
async def test_channel(channel_id: str, request: Request):
    """Send a test message to verify the channel is reachable."""
    request.state.tenant.require_permission("notifications:channels:write")
    tenant_id = request.state.tenant.tenant_id
    row = await _channel_repo.find_by_id(channel_id)
    if not row or row.get("tenant_id") != tenant_id:
        raise NotFoundError(f"Channel {channel_id!r} not found")

    channel_type = row.get("channel_type", "webhook")
    gateway = get_gateway(channel_type)
    if gateway is None:
        raise NotFoundError(f"Unsupported channel type: {channel_type}")

    credentials = await _resolve_channel_credentials(row)
    config = row.get("channel_config") or {}

    result = await gateway.test(config, credentials)

    if result.success:
        await _channel_repo.update(channel_id, {
            "verified_at": _utc_now(),
            "active": True,
            "updated_at": _utc_now(),
        })

    return APIResponse(data={
        "success": result.success,
        "channel_id": channel_id,
        "channel_type": channel_type,
        "error": result.error,
    }).to_dict()


async def _resolve_channel_credentials(channel: dict) -> str:
    from repositories.repos import ProvidersRepository
    try:
        record = await ProvidersRepository().find_for_tenant(
            channel.get("tenant_id") or "", channel.get("credentials_ref") or ""
        )
        if record:
            return record.get("api_key") or ""
    except Exception:
        logger.warning("channel credential unreadable", exc_info=True)
    return ""


# ── Slack OAuth ───────────────────────────────────────────────────────────────

@router.get("/channels/slack/connect")
async def slack_oauth_connect(request: Request):
    """Initiate Slack OAuth install flow. Returns a redirect URL."""
    tenant_id = request.state.tenant.tenant_id
    user_id = request.state.tenant.user_id or ""
    client_id = os.getenv("SLACK_CLIENT_ID", "")
    if not client_id:
        # Not configured is an honest 503 with a stable reason, not a crash.
        from shared.common.common import AetherError, ErrorCode
        raise AetherError(
            ErrorCode.SERVICE_UNAVAILABLE,
            "Slack is not set up for this deployment",
            details={"reason": "slack_client_id_not_configured"},
            retryable=False,
        )

    state = secrets.token_urlsafe(32)
    redirect_uri = os.getenv("SLACK_REDIRECT_URI", "/v1/notifications/channels/slack/callback")

    state_record = {
        "state": state,
        "tenant_id": tenant_id,
        "user_id": user_id,
        "redirect_uri": redirect_uri,
        "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat(),
    }
    await _oauth_state_repo.create(state_record)

    redirect_url = (
        f"https://slack.com/oauth/v2/authorize"
        f"?client_id={client_id}"
        f"&scope=chat:write,channels:read,incoming-webhook"
        f"&redirect_uri={redirect_uri}"
        f"&state={state}"
    )
    return APIResponse(data={"redirect_url": redirect_url}).to_dict()


@router.get("/channels/slack/callback")
async def slack_oauth_callback(
    request: Request,
    code: str = Query(...),
    state: str = Query(...),
):
    """Handle Slack OAuth callback — exchange code for bot token and register channel."""
    state_record = await _oauth_state_repo.find_by_id(state)
    if not state_record:
        raise ForbiddenError("Invalid or expired OAuth state")
    session = request.state.tenant
    if (
        session.tenant_id != state_record.get("tenant_id")
        or (session.user_id or "") != (state_record.get("user_id") or "")
    ):
        raise ForbiddenError("Invalid or expired OAuth state")

    now_iso = _utc_now()
    if state_record.get("expires_at", "") < now_iso:
        await _oauth_state_repo.delete(state)
        raise ForbiddenError("OAuth state expired")

    await _oauth_state_repo.delete(state)

    tenant_id = state_record["tenant_id"]
    user_id = state_record.get("user_id", "")
    client_id = os.getenv("SLACK_CLIENT_ID", "")
    client_secret = os.getenv("SLACK_CLIENT_SECRET", "")

    if not client_id or not client_secret:
        raise ForbiddenError("Slack OAuth not configured")

    # Exchange code for access token
    try:
        import httpx as _httpx
        async with _httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                "https://slack.com/api/oauth.v2.access",
                data={"code": code, "client_id": client_id, "client_secret": client_secret},
            )
            data = resp.json()
    except Exception as exc:
        logger.error("slack_oauth_exchange_failed: %s", exc)
        raise ForbiddenError("Slack token exchange failed")

    if not data.get("ok"):
        raise ForbiddenError(f"Slack OAuth failed: {data.get('error', 'unknown')}")

    access_token = data.get("access_token", "")
    team = data.get("team", {})
    webhook = data.get("incoming_webhook", {})
    channel_id_val = webhook.get("channel_id", "")
    channel_name_val = webhook.get("channel", "#aether-ops")
    workspace = team.get("name", "")
    if not team.get("id") or await _slack_team_bound_elsewhere(tenant_id, team["id"]):
        raise ForbiddenError("This Slack workspace cannot be connected")

    channel_uuid = str(uuid.uuid4())
    credentials_ref = f"notif_channel:{channel_uuid}"
    from repositories.repos import ProvidersRepository
    providers_repo = ProvidersRepository()
    await providers_repo.upsert(credentials_ref, {
        "api_key": access_token,
        "provider": "slack",
        "tenant_id": tenant_id,
    })

    channel = UserNotificationChannel(
        id=channel_uuid,
        tenant_id=tenant_id,
        user_id=user_id,
        channel_type="slack",
        channel_name=f"{workspace} / {channel_name_val}",
        credentials_ref=credentials_ref,
        channel_config={"channel_id": channel_id_val, "channel": channel_name_val,
                        "workspace_id": team.get("id", ""), "workspace_name": workspace},
        active=True,
        verified_at=_utc_now(),
    )
    channel_dict = channel.model_dump()
    channel_dict["id"] = channel_uuid
    channel_dict["tenant_id"] = tenant_id
    await _channel_repo.create(channel_dict)

    from shared.events.events import Event, Topic
    from dependencies.providers import get_producer
    try:
        producer = get_producer()
        await producer.publish(Event(
            topic=Topic.NOTIFICATION_CHANNEL_CONNECTED,
            tenant_id=tenant_id,
            payload={"channel_id": channel_uuid, "channel_type": "slack",
                     "workspace": workspace},
        ))
    except Exception:
        pass

    metrics.increment("aether_notification_channels_connected_total",
                      labels={"tenant_id": tenant_id, "channel_type": "slack"})

    return Response(
        status_code=302,
        headers={"Location": f"/settings/notifications?connected=slack&channel={channel_uuid}"},
    )


async def _active_slack_bindings(team_id: str, tenant_id: str | None = None) -> list[dict]:
    filters: dict[str, Any] = {"channel_type": "slack", "active": True}
    if tenant_id is not None:
        filters["tenant_id"] = tenant_id
    # workspace_id is nested in channel_config, so it is filtered here; a
    # dedicated indexed column with a uniqueness constraint would also close
    # the race between two concurrent installs.
    rows = await _channel_repo.find_many(filters=filters, limit=ALL_ROWS)
    return [r for r in rows if (r.get("channel_config") or {}).get("workspace_id") == team_id]


async def _slack_team_bound(tenant_id: str, team_id: str) -> bool:
    return bool(team_id) and bool(await _active_slack_bindings(team_id, tenant_id))


async def _slack_team_bound_elsewhere(tenant_id: str, team_id: str) -> bool:
    return any(r.get("tenant_id") != tenant_id for r in await _active_slack_bindings(team_id))


# ── Slack Interactive Callback ────────────────────────────────────────────────

@router.post("/slack/callback")
async def slack_interactive_callback(request: Request):
    """Handle Slack interactive component callbacks (button clicks on alert messages)."""
    body_bytes = await request.body()
    timestamp = request.headers.get("X-Slack-Request-Timestamp", "")
    signature = request.headers.get("X-Slack-Signature", "")
    signing_secret = os.getenv("SLACK_SIGNING_SECRET", "")

    # Persist to WebhookInbox BEFORE any business logic (best-effort)
    try:
        import base64 as _base64
        _inbox_id = str(uuid.uuid4())
        await _webhook_inbox_repo.insert(_inbox_id, {
            "id": _inbox_id,
            "tenant_id": "",  # extracted later from action payload
            "provider": "slack",
            "headers": _sanitize_headers(dict(request.headers)),
            "raw_body": body_bytes.decode("utf-8", errors="replace"),
            "signature": signature,
            "timestamp": timestamp,
            "verified": False,
            "processed": False,
        })
    except Exception as _exc:
        logger.debug("slack_callback_inbox_write_failed: %s", _exc)

    if not signing_secret:
        # Fail closed outside local: an unset SLACK_SIGNING_SECRET must never
        # mean "skip verification" on a public callback route.
        if os.getenv("AETHER_ENV", "local").lower() != "local":
            raise ForbiddenError("Slack signing secret is not configured")
    elif not SlackChannelGateway.verify_signature(
        body_bytes, timestamp, signature, signing_secret
    ):
        raise ForbiddenError("Invalid Slack signature")

    try:
        payload_str = body_bytes.decode("utf-8")
        if payload_str.startswith("payload="):
            import urllib.parse
            payload = json.loads(urllib.parse.unquote(payload_str[8:]))
        else:
            payload = json.loads(payload_str)
    except Exception as exc:
        logger.error("slack_callback_parse_error: %s", exc)
        return Response(status_code=400)

    actions = payload.get("actions", [])
    slack_user_id = payload.get("user", {}).get("id", "")
    slack_team_id = (payload.get("team") or {}).get("id", "")

    for action in actions:
        action_id = action.get("action_id", "")
        parts = action_id.split(":")
        if len(parts) < 3:
            continue
        action_type_str, notification_id = parts[0], parts[1]

        # The tenant is the notification's; the click must come from a Slack
        # team that tenant has actively connected.
        row = await _notif_repo.find_by_id(notification_id)
        tenant_id = (row or {}).get("tenant_id") or ""
        if not tenant_id or not await _slack_team_bound(tenant_id, slack_team_id):
            continue

        try:
            action_type = OperatorActionType(action_type_str)
        except ValueError:
            continue

        state_map = {
            OperatorActionType.APPROVE: NotificationLifecycleState.APPROVED,
            OperatorActionType.SUPPRESS: NotificationLifecycleState.SUPPRESSED,
        }
        engine = LifecycleEngine(repo=_notif_repo)

        if action_type in state_map:
            try:
                await engine.advance(
                    notification_id, state_map[action_type],
                    actor_user_id=slack_user_id,
                    actor_role="slack_operator",
                    metadata={"via": "slack_interactive"},
                )
            except Exception as exc:
                logger.warning("slack_action_failed action=%s id=%s error=%s",
                               action_type_str, notification_id, exc)

            action_rec = OperatorAction(
                notification_id=notification_id,
                tenant_id=tenant_id,
                action_type=action_type,
                actor_user_id=slack_user_id,
            )
            action_dict = action_rec.model_dump()
            action_dict["tenant_id"] = tenant_id
            await _action_repo.create(action_dict)
            metrics.increment("aether_notifications_operator_action_total",
                              labels={"tenant_id": tenant_id, "action_type": action_type_str})

    return Response(status_code=200)


# ── Telegram Callback ─────────────────────────────────────────────────────────

@router.post("/telegram/callback")
async def telegram_callback(request: Request):
    """Handle Telegram inline keyboard callbacks for the authenticated tenant."""
    from config.settings import settings

    if not settings.delivery.inbound_telegram_callback_enabled:
        return Response(status_code=404)
    tenant_id = getattr(getattr(request.state, "tenant", None), "tenant_id", "") or ""
    try:
        body = await request.json()
    except Exception:
        return Response(status_code=400)

    callback_query = body.get("callback_query", {})
    data = callback_query.get("data", "")
    telegram_user_id = str(callback_query.get("from", {}).get("id", ""))
    parts = data.split(":")
    if len(parts) < 3:
        return Response(status_code=200)

    action_type_str, notification_id = parts[0], parts[1]
    row = await _notif_repo.find_by_id(notification_id)
    if not tenant_id or not row or row.get("tenant_id") != tenant_id:
        return Response(status_code=200)

    try:
        action_type = OperatorActionType(action_type_str)
    except ValueError:
        return Response(status_code=200)

    state_map = {
        OperatorActionType.APPROVE: NotificationLifecycleState.APPROVED,
        OperatorActionType.SUPPRESS: NotificationLifecycleState.SUPPRESSED,
    }
    if action_type in state_map:
        engine = LifecycleEngine(repo=_notif_repo)
        try:
            await engine.advance(
                notification_id, state_map[action_type],
                actor_user_id=telegram_user_id,
                actor_role="telegram_operator",
                metadata={"via": "telegram_interactive"},
            )
        except Exception as exc:
            logger.warning("telegram_action_failed action=%s id=%s error=%s",
                           action_type_str, notification_id, exc)

        metrics.increment("aether_notifications_operator_action_total",
                          labels={"tenant_id": tenant_id, "action_type": action_type_str})

    return Response(status_code=200)


# ═══════════════════════════════════════════════════════════════════════════
# LEGACY STUB ENDPOINTS (kept for backward compatibility)
# ═══════════════════════════════════════════════════════════════════════════

class _WebhookConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=1, max_length=2048)
    events: list[str] = Field(min_length=1, max_length=16)
    secret: Optional[SecretStr] = Field(default=None, min_length=16, max_length=256)

    @field_validator("events")
    @classmethod
    def only_access_interaction_events(cls, value: list[str]) -> list[str]:
        from journeys.notification_intelligence.delivery_outbox import ACCESS_INTERACTION_EVENT_TYPES

        if len(value) != len(set(value)) or any(event not in ACCESS_INTERACTION_EVENT_TYPES for event in value):
            raise ValueError("events must be unique supported Access Kit interaction event types")
        return value


class _AlertRule(BaseModel):
    name: str
    condition: str
    channels: list[str]
    recipients: list[str] = []


@router.post("/webhooks")
async def create_webhook(body: _WebhookConfig, request: Request):
    from repositories.repos import ProvidersRepository, WebhookRepository
    from journeys.notification_intelligence.customer_webhook_delivery import (
        CustomerWebhookSecretStore,
        WebhookPolicyError,
        redact_webhook_record,
        resolve_safe_destination,
    )

    request.state.tenant.require_permission("write")
    try:
        resolve_safe_destination(body.url.strip())
    except WebhookPolicyError as exc:
        raise BadRequestError("Webhook URL must resolve to a public HTTPS destination") from exc

    wh_id = str(uuid.uuid4())
    tenant_id = request.state.tenant.tenant_id
    secret = body.secret.get_secret_value() if body.secret else secrets.token_urlsafe(32)
    secret_record = await CustomerWebhookSecretStore(ProvidersRepository()).store(
        tenant_id, wh_id, secret,
    )
    wh_repo = WebhookRepository()
    try:
        webhook = await wh_repo.insert(wh_id, {
            "tenant_id": tenant_id,
            "url": body.url.strip(),
            "events": list(body.events),
            "active": False,
            "status": "pending_test",
            "verification_status": "pending",
            "secret_ref": secret_record["secret_ref"],
            "secret_hash": secret_record["secret_hash"],
            "secret_configured": True,
        })
    except Exception:
        await ProvidersRepository().delete(secret_record["secret_ref"])
        raise
    return APIResponse(data={
        **redact_webhook_record(webhook),
        "secret": secret,
    }).to_dict()


@router.get("/webhooks")
async def list_webhooks(request: Request, limit: int = Query(default=50, ge=1, le=100), offset: int = Query(default=0, ge=0, le=1000)):
    from repositories.repos import WebhookRepository
    from journeys.notification_intelligence.customer_webhook_delivery import redact_webhook_record

    request.state.tenant.require_permission("read")
    wh_repo = WebhookRepository()
    all_hooks = await wh_repo.find_many(
        filters={"tenant_id": request.state.tenant.tenant_id}, limit=ALL_ROWS,
        sort_by="created_at", sort_order="desc",
    )
    hooks = all_hooks[offset:offset + limit]
    return APIResponse(data={
        "webhooks": [redact_webhook_record(hook) for hook in hooks],
        "pagination": {
            "limit": limit,
            "offset": offset,
            "total": len(all_hooks),
            "has_more": offset + len(hooks) < len(all_hooks),
        },
    }).to_dict()


@router.delete("/webhooks/{webhook_id}")
async def delete_webhook(webhook_id: str, request: Request):
    from repositories.repos import ProvidersRepository, WebhookRepository
    from shared.common.common import ForbiddenError, NotFoundError
    request.state.tenant.require_permission("write")
    wh_repo = WebhookRepository()
    webhook = await wh_repo.find_by_id(webhook_id)
    if not webhook:
        raise NotFoundError("Webhook")
    if webhook.get("tenant_id") != request.state.tenant.tenant_id:
        raise ForbiddenError("Webhook belongs to a different tenant")
    if webhook.get("secret_ref"):
        await ProvidersRepository().delete(str(webhook["secret_ref"]))
    await wh_repo.delete(webhook_id)
    return APIResponse(data={"deleted": True}).to_dict()


@router.post("/webhooks/{webhook_id}/test")
async def test_webhook(webhook_id: str, request: Request):
    """Send a signed test event through the pinned, bounded customer delivery service."""
    from repositories.repos import ProvidersRepository, WebhookRepository
    from shared.common.common import ForbiddenError, NotFoundError
    from journeys.notification_intelligence.customer_webhook_delivery import (
        CustomerWebhookDeliveryService,
        CustomerWebhookSecretStore,
        WebhookPolicyError,
        redact_webhook_record,
    )

    request.state.tenant.require_permission("write")
    wh_repo = WebhookRepository()
    webhook = await wh_repo.find_by_id(webhook_id)
    if not webhook:
        raise NotFoundError("Webhook")
    if webhook.get("tenant_id") != request.state.tenant.tenant_id:
        raise ForbiddenError("Webhook belongs to a different tenant")
    provider_repo = ProvidersRepository()
    secret_store = CustomerWebhookSecretStore(provider_repo)
    secret_ref = webhook.get("secret_ref")
    if not isinstance(secret_ref, str) or not secret_ref:
        # Migrate a legacy plaintext config once, then clear the old field.
        legacy_secret = webhook.get("secret")
        if not isinstance(legacy_secret, str) or not legacy_secret:
            raise BadRequestError("Webhook signing secret is not configured")
        stored = await secret_store.store(
            request.state.tenant.tenant_id, webhook_id, legacy_secret,
        )
        secret_ref = stored["secret_ref"]
        webhook = await wh_repo.update(webhook_id, {
            "secret": None,
            "secret_ref": secret_ref,
            "secret_hash": stored["secret_hash"],
            "secret_configured": True,
        })

    try:
        secret = await secret_store.resolve(request.state.tenant.tenant_id, secret_ref)
        outcome = await CustomerWebhookDeliveryService().test(
            tenant_id=request.state.tenant.tenant_id,
            webhook_id=webhook_id,
            url=str(webhook.get("url", "")),
            secret=secret,
        )
    except WebhookPolicyError as exc:
        outcome = None
        failure = f"blocked: {exc}"
    else:
        failure = outcome.error

    success = bool(outcome and outcome.success)
    updated = await wh_repo.update(webhook_id, {
        "active": success,
        "status": "active" if success else "test_failed",
        "verification_status": "verified" if success else "failed",
        "last_test": {
            "success": success,
            "status": outcome.status if outcome else "blocked",
            "status_code": outcome.status_code if outcome else None,
            "latency_ms": outcome.latency_ms if outcome else 0,
            "tested_at": _utc_now(),
        },
    })
    data = {
        "status": outcome.status if outcome else "blocked",
        "success": success,
        "webhook_id": webhook_id,
        "tenant_id": request.state.tenant.tenant_id,
        "idempotency_key": outcome.idempotency_key if outcome else "",
        "attempts": outcome.attempts if outcome else 0,
        "status_code": outcome.status_code if outcome else None,
        "latency_ms": outcome.latency_ms if outcome else 0,
        "error": failure,
        "attempt_id": outcome.attempt_id if outcome else None,
        "webhook": redact_webhook_record(updated),
    }
    return APIResponse(data=data).to_dict()


@router.post("/webhooks/{webhook_id}/rotate-secret")
async def rotate_webhook_secret(webhook_id: str, request: Request):
    from repositories.repos import ProvidersRepository, WebhookRepository
    from journeys.notification_intelligence.customer_webhook_delivery import (
        CustomerWebhookSecretStore,
        redact_webhook_record,
    )

    request.state.tenant.require_permission("write")
    repo = WebhookRepository()
    webhook = await repo.find_by_id(webhook_id)
    if not webhook:
        raise NotFoundError("Webhook")
    if webhook.get("tenant_id") != request.state.tenant.tenant_id:
        raise ForbiddenError("Webhook belongs to a different tenant")
    # Stop new dispatch before replacing the vault value. If secret storage or
    # the following record update fails, the old endpoint must remain paused.
    await repo.update(webhook_id, {
        "active": False,
        "status": "pending_test",
        "verification_status": "pending",
    })
    secret = secrets.token_urlsafe(32)
    stored = await CustomerWebhookSecretStore(ProvidersRepository()).store(
        request.state.tenant.tenant_id, webhook_id, secret,
    )
    updated = await repo.update(webhook_id, {
        "secret": None,
        "secret_ref": stored["secret_ref"],
        "secret_hash": stored["secret_hash"],
        "secret_configured": True,
        "active": False,
        "status": "pending_test",
        "verification_status": "pending",
    })
    return APIResponse(data={
        **redact_webhook_record(updated),
        "secret": secret,
    }).to_dict()


@router.get("/webhooks/{webhook_id}/deliveries")
async def list_webhook_deliveries(
    webhook_id: str,
    request: Request,
    limit: int = Query(default=50, ge=1, le=100),
):
    from repositories.repos import WebhookRepository
    from journeys.notification_intelligence.delivery_outbox import get_delivery_outbox_repository

    request.state.tenant.require_permission("read")
    tenant_id = request.state.tenant.tenant_id
    webhook = await WebhookRepository().find_by_id(webhook_id)
    if not webhook:
        raise NotFoundError("Webhook")
    if webhook.get("tenant_id") != tenant_id:
        raise ForbiddenError("Webhook belongs to a different tenant")
    rows = await get_delivery_outbox_repository().find_many(
        filters={"tenant_id": tenant_id, "channel": f"customer_webhook:{webhook_id}"},
        limit=limit, sort_by="created_at", sort_order="desc",
    )
    deliveries = []
    for row in rows:
        event = row.get("notification") or {}
        delivery = row.get("delivery") or {}
        deliveries.append({
            "delivery_id": row.get("id"),
            "event_id": event.get("id"),
            "event_type": event.get("type"),
            "created_at": row.get("created_at"),
            "status": row.get("status"),
            "attempts": row.get("attempts", 0),
            "last_status": delivery.get("status"),
            "status_code": delivery.get("status_code"),
            "latency_ms": delivery.get("latency_ms"),
            "error": delivery.get("error"),
        })
    return APIResponse(data={"items": deliveries, "count": len(deliveries)}).to_dict()


@router.post("/alerts")
async def create_alert(body: _AlertRule, request: Request):
    from repositories.repos import AlertRepository
    request.state.tenant.require_permission("write")
    alert_id = str(uuid.uuid4())
    alert_repo = AlertRepository()
    alert = await alert_repo.insert(alert_id, {
        "tenant_id": request.state.tenant.tenant_id, **body.model_dump()
    })
    return APIResponse(data=alert).to_dict()


@router.get("/alerts")
async def list_alerts(request: Request):
    from repositories.repos import AlertRepository
    alert_repo = AlertRepository()
    alerts = await alert_repo.find_many(filters={"tenant_id": request.state.tenant.tenant_id}, limit=ALL_ROWS)
    return APIResponse(data=alerts).to_dict()


# ── Inbound Connector Webhook Routes ─────────────────────────────────────────
# All routes below persist to WebhookInbox FIRST and return 200 immediately.
# Async processing happens via WebhookInboxProcessor background task.

@router.post("/webhooks/linear/events")
async def linear_webhook(request: Request):
    """Persist Linear webhook to WebhookInbox, verify signature, return 200 immediately."""
    body_bytes = await request.body()
    linear_sig = request.headers.get("Linear-Signature", "")
    inbox_id = str(uuid.uuid4())
    try:
        await _webhook_inbox_repo.insert(inbox_id, {
            "id": inbox_id,
            # The processor derives the tenant from the stored issue link.
            "tenant_id": "",
            "provider": "linear",
            "headers": _sanitize_headers(dict(request.headers)),
            "raw_body": body_bytes.decode("utf-8", errors="replace"),
            "signature": linear_sig,
            "timestamp": "",
            "received_at": _utc_now(),
            "verified": False,
            "processed": False,
        })
    except Exception as exc:
        logger.warning("linear_webhook_inbox_write_failed: %s", exc)
        # Return 500 so Linear retries — we must not silently lose outcomes
        return Response(status_code=500)
    return Response(status_code=200)


@router.post("/webhooks/jira/events")
async def jira_webhook(request: Request):
    """Persist Jira webhook to WebhookInbox, verify Jira signature, return 200 immediately."""
    from config.settings import settings

    if not settings.delivery.inbound_jira_webhook_enabled:
        return Response(status_code=404)
    body_bytes = await request.body()
    jira_sig = request.headers.get("X-Hub-Signature-256", "")
    inbox_id = str(uuid.uuid4())
    try:
        await _webhook_inbox_repo.insert(inbox_id, {
            "id": inbox_id,
            # The processor derives the tenant from the stored issue link and site.
            "tenant_id": "",
            "provider": "jira",
            "headers": _sanitize_headers(dict(request.headers)),
            "raw_body": body_bytes.decode("utf-8", errors="replace"),
            "signature": jira_sig,
            "timestamp": "",
            "received_at": _utc_now(),
            "verified": False,
            "processed": False,
        })
    except Exception as exc:
        logger.warning("jira_webhook_inbox_write_failed: %s", exc)
        # Return 500 so Jira retries — we must not silently lose outcomes
        return Response(status_code=500)
    return Response(status_code=200)


@router.post("/webhooks/aether/callback")
async def aether_callback(request: Request):
    """Inbound signed outcome callback from generic webhook adapter.

    Persists the callback to WebhookInbox before returning 200.
    The WebhookInboxProcessor handles verification and normalization
    asynchronously; the tenant and signing secret come from the delivery the
    body's ``delivery_id`` names.
    """
    body_bytes = await request.body()
    aether_sig = request.headers.get("X-Aether-Signature", "")
    aether_ts = request.headers.get("X-Aether-Timestamp", "")
    inbox_id = str(uuid.uuid4())
    try:
        await _webhook_inbox_repo.insert(inbox_id, {
            "id": inbox_id,
            "tenant_id": "",
            "provider": "webhook",
            "headers": _sanitize_headers(dict(request.headers)),
            "raw_body": body_bytes.decode("utf-8", errors="replace"),
            "signature": aether_sig,
            "timestamp": aether_ts,
            "received_at": _utc_now(),
            "verified": False,
            "processed": False,
        })
    except Exception as exc:
        logger.warning("aether_callback_inbox_write_failed: %s", exc)
        # Return 500 so the sender retries — we must not silently lose outcomes
        return Response(status_code=500)
    return Response(status_code=200)
