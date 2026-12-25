"""The two worked cases, checked against the replay rules they come from."""
from __future__ import annotations

from itertools import product

import pytest

from intelligence.work_evidence.economics.casebook import TOGGLES, cases, cross_chain_case, shared_wallet_case

DEFAULTS = {name: on for name, (_, on) in TOGGLES.items()}


def play(**change):
    return shared_wallet_case({**DEFAULTS, **change})


def test_the_default_evidence_gives_the_expense_to_one_run():
    found = play()
    assert found["amount"] == {"gross": "80000", "refund": "30000", "net": "50000", "asset": "USDC", "decimals": 6,
                               "receipts": ["F5", "L4"]}
    states = {k: found[k]["state"] for k in ("identity", "authority", "execution", "settlement", "delivery")}
    assert states == {"identity": "corroborated", "authority": "in_scope", "execution": "observed",
                      "settlement": "final", "delivery": "corroborated"}
    assert "Agent B receives no expense" in found["decision"]


def test_a_repeated_receipt_changes_no_conclusion():
    a, b = play(duplicate=True), play(duplicate=False)
    assert {**a, "evidence": None} == {**b, "evidence": None}


@pytest.mark.parametrize("change, part, state, decision", [
    ({"bind": False}, "identity", "unknown", "name no agent"),
    ({"sign": False}, "execution", "unknown", "name no agent"),
    ({"allow": False}, "authority", "unknown", "authority unknown"),
    ({"late": True}, "authority", "review", "grant mismatch"),
    ({"final": False}, "settlement", "unknown", "No net value"),
    ({"conflict": True}, "settlement", "disputed", "No net value"),
    ({"delivery": False}, "delivery", "unknown", "Assign this expense"),
])
def test_removing_one_record_changes_its_own_answer(change, part, state, decision):
    found = play(**change)
    assert found[part]["state"] == state and decision in found["decision"]


def test_no_combination_counts_money_without_a_clean_final_transfer():
    for values in product((False, True), repeat=len(TOGGLES)):
        has = dict(zip(TOGGLES, values, strict=True))
        amount = shared_wallet_case(has)["amount"]
        assert (amount is not None) == (has["final"] and not has["conflict"])
        if amount:
            assert int(amount["net"]) == (50_000 if has["refund"] else 80_000)


def test_missing_evidence_reads_as_absent_and_unknown_evidence_is_refused():
    assert shared_wallet_case({})["identity"]["state"] == "unknown"
    with pytest.raises(ValueError, match="unknown evidence: magic"):
        shared_wallet_case({"magic": True})


@pytest.mark.parametrize("status, state, paid", [
    ("PROCESSING", "pending", None), ("SUCCESS", "delivered", True), ("REFUNDED", "refunded", False),
    ("FAILED", "failed", False), ("KYT_BLOCKED", "held", False)])
def test_only_success_pays_the_merchant(status, state, paid):
    found = cross_chain_case(status)
    assert (found["state"], found["merchant_paid"]) == (state, paid)
    assert (found["paid_out"] is not None) == (status == "SUCCESS") and found["deposit"]["amount"] == "1005000"


def test_an_unknown_status_is_refused():
    with pytest.raises(ValueError, match="unknown route status"):
        cross_chain_case("success")


def test_the_page_can_draw_and_replay_both_cases_from_their_defaults():
    found = cases()
    shared_wallet_case({t["id"]: t["default"] for t in found["shared_wallet"]["toggles"]})
    assert cross_chain_case(found["cross_chain"]["default"])["state"] == "pending"
    assert len(found["cross_chain"]["statuses"]) == 5
