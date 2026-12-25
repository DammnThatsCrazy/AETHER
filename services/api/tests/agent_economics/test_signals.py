"""Each signal fires on its threshold, and stays quiet just short of it."""
from __future__ import annotations

import json

import pytest

from intelligence.work_evidence.contracts import parse_time
from intelligence.work_evidence.economics.signals import KINDS, signals
from intelligence.work_evidence.economics.synthetic import CASES, day

from .conftest import cut_of, raw
from .test_accounts import link, mandate, row, spend

NOW = parse_time(day(40), "now")
GOOD = {"provider": {"healthy": True, "last_seen": day(39)}}


def seen(rows, feeds=None, now=NOW):
    return signals(cut_of(rows), now=now, feeds=feeds)


def kinds(rows, feeds=None):
    return [s["kind"] for s in seen(rows, feeds)]


def hire(op="op", **fields):
    out = spend(op, "ma", **{"line_kind": "hire", "supplier": "outside", "order": "o1", **fields})
    out.pop("category")
    return out


def order(**fields):
    return row("engagement", "o1", **{"buyer": "ma", "supplier": "outside", "ordered_at": day(9), **fields})


@pytest.mark.parametrize("case", CASES)
def test_the_synthetic_scenarios_raise_only_the_real_breach(case):
    found = seen(raw(case), now=parse_time(day(90), "now"))
    # When the agents hire each other in a loop, the audit job really does pass its whole limit.
    assert [(s["kind"], s["mandate"]) for s in found] == ([("limit_breach", "audit")] if case == "recycle" else [])


def payees(**fields):
    return [link("p1", "seller-1", "payout_beneficiary", valid_to=day(5)),
            link("p2", "seller-2", "payout_beneficiary", valid_from=day(5), **fields)]


def test_a_changed_payee_names_both_records():
    [found] = seen(payees())
    assert (found["kind"], found["first_seen"]) == ("changed_payee", day(5))
    assert [e["record_id"] for e in found["evidence"]] == ["p1", "p2"] and found["review"]


@pytest.mark.parametrize("rows", [
    payees(verification="claimed"), payees(proof="tenant_declared"), payees()[1:],
    [payees()[0], {**payees()[1], "valid_from": day(50)}],
    [payees()[0], {**payees()[1], "actor_ref": "seller-1"}],
])
def test_a_claimed_first_future_or_unchanged_payee_is_no_signal(rows):
    assert kinds(rows) == []


def test_a_new_signer_is_wider_authority_and_a_registry_entry_is_not():
    rows = [link("s1", "a", "signer"), link("s2", "b", "signer", valid_from=day(5))]
    [found] = seen(rows)
    assert found["kind"] == "wider_authority" and "Whether the earlier holder" in found["missing"][1]
    assert kinds([rows[0], {**rows[1], "proof": "registry_entry"}]) == []


REVOKED = mandate("ma", "a", revoked_at=day(8))


def test_a_cost_that_arose_after_the_revocation_is_reviewed():
    [found] = seen([REVOKED, spend("op", "ma", stage="incurred")])
    assert (found["kind"], found["state"], found["operation"]) == ("action_after_revocation", "review", "op")


def test_a_late_settlement_is_kept_apart_from_a_new_action():
    [found] = seen([REVOKED, spend("op", "ma")])
    assert found["state"] == "pending_settlement" and "settled late" in found["missing"][0]
    began = {**spend("op", "ma", at=day(7), stage="incurred"), "record_id": "began", "source_ref": "began"}
    assert kinds([REVOKED, spend("op", "ma"), began]) == []


def test_a_hire_is_dated_by_its_order():
    assert kinds([REVOKED, hire(), order(ordered_at=day(7))]) == []
    [found] = seen([REVOKED, hire(), order(ordered_at=day(9))])
    assert (found["state"], found["first_seen"]) == ("review", day(9))


@pytest.mark.parametrize("change", [{"stage": "denied"}, {"verification": "claimed"}, {"at": day(8)}])
def test_a_denial_a_claim_or_an_action_in_time_is_no_signal(change):
    assert kinds([REVOKED, spend("op", "ma", **{"stage": "incurred", **change})]) == []


def test_a_revoked_parent_ends_the_child_and_a_missing_parent_is_said():
    parent, child = mandate("top", "boss", revoked_at=day(8)), mandate("ma", "a", parent_mandate="top")
    [found] = seen([parent, child, spend("op", "ma", stage="incurred")])
    assert {"kind": "mandate", "record_id": "top"} in found["evidence"]
    [found] = seen([mandate("ma", "a", parent_mandate="lost", revoked_at=day(8)), spend("op", "ma", stage="incurred")])
    assert "The full chain of permissions above this one." in found["missing"]


def test_two_equal_charges_on_one_order_are_possible_duplicates():
    [found] = seen([mandate("ma", "a"), hire("one"), hire("two", at=day(11)), order()])
    assert (found["kind"], found["operation"], found["order"]) == ("possible_duplicate_charge", "two", "o1")
    assert found["missing"] == ["Whether the contract allows instalments or repeat charges."]


@pytest.mark.parametrize("change", [
    {"order": "o2"}, {"money": {"amount": "5", "asset": "USDC", "decimals": 6}}, {"supplier": "someone"},
    {"stage": "billed"}, {"operation": "one"},
])
def test_retries_instalments_and_other_orders_are_not_duplicates(change):
    second = {**hire("two", at=day(11)), **change}
    if change.get("operation"):
        second["at"] = hire("one")["at"]
    assert kinds([mandate("ma", "a"), hire("one"), second, order()]) == []


def test_paid_and_not_delivered_needs_a_passed_deadline_and_a_working_feed():
    rows = [mandate("ma", "a"), hire(), order(due_at=day(20))]
    [found] = seen(rows, GOOD)
    assert (found["kind"], found["order"], found["first_seen"]) == ("paid_not_delivered", "o1", day(20))
    for change in ({"due_at": day(41)}, {"delivered_at": day(21)}, {"acceptance": "accepted"},
                   {"verification": "claimed"}):
        assert kinds([*rows[:2], {**rows[2], **change}], GOOD) == []
    assert kinds([rows[0], hire(stage="billed"), rows[2]], GOOD) == []
    rows[2].pop("due_at")
    assert kinds(rows, GOOD) == []


@pytest.mark.parametrize("feeds, count", [
    (None, 1), ({"provider": {"healthy": True, "last_seen": day(19)}}, 1),
    ({"provider": {"healthy": False, "last_seen": day(39)}}, 2)])
def test_a_feed_that_may_be_down_gives_coverage_loss_instead(feeds, count):
    assert kinds([mandate("ma", "a"), hire(), order(due_at=day(20))], feeds) == ["coverage_loss"] * count


def sale(**fields):
    out = spend("in", "ma", **{"line_kind": "sale", "stage": "collected", "payer": "x", "relation": "unknown",
                               **fields})
    out.pop("category")
    return out


def test_income_with_no_supported_job_is_unexplained():
    owed = {**order(buyer="x", supplier="ma"), "verification": "verified"}
    assert kinds([mandate("ma", "a"), sale()]) == ["unexplained_income"]
    assert kinds([mandate("ma", "a"), sale(order="o1")]) == ["unexplained_income"]
    assert kinds([mandate("ma", "a"), sale(order="o1"), {**owed, "verification": "claimed"}]) == ["unexplained_income"]
    assert kinds([mandate("ma", "a"), sale(order="o1"), owed]) == []
    assert kinds([mandate("ma", "a"), sale(verification="claimed")]) == []


def test_a_fully_refunded_sale_is_not_paid_and_undelivered():
    owed = order(buyer="x", supplier="ma", due_at=day(20))
    back = spend("back", "ma", at=day(12), line_kind="refund", stage="collected", original="in")
    back.pop("category")
    assert kinds([mandate("ma", "a"), sale(order="o1"), owed], GOOD) == ["paid_not_delivered"]
    assert kinds([mandate("ma", "a"), sale(order="o1"), owed, back], GOOD) == []


def test_an_unhealthy_feed_and_an_expired_credential_are_coverage_loss():
    rows = [mandate("ma", "a", credential_expires_at=day(12)), mandate("mb", "b", credential_expires_at=day(12),
                                                                       revoked_at=day(11))]
    found = seen(rows, {"chain": {"healthy": False, "last_seen": day(3)},
                        "other": {"healthy": False, "last_seen": None}})
    assert [(s["kind"], s["source_system"], s["mandate"], s["first_seen"]) for s in found] == [
        ("coverage_loss", "chain", None, day(3)), ("coverage_loss", "provider", "ma", day(12)),
        ("coverage_loss", "other", None, day(40))]


def test_every_signal_is_complete_and_calls_nothing_fraud():
    rows = [REVOKED, *payees(), hire("one"), hire("two", at=day(11)), order(due_at=day(20)), sale(order=None)]
    rows[-1].pop("order")
    found = seen(rows)
    assert found == seen(rows[::-1]) and "fraud" not in json.dumps(found).lower()
    for s in found:
        assert s["kind"] in KINDS and s["evidence"] and s["missing"] and s["review"] and s["first_seen"]


def test_equal_charges_written_with_other_decimals_are_still_equal():
    one, two = hire("one"), hire("two", at=day(11))
    wide = {**two["money"], "amount": two["money"]["amount"] + "00", "decimals": two["money"]["decimals"] + 2}
    assert kinds([mandate("ma", "a"), one, {**two, "money": wide}, order()]) == ["possible_duplicate_charge"]


def test_a_bill_does_not_date_the_action_behind_it():
    reports = [{**hire(stage=stage, at=day(at)), "record_id": stage, "source_ref": stage}
               for stage, at in (("billed", 10), ("settled", 20))]
    assert kinds([REVOKED, *reports, order(ordered_at=day(7), delivered_at=day(9))]) == []
    [found] = seen([REVOKED, *reports])
    assert found["state"] == "pending_settlement"
