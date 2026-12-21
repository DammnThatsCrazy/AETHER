"""``devices list``: one person's installations and their runtime evidence (Workstream E).

The inventory lists every installation registered for one principal in one
tenant, revoked ones included, and joins runtime evidence to each one by
exact installation ID only:

- ``reporter``: a client model-call report came from this installation;
- ``executor``: a server model-call fact ran on it;
- ``requester``: a server model-call fact was requested from it.

Coverage is ``with_evidence / eligible`` over installations that are not
revoked. When either side cannot be known (a source is down, or the list is
larger than one read can hold) the ratio is ``null``, never a guess.

No device name, push token, bundle identifier or other raw identifier is
returned.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any, Optional, Protocol

logger = logging.getLogger("aether.mobile.inventory")

MAX_INSTALLATIONS = 500
MAX_EVIDENCE_ROWS = 20000
DEFAULT_LIMIT = 50
MAX_LIMIT = 200
_CURSOR_PREFIX = "o:"


class DeviceInventorySources(Protocol):
    async def installations(self, tenant_id: str, principal_id: str) -> list[dict]: ...

    async def client_reports(self, tenant_id: str, start: str, end: str) -> list[dict]: ...

    async def model_calls(self, tenant_id: str, start: str, end: str) -> list[dict]: ...


class RepositoryDeviceInventorySources:
    async def installations(self, tenant_id: str, principal_id: str) -> list[dict]:
        from repositories.installation_repo import get_installation_repository

        return await get_installation_repository().list_for_principal(f"t:{tenant_id}", principal_id)

    async def client_reports(self, tenant_id: str, start: str, end: str) -> list[dict]:
        from ingestion.silver.projectors.ai_client_observation_projector import (
            AI_CLIENT_OBSERVATIONS_STORE,
        )
        from shared.store import get_store

        rows = await get_store(AI_CLIENT_OBSERVATIONS_STORE).find(tenant_id=tenant_id)
        return _in_window(rows, start, end)

    async def model_calls(self, tenant_id: str, start: str, end: str) -> list[dict]:
        from config.settings import settings
        from value.economic.ai_aggregation import list_facts

        if not settings.ai_economics.execution_facts_enabled:
            raise RuntimeError("ai_execution_facts_disabled")
        return _in_window(await list_facts(tenant_id), start, end)


def _instant(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _in_window(rows: list[dict], start: str, end: str) -> list[dict]:
    """Rows observed in ``[start, end)``, one more than the cap at most.

    The window comes before the cap, so old evidence cannot crowd out new."""
    start_at, end_at = _instant(start), _instant(end)
    if start_at is None or end_at is None:
        return []
    kept: list[dict] = []
    for row in rows:
        at = _instant(row.get("observed_at"))
        if at is not None and start_at <= at < end_at:
            kept.append(row)
            if len(kept) > MAX_EVIDENCE_ROWS:
                break
    return kept


def _parse_cursor(cursor: Optional[str]) -> int:
    if cursor is None:
        return 0
    if not cursor.startswith(_CURSOR_PREFIX) or not cursor[len(_CURSOR_PREFIX):].isdigit():
        raise ValueError("invalid cursor")
    return int(cursor[len(_CURSOR_PREFIX):])


class DeviceInventoryReader:
    def __init__(self, sources: Optional[DeviceInventorySources] = None) -> None:
        self._sources: DeviceInventorySources = sources or RepositoryDeviceInventorySources()

    async def list(
        self,
        tenant_id: str,
        principal_id: str,
        *,
        start: str,
        end: str,
        cursor: Optional[str] = None,
        limit: int = DEFAULT_LIMIT,
    ) -> dict[str, Any]:
        start_at, end_at = _instant(start), _instant(end)
        if start_at is None or end_at is None or not start_at < end_at:
            raise ValueError("start and end must be timezone-aware instants with start < end")
        offset = _parse_cursor(cursor)
        limit = max(1, min(int(limit), MAX_LIMIT))
        if not tenant_id or not principal_id:
            raise ValueError("tenant and principal are required")

        src = self._sources
        results = await asyncio.gather(
            src.installations(tenant_id, principal_id),
            src.client_reports(tenant_id, start, end),
            src.model_calls(tenant_id, start, end),
            return_exceptions=True,
        )
        for name, result in zip(("installations", "client_reports", "model_calls"), results):
            if isinstance(result, BaseException):
                logger.warning("device inventory source %s unavailable: %s", name, type(result).__name__)
        installs, reports, facts = results
        window = {"start": start, "end": end}
        if isinstance(installs, BaseException) or not isinstance(installs, list):
            return {
                "state": "unavailable",
                "devices": [],
                "coverage": {"with_evidence": None, "eligible": None, "ratio": None},
                "window": window,
                "next_cursor": None,
            }

        scope = f"t:{tenant_id}"
        installs = [
            r for r in installs if r.get("tenant_scope") == scope and r.get("principal_id") == principal_id
        ]
        truncated = len(installs) > MAX_INSTALLATIONS
        installs = sorted(installs, key=lambda r: (r.get("created_at") or "", r.get("id") or ""), reverse=True)
        installs = installs[:MAX_INSTALLATIONS]
        ids = {r["id"] for r in installs if r.get("id")}

        evidence_complete = True
        latest: dict[str, datetime] = {}
        latest_raw: dict[str, str] = {}
        roles: dict[str, set[str]] = {}

        def _note(installation_id: Any, role: str, row: dict) -> None:
            if not isinstance(installation_id, str) or installation_id not in ids:
                return
            at = _instant(row.get("observed_at"))
            if at is None or not (start_at <= at < end_at):
                return
            roles.setdefault(installation_id, set()).add(role)
            if installation_id not in latest or at > latest[installation_id]:
                latest[installation_id] = at
                latest_raw[installation_id] = row["observed_at"]

        for rows, pairs in (
            (reports, (("installation_id", "reporter"),)),
            (facts, (("executing_installation_id", "executor"), ("request_installation_id", "requester"))),
        ):
            if isinstance(rows, BaseException) or not isinstance(rows, list):
                evidence_complete = False
                continue
            if len(rows) > MAX_EVIDENCE_ROWS:
                evidence_complete = False  # what was read still counts; the ratio does not
            for row in rows[:MAX_EVIDENCE_ROWS]:
                if not isinstance(row, dict) or row.get("tenant_id") != tenant_id:
                    continue
                for field, role in pairs:
                    _note(row.get(field), role, row)

        devices = []
        for row in installs:
            iid = row["id"]
            gaps = [] if evidence_complete else ["evidence_partial"]
            devices.append(
                {
                    "installation_id": iid,
                    "platform": row.get("platform"),
                    "app_kind": row.get("app_kind"),
                    "environment": row.get("environment"),
                    "app_version": row.get("app_version"),
                    "roles": sorted(roles.get(iid, ())),
                    "registered_at": row.get("created_at"),
                    "last_evidence_at": latest_raw.get(iid),
                    "state": "revoked" if row.get("revoked_at") else "registered",
                    "gaps": gaps,
                }
            )

        eligible_rows = [d for d in devices if d["state"] != "revoked"]
        eligible: Optional[int] = None if truncated else len(eligible_rows)
        with_evidence: Optional[int] = (
            sum(1 for d in eligible_rows if d["last_evidence_at"]) if evidence_complete and not truncated else None
        )
        ratio = (
            round(with_evidence / eligible, 4)
            if eligible and with_evidence is not None
            else None
        )
        page = devices[offset: offset + limit]
        next_offset = offset + limit
        return {
            "state": "complete" if evidence_complete and not truncated else "partial",
            "devices": page,
            "coverage": {"with_evidence": with_evidence, "eligible": eligible, "ratio": ratio},
            "window": window,
            "next_cursor": f"{_CURSOR_PREFIX}{next_offset}" if next_offset < len(devices) else None,
        }
