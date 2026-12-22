"""Fidelity defects found by the accuracy audit; each test failed before its fix.

1. Fractional (allocated) credit was truncated into the Wilson interval, so the
   interval described a different number than the displayed rate.
2. A bounded rate above its declared range was still ``available``.
3. Canonical money lost precision through a binary float.
4. Partial aggregates (a missing numerator or denominator) looked complete.
5. Two different populations were both called "Conversion Rate".
"""
from __future__ import annotations

from decimal import Decimal

import pytest

from shared.computation import AggregationError
from shared.computation.aggregation import (
    ratio_of_sums,
    ratio_of_sums_detailed,
    sum_money,
    weighted_average,
)
from shared.computation.context import ComputationContext
from shared.computation.registry import get_definition, list_definitions
from shared.computation.result import ResultStatus
from shared.computation.runtime import money_result, rate_result
from shared.computation.serialization import result_to_wire
from shared.measurement.compute import rate_result as measurement_rate_result

CTX = ComputationContext(tenant_id="t-fidelity")
CONV = get_definition("campaign.conversion_rate")


# 1 ─ fractional credit and the interval ─────────────────────────────────────

def test_fractional_credit_keeps_its_value_and_gets_no_binomial_interval():
    result = rate_result(CONV, CTX, numerator="1.5", denominator=30)
    assert result.status is ResultStatus.AVAILABLE
    assert result.value == pytest.approx(0.05)
    # A Wilson interval needs whole successes and trials; allocated credit has none.
    assert result.uncertainty is None
    reasons = [d.reason for d in result.quality.dimensions if d.reason]
    assert any("allocated" in reason for reason in reasons)


def test_whole_counts_still_get_a_wilson_interval_around_the_displayed_rate():
    result = rate_result(CONV, CTX, numerator=3, denominator=60)
    assert result.uncertainty is not None
    assert result.uncertainty.point == pytest.approx(result.value)
    assert result.uncertainty.lower <= result.value <= result.uncertainty.upper


def test_measurement_rate_keeps_fractional_credit_too():
    value, state, uncertainty, _ = measurement_rate_result(1.5, 30, metric_name="conversion_rate")
    assert value == pytest.approx(0.05)
    assert uncertainty is None
    value, _, uncertainty, _ = measurement_rate_result(3, 60, metric_name="conversion_rate")
    assert value == pytest.approx(0.05) and uncertainty is not None


# 2 ─ bounded rates outside their range ──────────────────────────────────────

def test_a_rate_above_its_declared_range_is_conflicted_not_available():
    result = rate_result(CONV, CTX, numerator=31, denominator=30)
    assert result.status is ResultStatus.CONFLICTED
    assert result.value is None
    assert result.numerator == "31" and result.denominator == "30"
    validity = [d for d in result.quality.dimensions if d.name.value == "validity"]
    assert validity and "outside" in validity[0].reason


def test_measurement_rate_above_range_is_degraded_without_a_value():
    value, state, uncertainty, detail = measurement_rate_result(31, 30, metric_name="conversion_rate")
    assert value is None and uncertainty is None
    assert state.value == "degraded"
    assert "outside" in detail["reason"]


# 3 ─ money precision ────────────────────────────────────────────────────────

def test_money_keeps_an_exact_decimal_amount_on_the_wire():
    result = money_result(get_definition("campaign.media_spend"), CTX,
                          amount="9007199254740993.01", currency="USD")
    assert result.amount == "9007199254740993.01"
    wire = result_to_wire(result)
    assert wire["amount"] == "9007199254740993.01"
    assert wire["presentation"]["display_amount"] == "9007199254740993.01"
    assert Decimal(wire["amount"]) == Decimal("9007199254740993.01")


# 4 ─ partial aggregates ─────────────────────────────────────────────────────

def test_ratio_of_sums_refuses_a_partial_aggregate_and_the_detail_says_why():
    assert ratio_of_sums([None, 5], [10, 10]) is None
    detail = ratio_of_sums_detailed([None, 5], [10, 10])
    assert detail.status == "partial"
    assert detail.value == pytest.approx(0.5)  # over the complete pairs only
    assert (detail.included, detail.excluded) == (1, 1)
    complete = ratio_of_sums_detailed([2, 5], [10, 10])
    assert complete.status == "available" and complete.value == pytest.approx(0.35)
    assert ratio_of_sums([2, 5], [10, 10]) == pytest.approx(0.35)


def test_ratio_of_sums_requires_aligned_inputs():
    with pytest.raises(AggregationError):
        ratio_of_sums([1, 2, 3], [10, 10])


def test_weighted_average_and_money_sum_refuse_missing_components():
    assert weighted_average([1.0, None], [1, 1]) is None
    with pytest.raises(AggregationError):
        sum_money(["10.00", None], ["USD", "USD"])
    assert sum_money(["10.00", "2.50"], ["USD", "USD"]) == Decimal("12.50")


# 5 ─ one name, one population ───────────────────────────────────────────────

def test_the_two_conversion_rates_name_their_populations():
    journey = get_definition("measurement.conversion_rate")
    campaign = get_definition("campaign.conversion_rate")
    assert journey.display_name != campaign.display_name
    assert journey.population == "journeys"
    assert campaign.population == "eligible_clicks"


def test_a_shared_display_name_means_the_same_kind_of_number():
    """Two active definitions may share a name only with the same type and population."""
    seen: dict[str, tuple] = {}
    for definition in list_definitions():
        if definition.lifecycle_state.value != "active":
            continue
        meaning = (definition.output_type, definition.unit, definition.population)
        other = seen.setdefault(definition.display_name, (meaning, definition.definition_id))
        assert other[0] == meaning, (definition.display_name, other[1], definition.definition_id)


def test_attributed_conversions_are_fractional_everywhere():
    for did in ("measurement.attributed_conversions", "campaign.attributed_conversions"):
        assert get_definition(did).output_type.value == "fractional_count", did
