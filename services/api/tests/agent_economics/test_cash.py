"""Permission, money that is there, and pace: three reads that never mix."""
from __future__ import annotations

import pytest

from intelligence.work_evidence.economics import cash

from .conftest import cut_of, raw
from .test_bills import buy, codes, day, line, money, rec, use


def mandate(key, cap=None, **fields):
    return rec("mandate", key, actor_ref=f"agent-{key}", actor_kind="agent", organization="north",
               **{"valid_from": day(0), **({"cap": money(cap)} if cap is not None else {}), **fields})


def cost(record_id, amount, who="desk", **fields):
    return line(record_id, amount, **{"stage": "settled", "account_ref": "acct", **fields, "mandate": who})


def sale(record_id, amount, **fields):
    return line(record_id, amount, kind="sale", payer="client", relation="independent",
                **{"account_ref": "acct", **fields})


def balance(record_id, amount, at, **fields):
    asset, decimals = fields.pop("asset", "USD"), fields.pop("decimals", 2)
    return rec("balance", record_id, at=day(at), total=money(amount, asset, decimals),
               **{"account_ref": "acct", **fields})


def promise(record_id, amount, who="desk", **fields):
    return rec("commitment", record_id, mandate=who, money=money(amount), made_at=day(1), **fields)


def confirmed(*who):
    return [rec("coverage", f"cover-{w}", mandate=w, period_start=day(0), period_end=day(90), bills_complete=True,
                receipts_complete=True) for w in who]


def budget(rows, at=20):
    return {b["mandate"]: b for b in cash.budgets(cut_of(rows), at=day(at))}


def pace(rows, at=30, asset="USD", pool=None):
    found = cash.runway(cut_of(rows), at=day(at))
    return next(r for r in found if (r["asset"], r["credit_pool"]) == (asset, pool))


# ---- budgets

FAMILY = [mandate("top", 1000), mandate("a", 800, parent_mandate="top"), mandate("b", 800, parent_mandate="top")]


def test_the_demo_desk_has_210_dollars_left_after_its_first_period():
    desk = next(b for b in cash.budgets(cut_of(raw()), at=day(20)) if b["mandate"] == "desk")
    assert (desk["cap"], desk["spent"], desk["committed"], desk["remaining"]) == ("30000", "8000", "1000", "21000")


def test_two_children_share_their_parents_room():
    got = budget([*FAMILY, cost("x", 700, "a")])
    assert (got["b"]["remaining"], got["b"]["usable"], got["b"]["limited_by"]) == ("800", "300", "top")
    assert (got["a"]["usable"], got["a"]["limited_by"]) == ("100", "a")
    assert (got["top"]["spent"], got["top"]["spent_below"], got["top"]["usable"]) == ("0", "700", "300")


def test_a_grandchild_uses_every_limit_above_it():
    got = budget([*FAMILY, mandate("c", 500, parent_mandate="a"), cost("x", 400, "c"), promise("p", 50, "c")])
    assert [got[k]["remaining"] for k in ("c", "a", "top")] == ["50", "350", "550"]


def test_a_parent_without_a_limit_still_passes_on_the_one_above():
    rows = [mandate("top", 100), mandate("mid", parent_mandate="top"), mandate("low", 500, parent_mandate="mid")]
    got = budget(rows)
    assert set(got) == {"top", "low"} and (got["low"]["usable"], got["low"]["parents"]) == ("100", ["mid", "top"])


def test_a_payment_inside_one_limit_cancels():
    hire = line("job", 300, kind="hire", supplier="a", mandate="top")
    got = budget([*FAMILY, hire, cost("x", 200, "a")])
    assert (got["top"]["spent"], got["top"]["spent_below"]) == ("0", "200")


@pytest.mark.parametrize("rows, code", [
    ([mandate("a", 10, parent_mandate="b"), mandate("b", 10, parent_mandate="a")], "parent_loop"),
    ([mandate("a", 10, parent_mandate="gone")], "missing_parent"),
    ([mandate("a", 10, verification="claimed")], "claimed_permission"),
    ([mandate("a", 10), cost("x", 1, "a", asset="ETH", decimals=18)], "other_asset"),
    ([mandate("a", 10), mandate("p", cap=None, valid_from=day(0)), cost("x", 1, "a"), cost("y", 2, "a", op="x")],
     "quarantined_lines"),
    ([mandate("a", 10, parent_mandate="p"), mandate("p", 9) | {"cap": money(9, "USDC", 6)}], "cap_in_another_asset"),
])
def test_an_unclear_chain_gives_no_usable_figure(rows, code):
    got = budget(rows)["a"]
    assert got["usable"] is None and code in codes(got)


@pytest.mark.parametrize("change, state", [
    ({"valid_to": day(20)}, "expired"), ({"revoked_at": day(3)}, "revoked"), ({"valid_from": day(21)}, "not_started"),
    ({"credential_expires_at": day(4)}, "credential_expired"),
])
def test_an_ended_permission_allows_nothing(change, state):
    got = budget([mandate("a", 10, **change), mandate("b", 10, parent_mandate="a")])
    assert (got["a"]["state"], got["a"]["usable"], got["b"]["usable"]) == (state, "0", "0")
    assert codes(got["b"]) == ["parent_not_active"]


def test_spending_outside_the_dates_is_shown_apart():
    got = budget([mandate("a", 100, revoked_at=day(10)), cost("in", 30, "a"), cost("out", 40, "a", at=12)])["a"]
    assert (got["spent"], got["spent_outside"], got["remaining"]) == ("30", "40", "70")


def test_a_top_up_uses_no_expense_room_and_its_use_does():
    got = budget([mandate("desk", 100), buy(90), use(20, "u")])["desk"]
    assert (got["spent"], got["remaining"]) == ("20", "80")


def test_a_closed_promise_frees_its_room():
    rows = [mandate("desk", 100), promise("p", 60, closed_at=day(10))]
    assert (budget(rows, at=5)["desk"]["usable"], budget(rows)["desk"]["usable"]) == ("40", "100")


# ---- liquidity

def test_locked_reserved_and_due_money_come_off_once():
    rows = [mandate("desk"), balance("b", 1000, 10, locked="100", reserved="50"), promise("now", 30, account_ref="acct"),
            promise("later", 40, account_ref="acct", due_at=day(60)), promise("nowhere", 5),
            promise("elsewhere", 6, account_ref="other")]
    got = cash.liquidity(cut_of(rows), at=day(20))[0]
    assert (got["spendable"], got["due"], got["due_later"], got["due_without_account"]) == ("820", "30", "40", "5")
    assert (got["as_of"], got["age_days"]) == (day(10), 10)


def test_an_overcommitted_account_goes_below_zero():
    rows = [mandate("desk"), balance("b", 10, 1), promise("p", 30, account_ref="acct")]
    assert cash.liquidity(cut_of(rows), at=day(20))[0]["spendable"] == "-20"


def test_a_later_balance_is_not_read_early():
    rows = [balance("b1", 10, 1), balance("b2", 99, 30)]
    assert cash.liquidity(cut_of(rows), at=day(20))[0]["total"] == "10"


def test_a_claimed_balance_is_shown_and_not_spendable():
    got = cash.liquidity(cut_of([balance("b", 10, 1, verification="claimed")]), at=day(20))[0]
    assert (got["total"], got["spendable"], codes(got)) == ("10", None, ["claimed_balance"])


def test_two_balances_for_one_moment_are_a_conflict():
    got = cash.liquidity(cut_of([balance("b", 10, 1), balance("c", 11, 1)]), at=day(20))[0]
    assert (got["spendable"], codes(got)) == (None, ["conflicting_balances"])


def _checked(*extra, closing=1160):
    rows = [mandate("desk"), balance("b1", 1000, 1), sale("s", 200), cost("c", 40), balance("b2", closing, 20), *extra]
    return cash.liquidity(cut_of(rows), at=day(25))[0]["checks"][0]


def test_opening_plus_moves_matches_closing():
    got = _checked(line("bill", 9, stage="incurred"), buy(5, account_ref="other"))
    assert (got["in"], got["out"], got["difference"], got["state"]) == ("200", "40", "0", "reconciled")


def test_money_that_moved_without_a_line_is_a_difference():
    got = _checked(closing=1150)
    assert (got["difference"], got["state"]) == ("-10", "difference")


def test_money_leaves_when_a_bill_is_paid_not_when_it_is_incurred():
    got = _checked(line("use", 70, op="late", stage="incurred", at=10),
                   line("paid", 70, op="late", stage="settled", at=22, account_ref="acct"))
    assert got["state"] == "reconciled"


@pytest.mark.parametrize("extra, code", [
    (line("lost", 5, stage="settled"), "line_without_account"),
    (line("move", 5, kind="transfer", account_ref="acct"), "transfer_direction"),
    (cost("claim", 5, verification="claimed"), "claimed_lines"),
    (line("job", 5, kind="hire", supplier="desk", mandate="boss", account_ref="other"), "internal_receipt"),
])
def test_a_check_with_a_blind_spot_is_not_checkable(extra, code):
    got = _checked(extra, mandate("boss"))
    assert (got["state"], got["difference"]) == ("not_checkable", None) and code in codes(got)


def test_service_credit_is_a_separate_row_and_is_checked_by_pool():
    rows = [mandate("desk"), balance("b", 10, 1), balance("p1", 0, 0, credit_pool="credits"), buy(100), use(30, "u"),
            balance("p2", 70, 9, credit_pool="credits")]
    got = cash.liquidity(cut_of(rows), at=day(20))
    assert [(r["kind"], r["total"]) for r in got] == [("money", "10"), ("service_credit", "70")]
    assert got[1]["checks"][0]["state"] == "reconciled"


# ---- runway

BASE = [mandate("desk"), *confirmed("desk")]


def test_days_left_is_a_whole_number_from_whole_amounts():
    got = pace([*BASE, cost("c", 70), balance("b", 100, 29)])
    assert (got["burn"], got["days_left"]) == ({"amount": "70", "days": 30}, 42)
    assert "not a forecast" in got["label"]


def test_no_burn_is_not_a_number_of_days():
    got = pace([*BASE, sale("s", 90), cost("c", 90), balance("b", 100, 29)])
    assert (got["state"], got["days_left"]) == ("not_burning", None)


def test_frozen_money_buys_no_time():
    rows = [*BASE, cost("c", 30), balance("b", 100, 29, locked="90")]
    assert pace(rows)["days_left"] == 10
    assert pace([*BASE, cost("c", 30), balance("b", 100, 29, locked="100")])["state"] == "nothing_left"


def test_a_refund_counts_in_the_period_it_is_paid():
    rows = [*BASE, sale("s", 100), cost("c", 100), balance("b", 90, 29),
            line("back", 60, kind="refund", original="s", at=40, account_ref="acct")]
    assert pace(rows, at=30)["state"] == "not_burning"
    later = pace(rows, at=60)
    assert (later["burn"], later["days_left"]) == ({"amount": "60", "days": 60}, 90)


def test_losing_the_sponsor_shortens_the_time_left():
    rows = [*BASE, cost("c", 60), cost("gift", 30, paid_by="sponsor"), balance("b", 90, 29),
            line("grant", 30, kind="subsidy", payer="sponsor", account_ref="acct"),
            line("seed", 500, kind="seed", account_ref="acct")]
    got = pace(rows)
    assert got["days_left"] == 90
    assert got["without_sponsor"] == {"burn": "90", "state": "burning", "days_left": 30}


def test_credit_has_its_own_pace_and_is_not_money():
    rows = [*BASE, buy(100, account_ref="acct"), use(75, "u"), balance("b", 200, 29)]
    assert (pace(rows, pool="credits")["days_left"], pace(rows)["burn"]["amount"]) == (10, "100")


def test_used_up_credit_leaves_no_days():
    got = pace([*BASE, buy(100), use(100, "u")], pool="credits")
    assert (got["state"], got["days_left"]) == ("nothing_left", 0)


def test_a_providers_credit_balance_beats_our_own_sum():
    got = pace([*BASE, buy(100), use(60, "u"), balance("p", 20, 29, credit_pool="credits")], pool="credits")
    assert (got["left"], got["days_left"]) == ("20", 10)


def test_assets_are_never_added_together():
    rows = [*BASE, cost("c", 30), balance("b", 100, 29), balance("e", 5, 29, asset="ETH", decimals=18)]
    assert (pace(rows)["days_left"], pace(rows, asset="ETH")["state"]) == (100, "not_burning")


@pytest.mark.parametrize("rows, at, code", [
    ([mandate("desk"), cost("c", 5), balance("b", 9, 29)], 30, "missing_costs"),
    ([*BASE, cost("c", 5), balance("b", 9, 1)], 29, "no_finished_period"),
    ([*BASE, cost("c", 5)], 30, "no_balance"),
    ([*BASE, cost("c", 5), balance("b", 9, 1, verification="claimed")], 30, "unknown_balance"),
    ([*BASE, cost("c", 5, verification="claimed"), balance("b", 9, 1)], 30, "claimed_lines"),
])
def test_a_pace_with_a_gap_is_unknown(rows, at, code):
    got = pace(rows, at=at)
    assert (got["state"], got["days_left"]) == ("unknown", None) and code in codes(got)


@pytest.mark.parametrize("ids", [("a", "z"), ("z", "a")])
def test_who_paid_does_not_hang_on_which_report_is_shown(ids):
    def read(*payers):
        reports = [{**cost("c", 60), "record_id": i, "source_ref": i, **({"paid_by": p} if p else {})}
                   for i, p in zip(ids, payers)]
        return pace([*BASE, *reports, balance("b", 90, 29)])["state"]

    assert read(None, "sponsor") == "not_burning"
    assert read("north", None) == "burning"  # the team's own organization is no sponsor
    assert read("sponsor", "other") == "unknown"


def test_paying_a_bill_after_the_window_does_not_change_the_pace():
    owed = [*BASE, cost("c", 100, stage="incurred", at=5), balance("b", 1000, 89)]
    paid = {**cost("c", 100, at=95), "record_id": "paid", "source_ref": "paid"}
    before, after = pace(owed, at=90), pace([*owed, paid], at=90)
    assert before["burn"]["amount"] == "100" and after == before
