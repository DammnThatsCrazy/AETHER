"""A tracked agent's decision in the same shape as a session's. The envelope decides; the reader only maps."""
from __future__ import annotations

from decimal import Decimal

import pytest

from intelligence.agent_behavior.read_models import decision_detail
from intelligence.agent_choice.decisions import session_decision, tracked_decision
from intelligence.agent_choice.runs import read_run

from ..agent_sessions.test_runs import end, row, start
from .test_behavior_attribution import BOT, SAM_GRANT, fact, pats_work, sams_work


def considered(event_id, minute, seller):
    return fact(event_id, "agent_candidate_considered", minute, decision_ref="d-2", candidate_ref=seller)


def policy(event_id, minute, verdict, seller=None):
    target = {"candidate_ref": seller} if seller else {}
    return fact(event_id, "agent_policy_evaluated", minute, decision_ref="d-2", policy_id="p", policy_decision=verdict, **target)


def chosen(minute=8, **extra):
    return fact("pick", "agent_action_selected", minute, decision_ref="d-2", candidate_ref="a",
                principal_id="sam", **extra)


def explain(facts, decision="d-2", **kwargs):
    return tracked_decision(decision_detail(facts, decision, agent_ref=BOT, **kwargs), show_people=True)


def option(decision, name):
    return next(item for item in decision["options"] if item["name"] == name)


def test_both_readers_return_the_same_fields():
    run = read_run(row(start(1), end(1, "tool_failed"), start(2, "Read"), end(2, tool="Read")))
    session = session_decision(run, run["decisions"][0]["decision_ref"])
    tracked = explain([considered("c-a", 1, "a"), chosen()])
    assert set(tracked) == set(session)
    assert set(tracked["facts"]) == set(session["facts"])
    assert set(tracked["result"]) == set(session["result"])
    assert (tracked["source"], tracked["decision_ref"]) == ("tracked_agent", "d-2")


def test_a_reused_decision_id_lists_the_runs_and_explains_none():
    decision = explain(sams_work() + pats_work(), "d-1")
    assert set(decision) == {"decision_ref", "source", "state", "reason", "candidates"}
    assert decision["state"] == "ambiguous"
    assert {item["run_id"] for item in decision["candidates"]} == {"run-sam", "run-pat"}


def test_a_cut_short_read_is_unknown_and_explains_nothing():
    detail = {"state": "unknown", "reason": "agent_behavior_source_truncated", "decision_id": "d-9", "envelope": None}
    assert tracked_decision(detail, show_people=True) == {"decision_ref": "d-9", "source": "tracked_agent", "state": "unknown",
                                        "reason": "agent_behavior_source_truncated", "candidates": []}


def test_an_option_the_policy_blocked_is_available_and_not_permitted():
    decision = explain([considered("c-a", 1, "a"), considered("c-b", 2, "b"), policy("no-b", 3, "deny", "b"), chosen()])
    assert decision["facts"]["available"]["options"] == ["a", "b"]
    assert decision["facts"]["permitted"] == {"state": "partial", "options": [], "evidence": ["no-b"]}
    assert option(decision, "b")["result"] == "not_permitted"


def test_a_check_on_one_option_says_nothing_about_another():
    both = [considered("c-a", 1, "a"), considered("c-b", 2, "b")]
    assert explain([*both, policy("ok-a", 3, "allow", "a"), chosen()])["facts"]["permitted"]["options"] == ["a"]
    assert explain([*both, policy("ok-a", 3, "allow", "a"), chosen()])["free_choice"] == "not_shown"
    assert explain([*both, policy("ok", 3, "allow"), chosen()])["facts"]["permitted"]["options"] == ["a", "b"]


def test_one_eligible_option_is_not_called_a_free_choice():
    blocked = [considered("c-a", 1, "a"), considered("c-b", 2, "b"), policy("no-b", 3, "deny", "b"), chosen()]
    assert explain(blocked)["free_choice"] == "not_shown"
    free = [considered("c-a", 1, "a"), considered("c-b", 2, "b"), policy("ok-a", 3, "allow", "a"),
            policy("ok-b", 4, "allow", "b"), chosen()]
    assert explain(free)["free_choice"] == "possible"


def test_a_session_never_shows_a_free_choice():
    run = read_run(row(start(1), end(1, "tool_failed"), start(2, "Read")))
    assert session_decision(run, run["decisions"][0]["decision_ref"])["free_choice"] == "not_shown"


def test_another_persons_task_leaves_the_decision_unchanged():
    alone = explain(sams_work(), "d-1", grants=[SAM_GRANT], run_id="run-sam")
    assert explain(sams_work() + pats_work(), "d-1", grants=[SAM_GRANT], run_id="run-sam") == alone
    assert alone["asked_by"][0] == {"kind": "person", "ref": "sam", "state": "known"}


def test_unknown_eligibility_stays_unknown():
    decision = explain([considered("c-a", 1, "a"), considered("c-b", 2, "b"), chosen()])
    assert decision["facts"]["permitted"] == {"state": "unknown", "options": [], "evidence": []}
    assert decision["free_choice"] == "not_shown"


def test_a_decision_with_no_person_on_it_says_unknown():
    decision = explain([considered("c-a", 1, "a")])
    assert decision["asked_by"] == [{"kind": "person", "ref": None, "state": "unknown"},
                                    {"kind": "agent", "ref": BOT, "state": "known"}]


def test_a_recommendation_is_claimed_and_kept_apart_from_the_selection():
    decision = explain([considered("c-a", 1, "a"), chosen(attributes={"recommendedBy": "advisor"})])
    assert decision["facts"]["recommended"] == {"state": "claimed", "options": ["a"], "evidence": ["pick"]}
    assert explain([considered("c-a", 1, "a"), chosen()])["facts"]["recommended"]["state"] == "not_recorded"


def test_selecting_is_not_attempting_and_attempting_is_not_fulfilling():
    picked = explain([considered("c-a", 1, "a"), chosen()])["facts"]
    assert (picked["selected"]["state"], picked["attempted"]["state"], picked["fulfilled"]["state"]) == (
        "observed", "unknown", "unknown")
    ran = explain([considered("c-a", 1, "a"), chosen(),
                   fact("x", "agent_execution_succeeded", 9, decision_ref="d-2", status="succeeded")])
    assert ran["facts"]["attempted"] == {"state": "observed", "options": ["a"], "evidence": ["x"]}
    assert ran["facts"]["fulfilled"]["state"] == "unknown"
    assert ran["result"] == {"state": "succeeded", "tests": [], "pull_request": None, "held": "not_recorded", "later": []}


@pytest.mark.parametrize("event, status, result", [
    ("agent_execution_failed", "failed", "failed"), (None, None, "unknown")])
def test_the_result_is_the_envelopes_outcome(event, status, result):
    ending = [fact("x", event, 9, decision_ref="d-2", status=status)] if event else []
    assert explain([considered("c-a", 1, "a"), chosen(), *ending])["result"]["state"] == result


def test_a_rejected_option_was_passed_over_not_blocked():
    rejected = fact("r-b", "agent_candidate_rejected", 3, decision_ref="d-2", candidate_ref="b",
                    attributes={"reason": "too_slow"})
    decision = explain([considered("c-a", 1, "a"), considered("c-b", 2, "b"), rejected, chosen()])
    assert option(decision, "b") == {"name": "b", "known": "observed", "result": "passed_over",
                                            "evidence": ["c-b", "r-b"]}


def picked(event_id, minute, seller, **extra):
    return fact(event_id, "agent_action_selected", minute, decision_ref="d-2", candidate_ref=seller, **extra)


def ran(event_id, minute, seller=None, status="succeeded"):
    target = {"candidate_ref": seller} if seller else {}
    return fact(event_id, f"agent_execution_{status}", minute, decision_ref="d-2", status=status, **target)


BOTH = [considered("c-a", 1, "a"), considered("c-b", 2, "b")]


def results(decision):
    return {item["name"]: item["result"] for item in decision["options"]}


def gap_kinds(decision):
    return [gap["kind"] for gap in decision["gaps"]]


def test_a_failure_stays_with_the_option_that_failed():
    decision = explain([*BOTH, picked("p-a", 4, "a"), ran("x-a", 5, "a", "failed"), picked("p-b", 8, "b")])
    assert results(decision) == {"a": "failed", "b": "unknown"}
    assert decision["facts"]["selected"]["options"] == ["a", "b"]
    assert decision["facts"]["attempted"] == {"state": "observed", "options": ["a"], "evidence": ["x-a"]}
    assert (decision["path"], decision["result"]["state"]) == (
        [{"option": "a", "state": "failed", "seq": None, "repeat": False}], "unknown")
    both = explain([*BOTH, picked("p-a", 4, "a"), ran("x-a", 5, "a", "failed"), picked("p-b", 8, "b"), ran("x-b", 9, "b")])
    assert results(both) == {"a": "failed", "b": "succeeded"}
    assert (both["facts"]["attempted"]["options"], both["result"]["state"]) == (["a", "b"], "succeeded")


def test_running_another_option_is_not_running_the_chosen_one():
    decision = explain([*BOTH, picked("p-a", 4, "a"), ran("x-b", 5, "b")])
    assert results(decision) == {"a": "unknown", "b": "succeeded"}
    assert decision["facts"]["attempted"]["options"] == ["b"] and decision["result"]["state"] == "unknown"


def test_a_run_that_names_no_option_belongs_to_none_when_two_were_chosen():
    decision = explain([*BOTH, picked("p-a", 4, "a"), picked("p-b", 5, "b"), ran("x", 6, status="failed")])
    assert results(decision) == {"a": "unknown", "b": "unknown"}
    assert decision["facts"]["attempted"] == {"state": "unknown", "options": [], "evidence": ["x"]}
    assert "executed_option_not_recorded" in gap_kinds(decision)


def test_a_completed_decision_that_nothing_carried_out_has_no_result():
    done = fact("done", "agent_decision_completed", 9, decision_ref="d-2", status="succeeded")
    decision = explain([*BOTH, picked("p-a", 4, "a"), done])
    assert results(decision) == {"a": "unknown", "b": "not_chosen"} and decision["result"]["state"] == "unknown"


def test_a_check_on_an_option_that_is_not_listed_permits_no_other():
    decision = explain([*BOTH, policy("ok-c", 3, "allow", "c"), picked("p-a", 4, "a")])
    assert decision["facts"]["permitted"]["options"] == [] and decision["free_choice"] == "not_shown"


def test_several_possible_parents_leave_a_gap_in_the_chain():
    def handoff(event_id, parent, child=BOT, **extra):
        return fact(event_id, "agent_delegated_task", 0, agent=parent, run=f"run-{parent}", delegated_to_ref=child, **extra)

    unclear = {"kind": "agent", "ref": None, "state": "unknown"}
    decision = explain([handoff("h1", "boss-1"), handoff("h2", "boss-2"), considered("c-a", 1, "a"), chosen()])
    assert decision["asked_by"] == [{"kind": "person", "ref": "sam", "state": "known"}, unclear,
                                    {"kind": "child_agent", "ref": BOT, "state": "known"}]
    above = explain([handoff("h1", "top-1", "boss"), handoff("h2", "top-2", "boss"), handoff("h3", "boss"),
                     considered("c-a", 1, "a"), chosen()])
    assert above["asked_by"][1:] == [unclear, {"kind": "child_agent", "ref": "boss", "state": "known"},
                                     {"kind": "child_agent", "ref": BOT, "state": "known"}]


# --- what the agent said, what it was allowed, and what happened later ---

def complete(*extra):
    return [fact("open", "agent_decision_started", 0, decision_ref="d-2"), *extra,
            fact("shut", "agent_decision_completed", 9, decision_ref="d-2", attributes={"candidateSetComplete": True})]


def says(reason):
    return picked("p-a", 5, "a", attributes={"selectionReason": reason})


def test_a_claim_of_the_cheapest_is_contradicted_only_when_a_complete_list_held_one_option():
    alone = explain(complete(considered("c-a", 1, "a"), says("cheapest")))
    assert alone["reason"] == {"category": "cheapest", "verdict": "contradicted", "evidence": ["c-a", "p-a", "shut"]}
    assert explain(complete(*BOTH, says("cheapest")))["reason"]["verdict"] == "unproven"
    assert explain([considered("c-a", 1, "a"), says("cheapest")])["reason"]["verdict"] == "unproven"


@pytest.mark.parametrize("event_type", ["agent_price_evaluated", "agent_quote_received"])
def test_a_claim_of_the_cheapest_is_unproven_when_more_than_one_price_was_seen(event_type):
    def price(event_id, minute, option):
        return fact(event_id, event_type, minute, decision_ref="d-2", candidate_ref=option, amount=Decimal(minute), currency="USD")

    listed = [considered("c-a", 1, "a"), price("q-a", 2, "a")]
    assert explain(complete(*listed, says("cheapest")))["reason"]["verdict"] == "contradicted"
    assert explain(complete(*listed, price("q-b", 3, "b"), says("cheapest")))["reason"]["verdict"] == "unproven"


def test_free_text_in_a_reason_is_never_repeated():
    reason = explain(complete(considered("c-a", 1, "a"), says("Pat asked me at 5 Elm Street")))["reason"]
    assert reason == {"category": "other", "verdict": "unproven", "evidence": ["p-a"]}
    assert explain(complete(considered("c-a", 1, "a"), picked("p-a", 5, "a")))["reason"] is None


def spend(event_id, minute, amount="40", **extra):
    return fact(event_id, "agent_transaction_settled", minute, decision_ref="d-2", candidate_ref="a", status="succeeded",
                action_type="purchase", action_ref=event_id, amount=Decimal(amount), currency="USD", delegation_id="g", **extra)


def grant(**extra):
    return {"delegation_id": "g", "grantee_entity_id": BOT, "scope": {"actions": ["purchase"], "max_amount": "50"},
            "starts_at": "2020-01-01T00:00:00Z", **extra}


def test_permission_comes_from_the_recorded_grant_and_the_worst_answer_wins():
    facts = [considered("c-a", 1, "a"), chosen(2), spend("s-1", 3), spend("s-2", 5, "60")]
    assert explain(facts[:3], grants=[grant()])["permission"] == {"status": "inside", "reasons": [], "evidence": ["s-1"]}
    assert explain(facts, grants=[grant()])["permission"] == {
        "status": "outside", "reasons": ["max_transaction_exceeded"], "evidence": ["s-2"]}
    revoked = explain(facts[:3], grants=[grant(revoked_at="2020-01-02T00:00:00Z")])["permission"]
    assert (revoked["status"], revoked["reasons"]) == ("outside", ["grant_not_active_at_action_time"])
    assert explain(facts[:3])["permission"]["status"] == "unknown"


def test_without_a_payment_there_is_no_permission_answer_and_other_decisions_do_not_count():
    other = fact("s-9", "agent_transaction_settled", 4, decision_ref="d-3", status="succeeded", action_ref="x",
                 action_type="purchase", amount=Decimal("900"), currency="USD", delegation_id="g")
    assert explain([considered("c-a", 1, "a"), chosen(), other], grants=[grant()])["permission"] is None


def later(event_id, minute, outcome, **extra):
    return fact(event_id, "agent_outcome_recorded", minute, decision_ref="d-2", outcome=outcome, **extra)


def test_what_people_did_later_never_replaces_the_result():
    done = [considered("c-a", 1, "a"), picked("p-a", 2, "a"), ran("x-a", 3, "a")]
    accepted = explain([*done, later("l-1", 10, "accepted")])["result"]
    assert (accepted["state"], accepted["held"]) == ("succeeded", "not_recorded")
    result = explain([*done, later("l-1", 10, "accepted"), later("l-2", 20, "refunded", amount=Decimal("20.00"), currency="USD"),
                      later("l-3", 30, "reopened")])["result"]
    assert (result["state"], result["held"]) == ("succeeded", "reopened")
    assert [(item["outcome"], item["amount"], item["currency"], item["evidence"]) for item in result["later"]] == [
        ("accepted", None, None, ["l-1"]), ("refunded", "20.00", "USD", ["l-2"]), ("reopened", None, None, ["l-3"])]


@pytest.mark.parametrize("amount, currency", [
    ("20", "for Jane Doe, card 4111 1111"), ("20", "usd "), ("NaN", "USD"), ("Infinity", "USD"), ("-20", "USD"), ("0", "USD"), ("20", None)])
def test_a_refund_shows_its_amount_only_when_it_can_be_one(amount, currency):
    done = [considered("c-a", 1, "a"), picked("p-a", 2, "a"), ran("x-a", 3, "a")]
    (refund,) = explain([*done, later("l-1", 10, "refunded", amount=Decimal(amount), currency=currency)])["result"]["later"]
    assert (refund["outcome"], refund["amount"], refund["currency"]) == ("refunded", None, None)


def test_a_refund_amount_is_written_out_in_full():
    done = [considered("c-a", 1, "a"), picked("p-a", 2, "a"), ran("x-a", 3, "a")]
    (refund,) = explain([*done, later("l-1", 10, "refunded", amount=Decimal("1E+3"), currency="USDC")])["result"]["later"]
    assert (refund["amount"], refund["currency"]) == ("1000", "USDC")


def test_a_reported_switch_between_listed_options_names_both():
    def switched(before, after):
        return fact("sw", "agent_tool_switched", 6, decision_ref="d-2", previous_tool_name=before, tool_name=after)

    work = [*BOTH, picked("p-a", 4, "a"), ran("x-a", 5, "a", "failed"), picked("p-b", 7, "b"), ran("x-b", 8, "b")]
    decision = explain([*work, switched("a", "b")])
    assert decision["facts"]["replaced"] == {"state": "claimed", "options": ["a"], "evidence": ["sw"]}
    assert option(decision, "a")["replaced_by"] == "b" and "replaced_by" not in option(decision, "b")
    assert explain([*work, switched("elsewhere", "b")])["facts"]["replaced"]["state"] == "not_recorded"
