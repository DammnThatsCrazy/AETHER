"""The ratio is shown only when the periods are settled, and the checklist is stricter than the ratio."""
from __future__ import annotations

import pytest

from intelligence.work_evidence.contracts import parse_time
from intelligence.work_evidence.economics import engine
from intelligence.work_evidence.economics.earned import earned, first_purchase, ratio
from intelligence.work_evidence.economics.synthetic import GROUP, NOW, day

from .conftest import cut_of, raw

AT = parse_time(NOW, "now")


def read(rows, now=AT):
    cut = cut_of(rows)
    return earned(cut, engine.scopes(cut)[GROUP], now=now)


def states(found):
    return {c["code"]: c["state"] for c in found["checklist"]["checks"]}


def changed(rows, record_id, **fields):
    assert any(r["record_id"] == record_id for r in rows)
    return [{**r, **fields} if r["record_id"] == record_id else r for r in rows]


@pytest.mark.parametrize(("got", "spent", "shown"), [
    (152, 130, "1.17"), (999, 1000, "0.99"), (1000, 1000, "1.00"), (0, 5, "0.00"), (5, 0, None),
    (10**30 - 1, 10**30, "0.99"), (10**30, 1, f"{10**30}.00"), (-1, 3, "-0.33"), (-1, 1000, "0.00"), (201, 200, "1.01")])
def test_the_ratio_rounds_but_never_turns_a_shortfall_into_one(got, spent, shown):
    assert ratio(got, spent) == shown


def test_a_missing_bill_hides_the_ratio_and_leaves_the_checklist_open():
    found = read(raw("missing"))
    assert found["ratio"] is None and states(found)["covered_three_periods"] == "unknown"


def test_bills_that_are_owed_are_not_paid():
    found = read(raw())
    assert found["ratio"] is not None and states(found)["bills_paid"] == "no"
    paid = [{**r, "stage": "settled"} if r["kind"] == "line" and r["line_kind"] == "cost" else r for r in raw()]
    assert states(read(paid)) | {"no_new_funding": "-"} == {
        "covered_three_periods": "yes", "bills_paid": "yes", "work_delivered": "yes", "no_new_funding": "-"}


def test_a_sponsor_and_an_undelivered_order_each_fail_their_own_line():
    assert states(read(raw("sponsor")))["no_new_funding"] == "no"
    late = changed(raw(), "order-client-2", delivered_at=None)
    late = [{k: v for k, v in r.items() if v is not None} for r in late]
    assert states(read(late))["work_delivered"] == "no"


def test_two_finished_periods_are_not_enough():
    found = read(raw(), now=parse_time(day(60), "now"))
    assert (found["checklist"]["finished_periods"], found["checklist"]["state"] == "yes") == (2, False)
    assert states(found)["covered_three_periods"] == "unknown"


def test_the_first_purchase_comes_after_the_first_earned_payment_and_proves_no_funding():
    cut = cut_of(raw())
    found = first_purchase(cut, engine.scopes(cut)[GROUP], now=AT)
    assert found and all(f["bought_at"] is None or f["bought_at"] >= f["earned_at"] for f in found)
    assert all("show" in f["text"] or "No purchase" in f["text"] for f in found)


@pytest.mark.parametrize(("payer", "state"), [("research", "yes"), ("sponsor", "no")])
def test_a_cost_paid_inside_the_group_is_not_outside_money(payer, state):
    rows = [{**r, "stage": "settled"} if r["kind"] == "line" and r["line_kind"] == "cost" else r for r in raw()
            if r.get("line_kind") not in ("seed", "debt", "subsidy")]
    one = next(r["record_id"] for r in rows if r.get("line_kind") == "cost" and r["mandate"] == "desk")
    assert states(read(changed(rows, one, paid_by=payer)))["no_new_funding"] == state
