"""Evaluate fan-out thresholds against adjudicated principals.

Reports what each candidate threshold would have done on real adjudications. It changes
nothing: a person reads the result and updates ``fanout.POLICY``. Below ``MIN_LABELS`` of
each class, results are marked insufficient and no threshold is recommended, because a
threshold fit to a handful of cases is a guess presented as a measurement.
"""
from __future__ import annotations

from math import isfinite
from typing import Any, Iterable

MIN_LABELS = 50
THRESHOLD_GRID: tuple[float, ...] = (0.01, 0.02, 0.05, 0.1, 0.2, 0.3, 0.5)
RATE_SIGNALS: tuple[str, ...] = ("authority_failure_rate", "out_of_scope_execution_rate")


def _peak_rate(signals: dict[str, Any]) -> float | None:
    values = [signals.get(name) for name in RATE_SIGNALS if signals.get(name) is not None]
    if not values or any(type(v) not in (float, int) or not isfinite(v) or not 0 <= v <= 1 for v in values):
        return None
    return max(values)


def evaluate(points: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Exclude unlabelled and unmeasurable observations from both denominators."""
    labeled = []
    excluded = 0
    for point in points:
        rate = _peak_rate(point.get("signals") or {})
        if rate is None or not isinstance(point.get("confirmed"), bool):
            excluded += 1
            continue
        labeled.append({"confirmed": point["confirmed"], "rate": rate})
    positives = sum(1 for point in labeled if point["confirmed"])
    negatives = len(labeled) - positives
    results = []
    for threshold in THRESHOLD_GRID:
        tp = fp = fn = 0
        for point in labeled:
            flagged = point["rate"] >= threshold
            if flagged and point["confirmed"]:
                tp += 1
            elif flagged:
                fp += 1
            elif point["confirmed"]:
                fn += 1
        precision = tp / (tp + fp) if tp + fp else None
        recall = tp / (tp + fn) if tp + fn else None
        f1 = 2 * precision * recall / (precision + recall) if precision and recall else None
        results.append({
            "threshold": threshold, "precision": precision, "recall": recall, "f1": f1,
            "true_negatives": negatives - fp,
            "false_positive_rate": fp / negatives if negatives else None,
            "false_negative_rate": fn / positives if positives else None,
            "true_positives": tp, "false_positives": fp, "false_negatives": fn,
        })
    sufficient = positives >= MIN_LABELS and negatives >= MIN_LABELS
    scored = [row for row in results if row["f1"] is not None]
    recommended = max(scored, key=lambda row: row["f1"])["threshold"] if sufficient and scored else None
    return {
        "excluded": excluded, "positives": positives, "negatives": negatives, "min_labels_per_class": MIN_LABELS,
        "sufficient": sufficient, "recommended_threshold": recommended, "results": results,
    }

def replay_periods(periods: Iterable[tuple[str, list[dict[str, Any]]]]) -> list[dict[str, Any]]:
    """Replay ordered adjudication cohorts at the fixed deployed rate threshold."""
    from intelligence.risk360.fanout import ELEVATED_RATE
    from shared.temporal.instant import parse_instant_strict

    result = []
    previous = None
    for timestamp, points in sorted(periods, key=lambda item: parse_instant_strict(item[0])):
        instant = parse_instant_strict(timestamp)
        if previous and previous[0] >= instant:
            raise ValueError("duplicate replay instant")
        report = evaluate(points)
        row = next(r for r in report["results"] if r["threshold"] == ELEVATED_RATE)
        rates = ("false_positive_rate", "false_negative_rate")
        result.append({
            "as_of": instant.isoformat(), "excluded": report["excluded"], "sufficient": report["sufficient"],
            "threshold": ELEVATED_RATE, **{key: row[key] for key in rates},
            "change": {key: row[key] - previous[1][key] if previous and row[key] is not None
                       and previous[1][key] is not None else None for key in rates},
        })
        previous = instant, row
    return result


def replay_policy(periods: Iterable[tuple[str, list[dict[str, Any]]]], *,
                  tenant_id: str, source: str) -> list[dict[str, Any]]:
    """Measure the deployed behavioral rule on one tenant and label source.

    Each cohort counts distinct principals once. Population, both rates and
    revocation counts must be observed. Variance uses sufficient earlier
    cohorts only, with equal weight per period and no threshold fitting.
    """
    from statistics import fmean, pvariance

    from intelligence.risk360.fanout import triggered_signals
    from shared.temporal.instant import parse_instant_strict

    if not tenant_id or not source:
        raise ValueError("tenant and label source required")
    history: dict[str, list[float]] = {"false_positive_rate": [], "false_negative_rate": []}
    rows = []
    for instant, points in sorted(((parse_instant_strict(at), pts) for at, pts in periods), key=lambda x: x[0]):
        if rows and instant.isoformat() == rows[-1]["as_of"]:
            raise ValueError("duplicate replay instant")
        counts = dict(tp=0, fp=0, tn=0, fn=0)
        seen = set()
        excluded = 0
        for point in points:
            if point.get("tenant_id") != tenant_id or point.get("source") != source:
                raise ValueError("mixed tenant or label source")
            principal = point.get("principal")
            if not isinstance(principal, str) or not principal.strip() or principal in seen:
                raise ValueError("missing or duplicate principal")
            seen.add(principal)
            signals = point.get("signals")
            agents, label = point.get("agent_count"), point.get("confirmed")
            if (not isinstance(signals, dict) or type(agents) is not int or agents < 0
                    or type(label) is not bool or any(signals.get(key) is None for key in RATE_SIGNALS)
                    or _peak_rate(signals) is None or type(signals.get("revoked_agent_activity")) is not int
                    or signals["revoked_agent_activity"] < 0):
                excluded += 1
                continue
            flagged = bool(triggered_signals(signals, agents))
            counts[("t" if flagged == label else "f") + ("p" if flagged else "n")] += 1
        positives, negatives = counts["tp"] + counts["fn"], counts["tn"] + counts["fp"]
        sufficient = min(positives, negatives) >= MIN_LABELS
        rates = {
            "false_positive_rate": counts["fp"] / negatives if negatives else None,
            "false_negative_rate": counts["fn"] / positives if positives else None,
        }
        baseline = {}
        for name, prior in history.items():
            baseline[name] = {"periods": len(prior), "mean": fmean(prior) if prior else None,
                              "variance": pvariance(prior) if len(prior) >= 2 else None}
            if sufficient:
                prior.append(rates[name])
        rows.append({"as_of": instant.isoformat(), "tenant_id": tenant_id, "source": source,
                     "positives": positives, "negatives": negatives, "excluded": excluded,
                     "sufficient": sufficient, **counts, **rates, "prior": baseline})
    return rows
