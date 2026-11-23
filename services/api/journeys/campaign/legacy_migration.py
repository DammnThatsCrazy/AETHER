"""One-time migration of legacy JSONB campaigns into the canonical registry.

Before tenant-created campaigns became canonical, ``POST /v1/campaigns`` wrote
``repositories.repos.CampaignRepository`` (a ``BaseRepository`` JSONB row).
This module copies every such row into ``CampaignRegistryRepository`` as a
Custom Campaign (origin ``custom``):

* a UUID legacy ``campaign_id`` is kept as the canonical id, so touchpoints,
  conversions and attribution credits that reference it keep resolving;
* any other legacy id gets a new UUID and is recorded in
  ``properties.legacy_campaign_id``;
* ``utm_params`` and any other legacy properties are preserved; name, channel,
  status, start/end dates and budget map onto registry columns.

It is idempotent: a row whose canonical id (or ``legacy_campaign_id``) is
already in the registry for the same tenant counts as ``already_present``.
The report's ``verified`` flag is true only when every legacy row is present
in the registry afterwards; the campaign routes no longer read the legacy
store, so run this before (or with) deploying that change:

    cd services/api && python -m journeys.campaign.legacy_migration [--tenant T]

``entrypoint.sh`` runs it right after ``alembic upgrade head`` whenever
``RUN_MIGRATIONS=1`` (the deploy-time migration task), and a run that is not
``verified`` exits non-zero so that task fails.

It never deletes legacy rows; retire the store once ``verified`` is true.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import uuid
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from shared.logger.logger import get_logger
from shared.temporal.instant import assume_utc

logger = get_logger("aether.campaign.legacy_migration")

_PAGE = 500
_REGISTRY_SCAN = 5000
_KNOWN_FIELDS = {
    "campaign_id", "tenant_id", "name", "channel", "status", "start_date", "end_date",
    "budget_usd", "utm_params", "properties", "created_at", "updated_at", "id",
}


def _uuid(value: Any) -> Optional[uuid.UUID]:
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return None


def _day(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else assume_utc(parsed)


def _decimal(value: Any) -> Optional[Decimal]:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _properties(row: dict[str, Any]) -> dict[str, Any]:
    extra = row.get("properties") or {}
    if isinstance(extra, str):
        extra = json.loads(extra or "{}")
    extra = dict(extra)
    for key, value in row.items():
        if key not in _KNOWN_FIELDS:
            extra.setdefault(key, value)
    extra["utm_params"] = row.get("utm_params") or {}
    return extra


async def _legacy_store_is_jsonb() -> bool:
    """Whether ``campaigns`` is still the legacy JSONB store.

    On a database provisioned by the migrations, ``campaigns`` is already the
    columnar registry table (``20260627_campaign_registry``) with no ``data``
    column: there is nothing left to migrate, and reading it as JSONB would
    fail and abort the deploy-time migration step. Without a pool (local
    in-memory) the legacy store is the separate in-memory repository.
    """
    from repositories.repos import get_pool

    pool = await get_pool()
    if pool is None:
        return True
    async with pool.acquire() as conn:
        has_data = await conn.fetchval(
            "SELECT EXISTS (SELECT 1 FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = 'campaigns' "
            "AND column_name = 'data')"
        )
    return bool(has_data)


async def _legacy_rows(tenant_id: Optional[str]) -> list[dict[str, Any]]:
    from repositories.repos import CampaignRepository

    if not await _legacy_store_is_jsonb():
        logger.info("legacy campaign migration: campaigns is already the registry table; nothing to migrate")
        return []

    legacy = CampaignRepository()
    filters = {"tenant_id": tenant_id} if tenant_id else {}
    rows: list[dict[str, Any]] = []
    offset = 0
    while True:
        page = await legacy.find_many(filters=filters, limit=_PAGE, offset=offset)
        rows.extend(page)
        if len(page) < _PAGE:
            return rows
        offset += _PAGE


async def _present(registry: Any, tenant_id: str, legacy_id: str) -> bool:
    canonical = _uuid(legacy_id)
    if canonical is not None:
        row = await registry.get_by_id(tenant_id, canonical)
        return bool(row and row.get("tenant_id") == tenant_id)
    for row in await registry.list_campaigns(tenant_id, limit=_REGISTRY_SCAN):
        props = row.get("properties") or {}
        if isinstance(props, str):
            props = json.loads(props or "{}")
        if props.get("legacy_campaign_id") == legacy_id:
            return True
    return False


async def migrate_legacy_campaigns(tenant_id: Optional[str] = None) -> dict[str, Any]:
    """Copy legacy campaigns into the registry; return verified counts."""
    from journeys.campaign.repository import CampaignRegistryRepository

    registry = CampaignRegistryRepository()
    rows = await _legacy_rows(tenant_id)
    migrated = already = 0
    failed: list[dict[str, str]] = []
    for row in rows:
        legacy_id = str(row.get("campaign_id") or row.get("id") or "")
        owner = str(row.get("tenant_id") or "")
        if not legacy_id or not owner or not row.get("name"):
            failed.append({"campaign_id": legacy_id, "reason": "missing_identity_or_name"})
            continue
        try:
            if await _present(registry, owner, legacy_id):
                already += 1
                continue
            canonical = _uuid(legacy_id)
            properties = _properties(row)
            if canonical is None:
                properties["legacy_campaign_id"] = legacy_id
            await registry.create(
                owner,
                str(row["name"]),
                channel=row.get("channel"),
                origin="custom",
                status=str(row.get("status") or "active"),
                start_at=_day(row.get("start_date")),
                end_at=_day(row.get("end_date")),
                budget_usd=_decimal(row.get("budget_usd")),
                properties=properties,
                campaign_id=canonical,
            )
            migrated += 1
        except Exception as exc:  # noqa: BLE001 — reported, never silently dropped
            failed.append({"campaign_id": legacy_id, "reason": type(exc).__name__})

    missing = 0
    for row in rows:
        legacy_id = str(row.get("campaign_id") or row.get("id") or "")
        owner = str(row.get("tenant_id") or "")
        if not legacy_id or not owner or not await _present(registry, owner, legacy_id):
            missing += 1
    report = {
        "tenant_id": tenant_id,
        "legacy_total": len(rows),
        "migrated": migrated,
        "already_present": already,
        "failed": failed,
        "missing_after": missing,
        "verified": missing == 0 and not failed,
    }
    logger.info("legacy campaign migration: %s", {k: v for k, v in report.items() if k != "failed"})
    return report


def main() -> None:  # pragma: no cover - operator entry point
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tenant", default=None, help="limit the migration to one tenant")
    args = parser.parse_args()
    report = asyncio.run(migrate_legacy_campaigns(args.tenant))
    print(json.dumps(report, default=str, indent=2))
    # A deploy-time run must not boot routes that no longer read the legacy
    # store while legacy rows are still missing from the registry.
    if not report.get("verified"):
        raise SystemExit(1)


if __name__ == "__main__":  # pragma: no cover
    main()
