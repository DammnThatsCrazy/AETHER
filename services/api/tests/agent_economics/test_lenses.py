"""The operator, the seller and the buyer read one set of records and agree with the engine."""
from __future__ import annotations

import pytest

from intelligence.work_evidence.economics import engine, synthetic
from intelligence.work_evidence.economics.cash import budgets
from intelligence.work_evidence.economics.lenses import buyer, operator, seller

from .conftest import cut_of, raw

GROUP, NOW = synthetic.GROUP, synthetic.day(90)


def _get(rows, record_id, kind="line"):
    return next(r for r in rows if r["kind"] == kind and r["record_id"] == record_id)


def _order(rows, order, scope="mandate/desk", now=NOW):
    return next(o for o in seller(cut_of(rows), scope, now=now)["orders"] if o["order"] == order)


# ------------------------------------------------------------------ operator

@pytest.mark.parametrize("case", synthetic.CASES)
def test_every_reader_adds_up_to_the_engine(case):
    cut = cut_of(raw(case))
    for scope, keys in engine.scopes(cut).items():
        seen, spent = operator(cut, scope), buyer(cut, scope, now=NOW)
        tallies = [engine.tally(cut, keys, i) for i in cut.periods]
        for relation in ("independent", "unknown"):
            assert sum(int(p["net"]) for p in seen["who_paid"] if p["relation"] == relation) == sum(
                t.totals[relation] for t in tallies)
        spend = sum(t.spend for t in tallies)
        assert int(spent["spend"]) == spend
        for part in ("by_task", "by_mandate", "by_supplier", "by_order"):
            assert sum(int(r["spend"]) for r in spent[part]) == spend


def test_the_operator_sees_who_paid_and_how_much_rests_on_one_payer():
    seen = operator(cut_of(raw()), GROUP)
    assert seen["headline"]["state"] == "covered_every_period" and seen["headline"]["gaps"] == []
    assert [(p["payer"], p["relation"], p["net"]) for p in seen["who_paid"]] == [
        ("client-a", "independent", "36000"), ("client-b", "independent", "6000")]
    assert seen["dependence"]["largest_payer"] == "client-a" and seen["dependence"]["independent_total"] == "42000"
    assert seen["dependence"]["periods"][0]["margin_without"] == "-6000"


def test_income_from_another_mandate_is_related_and_disappears_inside_the_group():
    paid = operator(cut_of(raw()), "mandate/audit")["who_paid"]
    assert [(p["payer"], p["relation"], p["source"], p["net"]) for p in paid] == [("desk", "related", "hire", "12000")]
    assert all(p["source"] == "sale" for p in operator(cut_of(raw()), GROUP)["who_paid"])


def test_the_sponsor_is_named_as_the_one_who_fills_the_difference():
    last = operator(cut_of(raw("sponsor")), GROUP)["funding"][2]
    assert last["difference"] == "6000" and last["not_explained"] == "0"
    assert [(s["kind"], s["amount"]) for s in last["sources"]] == [("subsidy", "12000")]


def test_a_claimed_sponsor_explains_nothing():
    rows = raw("sponsor")
    _get(rows, "grant-2")["verification"] = "claimed"
    assert operator(cut_of(rows), GROUP)["funding"][2]["not_explained"] == "6000"


def test_a_bill_someone_else_paid_is_shown_with_who_paid_it():
    rows = raw("shock")
    _get(rows, "hosting-2")["paid_by"] = "parent-company"
    last = operator(cut_of(rows), GROUP)["funding"][2]
    assert {"kind": "paid_by_others", "from": "parent-company", "amount": "2000", "claimed": "0"} in last["sources"]
    assert last["not_explained"] == "4000"


def test_budget_is_shown_for_one_mandate_and_never_added_up():
    cut = cut_of(raw())
    budget = operator(cut, "mandate/desk")["budget"]
    assert budget["budget"] == next(b for b in budgets(cut, at=NOW) if b["mandate"] == "desk")
    assert (budget["budget"]["cap"], budget["budget"]["remaining"]) == ("30000", "6000")
    during = operator(cut, "mandate/desk", now=synthetic.day(20))["budget"]["budget"]
    assert (during["committed"], during["remaining"]) == ("1000", "21000")
    assert "not money held" in budget["text"]
    for scope in (GROUP, "org/north", "actor/atlas"):
        assert operator(cut, scope)["budget"]["reason"] == "several_mandates"


def test_a_mandate_with_no_limit_shows_no_budget():
    rows = raw()
    del _get(rows, "audit", "mandate")["cap"]
    assert operator(cut_of(rows), "mandate/audit")["budget"]["reason"] == "no_cap"


def test_a_hire_loop_is_shown_only_to_the_scopes_in_it():
    cut = cut_of(raw("recycle"))
    assert operator(cut, "mandate/desk")["hire_loops"] and not operator(cut, "mandate/research")["hire_loops"]


def test_an_unknown_scope_is_refused():
    for read in (operator, lambda c, s: seller(c, s, now=NOW), lambda c, s: buyer(c, s, now=NOW)):
        with pytest.raises(KeyError, match="scope_not_found"):
            read(cut_of(raw()), "org/other")


# ------------------------------------------------------------------ seller

def test_sales_and_hires_both_count_as_sold():
    assert _order(raw(), "order-client-0")["state"] == "paid_and_delivered"
    hired = _order(raw(), "order-job-0", "mandate/audit")
    assert (hired["state"], hired["collected"], hired["relation"]) == ("paid_and_delivered", "4000", "related")


def test_work_sold_inside_the_scope_is_marked_and_left_out_of_the_totals():
    got = seller(cut_of(raw()), GROUP, now=NOW)
    assert _order(raw(), "order-job-0", GROUP)["inside_scope"]
    assert got["totals"]["paid_and_delivered"] == {"orders": 6, "billed": "0", "collected": "42000", "net": "42000"}


@pytest.mark.parametrize("due, now, state", [
    (synthetic.day(20), synthetic.day(21), "paid_not_delivered"),
    (synthetic.day(20), synthetic.day(20), "awaiting_delivery"),
    (None, synthetic.day(80), "delivery_unknown"),
])
def test_paid_work_is_late_only_after_its_due_date(due, now, state):
    rows = raw()
    order = _get(rows, "order-client-0", "engagement")
    order.update(delivered_at=None, acceptance="pending", accepted_at=None, due_at=due)
    assert _order(rows, "order-client-0", now=now)["state"] == state


def test_a_claimed_delivery_is_not_a_delivery():
    rows = raw()
    _get(rows, "order-client-0", "engagement")["verification"] = "claimed"
    got = _order(rows, "order-client-0")
    assert (got["state"], got["delivered"]) == ("delivery_unknown", "claimed")


@pytest.mark.parametrize("change, state, billed", [
    ({"stage": "billed"}, "delivered_not_paid", "12000"),
    ({"stage": "denied"}, "delivered_not_paid", "0"),
    ({"verification": "claimed"}, "pending", "0"),
])
def test_delivered_work_without_a_proven_payment(change, state, billed):
    rows = raw()
    _get(rows, "client-0").update(change)
    got = _order(rows, "order-client-0")
    assert (got["state"], got["billed"], got["collected"]) == (state, billed, "0")


def test_refunds_and_disputes():
    rows = raw("refund")
    assert (_order(rows, "order-client-1")["state"], _order(rows, "order-client-1")["net"]) == (
        "paid_and_delivered", "2000")
    _get(rows, "order-client-1", "engagement").update(acceptance="disputed", accepted_at=None)
    assert _order(rows, "order-client-1")["state"] == "disputed"
    back = _get(rows, "reversal-2")
    back["money"] = {**back["money"], "amount": "12000"}
    assert _order(rows, "order-client-1")["state"] == "refunded"


def test_repeat_customers_are_independent_and_kept_their_orders():
    got = seller(cut_of(raw()), GROUP, now=NOW)["repeat_customers"]
    assert [(c["payer"], len(c["orders"]), c["net"]) for c in got] == [
        ("client-a", 3, "36000"), ("client-b", 3, "6000")]
    assert [c["payer"] for c in seller(cut_of(raw("uncertain")), GROUP, now=NOW)["repeat_customers"]] == ["client-b"]
    assert seller(cut_of(raw()), "mandate/audit", now=NOW)["repeat_customers"] == []


def test_money_that_names_no_known_order_is_listed_apart():
    rows = raw()
    del _get(rows, "client-0")["order"]
    _get(rows, "client-1")["order"] = "lost"
    got = seller(cut_of(rows), "mandate/desk", now=NOW)
    assert [(p["operation"], p["reason"]) for p in got["no_order"]["payments"]] == [
        ("client-0", "no_order"), ("client-1", "order_not_recorded")]
    assert got["no_order"]["collected"] == "24000"
    assert _order(rows, "order-client-0")["state"] == "delivered_not_paid"


# ------------------------------------------------------------------ buyer

def test_the_buyer_sees_spend_by_task_supplier_and_order():
    got = buyer(cut_of(raw()), "mandate/desk", now=NOW)
    assert [(r["task"], r["spend"]) for r in got["by_task"]] == [(f"job-{i}", "8000") for i in range(3)]
    assert {(r["supplier"], r["kind"], r["spend"]) for r in got["by_supplier"]} >= {("audit", "supplier", "12000")}
    assert {r["order"] for r in got["by_order"]} == {None, "order-job-0", "order-job-1", "order-job-2"}


def test_equal_charges_on_one_order_are_reviewed_and_never_merged():
    rows = raw()
    pay = _get(rows, "job-0")
    rows.append({**pay, "record_id": "job-0b", "operation": "job-0b", "source_ref": "job-0b",
                 "at": synthetic.day(8), "money": {"amount": "40000000", "asset": "USD", "decimals": 6}})
    got = buyer(cut_of(rows), "mandate/desk", now=NOW)
    assert [(c["order"], c["state"], [x["operation"] for x in c["charges"]]) for c in got["charged_twice"]] == [
        ("order-job-0", "review", ["job-0", "job-0b"])]
    assert "installments" in got["charged_twice"][0]["text"]
    assert next(r["spend"] for r in got["by_order"] if r["order"] == "order-job-0") == "8000"


def test_two_reports_of_one_charge_are_not_two_charges():
    rows = raw()
    rows.append({**_get(rows, "job-0"), "record_id": "again", "source_ref": "again"})
    assert buyer(cut_of(rows), "mandate/desk", now=NOW)["charged_twice"] == []


def test_spend_with_no_order_and_no_task_is_listed():
    rows = raw()
    del _get(rows, "hosting-0")["task_ref"]
    assert [c["operation"] for c in buyer(cut_of(rows), GROUP, now=NOW)["no_order_or_task"]] == ["hosting-0"]


@pytest.mark.parametrize("field, day, want", [
    ("valid_to", 100, ("mandate", "ending")), ("credential_expires_at", 104, ("credential", "ending")),
    ("revoked_at", 90, ("mandate", "ended")), ("valid_to", 105, None),
])
def test_permissions_about_to_end_are_listed(field, day, want):
    rows = raw()
    _get(rows, "desk", "mandate")[field] = synthetic.day(day)
    got = buyer(cut_of(rows), "mandate/desk", now=NOW)["authority"]
    assert [(r["what"], r["state"]) for r in got] == ([want] if want else [])


def test_spend_after_authority_ended_is_apart_from_a_late_payment():
    rows = raw()
    _get(rows, "desk", "mandate")["revoked_at"] = synthetic.day(7)
    _get(rows, "job-0")["at"] = synthetic.day(20)
    got = buyer(cut_of(rows), "mandate/desk", now=NOW)
    assert [r["operation"] for r in got["settled_late"]] == ["job-0"]
    assert {"compute-0", "job-1", "compute-1"} <= {r["operation"] for r in got["after_authority_ended"]}


def test_an_amount_in_another_asset_is_kept_in_that_asset():
    rows = raw()
    _get(rows, "job-0")["money"] = {"amount": "40000000", "asset": "USDC", "decimals": 6}
    got = buyer(cut_of(rows), "mandate/desk", now=NOW)
    assert got["unvalued"] == [{"asset": "USDC", "decimals": 6, "amount": "40000000"}] and got["spend"] == "20000"


# ------------------------------------------------------------------ one account behind several customers

def _paid(order, buyer, payer="eip155:8453:0xhub"):
    return [{"kind": "engagement", "record_id": order, "source_system": "s", "source_ref": order, "verification": "verified",
             "buyer": buyer, "supplier": "desk", "ordered_at": synthetic.day(1)},
            {"kind": "line", "record_id": f"p-{order}", "source_system": "s", "source_ref": f"p-{order}",
             "verification": "verified", "operation": f"p-{order}", "line_kind": "sale", "stage": "collected", "mandate": "desk",
             "at": synthetic.day(2), "payer": payer, "relation": "independent", "order": order,
             "money": {"amount": "100", "asset": "USD", "decimals": 2}}]


def test_a_shared_account_is_shown_and_is_not_one_loyal_customer():
    rows = [*raw(), *_paid("x1", "north-co"), *_paid("x2", "south-co")]
    seen = seller(cut_of(rows), "mandate/desk", now=NOW)
    [found] = seen["shared_payers"]
    assert (found["payer"], found["buyers"], found["known"]) == ("eip155:8453:0xhub", ["north-co", "south-co"], [])
    assert found["not_known"] == ["north-co", "south-co"]
    assert "eip155:8453:0xhub" not in {c["payer"] for c in seen["repeat_customers"]}


def test_only_a_supported_link_says_which_customer_is_behind_the_account():
    link = {"kind": "account_link", "record_id": "l", "source_system": "s", "source_ref": "l", "account_ref": "eip155:8453:0xhub",
            "network": "eip155:8453", "role": "payer", "actor_ref": "north-co", "valid_from": synthetic.day(0),
            "proof": "provider_record"}
    for grade, known in (("claimed", []), ("verified", ["north-co"])):
        rows = [*raw(), *_paid("x1", "north-co"), *_paid("x2", "south-co"), {**link, "verification": grade}]
        [found] = seller(cut_of(rows), "mandate/desk", now=NOW)["shared_payers"]
        assert found["known"] == known


def test_one_customer_with_two_orders_is_no_shared_account():
    rows = [*raw(), *_paid("x1", "north-co", "north-co"), *_paid("x2", "north-co", "north-co")]
    seen = seller(cut_of(rows), "mandate/desk", now=NOW)
    assert seen["shared_payers"] == [] and "north-co" in {c["payer"] for c in seen["repeat_customers"]}
