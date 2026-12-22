"""Aggregation algebra.

Every metric definition declares how it aggregates. This module names the legal
aggregations and provides guarded implementations of the ones that are commonly
gotten wrong — so a rate is aggregated as a ratio-of-sums, not an average of
per-row rates, and balance/TVL snapshots are never summed through time.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Optional, Sequence

from shared.computation.errors import AggregationError


def _num(value: object) -> Optional[Decimal]:
    """Lenient numeric parse for aggregation of counts/weights.

    Unlike money-grade :func:`shared.computation.types.to_decimal` (which rejects
    binary floats to protect monetary math), aggregation legitimately combines
    float weights (e.g. attribution credit) and counts, so floats are accepted
    here via ``str()`` to avoid binary artifacts. Bad/absent input still yields
    ``None`` (never silently 0).
    """
    if value is None or isinstance(value, bool):
        return None
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return d if d.is_finite() else None


class AggregationType(str, Enum):
    SUM = "sum"
    COUNT = "count"
    DISTINCT_COUNT = "distinct_count"
    MIN = "min"
    MAX = "max"
    FIRST = "first"
    LAST = "last"
    TIME_WEIGHTED_AVERAGE = "time_weighted_average"
    WEIGHTED_AVERAGE = "weighted_average"
    RATIO_OF_SUMS = "ratio_of_sums"
    DISTRIBUTION_MERGE = "distribution_merge"
    QUANTILE_SKETCH = "quantile_sketch"
    SET_UNION = "set_union"
    NON_AGGREGATABLE = "non_aggregatable"
    CUSTOM = "custom"


AGGREGATION_TYPES: tuple[str, ...] = tuple(a.value for a in AggregationType)


@dataclass(frozen=True)
class RatioAggregate:
    """A ratio-of-sums with its coverage: which aligned records it rests on."""

    value: Optional[float]
    status: str  # "available" | "partial" | "missing_inputs"
    included: int
    excluded: int


def ratio_of_sums_detailed(
    numerators: Sequence[object], denominators: Sequence[object]
) -> RatioAggregate:
    """sum(numerators) / sum(denominators) over aligned records, with coverage.

    Records are paired by position. A record missing either side is excluded
    from both sums (summing the sides independently would divide numbers from
    different populations) and counted, so a partial aggregate says so.
    """
    if len(numerators) != len(denominators):
        raise AggregationError("ratio_of_sums: numerators and denominators differ in length")
    num = Decimal("0")
    den = Decimal("0")
    included = excluded = 0
    for n, m in zip(numerators, denominators):
        dn, dm = _num(n), _num(m)
        if dn is None or dm is None:
            excluded += 1
            continue
        num += dn
        den += dm
        included += 1
    if den == 0:
        return RatioAggregate(None, "missing_inputs", included, excluded)
    return RatioAggregate(float(num / den), "partial" if excluded else "available", included, excluded)


def ratio_of_sums(
    numerators: Sequence[object], denominators: Sequence[object]
) -> Optional[float]:
    """Correct rate aggregation: sum(numerators) / sum(denominators).

    Returns ``None`` (never 0) when the summed denominator is undefined/zero, and
    when any record is missing a side: a partial aggregate is not this rate. Use
    :func:`ratio_of_sums_detailed` to report a partial value with its coverage.
    """
    result = ratio_of_sums_detailed(numerators, denominators)
    return result.value if result.status == "available" else None


def weighted_average(
    values: Sequence[object], weights: Sequence[object]
) -> Optional[float]:
    """Weighted mean; ``None`` when total weight is 0. Never an average of averages."""
    if len(values) != len(weights):
        raise AggregationError("weighted_average: values and weights differ in length")
    total_w = Decimal("0")
    acc = Decimal("0")
    for v, w in zip(values, weights):
        dv = _num(v)
        dw = _num(w)
        if dv is None or dw is None:
            # A missing component makes the mean partial; it is not this mean.
            return None
        acc += dv * dw
        total_w += dw
    if total_w == 0:
        return None
    return float(acc / total_w)


def sum_money(amounts: Sequence[object], currencies: Sequence[str]) -> Decimal:
    """Sum monetary amounts only when they share ONE currency.

    Raises rather than silently producing a meaningless mixed-currency scalar.
    """
    distinct = {c for c in currencies if c}
    if len(distinct) > 1:
        raise AggregationError(
            f"refusing to raw-sum mixed currencies {sorted(distinct)}; "
            "group by currency or value to a reporting currency first"
        )
    total = Decimal("0")
    missing = 0
    for a in amounts:
        d = _num(a)
        if d is None:
            missing += 1
            continue
        total += d
    if missing:
        raise AggregationError(
            f"refusing to sum money with {missing} missing or unparseable amount(s); "
            "an unpriced amount is unknown, not zero"
        )
    return total


def reject_snapshot_sum(reason: str = "balance/TVL") -> None:
    """Explicitly refuse to sum point-in-time snapshots through time."""
    raise AggregationError(
        f"refusing to sum {reason} snapshots through time; use LAST/time-weighted"
    )


__all__ = [
    "AggregationType",
    "AGGREGATION_TYPES",
    "RatioAggregate",
    "ratio_of_sums",
    "ratio_of_sums_detailed",
    "weighted_average",
    "sum_money",
    "reject_snapshot_sum",
]
