"""Origin stores: the full origin record beside its correlation observation,
and the tenant-declared account mappings that alone may bind a person."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Optional

from repositories.repos import BaseRepository
from shared.common.common import utc_now


def _digest(*parts: str) -> str:
    material = json.dumps(list(parts), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:40]


class OriginRecordRepository(BaseRepository):
    """One row per origin record (agent_origin_records)."""

    def __init__(self) -> None:
        super().__init__("agent_origin_records")

    @staticmethod
    def row_id(tenant_id: str, record_id: str) -> str:
        return "aor_" + _digest(tenant_id, record_id)

    async def create(self, tenant_id: str, row: dict[str, Any]) -> bool:
        """``False`` when the record ID already exists for this tenant."""
        return await self.insert_if_absent(self.row_id(tenant_id, row["record_id"]),
                                           {**row, "tenant_id": tenant_id}, tenant_id)

    async def get(self, tenant_id: str, record_id: str) -> Optional[dict[str, Any]]:
        row = await self.find_by_id(self.row_id(tenant_id, record_id))
        return row if row and row.get("tenant_id") == tenant_id else None

    async def mark_complete(self, tenant_id: str, row: dict[str, Any]) -> None:
        """Record that the row's keys are indexed and its observation correlated."""
        await self.insert(self.row_id(tenant_id, row["record_id"]), {**row, "tenant_id": tenant_id, "complete": True})


class OriginAccountMappingRepository(BaseRepository):
    """Admin-declared account mappings (agent_origin_account_mappings)."""

    def __init__(self) -> None:
        super().__init__("agent_origin_account_mappings")

    @staticmethod
    def row_id(tenant_id: str, mapping_ref: str) -> str:
        return "aom_" + _digest(tenant_id, mapping_ref)

    async def put(self, tenant_id: str, mapping_ref: str, *, principal_entity_id: str, issuer: str,
                  external_subject: str, declared_by: Optional[str]) -> dict[str, Any]:
        return await self.insert(self.row_id(tenant_id, mapping_ref), {
            "tenant_id": tenant_id, "mapping_ref": mapping_ref, "principal_entity_id": principal_entity_id,
            "issuer": issuer, "external_subject": external_subject, "declared_by": declared_by,
            "declared_at": utc_now().isoformat(),
        })

    async def get(self, tenant_id: str, mapping_ref: str) -> Optional[dict[str, Any]]:
        row = await self.find_by_id(self.row_id(tenant_id, mapping_ref))
        return row if row and row.get("tenant_id") == tenant_id else None

    async def delete_mapping(self, tenant_id: str, mapping_ref: str) -> bool:
        """``False`` when no such mapping exists for this tenant."""
        if await self.get(tenant_id, mapping_ref) is None:
            return False
        await self.delete(self.row_id(tenant_id, mapping_ref))
        return True

    async def list(self, tenant_id: str, limit: int = 200) -> list[dict[str, Any]]:
        rows = await self.find_many({"tenant_id": tenant_id}, limit=limit)
        return [r for r in rows if r.get("tenant_id") == tenant_id]
