"""Orders and subcontracts: trees, authority at the time of ordering, and what does not fit."""
from __future__ import annotations

import json

import pytest

from intelligence.work_evidence.contracts import ObservedGrant
from intelligence.work_evidence.economics import synthetic
from intelligence.work_evidence.economics.lenses import seller
from intelligence.work_evidence.economics.orders import order_findings, order_tree

from .conftest import cut_of, raw
from .test_accounts import mandate, row

NOW = synthetic.day(90)


def _get(rows, record_id, kind="engagement"):
    return next(r for r in rows if r["kind"] == kind and r["record_id"] == record_id)


def _node(rows, order):
    return next(n for n in order_tree(cut_of(rows))["orders"] if n["order_id"] == order)


def _codes(rows, subject, now=NOW, **options):
    return [f["code"] for f in order_findings(cut_of(rows), now=now, **options) if f["subject"] == subject]


def _grant(grant_id, **fields):
    return ObservedGrant.from_dict({"grant_id": grant_id, "grantor_ref": "north", "grantee_agent_ref": "atlas",
                                    "actions": ["buy"], "resources": ["work"], "issued_at": synthetic.day(0),
                                    **fields}).to_dict()


def test_two_levels_of_subcontracting_keep_every_party():
    tree = order_tree(cut_of(raw()))
    first = [n for n in tree["orders"] if n["order_id"].endswith("-0")]
    assert [(n["order_id"], n["depth"], n["children"]) for n in first if n["order_id"] != "order-other-0"] == [
        ("order-client-0", 0, ["order-job-0"]), ("order-job-0", 1, ["order-reviewer-0"]), ("order-reviewer-0", 2, [])]
    assert [(n["buyer"], n["supplier"], n["paid"]) for n in first if n["depth"]] == [
        ("desk", "audit", "4000"), ("audit", "review", "1000")]
    assert tree["loops"] == [] and order_findings(cut_of(raw()), now=NOW) == []


def test_who_commissioned_a_task_stays_apart_from_who_did_it():
    rows = raw()
    _get(rows, "order-job-0").update(commissioned_by="atlas", executed_by="iris")
    node = _node(rows, "order-job-0")
    assert (node["commissioned_by"], node["executed_by"]) == ("atlas", "iris")


def test_the_same_delivery_and_payment_reported_twice_count_once():
    rows = raw()
    pay = _get(rows, "job-0", "line")
    rows += [dict(_get(rows, "order-job-0")), {**pay, "record_id": "again", "source_ref": "again"}]
    tree = order_tree(cut_of(rows))
    assert [n["paid"] for n in tree["orders"] if n["order_id"] == "order-job-0"] == ["4000"]
    assert order_tree(cut_of(raw())) == tree


def test_a_loop_is_reported_and_every_order_still_appears_once():
    rows = raw()
    _get(rows, "order-client-0")["parent_order"] = "order-reviewer-0"
    rows.append({**_get(rows, "order-other-0"), "record_id": "hanger", "parent_order": "order-job-0"})
    tree = order_tree(cut_of(rows))
    loop = ["order-client-0", "order-job-0", "order-reviewer-0"]
    assert tree["loops"] == [loop]
    ids = [n["order_id"] for n in tree["orders"]]
    assert len(ids) == len(set(ids)) == sum(r["kind"] == "engagement" for r in rows)
    assert all(_codes(rows, key) == ["parent_loop"] for key in loop) and _codes(rows, "hanger") == []


def test_a_very_deep_tree_can_be_read_and_sent():
    rows = raw()
    base = _get(rows, "order-other-0")
    rows += [{**base, "record_id": f"deep-{i}", "parent_order": f"deep-{i - 1}" if i else None} for i in range(3000)]
    tree = order_tree(cut_of(rows))
    assert max(n["depth"] for n in tree["orders"]) == 2999 and json.dumps(tree)


def test_a_missing_parent_is_named():
    rows = raw()
    _get(rows, "order-job-0")["parent_order"] = "elsewhere"
    assert _codes(rows, "order-job-0") == ["missing_parent"]
    assert _node(rows, "order-job-0")["depth"] == 0


@pytest.mark.parametrize("mandate", ["desk", "audit"])
@pytest.mark.parametrize("field", ["valid_to", "revoked_at"])
def test_an_order_placed_after_a_mandate_ended_is_outside_authority(mandate, field):
    rows = raw()
    _get(rows, mandate, "mandate")[field] = synthetic.day(10)
    assert "ordered_outside_authority" in _codes(rows, "order-job-1")
    assert "ordered_outside_authority" not in _codes(rows, "order-job-0")


def test_a_late_settlement_is_not_a_new_action():
    rows = raw()
    _get(rows, "desk", "mandate")["revoked_at"] = synthetic.day(10)
    _get(rows, "job-0", "line")["at"] = synthetic.day(20)
    assert _codes(rows, "order-job-0") == []
    late = next(f for f in order_findings(cut_of(rows), now=NOW) if f["subject"] == "order-job-1")
    assert "not by when it was paid" in late["text"]


def test_an_expired_or_revoked_grant_and_the_one_above_it_are_checked():
    rows = raw()
    _get(rows, "order-job-1")["grant_id"] = "child"
    child = _grant("child", parent_grant_id="top")
    for top in (_grant("top", expires_at=synthetic.day(20)), _grant("top", revoked_at=synthetic.day(20))):
        assert _codes(rows, "order-job-1", grants=[child, top]) == ["ordered_outside_authority"]
        assert _codes(rows, "child", grants=[child, top]) == ["child_outlives_parent"]
    assert _codes(rows, "order-job-1", grants=[child, _grant("top")]) == []


def test_a_mandate_may_not_outlive_the_one_above_it():
    rows = raw()
    _get(rows, "audit", "mandate").update(parent_mandate="desk", valid_to=synthetic.day(60))
    assert _codes(rows, "audit") == []
    _get(rows, "desk", "mandate")["valid_to"] = synthetic.day(40)
    assert _codes(rows, "audit") == ["child_outlives_parent"]
    assert "ordered_outside_authority" in _codes(rows, "order-reviewer-2")


@pytest.mark.parametrize("change, code", [
    ({"acceptance": "pending", "accepted_at": None}, "paid_unaccepted"),
    ({"acceptance": "disputed", "accepted_at": None}, "paid_unaccepted"),
    ({"acceptance": "returned", "accepted_at": None}, "returned_but_paid"),
    ({"verification": "claimed"}, "paid_unaccepted"),
    ({"due_at": synthetic.day(3)}, "delivered_after_due"),
])
def test_failed_or_unconfirmed_work_is_reported(change, code):
    rows = raw()
    _get(rows, "order-job-0").update(change)
    assert _codes(rows, "order-job-0") == [code]


def test_returned_work_is_settled_only_by_a_proven_refund():
    rows = raw("refund")
    order = _get(rows, "order-client-1")
    order.update(acceptance="returned", accepted_at=None)
    found = [f for f in order_findings(cut_of(rows), now=NOW) if f["subject"] == "order-client-1"]
    assert found[0]["code"] == "returned_but_paid"
    assert found[0]["amounts"] == [{"asset": "USD", "decimals": 2, "amount": "2000"}]
    back = _get(rows, "reversal-2", "line")
    back["money"] = {**back["money"], "amount": "12000"}
    assert _codes(rows, "order-client-1") == []
    back["verification"] = "claimed"
    assert _codes(rows, "order-client-1") == ["returned_but_paid"]


@pytest.mark.parametrize("change", [{"verification": "claimed"}, {"stage": "denied"}, {"stage": "billed"}])
def test_an_unproven_or_refused_payment_is_not_paid(change):
    rows = raw()
    _get(rows, "order-job-0").update(acceptance="returned", accepted_at=None)
    _get(rows, "job-0", "line").update(change)
    node = _node(rows, "order-job-0")
    assert node["paid"] == "0" and "returned_but_paid" not in node["issues"]
    assert node["claimed"]["paid"] == ("4000" if "verification" in change else "0")


def test_a_payment_in_another_asset_is_listed_and_not_converted():
    rows = raw()
    _get(rows, "job-0", "line")["money"] = {"amount": "40000000", "asset": "USDC", "decimals": 6}
    _get(rows, "order-job-0").update(acceptance="pending", accepted_at=None)
    node = _node(rows, "order-job-0")
    assert node["paid"] == "0"
    assert node["unvalued"] == [{"what": "paid", "asset": "USDC", "decimals": 6, "amount": "40000000"}]
    assert node["issues"] == ["paid_unaccepted"]


def test_a_payment_to_someone_else_does_not_pay_the_order():
    rows = raw()
    _get(rows, "job-0", "line")["supplier"] = "stranger"
    assert _node(rows, "order-job-0")["paid"] == "0"


def test_findings_know_only_what_had_happened_by_now():
    rows = raw()
    _get(rows, "order-client-2").update(acceptance="returned", accepted_at=None)
    assert _codes(rows, "order-client-2", now=synthetic.day(30)) == []
    assert _codes(rows, "order-client-2") == ["returned_but_paid"]


def _split(*refunds):
    """One payment of 100 for o1 (60) and o2 (40), and what was given back."""
    money = {"asset": "USD", "decimals": 2}
    orders = [row("engagement", o, buyer="client", supplier="ma", ordered_at=synthetic.day(1), delivered_at=synthetic.day(2),
                  acceptance="accepted") for o in ("o1", "o2")]
    sale = row("line", "sale", operation="sale", line_kind="sale", mandate="ma", payer="client", relation="independent",
               at=synthetic.day(2), money={"amount": "100", **money},
               allocations=[{"order": "o1", "amount": "60"}, {"order": "o2", "amount": "40"}])
    back = [row("line", f"back-{i}", operation=f"back-{i}", line_kind="refund", mandate="ma", original="sale",
                at=synthetic.day(3),
                money={"amount": str(n), **money}, **({"order": o} if o else {}))
            for i, (n, o) in enumerate(refunds)]
    cut = cut_of([mandate("ma", "a"), *orders, sale, *back])
    sold = seller(cut, "mandate/ma", now=NOW)
    return {o["order"]: (o["net"], o["state"]) for o in sold["orders"]}, sold, cut


def test_a_full_refund_of_a_split_payment_reaches_every_order():
    for refunds in ([(100, None)], [(30, None), (70, None)], [(60, "o1"), (40, None)]):
        nets, sold, _ = _split(*refunds)
        assert nets == {"o1": ("0", "refunded"), "o2": ("0", "refunded")} and sold["repeat_customers"] == []


def test_a_refund_that_names_its_order_leaves_the_other_alone():
    nets, _, cut = _split((25, "o1"))
    assert (nets["o1"][0], nets["o2"][0]) == ("35", "40") and not _split_codes(cut)


def test_a_part_refund_that_names_no_order_leaves_the_nets_unknown():
    nets, sold, cut = _split((30, None))
    assert {net for net, _ in nets.values()} == {None} and _split_codes(cut) == {"o1", "o2"}
    assert None in {t["net"] for t in sold["totals"].values()}
    assert [(r["orders"], r["net"]) for r in sold["repeat_customers"]] == [(["o1", "o2"], "70")]


def _split_codes(cut):
    return {f["subject"] for f in order_findings(cut, now=NOW) if f["code"] == "refund_not_placed"}
