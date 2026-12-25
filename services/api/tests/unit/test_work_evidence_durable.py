"""Cost of a case that stayed resolved, and S08: one payment with its refund. Synthetic data only."""
from __future__ import annotations

from intelligence.work_evidence.durable import cost_per_durable_resolution, durable_acceptance
from intelligence.work_evidence.economics import engine, synthetic
from intelligence.work_evidence.economics.contracts import parse_record

AS_OF = "2026-12-20T10:00:00Z"


def _seen(case, kind, at, number):
    return {"case_id": case, "kind": kind, "at": f"2026-12-{at:02d}T10:00:00Z", "id": f"{case}-{number}", "source": "case_tool"}


def _cost(case, kind, amount, asset="USD", **more):
    return {"cost_id": f"{case}-{kind}-{asset}", "case_id": case, "kind": kind, "amount": amount, "asset": asset, "stage": "incurred", **more}


HISTORY = [_seen("a", "accepted", 1, 1), _seen("b", "accepted", 2, 1), _seen("b", "reopened", 4, 2), _seen("c", "opened", 12, 1)]
COSTS = [_cost("a", "model", "1"), _cost("a", "reviewer", "4"), _cost("b", "model", "3"), _cost("b", "reviewer", "2")]
OPENED = dict.fromkeys("ab", "2026-12-01T09:00:00Z")


def test_a_failed_case_costs_too():
    kept = durable_acceptance(OPENED, HISTORY, as_of=AS_OF)
    assert cost_per_durable_resolution(kept, COSTS) == {
        "resolved": 1, "of": 2, "per_resolution": {"USD": "10"}, "total": {"USD": "10"}, "withheld": None, "not_priced": 0}


def test_two_currencies_are_never_added_up():
    kept = durable_acceptance(OPENED, HISTORY, as_of=AS_OF)
    found = cost_per_durable_resolution(kept, [*COSTS, _cost("a", "tool", "500", "JPY")])
    assert found["per_resolution"] == {"JPY": "500", "USD": "10"}


def test_a_case_without_a_cost_or_without_labor_withholds_the_whole_figure():
    kept = durable_acceptance(OPENED, HISTORY, as_of=AS_OF)
    for costs in (COSTS[:2], [cost for cost in COSTS if cost["cost_id"] != "b-reviewer-USD"]):
        found = cost_per_durable_resolution(kept, costs)
        assert (found["per_resolution"], found["withheld"], found["not_priced"]) == (None, "cost_not_complete", 1)


def test_a_case_still_in_its_seven_days_withholds_it_too():
    kept = durable_acceptance(OPENED, HISTORY, as_of="2026-12-05T10:00:00Z")
    assert cost_per_durable_resolution(kept, COSTS)["withheld"] == "follow_up_not_over"


def test_a_case_with_no_events_runs_out_of_time_from_the_day_it_was_opened():
    opened = {"a": "2026-12-01T10:00:00Z", "d": "2026-12-01T10:00:00Z"}
    late = [*HISTORY, _seen("d", "commented", 14, 1)]
    for rows in (HISTORY, late):
        assert durable_acceptance(opened, rows, as_of="2026-12-15T09:00:00Z")["cases"][1]["state"] == "open"
        kept = durable_acceptance(opened, rows, as_of=AS_OF)
        assert kept["cases"][1]["state"] == "not_accepted"
        costs = [*COSTS, _cost("d", "model", "1"), _cost("d", "reviewer", "1")]
        assert cost_per_durable_resolution(kept, costs)["per_resolution"] == {"USD": "7"}


def _rows(*lines):
    base = [r for r in synthetic.records("baseline") if r["kind"] in ("mandate", "group", "account_link")]
    return [*base, *lines]


def _line(record, operation, kind, amount, *, asset="USD", decimals=2, **more):
    return {"kind": "line", "record_id": record, "source_system": more.pop("system", "shop"), "source_ref": record, "verification": "verified",
            "basis": "synthetic", "operation": operation, "line_kind": kind, "stage": "collected", "mandate": "atlas-a",
            "at": synthetic.day(1), "money": {"amount": amount, "asset": asset, "decimals": decimals}, **more}


def _kept(rows, mandate="atlas-a"):
    cut = engine.build_cut([parse_record(r) for r in rows], tenant="demo", start=synthetic.START)
    return engine.project(cut)["views"][f"mandate/{mandate}"]["periods"][0], cut


def test_s08_one_payment_seen_twice_and_its_refund_are_eighty_dollars():
    mandates = [r["record_id"] for r in synthetic.records("baseline") if r["kind"] == "mandate"]
    first, second = mandates[:2]
    sale = _line("shop-1", "pay-1", "sale", "10000", mandate=first, payer="customer-1", relation="independent", order="o-1")
    again = {**sale, "record_id": "stripe-1", "source_ref": "stripe-1", "source_system": "stripe"}
    back = _line("refund-1", "refund-1", "refund", "2000", mandate=first, original="pay-1")
    period, _ = _kept(_rows(sale, again, back), first)
    assert period["independent"] == "8000"
    # The same local reference in another account, and yen, stay out of it.
    other = {**sale, "record_id": "other", "source_ref": "acct-2:shop-1", "operation": "acct-2:pay-1", "mandate": second, "order": "o-2"}
    yen = _line("yen", "yen-1", "sale", "9000", asset="JPY", decimals=0, mandate=first, payer="customer-1", relation="independent", order="o-3")
    period, cut = _kept(_rows(sale, again, back, other, yen), first)
    assert period["independent"] == "8000"
    assert engine.project(cut)["views"][f"mandate/{second}"]["periods"][0]["independent"] == "10000"


def test_s08_a_receipt_that_does_not_say_its_account_is_set_aside_and_never_merged():
    first, second = [r["record_id"] for r in synthetic.records("baseline") if r["kind"] == "mandate"][:2]
    sale = _line("shop-1", "pay-1", "sale", "10000", mandate=first, payer="customer-1", relation="independent", order="o-1")
    same = {**sale, "record_id": "other", "operation": "acct-2:pay-1", "mandate": second, "order": "o-2"}
    period, _ = _kept(_rows(sale, same), first)
    assert period["independent"] == "0" and "quarantined_lines" in period["gaps"]
