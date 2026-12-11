"""The cross-360 monetary/FX guard catches FX vocabulary, not funnel metrics."""

from __future__ import annotations

import pytest

from scripts import validate_cross360_monetary_fx as gate


def _flags(text: str) -> bool:
    return any(pattern.search(text) for pattern in gate._PATTERNS)


@pytest.mark.parametrize("text", [
    '"conversion_rate": None',
    "conversion_rate = conversions / entities",
    "summary.conversion_rate",
])
def test_funnel_conversion_rate_is_not_monetary(text):
    assert not _flags(text)


@pytest.mark.parametrize("text", [
    "fx_conversion = rates[pair]",
    "usd_conversion_rate = 1.08",
    "currency_conversion_rate",
    "conversion_rate_to_usd",
    "conversion_rates_from_eur",
    "exchange_rate",
    "fx_rate",
    "amount_usd = money(x)",
])
def test_fx_vocabulary_is_still_flagged(text):
    assert _flags(text)


def test_scanned_roots_are_clean():
    assert gate.scan() - gate._load(gate.ALLOWLIST) == set()
