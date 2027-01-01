"""Governed storage for agent communication (WO-15 3.1 / 3.7a).

Two tenant-owned tables, kept apart so metadata and bodies have separate access:

* ``agent_communication_observations`` — the contract observation, its
  structural fingerprint, the crosswalk resolution and the tenant surface.
  Readable with ``agent_behavior``. First write wins per observation id.
* ``agent_communication_payloads`` — the captured body, one row per
  observation, readable only through the audited ``agent_payload`` open.
* ``agent_communication_interpretations`` — labelled interpretations from
  structural analysis (3.5), each citing the observations it rests on, with
  the review verdicts people gave it (3.7b).
* ``agent_communication_analyses`` — the latest structural analysis per
  tenant: swarms, dark channels, language mix and contact assessments.

All are erased by the ``agent_communication_records`` DSR component.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any, Iterable, Optional

from repositories.repos import BaseRepository
from shared.common.all_rows import ALL_ROWS, allows_all_rows
from shared.agent_communication.contracts import (
    CONTRACT_VERSION,
    REVIEW_VERDICTS,
    CommunicationObservation,
    StructuralFingerprint,
)


def _digest(*parts: str) -> str:
    material = json.dumps(list(parts), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:40]


def observation_row(
    obs: CommunicationObservation, *, fingerprint: Optional[StructuralFingerprint],
    resolution: dict[str, Any], tenant_surface: Optional[dict[str, Any]], payload_stored: bool,
    resource_operation: Optional[str] = None, covert_signals: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    row = asdict(obs)
    row["occurred_at"] = obs.occurred_at.astimezone(timezone.utc).isoformat()
    row["recipients"] = list(obs.recipients)
    row["fingerprint"] = asdict(fingerprint) if fingerprint is not None else None
    row["resolution"] = resolution
    # Canonical Agents denormalized from the resolution so 360 reads can filter exactly.
    sender = resolution.get("sender") or {}
    row["sender_agent_entity_id"] = (sender.get("canonical_agent_entity_id")
                                     if sender.get("status") == "resolved" else None)
    row["recipient_agent_entity_ids"] = sorted({
        r["canonical_agent_entity_id"] for r in resolution.get("recipients") or []
        if r.get("status") == "resolved" and r.get("canonical_agent_entity_id")})
    row["tenant_surface"] = tenant_surface
    row["declaration_claim_state"] = obs.declaration_claim_state
    row["payload_stored"] = payload_stored
    row["resource_operation"] = resource_operation
    row["covert_signals"] = covert_signals or None
    row["contract_version"] = CONTRACT_VERSION
    row["captured_at"] = datetime.now(timezone.utc).isoformat()
    return row


_FILTER_KEY = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]{0,63}")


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

    @allows_all_rows
    async def list_for_tenant(self, tenant_id: str, *, filters: Optional[dict[str, Any]] = None,
                              limit: int = 100, offset: int = 0,
                              since: Optional[str] = None, sort_order: str = "desc") -> list[dict[str, Any]]:
        """Messages by **event time** (``occurred_at``, then id), newest first
        unless ``sort_order`` is ``"asc"``.

        ``find_many`` sorts PostgreSQL rows only by insertion timestamps, which
        after delayed or replayed ingestion would return the most recently
        stored rows rather than the newest messages, so this query orders by
        the stored ``occurred_at`` itself. Every row holds it as a UTC ISO-8601
        string, whose text order is its time order. ``since`` keeps only
        messages at or after that UTC ISO instant, before the limit applies.
        """
        query = {k: v for k, v in (filters or {}).items() if v not in (None, "")}
        for key in query:
            if not _FILTER_KEY.fullmatch(key) or key == "tenant_id":
                raise ValueError(f"invalid filter key: {key!r}")
        pool = await self._ensure_pool()
        if pool is None:
            rows = [r for r in self._store.values() if r.get("tenant_id") == tenant_id
                    and all(str(r.get(k)) == str(v) for k, v in query.items())
                    and (since is None or str(r.get("occurred_at") or "") >= since)]
            rows.sort(key=lambda r: (str(r.get("occurred_at") or ""), str(r.get("id") or "")),
                      reverse=sort_order != "asc")
            return [dict(r) for r in rows[offset: offset + limit]]
        await self._ensure_table()
        conditions = ["tenant_id = $1"]
        params: list[Any] = [tenant_id]
        for key, value in query.items():
            params.append(str(value))
            conditions.append(f"data->>'{key}' = ${len(params)}")
        if since is not None:
            params.append(since)
            conditions.append(f"data->>'occurred_at' >= ${len(params)}")
        params += [max(0, int(limit)), max(0, int(offset))]
        direction = "ASC NULLS FIRST" if sort_order == "asc" else "DESC NULLS LAST"
        records = await pool.fetch(
            f"SELECT data FROM {self.table_name} WHERE {' AND '.join(conditions)} "
            f"ORDER BY data->>'occurred_at' {direction}, id {direction} "
            f"LIMIT ${len(params) - 1} OFFSET ${len(params)}", *params)
        rows = [json.loads(r["data"]) if isinstance(r["data"], str) else dict(r["data"]) for r in records]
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


    async def delete_body(self, tenant_id: str, observation_id: str) -> bool:
        row = await self.find_by_id(self.row_id(tenant_id, observation_id))
        if not row or row.get("tenant_id") != tenant_id:
            return False
        return await self.delete(self.row_id(tenant_id, observation_id))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ReviewError(ValueError):
    pass


class AgentCommunicationInterpretationRepository(BaseRepository):
    """Interpretations from structural analysis and the verdicts people gave them.

    A re-analysis refreshes the statement, confidence and evidence but never
    drops a review: verdicts are the input to the next run's calibration."""

    def __init__(self) -> None:
        super().__init__("agent_communication_interpretations")

    @staticmethod
    def row_id(tenant_id: str, interpretation_id: str) -> str:
        return "acr_" + _digest(tenant_id, interpretation_id)

    async def get(self, tenant_id: str, interpretation_id: str) -> Optional[dict[str, Any]]:
        row = await self.find_by_id(self.row_id(tenant_id, interpretation_id))
        return row if row and row.get("tenant_id") == tenant_id else None

    async def save_all(self, tenant_id: str, items: Iterable[dict[str, Any]], *, run_id: str) -> int:
        saved = 0
        for item in items:
            row = {**item, "tenant_id": tenant_id, "analysis_run_id": run_id, "updated_at": _now()}
            rid = self.row_id(tenant_id, item["interpretation_id"])
            if not await self.insert_if_absent(rid, {**row, "reviews": [], "review_state": "unreviewed",
                                                     "created_at": row["updated_at"]}, tenant_id):
                await self.update(rid, row)
            saved += 1
        return saved

    async def for_observation(self, tenant_id: str, observation_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        rows = await self.find_many(filters={"tenant_id": tenant_id}, limit=ALL_ROWS)
        return [r for r in rows if r.get("tenant_id") == tenant_id
                and observation_id in (r.get("lineage_refs") or r.get("evidence_refs") or [])][:limit]

    @allows_all_rows
    async def list_for_tenant(self, tenant_id: str, *, limit: int = ALL_ROWS) -> list[dict[str, Any]]:
        rows = await self.find_many(filters={"tenant_id": tenant_id}, limit=limit)
        return [r for r in rows if r.get("tenant_id") == tenant_id]

    async def review(self, tenant_id: str, interpretation_id: str, *, verdict: str, reviewer: str,
                     note: Optional[str] = None) -> dict[str, Any]:
        if verdict not in REVIEW_VERDICTS:
            raise ReviewError(f"verdict must be one of {list(REVIEW_VERDICTS)}")
        row = await self.get(tenant_id, interpretation_id)
        if row is None:
            raise LookupError(interpretation_id)
        review = {"verdict": verdict, "reviewer": reviewer, "reviewed_at": _now()}
        if note:
            review["note"] = note[:2_000]
        reviews = [*(row.get("reviews") or []), review][-50:]
        return await self.update(self.row_id(tenant_id, interpretation_id),
                                 {"reviews": reviews, "review_state": verdict})


class AgentCommunicationAnalysisRepository(BaseRepository):
    """The latest structural analysis per tenant (one row, replaced each run)."""

    def __init__(self) -> None:
        super().__init__("agent_communication_analyses")

    @staticmethod
    def row_id(tenant_id: str) -> str:
        return "aca_" + _digest(tenant_id)

    async def latest(self, tenant_id: str) -> Optional[dict[str, Any]]:
        row = await self.find_by_id(self.row_id(tenant_id))
        return row if row and row.get("tenant_id") == tenant_id else None

    async def replace(self, tenant_id: str, row: dict[str, Any]) -> dict[str, Any]:
        rid = self.row_id(tenant_id)
        data = {**row, "tenant_id": tenant_id, "updated_at": _now()}
        if not await self.insert_if_absent(rid, data, tenant_id):
            await self.update(rid, data)
        return data


__all__ = [
    "AgentCommunicationAnalysisRepository", "AgentCommunicationInterpretationRepository",
    "AgentCommunicationObservationRepository", "AgentCommunicationPayloadRepository", "ReviewError",
    "observation_row",
]
