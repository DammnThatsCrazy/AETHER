"""Intake joins on exact ids, keeps each source's grade, and leaves out what it cannot join."""
from __future__ import annotations

import pytest

from intelligence.work_evidence.contracts import parse_time
from intelligence.work_evidence.economics import engine, intake
from intelligence.work_evidence.economics.contracts import parse_record

from .conftest import raw
from .test_accounts import day, link, mandate, row

GRANT = {"grant_id": "g1", "grantor_ref": "boss", "grantee_agent_ref": "atlas", "actions": ["buy"], "resources": ["*"],
         "issued_at": day(0), "source_ref": "iam:1", "policy_version": "v3"}
ATTEMPT = {"attempt_id": "t1", "grant_id": "g1", "task_ref": "job-1", "trace_id": "tr-1", "deployment_ref": "dep-1"}
COST = {"cost_id": "c1", "attempt_id": "t1", "kind": "tool", "amount": "1.250", "asset": "USD", "at": day(1),
        "stage": "settled", "verification": "provider_reported"}
CALL = {"invocation_id": "i1", "task_id": "job-1", "selected_cost": 0.0123, "currency": "USD", "cost_basis": "billed",
        "observed_at": day(1)}
ORDER = {"commerceOrderRef": "o1", "payments": {
    "p": {"provider": "stripe", "providerPaymentId": "pi_1", "amount": "10.00", "currency": "USD",
          "status": "completed", "occurredAt": day(2)}}}
RECEIPT = {"receipt_id": "r1", "tx_hash": "0x1", "chain": "eip155:8453", "environment": "live", "amount_usd": 0.05,
           "payer": "0xAb", "recipient": "0xCd", "verified": True, "verified_at": day(3)}


def run(held=(), **sources):
    given = {"grants": [GRANT], "attempts": [ATTEMPT], **sources}
    return intake.plan(intake.Sources(**given), [{"body": b} for b in held], organization="north")


def of(found, prefix):
    return [r for r in found.records if r["record_id"].startswith(prefix)]


def why(found):
    return {(s["source"], s["reason"]) for s in found.skipped}


def test_a_grant_becomes_a_permission_with_its_rule_version_and_deployment():
    [found] = run().records
    assert (found["record_id"], found["policy_version"], found["deployment_ref"], found["verification"]) == (
        "g1", "v3", "dep-1", "provider_reported")
    [claim] = run(grants=[{**GRANT, "source_ref": None}]).records
    assert claim["verification"] == "claimed"


def test_a_case_cost_reaches_the_ledger_exactly_and_once():
    [found] = of(run(costs=[COST]), "cost:")
    assert found["money"] == {"amount": "125", "asset": "USD", "decimals": 2} and found["mandate"] == "g1"


def test_a_calculated_price_stays_an_estimate_and_an_unknown_cost_is_no_zero():
    [real] = of(run(ai_calls=[CALL]), "ai:")
    assert (real["stage"], real["verification"], real["money"]["amount"]) == ("incurred", "provider_reported", "123")
    [guess] = of(run(ai_calls=[{**CALL, "cost_basis": "calculated"}]), "ai:")
    assert (guess["stage"], guess["verification"]) == ("estimated", "claimed")
    assert ("ai_calls", "no_known_cost") in why(run(ai_calls=[{**CALL, "selected_cost": None}]))


def test_a_model_cost_reported_on_the_case_is_not_counted_again_from_its_calls():
    found = run(costs=[{**COST, "kind": "model"}], ai_calls=[CALL])
    assert not of(found, "ai:") and ("ai_calls", "already_reported") in why(found)


def test_only_an_exact_id_joins():
    assert ("ai_calls", "no_permission_named") in why(run(ai_calls=[{**CALL, "task_id": "job-10"}]))
    assert ("case_costs", "no_permission_named") in why(run(costs=[{**COST, "attempt_id": None}]))
    two = [ATTEMPT, {**ATTEMPT, "attempt_id": "t2", "grant_id": "g2"}]
    assert ("ai_calls", "several_permissions") in why(run(attempts=two, ai_calls=[CALL]))


def test_an_order_payment_counts_only_for_a_recorded_seller_and_never_as_independent():
    order = row("engagement", "o1", buyer="client", supplier="ma", ordered_at=day(1))
    held = [mandate("ma", "a"), order]
    refund = {"provider": "stripe", "adjustmentId": "re_1", "reversesPaymentId": "pi_1", "amount": "4.00",
              "currency": "USD", "occurredAt": day(4)}
    found = run(held, orders=[{**ORDER, "adjustments": {"r": refund}}])
    sale, back = of(found, "pay:")
    assert (sale["relation"], sale["payer"], back["original"]) == ("unknown", "client", sale["operation"])
    assert ("orders", "no_order_recorded") in why(run(orders=[ORDER]))
    assert ("orders", "source_disagrees") in why(run(held, orders=[{**ORDER, "conflictReason": "x"}]))


def test_an_x402_receipt_needs_a_live_final_payment_and_one_known_account():
    held = [mandate("ma", "a"), link("l", "a", account_ref="eip155:8453:0xab", network="eip155:8453", mandate="ma")]
    [found] = of(run(held, x402=[RECEIPT]), "x402:")
    assert (found["line_kind"], found["mandate"], found["money"]["amount"]) == ("hire", "ma", "5")
    assert ("x402", "test_payment") in why(run(held, x402=[{**RECEIPT, "environment": "sandbox"}]))
    assert ("x402", "not_final") in why(run(held, x402=[{**RECEIPT, "verified": False}]))
    assert ("x402", "no_account_match") in why(run(x402=[RECEIPT]))
    assert ("x402", "no_account_match") in why(run(held, x402=[{**RECEIPT, "chain": "eip155:42161"}]))


def test_what_another_source_already_reported_is_left_alone():
    order = row("engagement", "o1", buyer="client", supplier="ma", ordered_at=day(1))
    told = row("line", "mine", operation="mine", line_kind="sale", stage="collected", mandate="ma", at=day(2),
               payer="client", relation="independent", money={"amount": "1000", "asset": "USD", "decimals": 2})
    told |= {"source_system": "stripe", "source_ref": "pi_1"}
    found = run([mandate("ma", "a"), order, told], orders=[ORDER])
    assert not of(found, "pay:") and ("line", "held_from_another_source") in why(found)


def test_a_later_change_at_the_source_keeps_what_the_tenant_added():
    [first] = run().records
    cap = {"amount": "500", "asset": "USD", "decimals": 2}
    [again] = run([{**first, "cap": cap}], grants=[{**GRANT, "revoked_at": day(9)}]).records
    assert (again["cap"], again["revoked_at"]) == (cap, day(9))
    held = [mandate("ma", "a"), row("engagement", "o1", buyer="client", supplier="ma", ordered_at=day(1))]
    [sale] = of(run(held, orders=[ORDER]), "pay:")
    [kept] = of(run([*held, {**sale, "relation": "independent"}], orders=[ORDER]), "pay:")
    assert kept["relation"] == "independent"


def test_what_it_makes_reads_as_one_cut_with_nothing_set_aside():
    found = run(costs=[COST], ai_calls=[{**CALL, "invocation_id": "i2"}])
    cut = engine.build_cut([parse_record(r) for r in found.records], tenant="t", start=day(0))
    assert not cut.quarantined and engine.tally(cut, ["g1"], 0).costs["tools"] == 125


def test_every_reason_has_words_and_the_samples_are_never_touched():
    assert all(intake.SKIPPED.values()) and raw()


@pytest.mark.parametrize("given, amount, decimals", [
    ("1234567890123456789012345678.123456789", "1234567890123456789012345678123456789", 9),
    ("99999999999999999999999999999999.99", "9999999999999999999999999999999999", 2),
    ("1E+3", "100000", 2), ("0.10", "10", 2), ("5.000", "500", 2), ("0", "0", 2)])
def test_an_amount_is_never_rounded(given, amount, decimals):
    assert intake.money(given, "usd") == {"amount": amount, "asset": "USD", "decimals": decimals}


@pytest.mark.parametrize("given", ["1E+999999999", "NaN", "-1"])
def test_an_amount_no_record_can_hold_is_refused(given):
    with pytest.raises(ValueError):
        intake.money(given, "usd")


def test_a_case_cost_that_arrives_after_its_call_is_not_added_to_it():
    call = {**CALL, "selected_cost": 1.25}
    first = run(ai_calls=[call])
    held = [*first.records, row("line", "ai:mine", operation="ai:mine", line_kind="cost", mandate="g1", at=day(1),
                                category="model", money={"amount": "5", "asset": "USD", "decimals": 2})]
    sources = {"costs": [{**COST, "kind": "model"}], "ai_calls": [call, {**call, "invocation_id": "mine"}]}
    dry = run(held, **sources)
    [old] = dry.restated
    assert (old["record_id"], old["stage"]) == ("ai:i1", "estimated") and dry.show()["restated"] == 1
    after = [*(r for r in held if r["record_id"] != "ai:i1"), *dry.records, *dry.restated]
    cut = engine.build_cut([parse_record(r) for r in after], tenant="t", start=day(0))
    assert sum(x.record.money.units for x in cut.lines if x.record.stage == "settled") == 125 + 5
    assert run(after, **sources).restated == []  # the next run has nothing left to change


def test_only_real_spending_on_the_case_replaces_a_billed_call():
    call = {**CALL, "selected_cost": 1.25}
    held = run(ai_calls=[call]).records
    for change in ({"stage": "estimated"}, {"verification": "failed"}):
        found = run(held, costs=[{**COST, "kind": "model", **change}], ai_calls=[call])
        assert found.restated == [] and [r["stage"] for r in of(found, "ai:")] == ["incurred"]


def test_a_cost_corrected_to_zero_stops_counting_and_can_come_back():
    held = run(costs=[COST], ai_calls=[CALL]).records
    zero = {"costs": [{**COST, "amount": "0"}], "ai_calls": [{**CALL, "selected_cost": 0}]}
    found = run(held, **zero)
    assert {(r["record_id"], r["stage"]) for r in found.restated} == {("cost:c1", "estimated"), ("ai:i1", "estimated")}
    after = [r for r in held if r["kind"] == "mandate"] + found.restated
    cut = engine.build_cut([parse_record(r) for r in after], tenant="t", start=day(0))
    assert engine.tally(cut, ["g1"], 0).spend == 0 and run(after, **zero).restated == []
    assert {r["stage"] for r in run(after, costs=[COST], ai_calls=[CALL]).records if r["kind"] == "line"} == {
        "settled", "incurred"}


def test_what_the_tenant_let_expire_or_took_out_does_not_come_back():
    sources = {"grants": [GRANT, {**GRANT, "grant_id": "old", "revoked_at": day(3)}], "costs": [{**COST, "kind": "model"}],
               "ai_calls": [{**CALL, "observed_at": day(8)}], "attempts": [ATTEMPT]}

    def ids(held=(), **limits):
        found = intake.plan(intake.Sources(**sources), [{"body": b} for b in held], organization="north", **limits)
        return {r["record_id"] for r in found.records}, why(found)

    late = parse_time(day(5), "at")
    kept, reasons = ids(before=late)
    assert kept == {"g1", "ai:i1"} and {("grants", "past_retention"), ("case_costs", "past_retention")} <= reasons
    kept, reasons = ids(withdrawn={"line|cost:c1"})
    assert "ai:i1" in kept and "cost:c1" not in kept and ("case_costs", "withdrawn") in reasons
    assert "cost:c1" in ids(run(costs=[{**COST, "kind": "model"}]).records, before=late)[0]  # still held, so still corrected


def test_a_sale_that_turns_out_to_be_a_hire_loses_only_what_a_hire_cannot_hold():
    seller = link("got", None, "payout_beneficiary", account_ref="0xCd", network="eip155:8453", mandate="ma")
    held = [mandate("ma", "a"), mandate("mb", "b"), seller]
    [sale] = of(run(held, x402=[RECEIPT]), "x402:")
    assert sale["line_kind"] == "sale"
    buyer = link("paid", None, account_ref="0xAb", network="eip155:8453", mandate="mb")
    [hire] = of(run([*held, buyer, {**sale, "order": "o9"}], x402=[RECEIPT]), "x402:")
    assert (hire["line_kind"], hire["stage"], hire["supplier"], hire["order"]) == ("hire", "settled", "ma", "o9")
    parse_record(hire)


def test_a_new_amount_drops_the_split_and_the_rate_of_the_old_one():
    [cost] = of(run(costs=[COST]), "cost:")
    rate = {"amount": "125", "asset": "EUR", "decimals": 2, "rate_ref": "desk", "rate_at": day(1)}
    [same] = of(run([{**cost, "reporting": rate}], costs=[COST]), "cost:")
    [new] = of(run([{**cost, "reporting": rate}], costs=[{**COST, "amount": "2.50"}]), "cost:")
    assert same["reporting"] == rate and "reporting" not in new


def test_an_addition_that_no_longer_fits_stops_one_record_and_not_the_batch(monkeypatch):
    grant = run().records[0]
    found = run([{**grant, "supplier": "x"}], costs=[COST])  # a permission has no supplier
    assert ("mandate", "needs_review") in why(found) and of(found, "cost:")


def test_a_charge_and_its_fee_on_one_transaction_both_count():
    charge = {**COST, "tx_ref": "0x9", "source_ref": "a"}
    fee = {**charge, "cost_id": "c2", "kind": "settlement", "amount": "0.05", "source_ref": "b"}
    twice = {**charge, "cost_id": "c3"}

    def spent(*costs):
        found = of(run(costs=costs), "cost:")
        cut = engine.build_cut([parse_record(r) for r in run(costs=costs).records], tenant="t", start=day(0))
        return len(found), sum(x.value for x in cut.lines), len(cut.quarantined)

    assert spent(charge, fee) == (2, 130, 0)
    assert spent(charge, twice) == (2, 0, 2)  # one charge under two names: nothing says which is right


@pytest.mark.parametrize("change", [{"conflictReason": "x"}, {"conflictReason": "x", "payments": {}}, {"payments": {
    "p": {**ORDER["payments"]["p"], "status": "failed"}}, "adjustments": {}}])
def test_a_payment_its_source_no_longer_confirms_becomes_a_claim_and_can_come_back(change):
    refund = {"provider": "stripe", "adjustmentId": "re_1", "reversesPaymentId": "pi_1", "amount": "4.00",
              "currency": "USD", "occurredAt": day(4)}
    ledger = {**ORDER, "adjustments": {"r": refund}}
    base = [mandate("ma", "a"), row("engagement", "o1", buyer="client", supplier="ma", ordered_at=day(1))]
    held = [*base, *of(run(base, orders=[ledger]), "pay:")]
    found = run(held, orders=[{**ledger, **change}])
    assert of(found, "pay:") == [] and found.show()["doubted"] == len(found.doubted) >= 1
    assert "pay:stripe:pi_1" in {r["record_id"] for r in found.doubted}
    ids = {r["record_id"] for r in found.doubted}
    after = [*(r for r in held if r["record_id"] not in ids), *found.doubted]
    cut = engine.build_cut([parse_record(r) for r in after], tenant="t", start=day(0))
    assert "unproven_receipts" in engine.tally(cut, ["ma"], 0).gaps
    assert run(after, orders=[{**ledger, **change}]).doubted == []  # nothing left to change
    assert {r["verification"] for r in of(run(after, orders=[ledger]), "pay:")} == {"provider_reported"}


def test_a_receipt_that_loses_its_check_becomes_a_claim():
    base = [mandate("ma", "a"), link("got", None, "payout_beneficiary", account_ref="0xCd", network="eip155:8453",
                                     mandate="ma")]
    held = [*base, *of(run(base, x402=[RECEIPT]), "x402:")]
    [doubted] = run(held, x402=[{**RECEIPT, "verified": False}]).doubted
    assert (doubted["record_id"], doubted["verification"]) == ("x402:r1", "claimed")


# ------------------------------------------------------------------ accounts linked elsewhere in Aether

LINKED = {"link_id": "val_1", "subject_id": "atlas", "venue": "hyperliquid", "account_ref": "0xAb", "method": "wallet_proof",
          "chain_namespace": "eip155:8453", "linked_at": day(1), "proven": True}


def test_a_proven_wallet_of_a_recorded_agent_comes_in_and_ties_its_payments():
    found = run(accounts=[LINKED], x402=[RECEIPT])
    [held] = of(found, "val_1")
    assert (held["account_ref"], held["role"], held["proof"], held["verification"], held["actor_ref"]) == (
        "eip155:8453:0xAb", "signer", "wallet_challenge", "verified", "atlas")
    [paid] = of(found, "x402:")
    assert (paid["mandate"], paid["line_kind"]) == ("g1", "hire")
    assert ("x402", "no_account_match") in why(run(accounts=[{**LINKED, "chain_namespace": "eip155:1"}], x402=[RECEIPT]))
    assert ("x402", "no_account_match") in why(run(accounts=[{**LINKED, "linked_at": day(4)}], x402=[RECEIPT]))


def test_a_customers_own_wallet_stays_out_and_is_not_named():
    found = run(accounts=[{**LINKED, "subject_id": "customer-7"}])
    assert not of(found, "val_1") and ("accounts", "not_an_agents_account") in why(found)
    assert "0xAb" not in str(found.show()) and "customer-7" not in str(found.show())


@pytest.mark.parametrize(("change", "role", "grade"), [
    ({"proven": False}, "signer", "claimed"), ({"method": "oauth", "proven": False}, "beneficial_owner", "provider_reported"),
    ({"method": "tenant_push", "proven": False}, "beneficial_owner", "claimed")])
def test_a_link_is_worth_what_showed_it(change, role, grade):
    [held] = of(run(accounts=[{**LINKED, **change}]), "val_1")
    assert (held["role"], held["verification"]) == (role, grade)


def test_two_jobs_of_one_agent_leave_its_payment_undecided_and_an_ended_job_does_not():
    second = {**GRANT, "grant_id": "g2"}
    assert ("x402", "several_account_matches") in why(run(grants=[GRANT, second], accounts=[LINKED], x402=[RECEIPT]))
    found = run(grants=[GRANT, {**second, "revoked_at": day(2)}], accounts=[LINKED], x402=[RECEIPT])
    assert [r["mandate"] for r in of(found, "x402:")] == ["g1"]


def test_a_link_that_ended_is_closed_where_it_was_held_and_never_brought_in_late():
    ended = {**LINKED, "revoked_at": day(2), "proven": False}
    assert ("accounts", "link_ended") in why(run(accounts=[ended]))
    found = run(run(accounts=[LINKED]).records, accounts=[ended], x402=[RECEIPT])
    [held] = of(found, "val_1")
    assert (held["withdrawn_at"], held["verification"]) == (day(2), "verified")
    assert ("x402", "no_account_match") in why(found)  # the receipt came a day after the link ended


def test_an_agent_known_by_two_bound_ids_is_one_and_a_likeness_binds_nothing():
    bound = [{"source_agent_ref": "atlas", "canonical_agent_entity_id": "ent-1"}]
    [held] = of(run(accounts=[{**LINKED, "subject_id": "ent-1"}], aliases=bound), "val_1")
    assert held["actor_ref"] == "atlas"
    assert not of(run(accounts=[{**LINKED, "subject_id": "ent-11"}], aliases=bound), "val_1")
