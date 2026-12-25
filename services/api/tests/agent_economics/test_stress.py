"""The stress lab: exact arithmetic, and no scenario that improves on the evidence."""
from __future__ import annotations

import pytest

from intelligence.work_evidence.economics import engine, stress as lab
from intelligence.work_evidence.economics.synthetic import CASES, GROUP

from .conftest import cut_of, raw


def run(shocks, case="baseline", scope=GROUP, rows=None):
    return lab.stress(cut_of(rows or raw(case)), scope, shocks)


def receipts(p):
    return {"kind": "receipts_change", "percent": p}


def costs(p, category="*"):
    return {"kind": "cost_change", "category": category, "percent": p}


@pytest.mark.parametrize("case", CASES)
def test_no_shock_changes_nothing(case):
    got = run([], case)
    assert got["before"] == got["after"] and got["changes"] == []


@pytest.mark.parametrize("payer", ["largest", "client-a"])
def test_losing_the_largest_payer_matches_the_engines_own_figure(payer):
    got = run([{"kind": "lose_payer", "payer": payer}])
    for before, after in zip(got["before"]["periods"], got["after"]["periods"]):
        assert after["independent_margin"] == before["without_largest_payer"]
        assert after["coverage"] == "shortfall"
    assert "Period 1 goes from covered to shortfall." in got["changes"]
    assert got["label"] == "A scenario, not a forecast."


def test_losing_a_payer_takes_its_refunds_too():
    last = run([{"kind": "lose_payer", "payer": "client-a"}], "refund")["after"]["periods"][-1]
    assert (last["independent"], last["refunded"]) == ("2000", "0")


def test_shocks_apply_in_order():
    got = run([{"kind": "lose_payer", "payer": "largest"}, {"kind": "lose_payer", "payer": "largest"}])
    assert got["after"]["periods"][0]["independent"] == "0"


def test_a_sponsor_leaving_cuts_cash_and_not_the_independent_margin():
    rows = raw("sponsor")
    next(r for r in rows if r.get("operation") == "tools-0")["paid_by"] = "sponsor"
    got = run([{"kind": "sponsor_leaves"}], rows=rows)
    before, after = got["before"]["periods"][0], got["after"]["periods"][0]
    assert before["independent_margin"] == after["independent_margin"]
    assert (before["support"], after["support"], after["paid_by_others"]) == ("33000", "0", "0")
    assert int(before["result_with_support"]) - int(after["result_with_support"]) == 33000


def test_costs_round_up_and_receipts_round_down():
    rows = raw()
    for row in rows:
        if row.get("operation") in ("client-0", "hosting-0"):
            row["money"]["amount"] = "101"
    period = run([receipts(-50), costs(50, "hosting")], rows=rows)["after"]["periods"][0]
    assert (period["independent"], period["costs"]["hosting"]) == (str(50 + 1000), "152")


def test_a_supplier_change_moves_only_outside_suppliers():
    shock = [{"kind": "supplier_change", "percent": 50}]
    assert run(shock, scope="mandate/desk")["after"]["periods"][0]["outsourced"] == "6000"
    group = run(shock)
    assert group["after"] == group["before"]


@pytest.mark.parametrize("case", ["missing", "uncertain"])
@pytest.mark.parametrize("shock", [receipts(1000), costs(-50), {"kind": "lose_payer", "payer": "client-a"}])
def test_an_unknown_answer_never_becomes_a_positive_one(case, shock):
    got = run([shock], case)
    for before, after in zip(got["before"]["periods"], got["after"]["periods"]):
        if before["coverage"] == "unknown":
            assert after["coverage"] == "unknown" and set(before["gaps"]) <= set(after["gaps"])
    assert got["after"]["independent_coverage"] != "covered_every_period"


def test_removing_every_cost_is_unknown_and_not_covered():
    assert run([costs(-100)])["after"]["periods"][0]["coverage"] == "unknown"


@pytest.mark.parametrize("case, period", [("baseline", 0), ("refund", 1)])
def test_a_break_point_is_the_first_percent_that_breaks(case, period):
    rows = raw(case)
    for row in rows:  # odd amounts, so rounding matters
        if row["kind"] == "line":
            row["money"]["amount"] = str(int(row["money"]["amount"]) + 7)
    point = run([], rows=rows)["break_points"][period]
    drop, rise = point["receipts_drop_percent"], point["cost_rise_percent"]

    def state(shock):
        return run([shock], rows=rows)["after"]["periods"][period]["coverage"]

    assert (state(receipts(-drop)), state(receipts(1 - drop))) == ("shortfall", "covered")
    assert (state(costs(rise)), state(costs(rise - 1))) == ("shortfall", "covered")


@pytest.mark.parametrize("case, coverage", [("missing", "unknown"), ("shock", "shortfall")])
def test_a_period_that_is_not_covered_has_no_break_point(case, coverage):
    point = run([], case)["break_points"][-1]
    assert (point["receipts_drop_percent"], point["cost_rise_percent"]) == (None, None)
    assert point["reason"] == lab.NOT_COVERED[coverage]


@pytest.mark.parametrize("shock, code", [
    ({"kind": "lose_payer", "payer": "nobody"}, "unknown_payer"),
    ({"kind": "lose_payer"}, "bad_shock"), ({"kind": "boom"}, "bad_shock"), ({}, "bad_shock"),
    ({"kind": "sponsor_leaves", "payer": "x"}, "bad_shock"), ({"kind": ["x"]}, "bad_shock"),
    (costs(5, "nothing"), "unknown_category"), (receipts(-101), "bad_percent"), (receipts(1001), "bad_percent"),
    (receipts(1.5), "bad_percent"), (receipts(True), "bad_percent"),
])
def test_a_bad_shock_is_refused_with_a_code(shock, code):
    with pytest.raises(ValueError) as caught:
        run([shock])
    assert caught.value.args == (code,) and code in lab.ERRORS


def test_a_payer_outside_the_scope_is_not_confirmed():
    with pytest.raises(ValueError, match="unknown_payer"):
        run([{"kind": "lose_payer", "payer": "client-a"}], scope="mandate/research")


def test_no_independent_payer_and_no_such_scope_are_refused():
    with pytest.raises(ValueError, match="no_paying_customer"):
        run([{"kind": "lose_payer", "payer": "largest"}], scope="mandate/audit")
    with pytest.raises(KeyError, match="scope_not_found"):
        run([], scope="mandate/none")


def test_the_cut_given_is_left_alone():
    cut = cut_of(raw())
    before = engine.project(cut)
    lab.stress(cut, GROUP, [{"kind": "lose_payer", "payer": "largest"}, {"kind": "sponsor_leaves"}, costs(100)])
    assert engine.project(cut) == before


def test_a_break_point_can_be_larger_than_a_list_index():
    rows = [{**r, "money": {**r["money"], "amount": str(10**30)}} if r.get("line_kind") == "sale" else r for r in raw()]
    point = run([], rows=rows)["break_points"][0]
    assert point["reason"] is None and point["cost_rise_percent"] > 10**20
