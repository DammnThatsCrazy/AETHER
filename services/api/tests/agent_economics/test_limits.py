"""Limits are compared after the fact. What cannot be checked is counted, never called a breach."""
from __future__ import annotations

import pytest

from intelligence.work_evidence.contracts import ContractError, parse_time
from intelligence.work_evidence.economics.contracts import parse_record
from intelligence.work_evidence.economics.limits import limits
from intelligence.work_evidence.economics.signals import signals

from .conftest import cut_of
from .test_accounts import day, link, mandate, spend

NOW = parse_time(day(60), "now")


def usdc(units):
    return {"amount": str(units), "asset": "USDC", "decimals": 6}


def hire(op, to="shop", **fields):
    out = spend(op, "ma", **{"line_kind": "hire", "supplier": to, "account_ref": None, **fields})
    return {k: v for k, v in out.items() if v is not None and k != "category"}


def check(lines, **rules):
    [found] = limits(cut_of([mandate("ma", "a", **rules), *lines]), now=NOW)
    return found


def broken(found):
    return [(b["rule"], b["operation"]) for b in found["breaches"]]


def test_one_purchase_at_the_limit_is_fine_and_one_unit_more_is_not():
    found = check([hire("at", money=usdc(100)), hire("over", money=usdc(101))], per_purchase=usdc(100))
    assert broken(found) == [("per_purchase", "over")]
    assert (found["breaches"][0]["amount"], found["breaches"][0]["limit"]) == ("101", "100")


def test_a_period_limit_starts_again_and_names_the_purchase_that_crossed_it():
    lines = [hire("a", at=day(0), money=usdc(60)), hire("b", at=day(1), money=usdc(60)),
             hire("c", at=day(1), money=usdc(60)), hire("d", at=day(7), money=usdc(60))]
    found = check(lines, per_period=usdc(100), period_days=7)
    assert broken(found) == [("per_period", "b")] and found["breaches"][0]["amount"] == "180"
    assert "another clock" in found["note"]


def test_the_whole_limit_covers_every_permission_below_it():
    rows = [mandate("ma", "a", cap=usdc(100)), mandate("child", "b", parent_mandate="ma"),
            hire("a", money=usdc(60)), {**hire("b", money=usdc(60)), "mandate": "child"}]
    [found] = limits(cut_of(rows), now=NOW)
    assert broken(found) == [("total", "b")] and found["breaches"][0]["mandate"] == "child"


def test_a_payee_and_a_network_are_checked_only_when_they_are_named():
    lines = [hire("ok", "shop", network="base"), hire("bad", "stranger", network="solana"), spend("cost", "ma")]
    found = check(lines, allowed_payees=["shop"], allowed_networks=["base"])
    assert broken(found) == [("network", "bad"), ("payee", "bad")]
    assert found["unchecked"] == {"network": 1, "payee": 1}


def test_the_network_can_come_from_an_account_with_one_recorded_network():
    found = check([link("l", "a", network="solana"), hire("x", account_ref=link("l", "a")["account_ref"])],
                  allowed_networks=["base"])
    assert broken(found) == [("network", "x")]


@pytest.mark.parametrize("change", [{"verification": "claimed"}, {"verification": "failed"}])
def test_a_claim_breaks_no_limit_and_a_claimed_limit_is_not_read(change):
    assert check([hire("x", money=usdc(500), **change)], per_purchase=usdc(1))["breaches"] == []
    assert limits(cut_of([mandate("ma", "a", per_purchase=usdc(1), **change), hire("x")]), now=NOW) == []


def test_an_amount_in_another_asset_is_unchecked():
    found = check([hire("x")], per_purchase={"amount": "1", "asset": "EUR", "decimals": 2})
    assert (found["breaches"], found["unchecked"]) == ([], {"per_purchase": 1})


def test_a_breach_becomes_a_signal_with_its_evidence_and_what_is_missing():
    found = signals(cut_of([mandate("ma", "a", per_purchase=usdc(1)), hire("x", order="o")]), now=NOW)
    [breach] = [s for s in found if s["kind"] == "limit_breach"]
    assert breach["evidence"] == [{"kind": "line", "record_id": "x"}, {"kind": "mandate", "record_id": "ma"}]
    assert breach["missing"]


def test_a_period_limit_needs_its_length():
    with pytest.raises(ContractError):
        parse_record(mandate("ma", "a", per_period=usdc(1)))
