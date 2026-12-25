"""The engine: parity with the offline experiment, and the ways records can be wrong."""
from __future__ import annotations

import pytest

from intelligence.work_evidence.economics import engine, synthetic
from intelligence.work_evidence.economics.contracts import parse_record
from intelligence.work_evidence.economics.explain import explain
from intelligence.work_evidence.economy import project as experiment
from intelligence.work_evidence.economy_demo import CASES, scenario

from .conftest import cut_of, raw

SCOPES = {"role/": "mandate/", "actor/": "actor/", "org/": "org/"}


def _named(name: str) -> str:
    if name == "portfolio":
        return synthetic.GROUP
    prefix = next(p for p in SCOPES if name.startswith(p))
    return SCOPES[prefix] + name[len(prefix):]


@pytest.mark.parametrize("case", CASES)
def test_every_scope_and_period_matches_the_offline_experiment(case):
    want = experiment(scenario(case), tenant="demo")
    got = engine.project(cut_of(raw(case)))
    assert set(got["views"]) == {_named(n) for n in want["views"]}
    for name, expected in want["views"].items():
        found = got["views"][_named(name)]
        assert found["independent_coverage"] == {"covered_all_three": "covered_every_period"}.get(
            expected["independent_coverage"], expected["independent_coverage"])
        for a, b in zip(expected["periods"], found["periods"], strict=True):
            for key in ("independent", "related", "unknown", "seed", "subsidy", "transfer", "prepay", "contract_income",
                        "outsourced", "eliminated", "spend", "service_margin", "independent_margin",
                        "without_largest_payer"):
                assert b[key] == str(a[key]), (case, name, key)
            assert b["costs"] == {k: str(v) for k, v in sorted(a["costs"].items())}
            assert (b["coverage"], b["gaps"]) == (a["coverage"], a["gaps"])
            assert sorted(b["operations"]) == sorted(a["operations"])
    assert [c["period"] + 1 for c in got["hire_cycles"]] == want["hire_cycle_periods"]


def test_the_same_records_in_any_order_give_the_same_digest():
    rows = raw()
    assert engine.project(cut_of(rows))["digest"] == engine.project(cut_of(rows[::-1]))["digest"]


def _line(rows, operation):
    return next(r for r in rows if r["kind"] == "line" and r["operation"] == operation)


def _last(rows, scope=synthetic.GROUP, **options):
    return engine.project(cut_of(rows, **options), [scope])["views"][scope]["periods"][-1]


def test_two_reports_of_one_payment_count_once():
    rows = raw()
    rows.append({**_line(rows, "client-2"), "record_id": "webhook-again", "source_ref": "webhook-again"})
    assert _last(rows)["independent"] == _last(raw())["independent"]


def test_an_estimate_and_its_bill_are_one_cost():
    rows = raw()
    bill = _line(rows, "hosting-2")
    rows.append({**bill, "record_id": "guess", "source_ref": "guess", "stage": "estimated",
                 "money": {**bill["money"], "amount": "99999"}})
    assert _last(rows)["costs"]["hosting"] == "2000"


@pytest.mark.parametrize("change, gap", [
    ({"payer": "someone-else"}, "quarantined_lines"),
    ({"money": {"amount": "1", "asset": "USD", "decimals": 2}}, "quarantined_lines"),
])
def test_reports_that_disagree_are_set_aside(change, gap):
    rows = raw()
    rows.append({**_line(rows, "client-2"), "record_id": "other", "source_ref": "other", **change})
    period = _last(rows)
    assert period["coverage"] == "unknown" and gap in period["gaps"]
    assert period["independent"] == "2000"


def test_one_receipt_cannot_back_two_sales():
    rows = raw()
    rows.append({**_line(rows, "client-2"), "record_id": "copy", "operation": "copy"})
    assert "quarantined_lines" in _last(rows)["gaps"]


def test_a_claimed_sale_is_shown_and_never_earned():
    rows = raw()
    _line(rows, "client-2")["verification"] = "claimed"
    period = _last(rows)
    assert (period["independent"], period["unproven"]) == ("2000", "12000")
    assert period["gaps"] == ["unproven_receipts"] and period["coverage"] == "unknown"


def test_an_insider_cannot_be_called_independent():
    rows = raw()
    _line(rows, "client-2")["payer"] = "north"
    period = _last(rows)
    assert (period["independent"], period["related"]) == ("2000", "12000")


def test_another_asset_needs_a_sourced_rate():
    rows = raw()
    sale = _line(rows, "client-2")
    sale["money"] = {"amount": "120000000", "asset": "USDC", "decimals": 6}
    assert "unsupported_valuation" in _last(rows)["gaps"]
    sale["reporting"] = {"amount": "12000", "asset": "USD", "decimals": 2, "rate_ref": "desk-rate", "rate_at": sale["at"]}
    assert _last(rows)["independent"] == "14000"


@pytest.mark.parametrize("change", [{"original": "nothing"}, {"money": {"amount": "12001", "asset": "USD", "decimals": 2}}])
def test_a_refund_must_fit_its_sale(change):
    rows = raw("refund")
    _line(rows, "reversal-2").update(change)
    assert "quarantined_lines" in _last(rows)["gaps"]


def test_borrowed_money_is_not_income():
    rows = raw("sponsor")
    _line(rows, "grant-2")["line_kind"] = "debt"
    period = _last(rows)
    assert (period["debt"], period["independent"], period["coverage"]) == ("12000", "2000", "shortfall")


def test_two_organizations_are_joined_only_with_a_group():
    rows = [r for r in raw() if r["kind"] != "group"]
    names = set(engine.scopes(cut_of(rows)))
    assert "actor/atlas" not in names and {"actor/atlas @ north", "actor/atlas @ south", "actor/iris"} <= names


def test_a_statement_that_bills_are_missing_beats_one_that_they_are_not():
    rows = raw()
    done = next(r for r in rows if r["record_id"] == "audit-2")
    rows.append({**done, "record_id": "doubt", "bills_complete": False})
    assert _last(rows)["gaps"] == ["missing_costs"]


def test_a_payer_named_by_the_teams_own_account_is_never_independent():
    rows = synthetic.records()
    own = next(r["account_ref"] for r in rows if r["kind"] == "account_link")
    sale = next(r for r in rows if r["kind"] == "line" and r["line_kind"] == "sale")
    payer = sale["payer"]
    for row in rows:
        if row.get("payer") == payer:
            row["payer"] = own
    shown = engine.project(engine.build_cut([parse_record(r) for r in rows], tenant="a", start=synthetic.START))
    period = shown["views"][synthetic.GROUP]["periods"][0]
    assert (period["coverage"], period["unknown"], period["gaps"]) == ("unknown", "12000", ["unknown_payer"])


def test_a_claim_that_the_bills_are_complete_settles_nothing_but_a_claim_that_they_are_not_does():
    def coverage(verification, complete):
        rows = [{**r, "verification": verification, "bills_complete": complete} if r["kind"] == "coverage" else r
                for r in synthetic.records()]
        return engine.project(cut_of(rows))["views"][synthetic.GROUP]["independent_coverage"]

    assert [coverage("verified", True), coverage("claimed", True), coverage("claimed", False)] == [
        "covered_every_period", "unknown", "unknown"]


def test_a_refund_with_other_decimals_is_the_same_money():
    rows = raw()
    sale = next(r for r in rows if r["kind"] == "line" and r["line_kind"] == "sale")
    tenfold = {**sale["money"], "amount": sale["money"]["amount"] + "0", "decimals": sale["money"]["decimals"] + 1}
    twice = {**sale, "record_id": "again", "source_system": "bank", "source_ref": "again", "money": tenfold}
    base = {k: v for k, v in sale.items() if k not in ("payer", "relation", "order")}
    back = {**base, "record_id": "back", "operation": "back", "source_ref": "back", "line_kind": "refund",
            "original": sale["operation"]}
    for one, other in ((sale["money"], tenfold), (tenfold, sale["money"])):
        rest = [r for r in rows if r is not sale]
        cut = cut_of([*rest, {**sale, "money": one}, {**back, "money": other}])
        assert not cut.quarantined
        paid = {x.operation: x for x in cut.lines}
        assert paid["back"].value == paid[sale["operation"]].value
    assert not cut_of([*rows, twice]).quarantined
    over = {**tenfold, "amount": str(int(tenfold["amount"]) + 1)}
    assert [q["reason"] for q in cut_of([*rows, {**back, "money": over}]).quarantined] == ["excess_refund"]


def test_a_disputed_payer_is_unknown_whatever_the_reports_are_called():
    rows = raw()
    sale = next(r for r in rows if r["record_id"] == "client-2")
    for name in ("a-report", "z-report"):
        cut = cut_of([*rows, {**sale, "record_id": name, "source_system": "b", "source_ref": name, "relation": "related"}])
        assert cut.relations[sale["payer"]] == "unknown"


@pytest.mark.parametrize("ids", [("a", "b"), ("b", "a")])
def test_reports_that_disagree_on_a_rate_give_no_value_whichever_is_shown(ids):
    rows = raw()
    sale = next(r for r in rows if r["kind"] == "line" and r["operation"] == "client-2")
    rows.remove(sale)

    def rated(record_id, amount):
        rate = {"amount": amount, "asset": "USD", "decimals": 2, "rate_ref": "desk", "rate_at": sale["at"]}
        return {**sale, "record_id": record_id, "source_ref": record_id, "reporting": rate if amount else None,
                "money": {"amount": "120000000", "asset": "USDC", "decimals": 6}}

    def value(*amounts):
        [line] = [x for x in cut_of([*rows, *map(rated, ids, amounts)]).lines if x.operation == "client-2"]
        return line.value

    assert value("12000", "24000") is None
    assert value("12000", "12000") == value("12000", None) == 12000


@pytest.mark.parametrize("verification", ["failed", "claimed"])
def test_a_group_that_nothing_supports_joins_nobody(verification):
    rows = [{**r, "verification": verification} if r["kind"] == "group" else r for r in raw()]
    names = set(engine.scopes(cut_of(rows)))
    assert "actor/atlas" not in names and not any(n.startswith("group/") for n in names)


def test_paying_a_bill_late_moves_the_suppliers_income_and_not_the_buyers_expense():
    rows = raw()
    hire = next(r for r in rows if r.get("line_kind") == "hire" and r["mandate"] == "desk")
    paid = {**hire, "record_id": "paid-late", "source_ref": "paid-late", "stage": "settled", "at": synthetic.day(45)}
    owed = [{**r, "stage": "billed"} if r is hire else r for r in rows]
    supplier = f"mandate/{hire['supplier']}"

    def read(given):
        views = engine.project(cut_of(given), ["mandate/desk", supplier, synthetic.GROUP])["views"]
        return {n: [(p["spend"], p["contract_income"]) for p in v["periods"]] for n, v in views.items()}

    before, after = read(owed), read([*owed, paid])
    assert after["mandate/desk"] == before["mandate/desk"]
    assert after[synthetic.GROUP] == before[synthetic.GROUP]
    income = [int(b[1]) - int(a[1]) for a, b in zip(before[supplier], after[supplier])]
    assert [i > 0 for i in income] == [False, True, False]
    [counted] = [c for c in explain(cut_of([*owed, paid]), hire["operation"])["counted_in"] if c["scope"] == supplier]
    assert counted["period"] == 1


def test_an_actor_whose_name_looks_like_a_split_scope_is_not_joined_to_it():
    rows = [r for r in raw() if r["kind"] != "group"]
    job = next(r for r in rows if r["kind"] == "mandate" and r["organization"] == "south")
    rows.append({**job, "record_id": "other", "source_ref": "other", "actor_ref": "atlas@north"})
    found = engine.scopes(cut_of(rows))
    assert found["actor/atlas@north"] == {"other"} and "other" not in found["actor/atlas @ north"]


@pytest.mark.parametrize(("verification", "period"), [("claimed", 1), ("provider_reported", 0)])
def test_only_a_supported_report_dates_a_supported_expense(verification, period):
    rows = raw()
    cost = next(r for r in rows if r.get("line_kind") == "cost" and r["mandate"] == "desk")
    paid = {**cost, "stage": "settled", "at": synthetic.day(45), "verification": "verified"}
    early = {**cost, "record_id": "early", "source_ref": "early", "stage": "incurred", "at": synthetic.day(5),
             "verification": verification}
    cut = cut_of([*(paid if r is cost else r for r in rows), early])
    assert cut.by_operation()[cost["operation"]].period == period


@pytest.mark.parametrize("names", [("a-copy", "z-copy"), ("z-copy", "a-copy")])
@pytest.mark.parametrize(("second", "kept"), [("verified", []), ("claimed", [0])])
def test_shared_evidence_is_judged_the_same_whatever_the_operations_are_called(names, second, kept):
    rows = [r for r in raw() if r.get("operation") != "client-2"]
    sale = _line(raw(), "client-2")
    pair = [{**sale, "record_id": n, "operation": n, "source_ref": "one-receipt", "verification": v}
            for n, v in zip(names, (sale["verification"], second))]
    held = cut_of([*rows, *pair]).by_operation()
    assert [i for i, n in enumerate(names) if n in held] == kept
