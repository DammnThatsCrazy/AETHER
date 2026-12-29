"""Offline sensitivity study for independently approved and observed work destinations.

No production scoring or synthetic certification. The partial-observation and
misleading-evidence variants replay exactly the same principals and labels.
"""
from __future__ import annotations

import json
import random
from collections import defaultdict
from typing import NamedTuple

import numpy as np

import lineage_review_benchmark as bench
from lineage_followup import frozen_review
from lineage_review_samples import TENANT, cohort

# Six independent batches per workload. The operating rule is fixed before testing.
WORKLOADS = {"validation": 91001, "shift": 92001}
BATCH_SIZE = 8000
VARIANTS = ("sustained", "rotating", "intermittent", "outage", "stale", "unrelated")


class Order(NamedTuple):
    """One principal's approved order with an optional independently observed receipt."""
    key: int
    hour: int
    approved: int
    received: int | None


def review(orders: list[Order]) -> bool | None:
    """Return an offline review decision, or defer to the existing alert.

    Retries of the same order add no votes. Conflicting observations, scant
    receipt coverage and activity in just one hour cannot clear an alert.
    """
    unique = {}
    for order in orders:
        if unique.setdefault(order.key, order) != order:
            return None
    observed = [o for o in unique.values() if o.received is not None]
    if (len(observed) < 10 or len(observed) * 2 < len(unique)
            or len({o.hour for o in observed}) < 2):
        return None
    destinations = defaultdict(list)
    mismatches = 0
    for order in observed:
        if order.received != order.approved:
            destinations[order.received].append(order.hour)
            mismatches += 1
    # Repeated redirection to one destination, or widespread discrepancies
    # even when each order goes to a different destination.
    repeated = any(len(hours) >= 3 and min(hours) != max(hours) for hours in destinations.values())
    widespread = (mismatches >= 5 and 100 * mismatches >= 15 * len(observed)
                  and len({h for hours in destinations.values() for h in hours}) >= 2)
    return repeated or widespread


class Routing:
    """Simulate receipts as the actor performs work, before any scoring.

    The simulator assigns an actor strategy at the original intent draw.
    All variants share the same routing noise, loss and work orders.
    Only matched order observations leave this simulator.
    """

    def __init__(self, principal: str, divert: bool):
        self.rng = random.Random("orders-v1/" + principal)
        self.receiver = self.rng.randrange(64)
        self.offline = self.rng.random() < .20
        self.stale = self.rng.random() < .05
        self.divert = divert
        self.streams = {k: [] for k in VARIANTS}

    def observe(self, hour: int):
        key = len(self.streams["sustained"])
        intended, alternative = self.rng.randrange(64), self.rng.randrange(64)
        ordinary = alternative if self.rng.random() < .02 else intended
        action = self.rng.random()
        present = self.rng.random() < .90
        redirect = self.divert and action < .25
        actual = self.receiver if redirect else ordinary
        # After a batch reroute, a stale approval feed can mimic diversion.
        for name, target in (
            ("sustained", actual),
            ("rotating", alternative if redirect else ordinary),
            ("intermittent", self.receiver if self.divert and action < .05 else ordinary),
            ("outage", None if self.offline else actual),
            ("stale", self.receiver if self.stale else actual),
            ("unrelated", ordinary),
        ):
            self.streams[name].append(Order(key, hour, intended, target if present else None))


def _measure(data, decisions):
    """Keep deferred cases in all denominators, and never withdraw direct evidence."""
    deferred = np.asarray([v is None for v in decisions])
    candidate = np.where(deferred, data.policy, np.asarray(decisions, dtype=bool)) | data.protected
    counts = bench._comparison(data, candidate)
    return dict(**counts, deferred=int(deferred.sum()),
                belowBothUpperBounds=bool(counts["fpr"]["wilson95"][1] < .10
                                          and counts["fnr"]["wilson95"][1] < .02
                                          and counts["lostProtectedAlerts"] == 0))


def evaluate(batches, predict, seen):
    """Compare v6, the frozen first decision, and the alternative receipt channels."""
    labels, policies, protected, baseline = [], [], [], []
    decisions = {k: [] for k in VARIANTS}
    for rows in batches:
        group, _ = bench._partition(rows, TENANT, "seeded", seen, set(), None)
        if group.excluded:
            raise ValueError("invalid simulation row")
        labels.append(group.y)
        policies.append(group.policy)
        protected.append(group.protected)
        baseline.append(predict(group))
        for row in rows:
            for name in VARIANTS:
                decisions[name].append(review(row["orders"][name]))

    y, keep = np.concatenate(labels), np.concatenate(protected)
    comparison = Comparison(y, np.concatenate(baseline), keep)
    return dict(subjects=len(y), v6=bench._counts(y, np.concatenate(policies)),
                prior=bench._counts(y, comparison.policy), protected=bench._counts(y, keep),
                variants={k: _measure(comparison, values) for k, values in decisions.items()})


class Comparison(NamedTuple):
    y: np.ndarray
    policy: np.ndarray
    protected: np.ndarray
    excluded: int = 0


def sample():
    seen = set()
    predict = frozen_review(seen)
    results = {}
    for mode, start in WORKLOADS.items():
        batches = (cohort(mode, BATCH_SIZE, seed=seed, routing_factory=Routing)
                   for seed in range(start, start + 6))
        results[mode] = evaluate(batches, predict, seen)
    return dict(source="seeded", published=False, certified=False, baseline="dispersionReview",
                results=results)


if __name__ == "__main__":
    print(json.dumps(sample(), sort_keys=True, allow_nan=False))
