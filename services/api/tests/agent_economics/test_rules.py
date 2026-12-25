"""Looser spending rules: which changes count, which do not, and what the reader is told."""
from __future__ import annotations

import pytest

from intelligence.work_evidence.contracts import parse_time
from intelligence.work_evidence.economics.contracts import parse_record
from intelligence.work_evidence.economics.rules import looser, rule_changes, shown
from intelligence.work_evidence.economics.signals import signals

from .conftest import cut_of
from .test_accounts import day, mandate

NOW = parse_time(day(50), "now")


def usd(units: int, decimals: int = 2, asset: str = "USD") -> dict:
    return {"amount": str(units), "asset": asset, "decimals": decimals}


def of(**fields):
    return parse_record(mandate("ma", "a", **fields))


def stored(*bodies, start: int = 1, **row):
    """One revision per body, each learned ten days after the one before it."""
    return [{"kind": b["kind"], "natural_id": b["record_id"], "key": f"{b['kind']}|{b['record_id']}", "revision": i + 1,
             "state": "active", "recorded_at": day(start + 10 * i), "body": b, **row} for i, b in enumerate(bodies)]


@pytest.mark.parametrize(("old", "new", "codes"), [
    ({"cap": usd(100)}, {"cap": usd(200)}, ["total"]),
    ({"cap": usd(100)}, {}, ["total"]),
    ({"cap": usd(100)}, {"cap": usd(1000, 3)}, []),  # the same amount, written with more digits
    ({"cap": usd(200)}, {"cap": usd(100)}, []),
    ({}, {"cap": usd(100)}, []),  # a first limit is tighter than none
    ({"cap": usd(100)}, {"cap": usd(50, asset="EUR")}, ["total"]),  # cannot be shown to be as tight
    ({"per_purchase": usd(5)}, {"per_purchase": usd(6)}, ["per_purchase"]),
    ({"per_period": usd(100), "period_days": 30}, {"per_period": usd(100), "period_days": 30}, []),
    ({"per_period": usd(100), "period_days": 30}, {"per_period": usd(100), "period_days": 7}, ["per_period"]),
    ({"per_period": usd(100), "period_days": 30}, {"per_period": usd(20), "period_days": 7}, []),
    ({"per_period": usd(100), "period_days": 7}, {"per_period": usd(100), "period_days": 30}, []),
    ({"allowed_payees": ["x"]}, {"allowed_payees": ["x", "y"]}, ["payee"]),
    ({"allowed_payees": ["x", "y"]}, {"allowed_payees": ["y"]}, []),
    ({"allowed_networks": ["base"]}, {}, ["network"]),
    ({"approvals_needed": 2}, {"approvals_needed": 1}, ["approvals"]),
    ({"approvals_needed": 2}, {}, ["approvals"]),
    ({"approvals_needed": 1}, {"approvals_needed": 2}, []),
    ({"revoked_at": day(5)}, {}, ["restored"]),
    ({"parent_mandate": "top"}, {}, ["parent"]),
])
def test_only_a_change_that_is_not_as_tight_counts_as_looser(old, new, codes):
    assert list(looser(of(**old), of(**new))) == codes


def test_amounts_are_written_exactly():
    assert shown(of(cap=usd(1)).cap) == "0.01 USD"
    assert shown(of(cap=usd(1_500_000, 6, "USDC")).cap) == "1.50 USDC"
    assert shown(of(cap=usd(7, 0, "JPY")).cap) == "7 JPY"


def test_a_changed_permission_is_found_in_its_revisions_and_dated_by_when_it_was_learned():
    rows = stored(mandate("ma", "a", cap=usd(100), policy_version="v1"),
                  mandate("ma", "a", cap=usd(300), policy_version="v1"))
    [found] = rule_changes(rows, now=NOW)
    assert (found["mandate"], found["rules"], found["at"], found["new_version"]) == ("ma", ["total"], day(11), False)
    assert found["texts"] == ["The whole limit went from 1.00 USD to 3.00 USD."]
    assert rule_changes(rows, now=parse_time(day(5), "now")) == []  # nobody knew it then


def test_a_change_that_was_undone_or_a_permission_that_ended_raises_nothing():
    tight, loose = mandate("ma", "a", cap=usd(100)), mandate("ma", "a", cap=usd(300))
    assert rule_changes(stored(tight, loose, tight), now=NOW) == []
    assert rule_changes(stored(tight, {**loose, "revoked_at": day(20)}), now=NOW) == []


def test_a_claim_neither_sets_a_rule_nor_changes_one_and_a_withdrawn_record_says_nothing():
    tight, loose = mandate("ma", "a", cap=usd(100)), mandate("ma", "a", cap=usd(300))
    assert rule_changes(stored(tight, {**loose, "verification": "claimed"}), now=NOW) == []
    rows = stored(tight, loose)
    gone = {**rows[0], "revision": 3, "state": "withdrawn", "body": None}
    assert rule_changes([*rows, gone], now=NOW) == []


def test_a_new_permission_under_the_same_grant_is_compared_and_another_grant_is_not():
    old = mandate("m1", "a", grant_id="g", cap=usd(100), valid_to=day(10))
    new = mandate("m2", "a", grant_id="g", cap=usd(200), valid_from=day(10), policy_version="v2")
    [found] = rule_changes([*stored(old), *stored(new)], now=NOW)
    assert (found["mandate"], found["before"], found["new_version"]) == ("m2", "m1", True)
    for other in ({"grant_id": "h"}, {"actor_ref": "b"}):  # a likeness joins nothing
        assert rule_changes([*stored(old), *stored({**new, **other})], now=NOW) == []


def test_the_signal_escalates_only_a_change_without_a_new_rule_version():
    tight = mandate("ma", "a", cap=usd(100), policy_version="v1")
    for version, state in (("v1", "unexplained"), ("v2", "review")):
        rows = stored(tight, mandate("ma", "a", cap=usd(300), policy_version=version))
        [found] = signals(cut_of([rows[-1]["body"]]), now=NOW, history=rows)
        assert (found["kind"], found["state"], found["mandate"]) == ("looser_rules", state, "ma")
        assert found["missing"][0] == "Who approved the change."
