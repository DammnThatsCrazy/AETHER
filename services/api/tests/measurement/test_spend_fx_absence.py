"""Spend FX absence matches conversions (fidelity Phase 1): unknown is never parity."""
from __future__ import annotations

from decimal import Decimal

import pytest

from journeys.measurement.repositories import spend_repo as R


def _row(**kw):
    base = {"media_spend": "100", "billing_currency": "EUR", "normalized_currency": "USD"}
    return {**base, **kw}


def test_same_currency_is_exact_parity():
    assert R.normalized_spend_amount(_row(billing_currency="USD")) == Decimal("100")


def test_a_priced_foreign_row_converts_with_its_evidenced_rate():
    row = _row(exchange_rate="1.1", provenance={"fx_conversion": {"priced": True, "exchange_rate": "1.1"}})
    assert R.normalized_spend_amount(row) == Decimal("110.0")


@pytest.mark.parametrize("row", [
    _row(exchange_rate=None, provenance={"fx_conversion": {"priced": False}}),
    _row(exchange_rate="1.0"),  # legacy fabricated parity with no evidence
    _row(exchange_rate="1.2", provenance={"fx_conversion": {"priced": True, "exchange_rate": "1.1"}}),
    _row(media_spend=None),
])
def test_unpriced_mismatched_or_missing_spend_cannot_be_stated(row):
    assert R.normalized_spend_amount(row) is None


async def test_the_write_path_records_an_unknown_rate_as_null(monkeypatch):
    captured = {}

    def unpriced(src, norm):
        return {"unpriced": True, "exchange_rate": None, "conversion_source": None, "method": "none",
                "priced_at": None}
    monkeypatch.setattr(R, "_resolve_conversion_rate", unpriced)

    class _Pool:
        async def fetchrow(self, sql, *args):
            captured["args"] = args
            return None

        async def execute(self, *a, **k):
            return None

    async def pool(self):
        return _Pool()
    monkeypatch.setattr(R.SpendRepository, "_pool", pool)
    row = {"idempotency_key": "k1", "tenant_id": "t", "billing_currency": "EUR", "normalized_currency": "USD"}
    try:
        await R.SpendRepository().upsert(row)
    except Exception:  # the fake pool returns nothing; the row is what matters
        pass
    assert row["exchange_rate"] is None
    assert row["provenance"]["fx_conversion"]["priced"] is False


async def test_exploration_sums_normalized_spend_and_reports_unconverted_and_unavailable():
    from journeys.campaign.exploration import CampaignPopulationExplorer

    class _Spend:
        def __init__(self, rows=None, fail=False):
            self.rows, self.fail = rows or [], fail

        async def list_by_campaign(self, *a, **k):
            if self.fail:
                raise RuntimeError("down")
            return self.rows

    rows = [
        {"media_spend": "50", "billing_currency": "USD", "normalized_currency": "USD"},
        {"media_spend": "100", "billing_currency": "EUR", "normalized_currency": "USD", "exchange_rate": "1.1",
         "provenance": {"fx_conversion": {"priced": True, "exchange_rate": "1.1"}}},
        {"media_spend": "900", "billing_currency": "JPY", "normalized_currency": "USD", "exchange_rate": None,
         "provenance": {"fx_conversion": {"priced": False}}},
    ]
    service = CampaignPopulationExplorer(None, None, None, None, _Spend(rows))
    summary = await service._get_spend_summary("t", "c", None, None)  # noqa: SLF001
    assert summary["priced_subtotal_usd"] == pytest.approx(160.0)
    assert summary["total_spend_usd"] is None
    assert summary["unconverted_spend_records"] == 1 and summary["spend_state"] == "partial"
    down = CampaignPopulationExplorer(None, None, None, None, _Spend(fail=True))
    unavailable = await down._get_spend_summary("t", "c", None, None)  # noqa: SLF001
    assert unavailable["total_spend_usd"] is None and unavailable["spend_state"] == "unavailable"


async def test_all_unconverted_spend_is_unknown_not_zero():
    from journeys.campaign.exploration import CampaignPopulationExplorer

    class _Spend:
        async def list_by_campaign(self, *a, **k):
            return [{"media_spend": "900", "billing_currency": "JPY", "normalized_currency": "USD",
                     "exchange_rate": None, "provenance": {"fx_conversion": {"priced": False}}}]

    summary = await CampaignPopulationExplorer(None, None, None, None, _Spend())._get_spend_summary(  # noqa: SLF001
        "t", "c", None, None)
    assert summary["total_spend_usd"] is None
    assert summary["spend_state"] == "unavailable" and summary["unconverted_spend_records"] == 1
