"""Campaign reads over the canonical registry for former legacy-store readers.

The legacy JSONB ``CampaignRepository`` is retired once
``journeys.campaign.legacy_migration`` reports ``verified: true``. Every reader
that used it (campaign routes, command center, Noesis, semantic resolution,
analytics, mobile projections, demo seed) reads ``CampaignRegistryRepository``
through this module instead:

* :func:`registry_campaign_view` presents a registry row in the campaign API's
  shape (``campaign_id``, ``name``, ``channel``, ``status``, ``utm_params``,
  ``properties``...). Extra properties are also exposed at the top level, as the
  flat legacy rows did, without overriding a canonical field.
* :class:`CampaignRegistryReader` offers the small repository contract those
  readers relied on (``find_by_id`` / ``find_many`` / ``count`` / ``insert`` /
  ``delete``). Archived campaigns are not returned; ``delete`` archives, so
  touchpoints, conversions and attribution keep resolving the record.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from journeys.campaign.repository import (
    _LOCAL_CAMPAIGNS,
    CampaignRegistryRepository,
    _row_to_dict,
)
from shared.common.all_rows import ALL_ROWS

_CANONICAL_FIELDS = (
    "name", "channel", "status", "start_date", "end_date", "budget_usd",
    "utm_params", "properties", "campaign_id", "tenant_id", "origin",
    "created_at", "updated_at",
)


def _iso(value: Any) -> Any:
    return value.isoformat() if hasattr(value, "isoformat") else value


def _date_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    if hasattr(value, "date"):
        return value.date().isoformat()
    return str(value)[:10]


def registry_campaign_view(row: dict[str, Any]) -> dict[str, Any]:
    """Present a canonical registry campaign in the campaign API's shape."""
    properties = row.get("properties") or {}
    if isinstance(properties, str):
        properties = json.loads(properties or "{}")
    budget = row.get("budget_usd")
    extra = {k: v for k, v in properties.items() if k != "utm_params"}
    view = {
        "campaign_id": str(row["campaign_id"]),
        "tenant_id": row.get("tenant_id"),
        "name": row.get("display_name_override") or row.get("name"),
        "channel": row.get("channel"),
        "status": row.get("status"),
        "origin": row.get("origin"),
        "start_date": _date_text(row.get("start_at")),
        "end_date": _date_text(row.get("end_at")),
        "budget_usd": float(budget) if budget is not None else None,
        "utm_params": properties.get("utm_params") or {},
        "properties": extra,
        "created_at": _iso(row.get("created_at")),
        "updated_at": _iso(row.get("updated_at")),
    }
    for key, value in extra.items():
        view.setdefault(key, value)
    return view


def _uuid(value: Any) -> Optional[uuid.UUID]:
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return None


class CampaignRegistryReader:
    """Repository-shaped campaign reads and seed writes over the registry."""

    def __init__(self, repository: Optional[CampaignRegistryRepository] = None) -> None:
        self._repo = repository or CampaignRegistryRepository()

    async def _row_any_tenant(self, campaign_id: uuid.UUID) -> Optional[dict]:
        pool = await self._repo._acquire_pool()
        if pool is None:
            record = _LOCAL_CAMPAIGNS.get(str(campaign_id))
            return dict(record) if record else None
        row = await pool.fetchrow("SELECT * FROM campaigns WHERE campaign_id = $1", campaign_id)
        return _row_to_dict(row) if row else None

    async def find_by_id(
        self, campaign_id: Any, tenant_id: Optional[str] = None
    ) -> Optional[dict]:
        """A live campaign by id. Without ``tenant_id`` the owner is reported
        (``tenant_id`` in the view) so callers can enforce or detect scope."""
        canonical = _uuid(campaign_id)
        if canonical is None:
            return None
        if tenant_id:
            row = await self._repo.get_by_id(tenant_id, canonical)
            if not row or row.get("tenant_id") != tenant_id:
                return None
        else:
            row = await self._row_any_tenant(canonical)
        if not row or row.get("archived_at") is not None:
            return None
        return registry_campaign_view(row)

    async def find_many(
        self,
        filters: Optional[dict[str, Any]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict]:
        """Tenant-scoped campaigns; a filter without ``tenant_id`` returns none."""
        filters = dict(filters or {})
        tenant_id = filters.pop("tenant_id", None)
        if not tenant_id:
            return []
        rows = await self._repo.list_campaigns(
            str(tenant_id),
            status=filters.pop("status", None),
            origin=filters.pop("origin", None),
            limit=limit,
            offset=offset,
        )
        views = [registry_campaign_view(row) for row in rows]
        return [
            view for view in views
            if all(view.get(key) == value for key, value in filters.items())
        ]

    async def count(self, filters: Optional[dict[str, Any]] = None) -> int:
        return len(await self.find_many(filters, limit=ALL_ROWS))

    async def insert(self, campaign_id: Any, record: dict[str, Any]) -> dict:
        """Create a registry campaign with this id (demo seed)."""
        canonical = _uuid(campaign_id)
        if canonical is None:
            raise ValueError("registry campaigns need a UUID id")
        tenant_id = record.get("tenant_id")
        if not tenant_id:
            raise ValueError("registry campaigns need a tenant_id")
        # Seed, reset (archive), seed again derives the same id: the archived
        # row still holds the primary key, so restore the tenant's own record
        # instead of inserting over it. Another tenant's id is never taken.
        existing = await self._row_any_tenant(canonical)
        if existing:
            if existing.get("tenant_id") != str(tenant_id):
                raise ValueError("campaign id belongs to another tenant")
            restored = await self._repo.restore(str(tenant_id), canonical)
            return registry_campaign_view(restored or existing)
        properties = {
            key: value for key, value in record.items()
            if key not in _CANONICAL_FIELDS and key != "id"
        }
        if record.get("utm_params"):
            properties["utm_params"] = record["utm_params"]
        row = await self._repo.create(
            str(tenant_id),
            str(record.get("name") or "Untitled campaign"),
            channel=record.get("channel"),
            origin=str(record.get("origin") or "custom"),
            status=str(record.get("status") or "active"),
            properties=properties,
            campaign_id=canonical,
        )
        return registry_campaign_view(row)

    async def delete(self, campaign_id: Any) -> bool:
        """Archive (never hard-delete) a campaign."""
        canonical = _uuid(campaign_id)
        if canonical is None:
            return False
        row = await self._row_any_tenant(canonical)
        if not row:
            return False
        updated = await self._repo.update_metadata(
            row["tenant_id"], canonical, archived_at=datetime.now(timezone.utc)
        )
        return updated is not None
