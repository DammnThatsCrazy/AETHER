"""Explain this dollar: the trail behind one operation, including what is missing."""
from __future__ import annotations

import json

import pytest

from intelligence.work_evidence.economics import engine, synthetic
from intelligence.work_evidence.economics.contracts import parse_record
from intelligence.work_evidence.economics.explain import explain

from .conftest import cut_of, raw


def _get(rows, record_id, kind="line"):
    return next(r for r in rows if r["kind"] == kind and r["record_id"] == record_id)


def _explain(rows, operation, *, load=True):
    records = [parse_record(r) for r in rows] if load else []
    return explain(cut_of(rows), operation, records=records)


def _step(got, name):
    return next(s for s in got["steps"] if s["step"] == name)


def _as(got):
    return {c["as"]: c["scopes"] for c in got["counts_as"]}


def _missing(got):
    return {m["code"] for m in got["missing"]}


def _leg(leg_id, leg="destination_payout", state="final", **fields):
    return {"kind": "route_leg", "record_id": leg_id, "source_system": "chain", "source_ref": leg_id,
            "verification": "verified", "operation": "client-0", "protocol": "p", "leg": leg, "state": state,
            "network": "eip155:8453", "at": synthetic.day(5), **fields}


def test_an_unknown_operation_is_refused():
    with pytest.raises(KeyError, match="operation_not_found"):
        _explain(raw(), "nothing")


def test_a_customer_payment_is_followed_from_permission_to_result():
    rows = raw()
    got = _explain(rows, "client-0")
    assert [s["step"] for s in got["steps"]] == ["authority", "account", "order", "counterparty", "reports", "refunds"]
    assert {s["state"] for s in got["steps"][:5]} == {"observed"}
    assert _as(got).keys() == {"independent"}
    assert {(c["scope"], c["period"], c["amounts"]["independent"]) for c in got["counted_in"]} == {
        (s, 0, "12000") for s in ("mandate/desk", "org/north", "actor/atlas", synthetic.GROUP)}
    assert got["missing"] == [] and json.dumps(got)


def test_an_internal_hire_is_a_cost_an_income_or_nothing_depending_on_who_reads():
    counts = _as(_explain(raw(), "job-0"))
    assert counts["eliminated"] == [synthetic.GROUP]
    assert "mandate/desk" in counts["outsourced"] and "mandate/audit" in counts["contract_income"]


@pytest.mark.parametrize("case", synthetic.CASES)
def test_the_explained_parts_add_up_to_the_engine(case):
    cut = cut_of(raw(case))
    for scope, keys in engine.scopes(cut).items():
        total = {}
        for line in cut.lines:
            for c in explain(cut, line.operation)["counted_in"]:
                if c["scope"] == scope:
                    for k, v in c["amounts"].items():
                        total[k] = total.get(k, 0) + int(v)
        tallies = [engine.tally(cut, keys, i) for i in cut.periods]
        assert total.get("independent", 0) == sum(t.independent for t in tallies)
        assert total.get("cost", 0) + total.get("outsourced", 0) == sum(t.spend for t in tallies)


def test_a_subcontract_lists_the_orders_above_it():
    refs = _step(_explain(raw(), "reviewer-0"), "order")["refs"]
    assert refs[:3] == ["order-reviewer-0", "order-job-0", "order-client-0"]


@pytest.mark.parametrize("field, state", [("valid_to", "expired"), ("revoked_at", "withdrawn")])
def test_permission_is_judged_when_the_order_was_placed(field, state):
    rows = raw()
    _get(rows, "desk", "mandate")[field] = synthetic.day(10)
    assert _step(_explain(rows, "job-1"), "authority")["state"] == state
    _get(rows, "job-0")["at"] = synthetic.day(20)
    assert _step(_explain(rows, "job-0"), "authority")["state"] == "observed"


def test_the_chain_above_a_mandate_is_followed():
    rows = raw()
    audit = _get(rows, "audit", "mandate")
    audit["parent_mandate"] = "desk"
    assert _step(_explain(rows, "hosting-1"), "authority")["refs"] == ["audit", "desk"]
    _get(rows, "desk", "mandate")["revoked_at"] = synthetic.day(10)
    assert _step(_explain(rows, "hosting-1"), "authority")["state"] == "withdrawn"
    audit["parent_mandate"] = "lost"
    assert "parent_authority_not_recorded" in _missing(_explain(rows, "hosting-1"))


def test_an_account_role_must_be_in_force_and_for_this_mandate():
    rows = raw()
    line = _get(rows, "client-0")
    links = [r for r in rows if r["kind"] == "account_link" and r["account_ref"] == line["account_ref"]]
    mine = [r for r in links if r["mandate"] == "desk"]
    assert mine and len(links) > len(mine)  # the account is shared with another mandate
    for link in mine:
        link["withdrawn_at"] = synthetic.day(3)
    assert _step(_explain(rows, "client-0"), "account")["state"] == "withdrawn"
    gone = [r for r in rows if r not in mine]
    assert _step(_explain(gone, "client-0"), "account")["state"] == "unknown"
    del line["account_ref"]
    assert "account_not_named" in _missing(_explain(rows, "client-0"))


def test_a_claim_is_shown_and_never_counts():
    rows = raw()
    _get(rows, "client-0")["verification"] = "claimed"
    got = _explain(rows, "client-0")
    assert _step(got, "reports")["state"] == "unknown" and "provider_report" in _missing(got)
    assert _as(got).keys() == {"unproven"}


def test_only_separate_sources_corroborate():
    rows = raw()
    again = {**_get(rows, "client-0"), "record_id": "again", "source_ref": "again"}
    rows.append(again)
    got = _explain(rows, "client-0")
    assert _step(got, "reports")["state"] == "observed" and len(got["reports"]) == 2
    again["source_system"] = "bank"
    assert _step(_explain(rows, "client-0"), "reports")["state"] == "corroborated"
    bare = _explain(rows, "client-0", load=False)
    assert _step(bare, "reports")["state"] == "observed" and "report_details" in _missing(bare)
    assert {r["record_id"]: r["verification"] for r in bare["reports"]} == {"again": "verified", "client-0": None} or {
        r["record_id"]: r["verification"] for r in bare["reports"]} == {"again": None, "client-0": "verified"}


def test_a_refund_and_its_sale_point_at_each_other():
    rows = raw("refund")
    sale, back = _explain(rows, "client-1"), _explain(rows, "reversal-2")
    assert _step(sale, "refunds")["refs"] == ["reversal-2"] and "in part" in _step(sale, "refunds")["text"]
    assert back["counted_in"][0]["amounts"] == {"independent": "-10000", "refunded": "10000"}
    assert _step(back, "counterparty")["refs"] == ["client-a"]


def test_an_unsettled_payer_is_missing_evidence():
    got = _explain(raw("uncertain"), "client-2")
    assert "payer_relation" in _missing(got) and "unknown" in _as(got)
    rows = raw()
    _get(rows, "client-2")["relation"] = "related"
    assert _step(_explain(rows, "client-0"), "counterparty")["state"] == "disputed"
    _get(rows, "client-2").update(relation="independent", payer="north")
    got = _explain(rows, "client-2")
    assert "own parties" in _step(got, "counterparty")["text"] and _as(got).keys() == {"related"}


def test_transport_adds_no_money():
    rows = raw()
    plain = _explain(rows, "client-0")
    rows += [_leg("out", "origin_deposit", at=synthetic.day(4)), _leg("in")]
    got = _explain(rows, "client-0")
    assert [s["refs"][0] for s in got["steps"] if s["step"] == "route"] == ["out", "in"]
    assert got["counted_in"] == plain["counted_in"] and got["missing"] == []


@pytest.mark.parametrize("leg, state", [
    (_leg("x", state="reorged"), "withdrawn"), (_leg("x", state="held"), "disputed"),
    (_leg("x", state="reported"), "unknown"), (_leg("x", verification="claimed"), "unknown"),
])
def test_a_route_that_is_not_final_says_so(leg, state):
    got = _explain([*raw(), leg], "client-0")
    assert _step(got, "route")["state"] == state and "route_not_final" in _missing(got)


@pytest.mark.parametrize("load", [True, False])
def test_an_operation_that_was_set_aside_is_explained_with_the_reason(load):
    rows = raw()
    rows.append({**_get(rows, "client-2"), "record_id": "other", "source_ref": "other", "payer": "someone"})
    got = _explain(rows, "client-2", load=load)
    assert {s["reason"] for s in got["set_aside"]} == {"conflicting_operation"}
    assert _step(got, "set_aside")["state"] == "disputed" and got["counted_in"] == []
    assert _as(got).keys() == {"set_aside"} and "mandate/desk" in _as(got)["set_aside"]
    assert (got["money"] is not None) is load


def test_a_line_on_an_unknown_mandate_is_explained():
    rows = raw()
    _get(rows, "client-2")["mandate"] = "ghost"
    got = _explain(rows, "client-2")
    assert got["set_aside"][0]["reason"] == "unknown_mandate" and "authority_not_recorded" in _missing(got)


def test_an_amount_with_no_rate_and_one_outside_the_periods():
    rows = raw()
    _get(rows, "client-0")["money"] = {"amount": "1", "asset": "ETH", "decimals": 18}
    got = _explain(rows, "client-0")
    assert "sourced_rate" in _missing(got) and _as(got).keys() == {"no_value"} and got["value"] is None
    late = explain(cut_of(raw(), periods=1), "client-2")
    assert late["counted_in"] == [] and "outside_period" in _missing(late)


def test_an_order_that_was_not_delivered_or_accepted_is_missing_evidence():
    rows = raw()
    order = _get(rows, "order-client-0", "engagement")
    order.update(delivered_at=None, acceptance="pending", accepted_at=None)
    assert _missing(_explain(rows, "client-0")) == {"delivery_not_recorded", "acceptance_not_recorded"}
    order["acceptance"] = "disputed"
    assert _step(_explain(rows, "client-0"), "order")["state"] == "disputed"
    rows.remove(order)
    assert "order_not_recorded" in _missing(_explain(rows, "client-0"))
