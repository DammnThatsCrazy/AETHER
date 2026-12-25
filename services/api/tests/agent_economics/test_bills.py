"""Usage, bills and prepaid credit: one charge per consumed unit."""
from __future__ import annotations

import pytest

from intelligence.work_evidence.economics import bills
from intelligence.work_evidence.economics.contracts import parse_record
from intelligence.work_evidence.economics.synthetic import day

from .conftest import cut_of


def rec(kind, record_id, **fields):
    return {"kind": kind, "record_id": record_id, "source_system": "meter", "source_ref": record_id,
            "verification": "verified", **fields}


def money(amount, asset="USD", decimals=2):
    return {"amount": str(amount), "asset": asset, "decimals": decimals}


def line(record_id, amount, *, op=None, kind="cost", at=5, asset="USD", decimals=2, **fields):
    extra = {"category": "model"} if kind == "cost" else {}
    return rec("line", record_id, operation=op or record_id, line_kind=kind, at=day(at),
               money=money(amount, asset, decimals), **{"mandate": "desk", **extra, **fields})


def both(op, usage, billed, **fields):
    """A usage report, and its bill twenty days later."""
    return [line(f"{op}-use", usage, op=op, stage="incurred", task_ref="job", **fields),
            line(f"{op}-bill", billed, op=op, stage="settled", task_ref="job", at=25, **fields)]


def base(complete=True):
    return [rec("mandate", "desk", actor_ref="atlas", actor_kind="agent", organization="north", valid_from=day(0)),
            rec("coverage", "all", mandate="desk", period_start=day(0), period_end=day(90), bills_complete=complete,
                receipts_complete=True)]


def check(rows):
    return bills.bill_check(cut_of(rows), [parse_record(r) for r in rows])


def codes(result):
    return [r["code"] for r in result["reasons"]]


def buy(amount, record_id="buy", at=1, **fields):
    return line(record_id, amount, kind="prepay", credit_pool="credits", at=at, **fields)


def use(amount, record_id, at=5, **fields):
    return line(record_id, amount, stage="incurred", credit_pool="credits", at=at, task_ref="job", **fields)


CONTROL = [*base(), *both("a", 400, 400), *both("b", 250, 250), *both("c", 90, 90, category="hosting")]


def test_the_control_invoices_reconcile_completely():
    got = check(CONTROL)
    assert (got["state"], got["reasons"]) == ("reconciled", [])
    assert [(g["category"], g["state"], g["compared"], g["usage"], g["billed"], g["difference"])
            for g in got["groups"]] == [("hosting", "reconciled", 1, "90", "90", "0"),
                                        ("model", "reconciled", 2, "650", "650", "0")]


def test_offsetting_differences_are_not_reconciled():
    got = check([*base(), *both("a", 400, 450), *both("b", 250, 200)])
    group = got["groups"][0]
    assert got["state"] == "difference" and group["difference"] == "0"
    assert [d["difference"] for d in group["differences"]] == ["50", "-50"]


@pytest.mark.parametrize("extra, code", [
    ([line("late", 10, stage="incurred", task_ref="job")], "no_bill"),
    ([line("guess", 10, stage="estimated", task_ref="job")], "estimate_only"),
    ([line("rent", 10, stage="settled", task_ref="job")], "no_usage"),
    (both("claim", 10, 10, verification="claimed"), "unproven_costs"),
    (both("gas", 10, 10, asset="ETH", decimals=18), "unsupported_valuation"),
    ([line("x", 10), line("y", 11, op="x")], "quarantined_lines"),
])
def test_one_missing_or_unsupported_cost_suppresses_the_conclusion(extra, code):
    got = check([*CONTROL, *extra])
    assert got["state"] == "incomplete" and code in codes(got)


def test_a_gap_hides_no_difference_but_still_stops_the_conclusion():
    got = check([*base(), *both("a", 400, 450), line("late", 10, stage="incurred", task_ref="job")])
    assert got["state"] == "incomplete" and got["groups"][0]["differences"][0]["difference"] == "50"


def test_bills_nobody_confirmed_complete_stay_incomplete():
    got = check([*base(complete=False), *both("a", 400, 400)])
    assert (got["state"], codes(got)) == ("incomplete", ["missing_costs"])


def test_no_costs_at_all_is_not_a_reconciliation():
    assert codes(check(base())) == ["no_cost_basis"]


def test_a_bill_cannot_be_checked_without_the_usage_reports():
    got = bills.bill_check(cut_of(CONTROL))
    assert (got["state"], codes(got)) == ("incomplete", ["usage_not_supplied"])


def test_a_bill_without_a_task_is_overhead_and_is_not_spread():
    got = check([*CONTROL, line("rent", 70, stage="settled")])
    assert got["unallocated"] == {"amount": "70", "operations": ["rent"]}
    assert next(g for g in got["groups"] if g["category"] == "model")["billed"] == "650"


def test_costs_someone_else_paid_are_named():
    got = check([*base(), *both("a", 400, 400, paid_by="sponsor")])
    assert got["paid_by_others"] == [{"paid_by": "sponsor", "amount": "400", "operations": ["a"]}]


def test_a_network_fee_without_a_rate_stays_in_its_own_asset():
    got = check([*base(), *both("gas", 7, 7, asset="ETH", decimals=18, category="network-fee")])
    assert got["native_costs"] == [{"category": "network-fee", "amount": "7", "asset": "ETH", "decimals": 18,
                                    "operations": ["gas"]}]
    assert got["groups"][0]["billed"] == "0"


def test_one_native_charge_at_two_rates_is_not_a_wrong_bill():
    rows = [*base(), *both("gas", 7, 7, asset="ETH", decimals=18)]
    for row, cents in zip(rows[2:], (100, 120)):
        row["reporting"] = {**money(cents), "rate_ref": "desk", "rate_at": row["at"]}
    got = check(rows)
    assert got["state"] == "reconciled"
    assert got["groups"][0]["differences"][0]["rate_only"] is True


def test_usage_paid_from_credit_needs_no_second_bill():
    got = check([*base(), buy(100), use(60, "u1")])
    assert got["state"] == "reconciled" and got["groups"][0]["from_credit"] == "60"


def test_usage_beyond_the_credit_bought_is_not_covered():
    assert codes(check([*base(), buy(100), use(160, "u1")])) == ["credit_not_covered"]


def test_a_pool_shows_what_was_bought_used_and_left():
    rows = [*base(), buy(100), use(30, "u1", quantity="1000", quantity_unit="tokens"),
            use(30, "u2", at=6, quantity="4", quantity_unit="images")]
    pool = bills.credit_pools(cut_of(rows))[0]
    assert (pool["bought"], pool["used"], pool["unused"], pool["state"]) == ("100", "60", "40", "open")
    assert pool["quantities"] == {"images": "4", "tokens": "1000"}
    assert (pool["first_used_at"], pool["last_used_at"], pool["ran_out_at"]) == (day(5), day(6), [])


def test_a_pool_names_every_day_it_ran_out():
    rows = [*base(), buy(50), use(50, "u1"), buy(50, "again", at=8), use(60, "u2", at=9)]
    pool = bills.credit_pools(cut_of(rows))[0]
    assert pool["ran_out_at"] == [day(5), day(9)]
    assert (pool["overdrawn"], pool["unused"], pool["state"]) == (True, "-10", "overdrawn")
    assert bills.credit_pools(cut_of(rows), at=day(5))[0]["state"] == "used_up"


@pytest.mark.parametrize("rows, code", [
    ([use(10, "u1")], "no_purchase_on_record"),
    ([buy(100, asset="CREDIT", decimals=0), use(10, "u1")], "no_purchase_on_record"),
    ([buy(5), buy(100, "claim", verification="claimed"), use(10, "u1")], "unproven_credit"),
])
def test_a_pool_without_proven_credit_is_unknown_and_not_overdrawn(rows, code):
    pool = next(p for p in bills.credit_pools(cut_of([*base(), *rows])) if p["asset"] == "USD")
    assert (pool["state"], pool["overdrawn"], codes(pool)) == ("unknown", None, [code])


def test_amounts_with_different_decimals_add_exactly():
    rows = [*base(), buy(1), use(1, "u1", decimals=6)]
    pool = bills.credit_pools(cut_of(rows))[0]
    assert (pool["unused"], pool["decimals"]) == ("9999", 6)
