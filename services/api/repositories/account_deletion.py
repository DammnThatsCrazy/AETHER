"""Durable repositories for account deletion and detached legal retention."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from repositories.repos import BaseRepository
from repositories.typed_repo import TypedTableRepository
from shared.common.all_rows import ALL_ROWS


class AccountDeletionWorkflowRepository(TypedTableRepository):
    """PostgreSQL-backed workflow state with an idempotent tenant key."""

    table_name = "account_deletion_workflows"
    instant_columns = frozenset({"recovery_until"})
    columns = (
        "id", "tenant_id", "requested_at", "recovery_until", "status",
        "actor_id", "actor_type", "reauth_evidence", "idempotency_key",
        "storage_results", "retry_count", "completed_at", "failed_at",
        "cancelled_at", "erasure_manifest", "created_at", "updated_at",
    )
    jsonb_columns = frozenset({"reauth_evidence", "storage_results", "erasure_manifest"})
    conflict_key = ("tenant_id", "idempotency_key")

    async def find_by_request_id(self, request_id: str) -> Optional[dict]:
        return await self.find_one({"id": request_id})

    async def find_by_tenant(self, tenant_id: str) -> list[dict]:
        return await self.find_many({"tenant_id": tenant_id}, limit=ALL_ROWS)

    async def find_by_idempotency(self, tenant_id: str, idempotency_key: str) -> Optional[dict]:
        return await self.find_one({"tenant_id": tenant_id, "idempotency_key": idempotency_key})

    async def find_open(self) -> list[dict]:
        """Every deletion that is neither finished nor cancelled, oldest first."""
        rows: list[dict] = []
        for status in ("recovery", "failed", "processing"):
            page: list[dict] = []
            while batch := await self.find_many({"status": status}, limit=200, offset=len(page)):
                page += batch
            rows += page
        return sorted(rows, key=lambda row: str(row.get("requested_at")))

    async def claim(self, request_id: str, *, stalled_before: datetime) -> bool:
        """Start processing, once: two workers never run the same deletion.

        A run that stopped writing progress before ``stalled_before`` died, and
        may be taken over.
        """
        pool = await self._pool()
        if pool is None:
            for row in self._rows:
                if row.get("id") == request_id and row.get("status") in {"recovery", "failed"}:
                    row.update(status="processing", retry_count=int(row.get("retry_count") or 0) + 1)
                    return True
            return False
        return await pool.fetchval(
            f"UPDATE {self.table_name} SET status = 'processing', retry_count = retry_count + 1, "
            "updated_at = now() WHERE id = $1 AND (status IN ('recovery', 'failed') "
            "OR (status = 'processing' AND updated_at < $2)) RETURNING true",
            request_id, stalled_before,
        ) is True

    async def update_request(self, request_id: str, changes: dict[str, Any]) -> bool:
        return await self.update_by_key({"id": request_id}, changes)


class DetachedRetentionStubRepository(BaseRepository):
    """Minimal non-operational stubs for legally retained billing/audit facts."""

    def __init__(self) -> None:
        super().__init__("account_retention_stubs")
