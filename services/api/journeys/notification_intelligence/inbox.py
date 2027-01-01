"""Notification Intelligence — Tenant In-App Notification Inbox.

Persists tenant-facing in-app notifications in the ``notification_inbox``
BaseRepository-shape table (created by
alembic/versions/20260713_platform_control_plane.py; auto-created at runtime
by BaseRepository._ensure_table in exact parity).

``create_inbox_notification`` is the stable module-level entry point that
other services lazily import — keep its signature backward compatible.

Dedupe contract: a create carrying a ``dedupe_key`` that matches an UNREAD,
non-archived row for the same tenant created within the last 24 hours
increments that row's ``count`` instead of inserting a new row.

A row with a ``recipient_id`` belongs to that one person. Every function that reads
or changes rows takes ``viewer``, the signed-in person asking, and treats another
person's row as missing. Without a ``viewer`` only shared rows are seen.

``create_alert_once`` writes a row that stays inside Aether: nothing is published,
so no email, phone or webhook delivery can start from it.

Event publishing is best-effort and defensive: topics are resolved with
``getattr(Topic, name, None)`` (topics may be added concurrently) and any
publish failure is swallowed — the inbox write is the source of truth.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from repositories.repos import BaseRepository
from shared.common.all_rows import ALL_ROWS
from shared.common.common import NotFoundError, utc_now
from shared.logger.logger import get_logger, metrics
from journeys.notification_intelligence.models import NotificationSeverity

logger = get_logger("aether.notification.inbox")

DEDUPE_WINDOW_HOURS = 24

# Bounded scan window for Python-side read/archived filtering. Boolean JSONB
# fields can't be pushed into BaseRepository.find_many filters portably
# (str(True) != jsonb 'true' on the Postgres backend), so list/count fetch a
# bounded window and filter in Python.
_SCAN_LIMIT = 1000


class NotificationInboxRepository(BaseRepository):
    """Tenant-scoped in-app inbox rows (table: notification_inbox)."""

    def __init__(self) -> None:
        super().__init__("notification_inbox")

    async def set_flags(
        self, record_id: str, tenant_id: str, flags: dict[str, Any]
    ) -> Optional[dict]:
        """Atomically merge a targeted set of flag fields onto an inbox row.

        Merges ONLY the changed fields (``data || $2::jsonb``) instead of the
        read-modify-write whole-row overwrite that ``BaseRepository.update``
        performs — a concurrent mutation of a DIFFERENT field is never clobbered
        (M8-B5: no lost update between concurrent read/archive from devices).

        Returns the updated row, or None when the row is absent or belongs to
        another tenant.
        """
        pool = await self._ensure_pool()
        if pool is None:
            row = self._store.get(record_id)
            if not row or row.get("tenant_id") != tenant_id:
                return None
            row.update(flags)
            row["updated_at"] = utc_now().isoformat()
            return dict(row)
        await self._ensure_table()
        rows = await pool.fetch(
            f"""
            UPDATE {self.table_name}
            SET data = data || $2::jsonb, updated_at = NOW()
            WHERE id = $1 AND data->>'tenant_id' = $3
            RETURNING data
            """,
            record_id,
            json.dumps(flags, default=str),
            tenant_id,
        )
        return json.loads(rows[0]["data"]) if rows else None

    async def increment_count(
        self, record_id: str, tenant_id: str, last_seen_at: str
    ) -> Optional[dict]:
        """Atomically increment a dedupe row's count (no lost increment when two
        producers dedupe onto the same open row at once)."""
        pool = await self._ensure_pool()
        if pool is None:
            row = self._store.get(record_id)
            if not row or row.get("tenant_id") != tenant_id:
                return None
            row["count"] = int(row.get("count", 1) or 1) + 1
            row["last_seen_at"] = last_seen_at
            row["updated_at"] = utc_now().isoformat()
            return dict(row)
        await self._ensure_table()
        rows = await pool.fetch(
            f"""
            UPDATE {self.table_name}
            SET data = jsonb_set(
                    jsonb_set(
                        data,
                        '{{count}}',
                        to_jsonb((COALESCE((data->>'count')::int, 1)) + 1)
                    ),
                    '{{last_seen_at}}', to_jsonb($2::text)
                ),
                updated_at = NOW()
            WHERE id = $1 AND data->>'tenant_id' = $3
            RETURNING data
            """,
            record_id,
            last_seen_at,
            tenant_id,
        )
        return json.loads(rows[0]["data"]) if rows else None


_repo: Optional[NotificationInboxRepository] = None


def get_inbox_repository() -> NotificationInboxRepository:
    """Lazy module-level repository singleton."""
    global _repo
    if _repo is None:
        _repo = NotificationInboxRepository()
    return _repo


# ── helpers ──────────────────────────────────────────────────────────────────

def _coerce_severity(severity: Any) -> str:
    """Normalise to a NotificationSeverity value; unknown values degrade to
    'info' (with a warning) so producer bugs never lose a notification."""
    value = severity.value if hasattr(severity, "value") else str(severity)
    try:
        return NotificationSeverity(value).value
    except ValueError:
        logger.warning("unknown inbox severity %r — defaulting to 'info'", value)
        return NotificationSeverity.INFO.value


def _coerce_category(category: Any) -> str:
    """Categories align with NotificationClass values for delivery-facing
    notifications but are intentionally open (platform surfaces emit
    categories like 'jobs' or 'billing'). Coerce enums to their value."""
    return category.value if hasattr(category, "value") else str(category)


def _parse_ts(raw: Any) -> Optional[datetime]:
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _visible(row: Optional[dict], tenant_id: str, viewer: Optional[str]) -> bool:
    """Whether this caller may know that the row exists."""
    return bool(row) and row.get("tenant_id") == tenant_id and row.get("recipient_id") in (None, viewer)


async def publish_notification_event(
    topic_attr: str, tenant_id: str, payload: dict[str, Any]
) -> None:
    """Best-effort publish. Resolves the Topic defensively (it may not exist
    yet while topics land concurrently) and never raises."""
    try:
        from shared.events.events import Event, Topic

        topic = getattr(Topic, topic_attr, None)
        if topic is None:
            return
        from dependencies.providers import get_producer

        producer = get_producer()
        await producer.publish(
            Event(topic=topic, tenant_id=tenant_id, payload=payload)
        )
    except Exception as exc:
        logger.debug(
            "notification event publish skipped topic=%s error=%s", topic_attr, exc
        )


async def _find_dedupe_target(
    repo: NotificationInboxRepository,
    tenant_id: str,
    dedupe_key: str,
    now: datetime,
) -> Optional[dict]:
    """Unread, non-archived row for (tenant, dedupe_key) created within the
    dedupe window — or None."""
    candidates = await repo.find_many(
        filters={"tenant_id": tenant_id, "dedupe_key": dedupe_key}, limit=ALL_ROWS
    )
    window_start = now - timedelta(hours=DEDUPE_WINDOW_HOURS)
    for row in candidates:
        if row.get("read") or row.get("archived"):
            continue
        created = _parse_ts(row.get("created_at"))
        if created is not None and created >= window_start:
            return row
    return None


# ── public API ───────────────────────────────────────────────────────────────

async def create_inbox_notification(
    tenant_id: str,
    *,
    category: Any,
    severity: Any,
    title: str,
    body: str,
    link: Optional[str] = None,
    correlation_id: Optional[str] = None,
    dedupe_key: Optional[str] = None,
) -> dict:
    """Create (or dedupe-increment) a tenant in-app inbox notification.

    Returns the persisted row dict. Stable entry point — other services
    lazily import this function.
    """
    repo = get_inbox_repository()
    now = utc_now()

    if dedupe_key:
        existing = await _find_dedupe_target(repo, tenant_id, dedupe_key, now)
        if existing is not None:
            # Atomic increment — two producers deduping onto the same open row
            # can never lose a count (M8-B5).
            updated = await repo.increment_count(
                existing["id"], tenant_id, now.isoformat()
            )
            metrics.increment(
                "aether_notification_inbox_total",
                labels={"tenant_id": tenant_id, "outcome": "deduplicated"},
            )
            return updated or existing

    notification_id = str(uuid.uuid4())
    row = {
        "id": notification_id,
        "tenant_id": tenant_id,
        "category": _coerce_category(category),
        "severity": _coerce_severity(severity),
        "title": title,
        "body": body,
        "link": link,
        "correlation_id": correlation_id,
        "dedupe_key": dedupe_key,
        "read": False,
        "read_at": None,
        "archived": False,
        "count": 1,
        "created_at": now.isoformat(),
    }
    # Redacted mobile push projection (M1a, decision-log D11): derived, redacted,
    # bounded fields — never raw payload/PII. Populated at creation so the
    # canonical inbox record always carries a safe push surface.
    from journeys.notification_intelligence.projection import build_projection

    projection = build_projection(
        title=title,
        body=body,
        category=_coerce_category(category),
        notification_class=_coerce_category(category),
        severity=_coerce_severity(severity),
        deep_link=link,
        link=link,
    )
    row.update(projection.as_payload())
    created = await repo.insert(notification_id, row)
    metrics.increment(
        "aether_notification_inbox_total",
        labels={"tenant_id": tenant_id, "outcome": "created"},
    )
    await publish_notification_event(
        "NOTIFICATION_CREATED",
        tenant_id,
        {
            "notification_id": notification_id,
            "category": row["category"],
            "severity": row["severity"],
            "title": title,
            "correlation_id": correlation_id or "",
        },
    )
    return created


async def create_alert_once(
    tenant_id: str,
    *,
    alert_key: str,
    category: Any,
    severity: Any,
    title: str,
    body: str,
    link: str,
    evidence: list[str],
    unknown: str,
    recipient_id: Optional[str] = None,
    about: Optional[list[str]] = None,
) -> bool:
    """Create an alert that appears once, only inside Aether. False when it already exists.

    ``alert_key`` decides the row ID, so an alert that was read or archived never
    comes back. ``recipient_id`` makes it private to that person. ``about`` names
    what it was drawn from, so ``forget_alerts`` can remove it with its source.
    """
    # A key names its recipient too, so two people can hold the same alert.
    alert_id = hashlib.sha256("\n".join((tenant_id, recipient_id or "", alert_key)).encode()).hexdigest()
    row = {
        "id": alert_id,
        "tenant_id": tenant_id,
        "category": _coerce_category(category),
        "severity": _coerce_severity(severity),
        "title": title,
        "body": body,
        "link": link,
        "correlation_id": None,
        "dedupe_key": alert_key,
        "read": False,
        "read_at": None,
        "archived": False,
        "count": 1,
        "created_at": utc_now().isoformat(),
        "evidence": evidence,
        "unknown": unknown,
        "about": about or [],
        **({"recipient_id": recipient_id} if recipient_id else {}),
    }
    created = await get_inbox_repository().insert_if_absent(alert_id, row, tenant_id)
    metrics.increment(
        "aether_notification_inbox_total",
        labels={"tenant_id": tenant_id, "outcome": "created" if created else "deduplicated"},
    )
    return created


async def _every_row(filters: dict[str, Any]) -> list[dict]:
    rows: list[dict] = []
    while True:
        page = await get_inbox_repository().find_many(
            filters=filters, limit=_SCAN_LIMIT, offset=len(rows), sort_by="created_at")
        rows += page
        if len(page) < _SCAN_LIMIT:
            return rows


async def alerts_of(tenant_id: str, *, category: Any, recipient_id: Optional[str] = None) -> list[dict]:
    """Every alert of one kind held by one person, or shared, read and archived ones too."""
    filters = {"tenant_id": tenant_id, "category": _coerce_category(category)}
    if recipient_id:
        filters["recipient_id"] = recipient_id
    return [row for row in await _every_row(filters) if row.get("recipient_id") == recipient_id]


async def forget_alerts(tenant_id: str, recipient_id: Optional[str], about: Optional[set[str]] = None) -> int:
    """Delete a person's private alerts: those drawn from any of ``about``, or all of them.

    Without a person it deletes shared alerts, and then ``about`` must say which.
    """
    if recipient_id is None and not about:
        return 0
    rows = await _every_row({"tenant_id": tenant_id, **({"recipient_id": recipient_id} if recipient_id else {})})
    ids = [row["id"] for row in rows if row.get("recipient_id") == recipient_id
           and (about is None or about & set(row.get("about") or ()))]
    return await get_inbox_repository().delete_for_tenant_where(tenant_id, "id", ids) if ids else 0


async def list_inbox_notifications(
    tenant_id: str,
    *,
    unread_only: bool = False,
    include_archived: bool = False,
    limit: int = 50,
    offset: int = 0,
    viewer: Optional[str] = None,
) -> list[dict]:
    """Newest-first inbox listing for a tenant with unread filtering and
    offset/limit pagination (applied after read/archived filtering)."""
    repo = get_inbox_repository()
    rows = await repo.find_many(
        filters={"tenant_id": tenant_id},
        limit=_SCAN_LIMIT,
        sort_by="created_at",
        sort_order="desc",
    )
    filtered = [
        r for r in rows
        if _visible(r, tenant_id, viewer)
        and (include_archived or not r.get("archived"))
        and (not unread_only or not r.get("read"))
    ]
    return filtered[offset: offset + limit]


async def unread_notification_count(tenant_id: str, *, viewer: Optional[str] = None) -> int:
    """Count of unread, non-archived inbox rows for a tenant."""
    repo = get_inbox_repository()
    rows = await repo.find_many(filters={"tenant_id": tenant_id}, limit=_SCAN_LIMIT)
    return sum(1 for r in rows if _visible(r, tenant_id, viewer) and not r.get("read") and not r.get("archived"))


async def inbox_snapshot(
    tenant_id: str,
    *,
    unread_only: bool = False,
    include_archived: bool = False,
    limit: int = 50,
    offset: int = 0,
    viewer: Optional[str] = None,
) -> dict:
    """Single-snapshot inbox listing + unread count.

    M8-B5: the returned rows AND ``unread_count`` are derived from ONE
    ``find_many`` read. Projection surfaces that pair a listing with a count
    must use this instead of two back-to-back calls, which can straddle a
    concurrent create/read/archive and present a count from a different moment
    than the listed rows.
    """
    repo = get_inbox_repository()
    rows = await repo.find_many(
        filters={"tenant_id": tenant_id},
        limit=_SCAN_LIMIT,
        sort_by="created_at",
        sort_order="desc",
    )
    unread = sum(
        1 for r in rows if _visible(r, tenant_id, viewer) and not r.get("read") and not r.get("archived"))
    filtered = [
        r for r in rows
        if _visible(r, tenant_id, viewer)
        and (include_archived or not r.get("archived"))
        and (not unread_only or not r.get("read"))
    ]
    return {
        "rows": filtered[offset: offset + limit],
        "unread_count": unread,
    }


async def mark_notification_read(tenant_id: str, notification_id: str, *, viewer: Optional[str] = None) -> dict:
    """Mark one notification read (tenant-scoped). Idempotent.

    M8-B5: uses an atomic flag merge (``data || flags``) instead of the blind
    read-modify-write whole-row overwrite, so a concurrent archive/flag change
    from another device is never clobbered (no lost update).
    """
    repo = get_inbox_repository()
    row = await repo.find_by_id(notification_id)
    if not _visible(row, tenant_id, viewer):
        raise NotFoundError(f"Inbox notification {notification_id!r} not found")
    if not row.get("read"):
        updated = await repo.set_flags(
            notification_id, tenant_id, {"read": True, "read_at": utc_now().isoformat()}
        )
        row = updated or row
        await publish_notification_event(
            "NOTIFICATION_READ", tenant_id, {"notification_id": notification_id}
        )
    return row


async def mark_all_notifications_read(tenant_id: str, *, viewer: Optional[str] = None) -> int:
    """Mark every unread, non-archived notification read. Returns the count."""
    repo = get_inbox_repository()
    rows = await repo.find_many(filters={"tenant_id": tenant_id}, limit=_SCAN_LIMIT)
    now_iso = utc_now().isoformat()
    updated = 0
    for row in rows:
        if not _visible(row, tenant_id, viewer) or row.get("read") or row.get("archived"):
            continue
        # Atomic merge (M8-B5): never clobbers a concurrent archive/flag change.
        await repo.set_flags(row["id"], tenant_id, {"read": True, "read_at": now_iso})
        updated += 1
    if updated:
        await publish_notification_event(
            "NOTIFICATION_READ", tenant_id, {"read_all": True, "count": updated}
        )
    return updated


async def archive_notification(tenant_id: str, notification_id: str, *, viewer: Optional[str] = None) -> dict:
    """Archive one notification (tenant-scoped). Idempotent. Archived rows
    drop out of listings and the unread count."""
    repo = get_inbox_repository()
    row = await repo.find_by_id(notification_id)
    if not _visible(row, tenant_id, viewer):
        raise NotFoundError(f"Inbox notification {notification_id!r} not found")
    if not row.get("archived"):
        # Atomic merge (M8-B5): never clobbers a concurrent read/flag change.
        updated = await repo.set_flags(
            notification_id,
            tenant_id,
            {"archived": True, "archived_at": utc_now().isoformat()},
        )
        row = updated or row
    return row
