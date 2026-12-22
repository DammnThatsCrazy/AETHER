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
MAX_CAMPAIGN_SPEND_COVERAGE_ATTESTATIONS = 200  # page size
# Hard bound on one campaign's coverage read. A missing attestation can only
# make spend read as not covered, never as covered, so reading newest-first and
# stopping here stays honest; it just cannot vouch for windows past the bound.
MAX_CAMPAIGN_SPEND_COVERAGE_SCAN = 5000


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
        self, tenant_id: str, campaign_id: str, *, limit: int,
        max_rows: int = MAX_CAMPAIGN_SPEND_COVERAGE_SCAN,
    ) -> list[dict[str, Any]]:
        """Every attestation for the campaign, newest first, paged by ``limit``.

        Pages until a short page or ``max_rows``; a fixed first page would
        leave newly attested windows permanently unread once a campaign has
        more than one page of windows.
        """
        repo = self.for_tenant(tenant_id)
        out: list[dict[str, Any]] = []
        offset = 0
        page_size = max(1, limit)
        while offset < max_rows:
            rows = await repo.find_many(
                filters={"tenant_id": tenant_id, "campaign_id": campaign_id},
                limit=min(page_size, max_rows - offset),
                offset=offset,
                sort_by="created_at",
                sort_order="desc",
            )
            out.extend(
                row
                for row in rows
                if isinstance(row, dict)
                and row.get("tenant_id") == tenant_id
                and row.get("campaign_id") == campaign_id
            )
            if len(rows) < min(page_size, max_rows - offset):
                break
            offset += len(rows)
        return out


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
    "MAX_CAMPAIGN_SPEND_COVERAGE_SCAN",
    "SpendCoverageRepository",
    "attestation_id",
    "parse_bound",
]
