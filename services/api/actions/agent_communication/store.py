"""Governed storage for agent communication (WO-15 3.1 / 3.7a).

Two tenant-owned tables, kept apart so metadata and bodies have separate access:

* ``agent_communication_observations`` — the contract observation, its
  structural fingerprint, the crosswalk resolution and the tenant surface.
  Readable with ``agent_behavior``. First write wins per observation id.
* ``agent_communication_payloads`` — the captured body, one row per
  observation, readable only through the audited ``agent_payload`` open.

Both are erased by the ``agent_communication_records`` DSR component.
"""
from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any, Optional

from repositories.repos import BaseRepository
from shared.agent_communication.contracts import (
    CONTRACT_VERSION,
    CommunicationObservation,
    StructuralFingerprint,
)


def _digest(*parts: str) -> str:
    material = json.dumps(list(parts), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:40]


def observation_row(
    obs: CommunicationObservation, *, fingerprint: Optional[StructuralFingerprint],
    resolution: dict[str, Any], tenant_surface: Optional[dict[str, Any]], payload_stored: bool,
    resource_operation: Optional[str] = None,
) -> dict[str, Any]:
    row = asdict(obs)
    row["occurred_at"] = obs.occurred_at.astimezone(timezone.utc).isoformat()
    row["recipients"] = list(obs.recipients)
    row["fingerprint"] = asdict(fingerprint) if fingerprint is not None else None
    row["resolution"] = resolution
    row["tenant_surface"] = tenant_surface
    row["declaration_claim_state"] = obs.declaration_claim_state
    row["payload_stored"] = payload_stored
    row["resource_operation"] = resource_operation
    row["contract_version"] = CONTRACT_VERSION
    row["captured_at"] = datetime.now(timezone.utc).isoformat()
    return row


class AgentCommunicationObservationRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("agent_communication_observations")

    @staticmethod
    def row_id(tenant_id: str, observation_id: str) -> str:
        return "acm_" + _digest(tenant_id, observation_id)

    async def save(self, row: dict[str, Any]) -> bool:
        """Store ``row``; False when this observation id was already stored (first write wins)."""
        tenant_id = row["tenant_id"]
        return await self.insert_if_absent(self.row_id(tenant_id, row["observation_id"]), dict(row), tenant_id)

    async def get(self, tenant_id: str, observation_id: str) -> Optional[dict[str, Any]]:
        row = await self.find_by_id(self.row_id(tenant_id, observation_id))
        return row if row and row.get("tenant_id") == tenant_id else None

    async def list_for_tenant(self, tenant_id: str, *, filters: Optional[dict[str, Any]] = None,
                              limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        query = {k: v for k, v in (filters or {}).items() if v not in (None, "")}
        query["tenant_id"] = tenant_id
        rows = await self.find_many(filters=query, limit=limit, offset=offset,
                                    sort_by="occurred_at", sort_order="desc")
        return [r for r in rows if r.get("tenant_id") == tenant_id]


class AgentCommunicationPayloadRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("agent_communication_payloads")

    @staticmethod
    def row_id(tenant_id: str, observation_id: str) -> str:
        return "acp_" + _digest(tenant_id, observation_id)

    async def save(self, obs: CommunicationObservation, payload: bytes) -> bool:
        row = {
            "tenant_id": obs.tenant_id,
            "observation_id": obs.observation_id,
            "payload_digest": obs.payload_digest,
            "length_bytes": len(payload),
            "encoding": "base64",
            "body": base64.b64encode(payload).decode("ascii"),
        }
        return await self.insert_if_absent(self.row_id(obs.tenant_id, obs.observation_id), row, obs.tenant_id)

    async def get_body(self, tenant_id: str, observation_id: str) -> Optional[bytes]:
        row = await self.find_by_id(self.row_id(tenant_id, observation_id))
        if not row or row.get("tenant_id") != tenant_id or not isinstance(row.get("body"), str):
            return None
        return base64.b64decode(row["body"])


__all__ = [
    "AgentCommunicationObservationRepository", "AgentCommunicationPayloadRepository", "observation_row",
]
