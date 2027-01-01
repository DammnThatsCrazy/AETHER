"""Measurement connector repository — durable access to measurement_connectors.

Production: asyncpg queries against the typed ``measurement_connectors`` table.
Local/test (``AETHER_ENV=local``, no pool): a module-level in-memory store shared
across instances, so ``connect`` followed by ``list``/``get``/``sync`` is
consistent. The raw-pool route handlers previously skipped the write entirely in
local mode (``if pool:``) and returned a fabricated ``connector_id`` that no
subsequent read could ever see, and swallowed INSERT failures in production —
either way reporting a connected source that was never persisted.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Any, Optional, Sequence
from uuid import UUID, uuid4

from shared.logger.logger import get_logger
from repositories.repos import get_pool

logger = get_logger("aether.measurement.connector_repo")

_IS_LOCAL = os.getenv("AETHER_ENV", "local").lower() == "local"

# In-memory fallback (local/test only), keyed by "tenant_id:connector_id" so one
# tenant can never read or mutate another tenant's connector.
_local_connectors: dict[str, dict[str, Any]] = {}

_TIMESTAMP_FIELDS = (
    "last_sync_at", "last_success_at", "next_sync_at", "sync_lease_until", "created_at", "updated_at",
)


def _reset_local_connectors() -> None:
    """Test helper — clear the in-memory connector store between cases."""
    _local_connectors.clear()


def _uuid_or_none(value: Any) -> Optional[UUID]:
    try:
        return UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return None


def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else value


def _normalize(record: dict[str, Any]) -> dict[str, Any]:
    """Return a copy with timestamp columns coerced to ISO strings (or None), so
    local (str) and production (datetime) rows present the same shape to callers."""
    out = dict(record)
    for field in _TIMESTAMP_FIELDS:
        if field in out:
            out[field] = _iso(out[field])
    return out


class MeasurementConnectorRepository:
    """Durable access to ``measurement_connectors`` (dual-mode: asyncpg / in-memory)."""

    async def _pool(self):
        return await get_pool()

    async def create(
        self,
        *,
        tenant_id: str,
        connector_type: str,
        name: Optional[str] = None,
        config: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Persist a new connector and return it.

        Raises on write failure so the caller cannot return a fabricated
        ``connector_id`` for a source that was never stored.
        """
        connector_id = str(uuid4())
        now = datetime.now(timezone.utc)
        record: dict[str, Any] = {
            "connector_id": connector_id,
            "tenant_id": tenant_id,
            "connector_type": connector_type,
            "name": name or connector_type,
            "status": "active",
            "config": dict(config or {}),
            "cursor_state": {},
            "last_sync_at": None,
            "last_success_at": None,
            "next_sync_at": None,
            "sync_lease_until": None,
            "health_status": "unknown",
            "health_message": None,
            "sync_run_count": 0,
            "error_count": 0,
            "created_at": now.isoformat(),
            "updated_at": now.isoformat(),
        }

        pool = await self._pool()
        if pool is None:
            _local_connectors[f"{tenant_id}:{connector_id}"] = dict(record)
            return _normalize(record)

        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO measurement_connectors
                  (connector_id, tenant_id, connector_type, name, config, status,
                   cursor_state, health_status, created_at, updated_at)
                VALUES ($1, $2, $3, $4, $5, 'active', '{}'::jsonb, 'unknown', NOW(), NOW())
                RETURNING connector_id, tenant_id, connector_type, name, status,
                          health_status, health_message, last_sync_at, last_success_at,
                          next_sync_at, error_count, created_at, updated_at
                """,
                UUID(connector_id), tenant_id, connector_type,
                name or connector_type, json.dumps(dict(config or {})),
            )
        merged = {**record, **(dict(row) if row else {})}
        merged["connector_id"] = str(merged.get("connector_id", connector_id))
        return _normalize(merged)

    async def list_by_tenant(
        self,
        tenant_id: str,
        *,
        status: Optional[str] = None,
        connector_type: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """List connectors for a tenant, optionally filtered by status/connector_type."""
        pool = await self._pool()
        if pool is None:
            rows = [
                v for v in _local_connectors.values()
                if v.get("tenant_id") == tenant_id
                and (status is None or v.get("status") == status)
                and (connector_type is None or v.get("connector_type") == connector_type)
            ]
            rows.sort(key=lambda r: r.get("created_at", ""), reverse=True)
            return [_normalize(r) for r in rows]

        conditions = ["tenant_id = $1"]
        params: list[Any] = [tenant_id]
        p = 2
        if status:
            conditions.append(f"status = ${p}")
            params.append(status)
            p += 1
        if connector_type:
            conditions.append(f"connector_type = ${p}")
            params.append(connector_type)
            p += 1

        async with pool.acquire() as conn:
            rows = await conn.fetch(
                f"SELECT * FROM measurement_connectors WHERE {' AND '.join(conditions)} "
                "ORDER BY created_at DESC",
                *params,
            )
        return [_normalize(dict(r)) for r in rows]

    async def list_for_tenant(self, tenant_id: str) -> list[dict[str, Any]]:
        """Alias for the unfiltered case — kept for existing call sites."""
        return await self.list_by_tenant(tenant_id)

    async def get(self, tenant_id: str, connector_id: str) -> Optional[dict[str, Any]]:
        pool = await self._pool()
        if pool is None:
            record = _local_connectors.get(f"{tenant_id}:{connector_id}")
            return _normalize(record) if record else None
        cid = _uuid_or_none(connector_id)
        if cid is None:
            return None
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM measurement_connectors "
                "WHERE tenant_id = $1 AND connector_id = $2",
                tenant_id, cid,
            )
        return _normalize(dict(row)) if row else None

    async def reconnect(
        self,
        tenant_id: str,
        connector_id: str,
        *,
        config: Optional[dict[str, Any]] = None,
    ) -> Optional[dict[str, Any]]:
        """Replace an existing connector's stored config in place and reset its
        health/error state to the never-synced baseline.

        This is the in-place config-update path the ad connect flow was missing:
        instead of archive-and-rotate (``set_source_account``) or creating a
        fresh row, an existing degraded/disabled/revoked source keeps its
        ``connector_id`` and its accrued sync history (``cursor_state``,
        ``sync_run_count``, ``last_sync_at`` / ``last_success_at`` stay as
        historical facts) while its credential set is replaced and its
        health/error sub-state is reset the way ``create`` seeds a fresh source:
        ``health_status`` -> ``"unknown"`` (the store's never-synced baseline,
        not ``"healthy"`` — a freshly stored credential has not been exercised
        by a sync), ``health_message`` -> None, ``error_count`` -> 0,
        ``updated_at`` -> now. ``next_sync_at`` -> now, so the new credentials are
        tried at once and a sync still running on the old ones cannot record its
        outcome (see ``finish_claimed_sync``).

        The row's ``status`` is deliberately preserved: re-credentialing a
        disabled source keeps it disabled (the operator enables it afterwards) —
        this store only activates a row on ``create`` or ``set_status``, so a
        re-credential is NOT a re-activation.

        ``secret_configured`` / ``missing_secrets`` are not persisted columns;
        they are recomputed at read time from ``config`` by
        ``campaign.ad_source_links.project_source`` exactly as they are for a
        freshly created source. Whether the stored set is complete/valid is a
        domain decision owned by the campaign orchestration layer; this storage
        primitive persists whatever ``config`` it is handed.

        Returns the refreshed row, or ``None`` if the connector does not exist
        for the tenant (this repo's not-found convention — see ``get``).
        """
        config = dict(config or {})
        now = datetime.now(timezone.utc)
        pool = await self._pool()
        if pool is None:
            key = f"{tenant_id}:{connector_id}"
            record = _local_connectors.get(key)
            if record is None:
                return None
            record["config"] = config
            record["health_status"] = "unknown"
            record["health_message"] = None
            record["error_count"] = 0
            record["next_sync_at"] = now.isoformat()
            record["updated_at"] = now.isoformat()
            return _normalize(record)

        cid = _uuid_or_none(connector_id)
        if cid is None:
            return None
        async with pool.acquire() as conn:
            result = await conn.execute(
                "UPDATE measurement_connectors "
                "SET config = $1, health_status = 'unknown', health_message = NULL, "
                "    error_count = 0, next_sync_at = NOW(), updated_at = NOW() "
                "WHERE tenant_id = $2 AND connector_id = $3",
                json.dumps(config), tenant_id, cid,
            )
            if result.split()[-1] == "0":
                return None
        return await self.get(tenant_id, connector_id)

    async def request_sync(self, tenant_id: str, connector_id: str) -> bool:
        """Queue a sync for the connector. Returns False when it does not exist."""
        pool = await self._pool()
        if pool is None:
            record = _local_connectors.get(f"{tenant_id}:{connector_id}")
            if record is None:
                return False
            now = datetime.now(timezone.utc).isoformat()
            record["next_sync_at"] = now
            record["updated_at"] = now
            return True
        cid = _uuid_or_none(connector_id)
        if cid is None:
            return False
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT connector_id FROM measurement_connectors "
                "WHERE tenant_id = $1 AND connector_id = $2",
                tenant_id, cid,
            )
            if row is None:
                return False
            await conn.execute(
                "UPDATE measurement_connectors SET next_sync_at = NOW(), updated_at = NOW() "
                "WHERE tenant_id = $1 AND connector_id = $2",
                tenant_id, cid,
            )
        return True

    async def set_status(self, tenant_id: str, connector_id: str, status: str) -> bool:
        """Update a connector's status. Returns False when it does not exist."""
        pool = await self._pool()
        if pool is None:
            record = _local_connectors.get(f"{tenant_id}:{connector_id}")
            if record is None:
                return False
            record["status"] = status
            record["updated_at"] = datetime.now(timezone.utc).isoformat()
            return True

        cid = _uuid_or_none(connector_id)
        if cid is None:
            return False
        async with pool.acquire() as conn:
            result = await conn.execute(
                "UPDATE measurement_connectors SET status = $1, updated_at = NOW() "
                "WHERE tenant_id = $2 AND connector_id = $3",
                status, tenant_id, cid,
            )
            return result.split()[-1] != "0"

    async def update_cursor(
        self, tenant_id: str, connector_id: str, cursor_state: dict[str, Any]
    ) -> bool:
        """Persist the durable sync cursor. Returns False when it does not exist."""
        pool = await self._pool()
        if pool is None:
            record = _local_connectors.get(f"{tenant_id}:{connector_id}")
            if record is None:
                return False
            record["cursor_state"] = cursor_state
            record["updated_at"] = datetime.now(timezone.utc).isoformat()
            return True

        cid = _uuid_or_none(connector_id)
        if cid is None:
            return False
        async with pool.acquire() as conn:
            result = await conn.execute(
                "UPDATE measurement_connectors SET cursor_state = $1, updated_at = NOW() "
                "WHERE tenant_id = $2 AND connector_id = $3",
                json.dumps(cursor_state), tenant_id, cid,
            )
            return result.split()[-1] != "0"

    async def record_sync(
        self,
        tenant_id: str,
        connector_id: str,
        *,
        success: bool,
        next_sync_at: Optional[datetime] = None,
        health_status: str = "healthy",
    ) -> bool:
        """Record the outcome of a sync attempt. Returns False when the connector
        does not exist."""
        now = datetime.now(timezone.utc)
        pool = await self._pool()
        if pool is None:
            record = _local_connectors.get(f"{tenant_id}:{connector_id}")
            if record is None:
                return False
            record["last_sync_at"] = now.isoformat()
            record["health_status"] = health_status
            record["updated_at"] = now.isoformat()
            record["sync_run_count"] = int(record.get("sync_run_count") or 0) + 1
            if success:
                record["last_success_at"] = now.isoformat()
            else:
                record["error_count"] = int(record.get("error_count") or 0) + 1
            if next_sync_at:
                record["next_sync_at"] = next_sync_at.isoformat()
            return True

        cid = _uuid_or_none(connector_id)
        if cid is None:
            return False

        updates = [
            "last_sync_at = $3", "health_status = $4", "updated_at = NOW()",
            "sync_run_count = sync_run_count + 1",
        ]
        params: list[Any] = [tenant_id, cid, now, health_status]
        if success:
            updates.append(f"last_success_at = ${len(params) + 1}")
            params.append(now)
        else:
            updates.append("error_count = error_count + 1")
        if next_sync_at:
            updates.append(f"next_sync_at = ${len(params) + 1}")
            params.append(next_sync_at)

        async with pool.acquire() as conn:
            result = await conn.execute(
                f"UPDATE measurement_connectors SET {', '.join(updates)} "
                "WHERE tenant_id = $1 AND connector_id = $2",
                *params,
            )
            return result.split()[-1] != "0"

    async def claim_due(
        self,
        connector_types: Sequence[str],
        *,
        now: datetime,
        lease_until: datetime,
        limit: int,
    ) -> list[dict[str, Any]]:
        """Claim active connectors, of any tenant, whose sync is due.

        A connector that was never scheduled (``next_sync_at`` is NULL) is due.
        Claiming sets ``sync_lease_until``: no other worker takes the row before
        then, even if a sync is requested meanwhile, and a worker that dies gives
        it back by itself. Pass the claimed row to ``finish_claimed_sync``.
        """
        pool = await self._pool()
        if pool is None:
            due = [
                r for r in _local_connectors.values()
                if r.get("status") == "active"
                and r.get("connector_type") in connector_types
                and all(not r.get(f) or datetime.fromisoformat(r[f]) <= now for f in ("next_sync_at", "sync_lease_until"))
            ]
            due.sort(key=lambda r: r.get("next_sync_at") or "")
            for record in due[:limit]:
                record["sync_lease_until"] = lease_until.isoformat()
            return [_normalize(r) for r in due[:limit]]

        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """
                WITH due AS MATERIALIZED (
                    SELECT tenant_id, connector_id
                      FROM measurement_connectors
                     WHERE status = 'active'
                       AND connector_type = ANY($1::text[])
                       AND (next_sync_at IS NULL OR next_sync_at <= $2)
                       AND (sync_lease_until IS NULL OR sync_lease_until <= $2)
                     ORDER BY next_sync_at ASC NULLS FIRST
                     LIMIT $4
                     FOR UPDATE SKIP LOCKED
                )
                UPDATE measurement_connectors AS c
                   SET sync_lease_until = $3
                  FROM due
                 WHERE c.tenant_id = due.tenant_id AND c.connector_id = due.connector_id
                RETURNING c.*
                """,
                list(connector_types), now, lease_until, limit,
            )
        claimed = [_normalize(dict(r)) for r in rows]
        for row in claimed:
            row["connector_id"] = str(row["connector_id"])
            for field in ("config", "cursor_state"):  # asyncpg returns JSONB as text
                if isinstance(row.get(field), str):
                    row[field] = json.loads(row[field])
        return claimed

    async def finish_claimed_sync(
        self,
        claimed: dict[str, Any],
        *,
        success: bool,
        cursor_state: dict[str, Any],
        health_status: str,
        health_message: Optional[str],
        next_sync_at: datetime,
    ) -> bool:
        """Give back a claimed connector and record how its sync went.

        Returns False, leaving cursor, health and schedule alone, when a sync was
        requested or the source was re-credentialed since the claim (either moves
        ``next_sync_at``), or when the lease ran out and another worker took it.
        The sync that is then due covers the same window.
        """
        now = datetime.now(timezone.utc)
        tenant_id, connector_id = claimed["tenant_id"], claimed["connector_id"]
        pool = await self._pool()
        if pool is None:
            record = _local_connectors.get(f"{tenant_id}:{connector_id}")
            if record is None or record.get("sync_lease_until") != claimed["sync_lease_until"]:
                return False
            record["sync_lease_until"] = None
            if record.get("next_sync_at") != claimed["next_sync_at"]:
                return False
            record["cursor_state"] = dict(cursor_state)
            record["health_status"] = health_status
            record["health_message"] = health_message
            record["next_sync_at"] = next_sync_at.isoformat()
            record["last_sync_at"] = record["updated_at"] = now.isoformat()
            record["sync_run_count"] = int(record.get("sync_run_count") or 0) + 1
            if success:
                record["last_success_at"] = now.isoformat()
            else:
                record["error_count"] = int(record.get("error_count") or 0) + 1
            return True

        lease_until = datetime.fromisoformat(claimed["sync_lease_until"])
        scheduled = claimed["next_sync_at"] and datetime.fromisoformat(claimed["next_sync_at"])
        key = (tenant_id, UUID(connector_id), lease_until)
        async with pool.acquire() as conn:
            result = await conn.execute(
                """
                UPDATE measurement_connectors
                   SET cursor_state = $5::jsonb, health_status = $6, health_message = $7,
                       next_sync_at = $8, last_sync_at = $9, updated_at = $9,
                       sync_lease_until = NULL,
                       sync_run_count = sync_run_count + 1,
                       last_success_at = CASE WHEN $10 THEN $9 ELSE last_success_at END,
                       error_count = error_count + CASE WHEN $10 THEN 0 ELSE 1 END
                 WHERE tenant_id = $1 AND connector_id = $2 AND sync_lease_until = $3
                   AND next_sync_at IS NOT DISTINCT FROM $4
                """,
                *key, scheduled, json.dumps(cursor_state), health_status, health_message,
                next_sync_at, now, success,
            )
            if result.split()[-1] != "0":
                return True
            await conn.execute(
                "UPDATE measurement_connectors SET sync_lease_until = NULL "
                "WHERE tenant_id = $1 AND connector_id = $2 AND sync_lease_until = $3",
                *key,
            )
        return False
