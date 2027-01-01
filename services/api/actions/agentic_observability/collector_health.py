"""What a collector that runs at the tenant says about itself.

Aether cannot look at such a collector. It only sees the reports that arrive, so
a paused or failing one looks the same as a source where nothing happened. The
collector can therefore send its own checkpoint state. The source inventory
shows it beside the reports, as the collector's statement and with its time.

Only the newest statement per stream is kept. It holds no rows, no record ids
and no error text. Nothing is decided by it: rights, consent and the reports
themselves do not depend on it.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Annotated, Any

from fastapi import HTTPException
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool

from actions.agentic_observability.mcp_feed import _Name
from repositories.repos import BaseRepository

MAX_STREAMS = 1000
_Count = Annotated[int, Field(ge=0, le=10**12, strict=True)]


class CollectorStream(BaseModel):
    model_config = ConfigDict(extra="forbid")
    integration_id: _Name
    provider: _Name
    server_name: _Name
    tool_name: _Name
    state: str = Field(pattern=r"^[a-z][a-z_]{0,39}$")
    checked_at: AwareDatetime
    through: AwareDatetime | None = None
    target: AwareDatetime | None = None
    paused: StrictBool = False
    failures: _Count = 0
    late: _Count = 0
    corrected_records: _Count = 0
    new_source_fields: _Count = 0
    schema_breaks: _Count = 0
    mapping_version: str | None = Field(None, pattern=r"^[a-zA-Z0-9_.:-]{1,80}$")


class CollectorHealthReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tenant_id: str = Field(min_length=1, max_length=256)
    # After this long without a new statement the collector is shown as silent.
    expected_every_seconds: int = Field(86400, ge=60, le=31536000, strict=True)
    streams: list[CollectorStream] = Field(min_length=1, max_length=50)


class CollectorHealthRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("collector_health")

    async def all(self, tenant_id: str) -> list[dict[str, Any]]:
        return await self.find_many(filters={"tenant_id": tenant_id}, limit=MAX_STREAMS + 1)


async def record(tenant_id: str, report: CollectorHealthReport, *, now: datetime | None = None) -> int:
    """Keep the newest statement per stream. Returns how many were newer than the kept ones."""
    now, repository = now or datetime.now(timezone.utc), CollectorHealthRepository()
    held = {row["id"]: row for row in await repository.all(tenant_id)}
    rows: dict[str, CollectorStream] = {}
    for item in sorted(report.streams, key=lambda item: item.failures):  # Of two readers of one stream, the worse one.
        rows[":".join((tenant_id, item.integration_id, item.server_name, item.tool_name))] = item
    if len(held.keys() | rows.keys()) > MAX_STREAMS:
        raise HTTPException(status_code=422, detail="Too many collector streams. Remove the ones no longer used.")
    kept = 0
    for item in rows.values():
        if item.checked_at > now + timedelta(minutes=5):
            raise HTTPException(status_code=422, detail="checked_at is in the future")
    for key, item in rows.items():
        if key in held and datetime.fromisoformat(held[key]["checked_at"]) > item.checked_at:
            continue  # A delayed statement never replaces a newer one.
        await repository.insert(key, {
            **item.model_dump(mode="json"), "checked_at": item.checked_at.astimezone(timezone.utc).isoformat(),
            "tenant_id": tenant_id, "reported_at": now.isoformat(),
            "expected_every_seconds": report.expected_every_seconds})
        kept += 1
    return kept


async def forget(tenant_id: str, integration_id: str) -> int:
    """Remove the statements of a collector that was taken down. Its reports stay."""
    repository, removed = CollectorHealthRepository(), 0
    for row in await repository.all(tenant_id):
        if row["integration_id"] == integration_id:
            await repository.delete(row["id"])
            removed += 1
    return removed


def stated(row: dict[str, Any], now: datetime) -> dict[str, Any]:
    """One kept statement as the inventory shows it, with Aether's own view of its age."""
    silent = now - datetime.fromisoformat(row["reported_at"]) > timedelta(seconds=row["expected_every_seconds"])
    return {
        "said_by": "collector",
        "status": "silent" if silent else "paused" if row["paused"] else "failing" if row["failures"] else "ok",
        **{name: row.get(name) for name in (
            "state", "checked_at", "reported_at", "through", "target", "failures", "late", "corrected_records",
            "new_source_fields", "schema_breaks", "mapping_version")}}


def overall(statuses: list[str]) -> str:
    """One word for a collector: the first of these that any of its streams has."""
    for status in ("silent", "failing", "paused"):
        if status in statuses:
            return status
    return "reporting"


__all__ = ["CollectorHealthReport", "CollectorHealthRepository", "forget", "overall", "record", "stated"]
