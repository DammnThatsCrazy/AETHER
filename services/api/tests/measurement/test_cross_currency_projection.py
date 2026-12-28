"""Every fiat pair the snapshot supports, through both writers and reporting reads."""
from decimal import Decimal, ROUND_HALF_UP
from itertools import product
from unittest.mock import AsyncMock

import pytest

from journeys.campaign.attribution_reader import _normalized
from journeys.campaign.campaign360_provider import _conversion_monetary_state, _normalized_spend_amount
from journeys.measurement.repositories import conversion_repo, spend_repo
from value.value.fx_provider import _SNAPSHOT_RATES

RATES = {"USD": Decimal(1), **_SNAPSHOT_RATES}


@pytest.mark.asyncio
@pytest.mark.parametrize("native,target", product(sorted(RATES), repeat=2))
async def test_consistent_currency_basis(native, target, monkeypatch):
    for module in (conversion_repo, spend_repo):
        monkeypatch.setattr(module, "get_pool", AsyncMock(return_value=None))
        monkeypatch.setattr(module, "_local_store", {})
    base = dict(tenant_id="t", normalized_currency=target)
    amount = "100.00000000"
    conversion = await conversion_repo.ConversionRepository().upsert(
        dict(base, currency=native, gross_value=amount, deduplication_key="order"))
    spend = await spend_repo.SpendRepository().upsert(
        dict(base, billing_currency=native, total_cost=amount, media_spend=amount, idempotency_key="spend"))
    expected = Decimal(amount) * (RATES[native] / RATES[target]).quantize(Decimal("1e-8"), rounding=ROUND_HALF_UP)
    assert conversion_repo.normalized_money(conversion, "gross_value") == expected
    assert spend_repo.normalized_spend_amount(spend) == expected
    assert _normalized_spend_amount(spend) == (expected, target)
    assert _conversion_monetary_state(conversion) == "normalized"
    assert Decimal(_normalized(conversion, "gross_value", target)) == expected
    if native != target:
        for row in (spend, conversion):
            row["provenance"]["fx_conversion"]["base_currency"] = "ZZZ"
        assert _conversion_monetary_state(conversion) == "unpriced"
        assert _normalized_spend_amount(spend) is None
        assert conversion_repo.normalized_money(conversion, "gross_value") is None
        assert spend_repo.normalized_spend_amount(spend) is None
