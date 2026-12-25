"""Next best evidence: every what-if is checked by really sending the record."""
from __future__ import annotations

import pytest

from intelligence.work_evidence.economics import engine, synthetic
from intelligence.work_evidence.economics.gaps import next_evidence

from .conftest import cut_of, raw

GROUP = synthetic.GROUP


def _get(rows, record_id, kind="line"):
    return next(r for r in rows if r["kind"] == kind and r["record_id"] == record_id)


def _asks(rows, scope=GROUP, **options):
    return next_evidence(cut_of(rows), scope, **options)


def _becomes(ask):
    return {a["answer"]: a["becomes"] for a in ask["settles"]}


def _coverage(rows, scope=GROUP, period=2):
    return engine.project(cut_of(rows), [scope])["views"][scope]["periods"][period]["coverage"]


@pytest.mark.parametrize("case", ["baseline", "sponsor", "recycle", "shock", "refund"])
def test_a_settled_scope_needs_nothing(case):
    assert _asks(raw(case)) == []


def test_a_missing_bill_has_no_amount_and_shows_the_margin_behind_it():
    rows = raw("missing")
    ask, = _asks(rows)
    assert (ask["kind"], ask["mandate"], ask["period"]) == ("confirm_bills", "audit", 2)
    assert ask["amount_at_stake"] is None and ask["margin_so_far"] == "8000"
    assert _becomes(ask) == {"complete": "covered", "small_bill": "covered", "large_bill": "shortfall"}
    assert {a["limit"] for a in ask["settles"] if "limit" in a} == {"8000"} and ask["settles_period"] == "always"
    # Send the record for real: the bill at the limit is covered, one unit more is not.
    _get(rows, "audit-2", "coverage")["bills_complete"] = True
    assert _coverage(rows) == "covered"
    bill = {**_get(rows, "hosting-1"), "record_id": "late", "operation": "late", "source_ref": "late",
            "at": synthetic.day(65), "money": {"amount": "8000", "asset": "USD", "decimals": 2}}
    assert _coverage([*rows, bill]) == "covered"
    assert _coverage([*rows, {**bill, "money": {**bill["money"], "amount": "8001"}}]) == "shortfall"


def test_a_missing_receipt_can_lift_a_shortfall_only_when_it_is_large_enough():
    rows = raw("shock")
    _get(rows, "desk-2", "coverage")["receipts_complete"] = False
    ask, = _asks(rows)
    assert ask["kind"] == "confirm_receipts"
    assert _becomes(ask) == {"complete": "shortfall", "small_receipt": "shortfall", "large_receipt": "covered"}
    assert ask["settles"][2]["limit"] == "6000"


def test_one_statement_can_settle_bills_and_receipts_together():
    rows = [r for r in raw() if r["record_id"] != "desk-1"]
    ask, = _asks(rows)
    assert (ask["kind"], ask["period"]) == ("confirm_bills_and_receipts", 1)
    assert _becomes(ask)["complete"] == "covered" and _becomes(ask)["any_receipt"] == "covered"


def test_an_unknown_payer_is_settled_either_way():
    rows = raw("uncertain")
    asks = _asks(rows)
    assert [(a["payer"], a["period"], a["amount_at_stake"]["value"]) for a in asks] == [
        ("client-a", i, "12000") for i in range(3)]
    assert _becomes(asks[0]) == {"independent": "covered", "related": "shortfall"}


def test_a_claimed_sale_and_a_claimed_cost():
    rows = raw()
    _get(rows, "client-2")["verification"] = "claimed"
    ask, = _asks(rows)
    assert (ask["kind"], ask["operation"]) == ("prove_receipt", "client-2")
    assert _becomes(ask) == {"confirmed": "covered", "denied": "shortfall"}
    _get(rows, "client-2")["verification"] = "verified"
    _get(rows, "hosting-2")["verification"] = "claimed"
    ask, = _asks(rows)
    assert (ask["kind"], _becomes(ask)) == ("prove_cost", {"confirmed": "covered", "denied": "covered"})


def test_the_refund_of_an_unproven_sale_asks_for_the_sale():
    rows = raw("refund")  # the refund falls in the period after its sale
    _get(rows, "client-1")["verification"] = "claimed"
    asks = _asks(rows)
    assert {a["id"]: _becomes(a) for a in asks} == {
        "prove_receipt/client-1/1": {"confirmed": "covered", "denied": "shortfall"},
        "prove_receipt/client-1/2": {"confirmed": "shortfall", "denied": "covered"}}


def test_when_two_things_are_missing_neither_settles_alone_and_the_rest_is_named():
    rows = raw("missing")
    _get(rows, "client-2")["verification"] = "claimed"
    asks = _asks(rows)
    assert [a["kind"] for a in asks] == ["prove_receipt", "confirm_bills"]  # a known amount comes first
    assert all(a["settles_period"] == "never" for a in asks)
    assert {r["code"] for a in asks[0]["settles"] for r in a["remains"]} == {"missing_costs"}


def test_an_amount_with_no_rate_gives_the_limit_and_no_value():
    rows = raw()
    _get(rows, "client-2")["money"] = {"amount": "120000000", "asset": "USDC", "decimals": 6}
    ask, = _asks(rows)
    assert ask["amount_at_stake"] == {"amount": "120000000", "asset": "USDC", "decimals": 6, "value": None}
    assert _becomes(ask) == {"small_value": "shortfall", "large_value": "covered"}
    assert ask["settles"][1]["limit"] == "6000"


def test_a_record_set_aside_depends_on_its_correction():
    rows = raw()
    rows.append({**_get(rows, "client-2"), "record_id": "other", "source_ref": "other", "payer": "someone"})
    ask, = _asks(rows)
    assert (ask["kind"], ask["operation"], ask["settles_period"]) == ("settle_records", "client-2", "sometimes")
    assert _becomes(ask) == {"withdrawn": "shortfall", "corrected": "still_unknown"} and ask["reason"]


def test_a_scope_with_no_costs_asks_for_the_first_bill():
    rows = [r for r in raw() if r["record_id"] != "tools-1"]
    ask, = _asks(rows, "mandate/research")
    assert (ask["kind"], ask["mandate"], ask["period"]) == ("first_bill", "research", 1)
    assert _becomes(ask) == {"small_bill": "covered", "large_bill": "shortfall"}


def test_what_settles_a_period_comes_first_then_the_larger_amount():
    rows = raw()
    _get(rows, "client-0")["verification"] = "claimed"
    _get(rows, "client-2")["verification"] = "claimed"
    _get(rows, "other-1")["verification"] = "claimed"
    _get(rows, "audit-2", "coverage")["bills_complete"] = False
    asks = _asks(rows)
    assert [a["id"] for a in asks] == ["prove_receipt/client-0/0", "prove_receipt/other-1/1",
                                       "prove_receipt/client-2/2", "confirm_bills/audit/2"]
    assert _asks(rows, limit=2) == asks[:2]


def test_the_what_ifs_leave_the_cut_alone():
    cut = cut_of(raw("missing"))
    before = engine.project(cut)
    next_evidence(cut, GROUP)
    assert engine.project(cut) == before
    with pytest.raises(KeyError, match="scope_not_found"):
        next_evidence(cut, "org/other")
