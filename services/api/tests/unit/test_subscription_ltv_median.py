"""Cohort median LTV is the true median: an even cohort averages its middle pair."""

from __future__ import annotations

import asyncio
from decimal import Decimal

from journeys.measurement.engine.subscription_ltv import SubscriptionLTVService


class _Conversions:
    def __init__(self, rows: list[dict]) -> None:
        self._rows = rows

    async def list_by_tenant(self, tenant_id: str, **_kwargs) -> list[dict]:
        return self._rows


def test_even_cohort_median_ltv_averages_the_middle_pair():
    ltv = {"s1": "10", "s2": "20", "s3": "30", "s4": "40"}
    service = SubscriptionLTVService.__new__(SubscriptionLTVService)
    service._conv_repo = _Conversions([
        {"conversion_type": "subscription_started", "subscription_id": sid} for sid in ltv
    ])

    async def _compute_ltv(tenant_id: str, subscription_id: str) -> dict:
        return {"total_net_value": ltv[subscription_id], "renewal_count": 0}

    service.compute_ltv = _compute_ltv  # type: ignore[method-assign]
    result = asyncio.run(service.compute_cohort_ltv("t1", "2026-11"))

    # 25, not the upper-middle 30.
    assert Decimal(result["median_ltv"]) == Decimal("25")
    assert result["cohort_size"] == 4
