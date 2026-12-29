"""Measure a second review two hours later without rewriting the initial decision."""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, replace
from datetime import timedelta

import numpy as np

import lineage_review_benchmark as bench
from lineage_review_samples import ROBUST, TENANT, cohort
from shared.temporal.instant import parse_instant_strict

DELAY = timedelta(hours=2)
# The same persistence assumption applies to both classes. The stress group
# stops all transient bursts before the second observation.
SELECTION = ("selection", "shiftSelection", "resolvedSelection")
SAMPLES = {
    "fit": (("validation", 66101, 4000, .75), ("shift", 66201, 4000, .75),
            ("validation", 66301, 6000, .75), ("shift", 66401, 8000, .75)),
    "selection": (("validation", 67101, 12000, .75),),
    "shiftSelection": (("shift", 67201, 24000, .75),),
    "resolvedSelection": (("shift", 67301, 12000, 0),),
    "validation": (("validation", 78101, 16000, .75),),
    "shift": (("shift", 78201, 32000, .75),),
    "resolved": (("shift", 78301, 16000, 0),),
}


def sample():
    for name, specs in SAMPLES.items():
        yield name, [row for mode, seed, size, chance in specs
                     for row in cohort(mode, size, seed=seed, continuation=chance)]


def frozen_review(seen):
    """Rebuild the previous synthetic comparator on its original training subjects."""
    def load(name):
        if name in ROBUST:
            mode, seed, size = ROBUST[name]
            rows = cohort(mode, size, seed=seed)
        else:
            rows = cohort(name)
        return bench._partition(rows, TENANT, "seeded", seen, set(), None)[0]

    def eligible(data):
        return np.isfinite(data.x).all(axis=1) & ~data.protected & data.adverse

    fit, cal = load("fit"), load("calibration")
    _, estimate = bench._fit_scaled(fit, cal, eligible(fit), eligible(cal), fit.x.shape[1])
    if estimate is None:
        raise ValueError("inverted reference calibration")
    score = bench._fit_dispersion([load("selection"), load("shiftSelection")], eligible)

    def predict(data):
        mask = eligible(data)
        first = bench._apply_pair(data, mask, estimate, (.235, .54))
        return bench._apply_pair(replace(data, policy=first), mask, score, (.10, .31))

    return predict


def _consistent(first, second):
    """Check shared closed hours and allow the first open hour to finish."""
    a, b = first["activity"], second["activity"]
    old, new = a.get("decision_hours"), b.get("decision_hours")
    if not old or not new or len(new) <= 2:
        return False
    overlap = min(len(old), len(new) - 2)
    before, after = old[-overlap:], new[-overlap - 2:-2]
    if before[:-1] != after[:-1] or before[-1]["start"] != after[-1]["start"]:
        return False
    extra = after[-1]["events"] - before[-1]["events"]
    denied = after[-1]["denied"] - before[-1]["denied"]
    return (0 <= denied <= extra
            and b["event_count"] - a["event_count"] == extra + sum(h["events"] for h in new[-2:])
            and b["denied_event_count"] - a["denied_event_count"] == denied + sum(h["denied"] for h in new[-2:]))


@dataclass
class Review:
    y: np.ndarray
    policy: np.ndarray
    protected: np.ndarray
    excluded: int
    initial: np.ndarray
    latest: np.ndarray
    eligible: np.ndarray
    x: np.ndarray
    missing: int


def _features(first, later, mask):
    """Use disjoint recent windows. Never add lifetime counters or count overlapping hours twice."""
    prior_n, prior_d, n0, d0, agents0 = first.evidence[mask].T
    n1, d1, agents1 = later.evidence[mask, 2:].T
    total_n, total_d = n0 + n1, d0 + d1
    # Without identities we cannot tell if two isolated windows involved the same agent.
    concentrated = (agents0 <= 1) & (agents1 <= 1)
    isolated0 = (agents0 == 1) & (d0 >= 2)
    isolated1 = (agents1 == 1) & (d1 >= 2)
    spread0, spread1 = agents0 >= 2, agents1 >= 2

    def split(value):
        return value * concentrated, value * ~concentrated

    excess = bench._excess
    prior = excess(prior_n, prior_d)
    first_level = excess(n0, d0)
    return np.column_stack((
        prior_d, prior, np.maximum(0, prior), np.log1p(prior_d), concentrated,
        *split(total_d), *split(np.log1p(total_d)), *split(excess(total_n, total_d)),
        *split(np.log1p(total_n)), *split(np.log1p(prior_d)), *split(prior),
        *split(np.minimum(first_level, excess(n1, d1))),
        *split(np.maximum(0, excess(prior_n + total_n, prior_d + total_d))),
        *split(d0), *split(first_level), *split(np.log1p(d0)), *split(np.log1p(n0)),
        isolated0, isolated1, isolated0 & isolated1, spread0 & spread1,
        np.minimum(agents0, agents1), np.maximum(agents0, agents1),
        spread0 * d1, spread1 * d0, spread0 * np.log1p(d1), spread1 * np.log1p(d0),
        np.log1p(d0) * isolated1, np.log1p(d1) * isolated0,
    ))


def _group(rows, tenant, source, seen, outcomes, previous, predict):
    first, last = bench._partition(rows, tenant, source, seen, outcomes, previous)
    if first.excluded:
        raise ValueError("unusable initial observations")
    initial = predict(first)
    second_rows = []
    missing = 0
    for row in rows:
        start = parse_instant_strict(row["summary"]["disclosure"]["as_of"])
        if source == "adjudicated" and parse_instant_strict(row["adjudicatedAt"]) <= start + DELAY:
            raise ValueError("label predates review")
        later = row.get("followup")
        if later is None:
            # Preserve row alignment and denominator. This row cannot be scored.
            missing += 1
            second_rows.append(row)
            continue
        if parse_instant_strict(later["disclosure"]["as_of"]) != start + DELAY:
            raise ValueError("wrong follow-up time")
        second_rows.append({**row, "summary": later})
    later, _ = bench._partition(second_rows, tenant, source, set(), set(), None)
    if later.excluded:
        raise ValueError("unusable follow-up observations")
    aligned = np.array([r.get("followup") is not None and _consistent(r["summary"], r["followup"])
                        for r in rows])
    protected = first.protected | later.protected
    # Both sides of the comparison retain direct evidence visible by the review time.
    baseline = initial | protected
    usable = (aligned & ~protected & later.adverse
              & np.isfinite(first.evidence).all(axis=1) & np.isfinite(later.evidence).all(axis=1))
    latest = np.where(usable, predict(later), baseline) | protected
    # Silence in the second window cannot clear or create a review.
    usable &= later.evidence[:, 3] > 0
    features = _features(first, later, usable)
    x = np.full((len(rows), features.shape[1]), np.nan)
    x[usable] = features
    return Review(first.y, baseline, protected, 0, initial, latest, usable, x, missing), last


def compare(groups, tenant, source, *, reference=None, seen=None):
    """Train first, select on separate groups, then evaluate without revisiting cutoffs."""
    if source not in ("adjudicated", "seeded") or (reference is not None and source != "seeded"):
        raise ValueError("invalid benchmark source")
    tenant = bench._identifier(tenant)
    predict = reference if reference is not None else lambda data: data.policy
    subjects, outcomes = set(seen or ()), set()
    data = {}
    expected = iter(SAMPLES)
    fit_end = selection_end = None
    for name, rows in groups:
        if name != next(expected, None) or name is None:
            raise ValueError("unexpected partition order")
        previous = fit_end if name in SELECTION else selection_end
        group, last = _group(rows, tenant, source, subjects, outcomes, previous, predict)
        data[name] = group
        if name == "fit":
            fit_end = last
        elif name in SELECTION and last is not None:
            selection_end = max(last, selection_end or last)
    if set(SAMPLES) - data.keys():
        raise ValueError("all three test workloads required")
    fit = data.pop("fit")
    selection = [data.pop(k) for k in SELECTION]
    y = fit.y[fit.eligible]
    if min(y.sum(), (~y).sum()) < bench.MIN_LABELS:
        raise ValueError("insufficient eligible training subjects")
    weights = bench._fit(fit.x[fit.eligible], y)

    def score(group, mask):
        return bench._sigmoid(group.x[mask] @ weights[1:] + weights[0])

    paired = bench._paired_review(selection, data, lambda g: g.eligible, score)
    cohorts = {}
    for name, group in data.items():
        cohorts[name] = dict(initial=bench._counts(group.y, group.initial),
                             carryForward=bench._counts(group.y, group.policy),
                             latestOnly=bench._counts(group.y, group.latest),
                             missing=group.missing, deferred=int((~group.eligible).sum()),
                             newProtected=int((group.protected & ~group.initial).sum()))
    return dict(source=source, delayHours=2, certified=False, published=False, fitEligible=len(y),
                baseline="dispersionReview" if reference else "policy", cohorts=cohorts, followup=paired)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", action="store_true")
    args = parser.parse_args()
    try:
        if args.sample:
            prior = set()
            report = compare(sample(), TENANT, "seeded", reference=frozen_review(prior), seen=prior)
        else:
            bundle = json.load(sys.stdin)
            groups = ((name, bundle[name]) for name in SAMPLES)
            report = compare(groups, bundle["tenant"], bundle["source"])
        print(json.dumps(report, allow_nan=False, sort_keys=True))
    except (TypeError, ValueError, KeyError, IndexError, AttributeError, OverflowError, np.linalg.LinAlgError):
        sys.exit("Invalid follow-up input, insufficient labels or failed fit.")
