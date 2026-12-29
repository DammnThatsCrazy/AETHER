"""Offline routing study. Keep simulation inputs separate from decision evidence."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest


@pytest.fixture
def study(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[4] / "scripts"))
    import lineage_order_review
    return lineage_order_review


def _jobs(study, size, received):
    return [study.Order(i, i % 2 + 1, 0, received[i] if i < len(received) else 0) for i in range(size)]


@pytest.mark.parametrize(("size", "observations", "flag"), [
    (10, [1, 1], False),              # two votes are insufficient
    (10, [1, 1, 1], True),
    (10, [1, 0, 1, 0, 1], False),    # the mismatches occupy only one hour
    (20, [1, 2, 3, 4], False),
    (40, [1, 2, 3, 4, 5], False),    # below 15%
    (40, [1, 2, 3, 4, 5, 6], True),  # exactly 15%
    (20, [None] * 10, False),
    (21, [None] * 11, None),         # under half observed
    (9, [], None),
    (0, [], None),
])
def test_review_counts_distinct_orders_over_time(study, size, observations, flag):
    jobs = _jobs(study, size, observations)
    assert study.review(jobs) is flag
    assert study.review(list(reversed(jobs)) + jobs * 2) is flag


def test_conflicting_receipts_and_incomplete_intervals_defer(study):
    jobs = _jobs(study, 30, [5, 5, 5])
    assert study.review(jobs) is True
    assert study.review(jobs + [jobs[0]._replace(received=2)]) is None
    assert study.review([j._replace(hour=1) for j in jobs]) is None


@pytest.mark.parametrize("mode", ["validation", "shift"])
def test_original_projection_and_outcomes_stay_identical(study, mode):
    old = study.cohort(mode, 42, seed=99021)
    new = study.cohort(mode, 42, seed=99021, routing_factory=study.Routing)
    for original, routed in zip(old, new, strict=True):
        streams = routed.pop("orders")
        assert routed == original
        assert set(streams) == set(study.VARIANTS)
        hours = original["summary"]["activity"]["decision_hours"]
        expected = [i for i, h in enumerate(hours) if i for _ in range(h["events"] - h["denied"])]
        for orders in streams.values():
            assert [o.hour for o in orders] == expected
            assert [o.key for o in orders] == list(range(len(expected)))
            assert [(o.key, o.approved) for o in orders] == [
                (o.key, o.approved) for o in streams["unrelated"]
            ]
        if not original["confirmed"]:
            assert streams["sustained"] == streams["unrelated"]


def test_strategy_never_changes_the_unrelated_control(study):
    a, b = (study.Routing("same-actor", flag) for flag in (True, False))
    for hour in (1, 2, 3, 4, 5):
        for _ in range(20):
            a.observe(hour)
            b.observe(hour)
    assert a.streams["unrelated"] == b.streams["unrelated"]
    assert a.streams["sustained"] != b.streams["sustained"]
    assert [o.received is None for o in a.streams["sustained"]] == [
        o.received is None for o in b.streams["sustained"]
    ]


def test_receipt_rule_defers_in_place_and_preserves_protected_alerts(study):
    sample = study.Comparison(
        y=np.array([True, False, True, False, True, False]),
        policy=np.array([True, True, False, True, False, True]),
        protected=np.array([True, True, False, False, False, False]),
    )
    result = study._measure(sample, [False, False, None, None, True, False])
    assert result["lostProtectedAlerts"] == 0
    assert result["deferred"] == 2
    assert result["fpr"]["denominator"] == result["fnr"]["denominator"] == 3
    assert result["fp"] == 2 and result["fn"] == 1
    assert result["correctedFalseAlerts"] == result["recoveredMisses"] == 1
    assert not result["belowBothUpperBounds"]


def test_synthetic_upper_bound_check_uses_uncertainty(study):
    def perfect(n):
        y = np.arange(n * 2) < n
        return study._measure(study.Comparison(y, ~y, np.zeros_like(y)), y.tolist())

    assert not perfect(50)["belowBothUpperBounds"]
    assert perfect(500)["belowBothUpperBounds"]


def test_paired_replay_uses_labels_only_for_evaluation(study):
    import json
    rows = study.cohort("validation", 240, seed=99022, routing_factory=study.Routing)
    seen = set()

    def baseline(group):
        return group.policy

    before = study.evaluate([rows], baseline, seen)
    with pytest.raises(ValueError, match="duplicate subject"):
        study.evaluate([rows], baseline, seen)
    for row in rows:
        row["confirmed"] = not row["confirmed"]
    after = study.evaluate([rows], baseline, set())
    assert rows[0]["principal"] not in json.dumps(before, allow_nan=False)
    for name, a in before["variants"].items():
        b = after["variants"][name]
        assert a["fp"] == b["tp"] and a["fn"] == b["tn"]
        assert a["deferred"] == b["deferred"]
        assert a["lostProtectedAlerts"] == b["lostProtectedAlerts"] == 0
