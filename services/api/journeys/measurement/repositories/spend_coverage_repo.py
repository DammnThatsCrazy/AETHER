"""Spend coverage attestations: when a campaign's spend ledger is complete.

``spend_records`` rows are observations: their presence never proves a period's
campaign spend is complete. An importer that knows it has delivered the
campaign's complete spend across every platform for ``[covered_from,
covered_through)`` attests that window through ``POST /v1/spend/imports``. The
attestation is the spend ledger's coverage watermark: Campaign360 treats spend
as complete only inside an attested window.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any, Optional

from repositories.repos import TenantOwnedRepository

TABLE = "spend_coverage_attestations"
MAX_CAMPAIGN_SPEND_COVERAGE_ATTESTATIONS = 200


def attestation_id(
    tenant_id: str, campaign_id: str, covered_from: datetime, covered_through: datetime
) -> str:
    """Stable id: re-attesting the same window replaces the earlier record."""
    digest = hashlib.sha256(
        "\x1f".join(
            (tenant_id, campaign_id, covered_from.isoformat(), covered_through.isoformat())
        ).encode()
    ).hexdigest()[:32]
    return f"spend_cov_{digest}"


class SpendCoverageRepository(TenantOwnedRepository):
    """Campaign-wide spend coverage windows attested by the tenant's importer."""

    def __init__(self) -> None:
        super().__init__(TABLE)

    async def attest(
        self,
        tenant_id: str,
        campaign_id: str,
        *,
        covered_from: datetime,
        covered_through: datetime,
        source: str,
        spend_record_count: int,
    ) -> dict[str, Any]:
        if not tenant_id or not campaign_id:
            raise ValueError("spend coverage requires a tenant and a campaign")
        if covered_from.tzinfo is None or covered_through.tzinfo is None:
            raise ValueError("spend coverage bounds must carry a timezone")
        if covered_through <= covered_from:
            raise ValueError("covered_through must be after covered_from")
        record_id = attestation_id(tenant_id, campaign_id, covered_from, covered_through)
        return await self.upsert(
            record_id,
            {
                "tenant_id": tenant_id,
                "campaign_id": campaign_id,
                "covered_from": covered_from.astimezone(timezone.utc).isoformat(),
                "covered_through": covered_through.astimezone(timezone.utc).isoformat(),
                "scope": "campaign_all_platforms",
                "source": source,
                "spend_record_count": spend_record_count,
                "attested_at": datetime.now(timezone.utc).isoformat(),
            },
            tenant_id,
        )

    async def list_for_campaign(
        self, tenant_id: str, campaign_id: str, *, limit: int
    ) -> list[dict[str, Any]]:
        rows = await self.for_tenant(tenant_id).find_many(
            filters={"tenant_id": tenant_id, "campaign_id": campaign_id},
            limit=limit,
            sort_by="created_at",
            sort_order="asc",
        )
        return [
            row
            for row in rows
            if isinstance(row, dict)
            and row.get("tenant_id") == tenant_id
            and row.get("campaign_id") == campaign_id
        ]


def parse_bound(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    return parsed if parsed.tzinfo is not None else None


__all__ = [
    "MAX_CAMPAIGN_SPEND_COVERAGE_ATTESTATIONS",
    "SpendCoverageRepository",
    "attestation_id",
    "parse_bound",
]
