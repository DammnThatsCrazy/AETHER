"""The platform reader, the study counts, split payments and payments the network took back."""
from __future__ import annotations

import pytest

from intelligence.work_evidence.contracts import ContractError, parse_time
from intelligence.work_evidence.economics import cash, engine, lenses, orders, synthetic
from intelligence.work_evidence.economics.contracts import parse_record
from intelligence.work_evidence.economics.counts import counts, lag
from intelligence.work_evidence.economics.platform_view import platform

from .conftest import cut_of, raw
from .test_accounts import day, link, mandate, row, spend

NOW = parse_time(day(40), "now")


def order(key, **fields):
    return row("engagement", key, **{"buyer": "ma", "supplier": "shop", "ordered_at": day(5), **fields})


def split(*parts, amount=100, **fields):
    out = spend("pay", "ma", **{"line_kind": "hire", "supplier": "shop", **fields,
                                "money": {"amount": str(amount), "asset": "USD", "decimals": 2},
                                "allocations": [{"order": o, "amount": str(n)} for o, n in parts]})
    out.pop("category")
    return out


# ------------------------------------------------------------------ platform

def test_a_permission_that_ended_and_is_open_elsewhere_is_named():
    rows = [mandate("ma", "a", revoked_at=day(10), policy_version="v1"), link("l", "a", mandate="ma")]
    found = platform(cut_of(rows), "mandate/ma", now=NOW)
    assert found["totals"]["ended_and_still_open_elsewhere"] == 1
    closed = [rows[0], link("l", "a", mandate="ma", withdrawn_at=day(11))]
    [one] = platform(cut_of(closed), "mandate/ma", now=NOW)["permissions"]
    assert (one["still_open"], one["slowest_close_minutes"]) == ([], 24 * 60)


def test_a_running_permission_is_not_called_ended():
    [one] = platform(cut_of([mandate("ma", "a", valid_to=day(80)), link("l", "a", mandate="ma")]), "mandate/ma",
                     now=NOW)["permissions"]
    assert (one["ended_at"], one["still_open"]) == (None, [])


# ------------------------------------------------------------------ split payments

def test_one_payment_for_two_orders_counts_once_and_pays_each_its_part():
    cut = cut_of([mandate("ma", "a"), order("o1"), order("o2"), split(("o1", 60), ("o2", 30))])
    assert engine.tally(cut, ["ma"], 0).spend == 100
    money = orders.order_money(cut)
    assert {k: m.value["paid"] for k, m in money.items()} == {"o1": 60, "o2": 30}
    found = lenses.buyer(cut, "mandate/ma", now=NOW)
    assert {r["order"]: r["spend"] for r in found["by_order"]} == {"o1": "60", "o2": "30", None: "10"}
    assert found["spend"] == "100"


@pytest.mark.parametrize("bad", [split(("o1", 60), ("o2", 60)), split(("o1", 1), ("o1", 1)),
                                 {**split(("o1", 1)), "order": "o1"}])
def test_a_split_that_does_not_fit_is_refused(bad):
    with pytest.raises(ContractError):
        parse_record(bad)


# ------------------------------------------------------------------ taken back by the network

def leg(key, state, at, **fields):
    return row("route_leg", key, **{"operation": "op", "protocol": "direct", "leg": "destination_payout",
                                    "state": state, "network": "base", "at": day(at), **fields})


def test_a_dropped_payment_stops_counting_until_it_is_seen_again():
    rows = [mandate("ma", "a"), spend("op", "ma"), leg("one", "reorged", 11)]
    assert [q["reason"] for q in cut_of(rows).quarantined] == ["payment_dropped"]
    assert not cut_of([*rows, leg("two", "final", 12)]).quarantined
    assert not cut_of([*rows[:2], leg("one", "reorged", 11, verification="claimed")]).quarantined


# ------------------------------------------------------------------ pace

def test_the_harder_cases_are_never_kinder_than_today():
    for r in cash.runway(cut_of(raw()), at=parse_time(day(90), "at")):
        for case in ("without_largest_payer", "dearer_compute"):
            assert int(r[case]["burn"]) >= int(r["burn"]["amount"])


def test_the_buyer_reads_spend_by_project_deployment_and_budget():
    usd = {"amount": "100", "asset": "USD", "decimals": 2}
    rows = [mandate("top", "a", cap=usd), mandate("ma", "a", parent_mandate="top", project_ref="p", deployment_ref="d"),
            spend("op", "ma", money=usd)]
    found = lenses.buyer(cut_of(rows), "mandate/ma", now=NOW)
    assert (found["by_project"][0]["project"], found["by_deployment"][0]["deployment"],
            found["by_budget"][0]["budget"]) == ("p", "d", "top")


# ------------------------------------------------------------------ counts

def test_each_step_has_its_own_total_and_an_unseen_step_is_not_a_zero():
    rows = [mandate("shop", "seller"), link("reg", "seller", proof="registry_entry"),
            *(order(f"o{i}", buyer="client", supplier="shop", delivered_at=day(6), acceptance="accepted")
              for i in (1, 2)),
            *(spend(f"s{i}", "shop", line_kind="sale", stage="collected", payer="client", relation="independent",
                    order=f"o{i}", category=None) for i in (1, 2))]
    rows = [{k: v for k, v in r.items() if v is not None} for r in rows]
    stored = [{"kind": r["kind"], "natural_id": r["record_id"], "revision": 1, "body": r, "recorded_at": day(15)}
              for r in rows]
    found = counts(cut_of(rows), stored)
    assert {k: v for k, v in found["registry"].items() if k != "answered_reason"} == {
        "listed": 1, "answered": None, "finished_a_paid_job": 1, "had_a_repeat_buyer": 1}
    assert found["days_to_reconcile"] == {"orders": 2, "median": 10, "longest": 10}
    early = [spend(f"c{i}", "shop", order=f"o{i}") for i in (1, 2)]  # the seller's own costs do not pay the order
    before = [{"kind": "line", "natural_id": r["record_id"], "revision": 1, "body": r, "recorded_at": day(7)} for r in early]
    late = [{**r, "recorded_at": day(8)} if r["kind"] == "engagement" else r for r in stored]
    assert counts(cut_of([*rows, *early]), [*before, *late])["days_to_reconcile"]["median"] == 10
    assert found["accepted_without_an_address"] == {"count": 0, "of": 2}
    assert lag(stored)["longest_days"] == 10


def test_a_sample_can_be_counted():
    found = counts(cut_of(raw()), synthetic.stored())
    assert found["jobs_per_payment"]["jobs"] == found["jobs_per_payment"]["payments"] > 0


def test_each_part_of_a_split_payout_is_taken_back_on_its_own():
    def paid(key, state, at, dollars, tx, **fields):
        return leg(key, state, at, tx_ref=tx, money={"amount": str(dollars * 100), "asset": "USD", "decimals": 2}, **fields)

    def dropped(*legs):
        whole = {"amount": "10000", "asset": "USD", "decimals": 2}
        return bool(cut_of([mandate("ma", "a"), spend("op", "ma", money=whole), *legs]).quarantined)

    large, small = paid("large", "final", 11, 90, "0x1"), paid("small", "final", 14, 10, "0x2")
    gone = paid("gone", "reorged", 13, 90, "0x1")
    assert dropped(large, gone, small) and dropped(gone, small)
    assert not dropped(large, small)
    assert not dropped(large, gone, small, paid("again", "final", 15, 90, "0x1", position="b:1"))
    assert not dropped(large, gone, small, paid("other", "final", 15, 90, "0x3"))  # paid again, elsewhere
    assert not dropped(large, gone, small, paid("new", "final", 15, 89, "0x3", replaces="gone"),
                       paid("newer", "final", 15, 1, "0x4"))
    one, two = (paid(k, "final", 11, 50, "0x1", position=k) for k in ("p:1", "p:2"))
    both = paid("both", "reorged", 12, 50, "0x1")
    assert dropped(one, two, both, paid("half", "final", 13, 50, "0x1", position="q:1"))
