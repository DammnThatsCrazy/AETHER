"""Parallel Worlds: which past decisions one changed rule would have opened, and nothing about what then."""
from __future__ import annotations

import json
import random
from dataclasses import replace
from decimal import Decimal

import pytest

from intelligence.agent_choice.worlds import Change, choices, replay

from ..agent.test_behavior_attribution import fact
from .test_choice360_ghosts import END, START, chose, ran, saw


def refused(name, target=None, policy="preferred", version="1", minute=2, codes=(), decision="d-1", run="run-1"):
    return fact(f"{run}-{decision}-{name}", "agent_policy_evaluated", minute, run=run, decision_ref=decision, candidate_ref=target,
                policy_id=policy, policy_version=version, policy_decision="deny", policy_reason_codes=codes)


def price(option, amount, currency="USD", minute=2, decision="d-1", run="run-1"):
    return fact(f"{run}-{decision}-price-{option}-{minute}", "agent_price_evaluated", minute, run=run, decision_ref=decision,
                candidate_ref=option, amount=Decimal(amount), currency=currency)


def world(facts, change, **ask):
    return replay(facts, START, END, change, **ask)


def only(facts, change):
    """The one decision, or None when the change left it as it was."""
    return next(iter(world(facts, change)["decisions"]), None)


NO_RULE = Change("rule", rule="preferred")
KEPT_OUT = [*saw("a", "b"), refused("no-b", "b"), chose("a"), ran("a")]


# ── A rule had not been there ────────────────────────────────────────────────

def test_without_the_rule_the_option_is_open_and_the_choice_is_unknown():
    answer = world(KEPT_OUT, NO_RULE)
    (one,) = answer["decisions"]
    assert (one["state"], one["used"], one["open_before"], one["open_after"], one["opened"], one["shut"]) == (
        "contestable", "a", ["a"], ["a", "b"], ["b"], [])
    assert answer["opened"] == [{"option": "b", "decisions": 1}]
    assert answer["causal_claim"] == "counterfactual_estimate"


def test_no_answer_names_a_likely_pick_or_a_result():
    text = json.dumps(world(KEPT_OUT, NO_RULE)).lower()
    assert not any(word in text for word in ("likely", "winner", "would_choose", "pick", "outcome", "predict"))


def test_another_rule_or_another_version_changes_nothing():
    for change in (Change("rule", rule="other"), Change("rule", rule="preferred", version="2")):
        answer = world(KEPT_OUT, change)
        assert (answer["counts"]["unchanged"], answer["decisions"]) == (1, [])
    assert only(KEPT_OUT, Change("rule", rule="preferred", version="1"))["opened"] == ["b"]


def test_an_option_that_two_rules_stop_stays_closed_without_one_of_them():
    assert only([*KEPT_OUT, refused("also", "b", policy="region")], NO_RULE) is None


def test_a_rule_that_stopped_the_whole_decision():
    everything = [*saw("a", "b"), refused("all")]
    one = only(everything, NO_RULE)
    assert (one["state"], one["used"], one["open_before"], one["open_after"]) == ("contestable", None, [], ["a", "b"])
    assert only([*everything, refused("all-2", policy="region")], NO_RULE) is None
    assert only([*KEPT_OUT, refused("all", policy="region", minute=5)], NO_RULE) is None


def test_a_refusal_without_a_name_cannot_be_replayed_for_a_rule():
    answer = world([*KEPT_OUT, refused("who", "a", policy=None, minute=8)], NO_RULE)
    assert (answer["counts"]["not_replayable"], answer["not_replayable"]["rule_not_recorded"], answer["decisions"]) == (1, 1, [])


def test_an_authorization_that_was_denied_counts_as_a_refusal():
    denied = fact("denied", "agent_authorization_denied", 2, run="run-1", decision_ref="d-1", candidate_ref="b", policy_id="preferred")
    assert only([*saw("a", "b"), denied, chose("a"), ran("a")], NO_RULE)["opened"] == ["b"]


# ── An option had been allowed, refused, or not there ────────────────────────

def test_allowing_an_option_lifts_what_named_it_and_not_what_stopped_everything():
    allow = Change("permission", option="b", allowed=True)
    assert only(KEPT_OUT, allow)["opened"] == ["b"]
    assert only([*KEPT_OUT, refused("also", "b", policy=None)], allow)["opened"] == ["b"]      # whichever rule it was
    assert only([*saw("a", "b"), refused("no-b", "b"), refused("all", policy="freeze")], allow) is None


@pytest.mark.parametrize("change", [Change("permission", option="a", allowed=False), Change("option", option="a")])
def test_shutting_the_option_that_was_used_leaves_the_others(change):
    one = only([*saw("a", "b", "c"), chose("a"), ran("a")], change)
    assert (one["state"], one["open_after"], one["shut"]) == ("contestable", ["b", "c"], ["a"])


def test_shutting_an_option_that_was_not_used_narrows_the_list():
    one = only([*saw("a", "b"), chose("a"), ran("a")], Change("option", option="b"))
    assert (one["state"], one["open_after"], one["shut"]) == ("narrowed", ["a"], ["b"])


def test_nothing_may_be_left():
    one = only([*saw("a"), chose("a"), ran("a")], Change("option", option="a"))
    assert (one["state"], one["open_after"]) == ("closed", [])


def test_an_option_that_was_not_on_the_list_changes_nothing():
    assert world(KEPT_OUT, Change("option", option="z"))["counts"]["unchanged"] == 1


def test_an_option_that_was_used_in_spite_of_a_refusal_was_open():
    for minute in (2, 6):
        facts = [*saw("a", "b"), refused("no-a", "a", minute=minute), chose("a"), ran("a")]
        assert only(facts, NO_RULE) is None
        assert only(facts, Change("option", option="a"))["shut"] == ["a"]


def test_after_a_switch_the_option_that_was_used_last_counts():
    switch = fact("sw", "agent_tool_switched", 5, run="run-1", decision_ref="d-1", tool_name="b", previous_tool_name="a")
    facts = [*saw("a", "b", "c"), chose("a"), ran("a", "failed"), switch, ran("b", minute=6)]
    assert (only(facts, Change("option", option="a"))["state"], only(facts, Change("option", option="b"))["state"]) == ("narrowed", "contestable")


# ── A spending limit ─────────────────────────────────────────────────────────

def limit(amount, currency="USD"):
    return Change("limit", amount=Decimal(amount), currency=currency)


PRICED = [*saw("a", "b"), price("a", "90"), price("b", "40"), chose("a"), ran("a")]


def test_a_limit_shuts_what_costs_more_and_not_what_costs_as_much():
    one = only(PRICED, limit("40"))
    assert (one["state"], one["open_after"], one["shut"]) == ("contestable", ["b"], ["a"])
    assert only(PRICED, limit("90")) is None


def test_a_higher_limit_opens_what_the_old_one_refused():
    facts = [*saw("a", "b"), price("a", "40"), price("b", "90"), refused("dear", "b", policy="cap", codes=("spend_limit_exceeded",)), chose("a"), ran("a")]
    assert only(facts, limit("100"))["opened"] == ["b"]
    assert only(facts, limit("60")) is None
    assert only([*facts, refused("no", "b", policy="region")], limit("100")) is None


def test_the_latest_price_of_the_decision_counts():
    assert only([*PRICED, price("a", "30", minute=6)], limit("50")) is None


@pytest.mark.parametrize("prices", [[price("a", "90")], [price("a", "90"), price("b", "40", currency="EUR")], [price("a", "NaN"), price("b", "40")]])
def test_an_open_option_without_a_price_in_that_currency_cannot_be_replayed(prices):
    answer = world([*saw("a", "b"), *prices, chose("a"), ran("a")], limit("50"))
    assert (answer["not_replayable"]["price_not_recorded"], answer["decisions"]) == (1, [])


def test_a_closed_option_needs_no_price():
    assert only([*saw("a", "b"), price("a", "90"), refused("no-b", "b", codes=("region_blocked",)), chose("a"), ran("a")],
                limit("50"))["state"] == "closed"


def test_a_decision_that_records_no_spending_is_counted_apart():
    answer = world(KEPT_OUT, limit("50"))
    assert (answer["counts"]["not_about_spending"], answer["counts"]["not_replayable"], answer["counts"]["unchanged"]) == (1, 0, 0)


def test_money_that_came_back_later_is_no_price():
    refund = fact("back", "agent_outcome_recorded", 20, run="run-1", decision_ref="d-1", candidate_ref="a", outcome="refunded",
                  amount=Decimal("5"), currency="USD")
    assert only([*PRICED, refund], limit("50"))["shut"] == ["a"]


# ── What is counted, and what is left out ────────────────────────────────────

def many():
    facts = []
    for n in range(6):
        run = f"run-{n}"
        facts += [*saw("a", "b", run=run), *([refused("no-b", "b", run=run)] if n < 3 else []),
                  *([refused("who", "a", policy=None, run=run)] if n == 5 else []), chose("a", run=run), ran("a", run=run)]
    return [*facts, chose(None, run="run-6")]


def test_every_decision_is_counted_once():
    answer = world(many(), NO_RULE)
    assert answer["counts"] == {"decisions": 7, "unchanged": 2, "contestable": 3, "narrowed": 0, "closed": 0,
                                "not_replayable": 2, "not_about_spending": 0}
    assert answer["not_replayable"] == {"options_not_recorded": 1, "rule_not_recorded": 1, "price_not_recorded": 0}


def test_the_newest_are_listed_first_and_the_total_is_kept():
    answer = world(many(), NO_RULE, limit=2)
    assert (len(answer["decisions"]), answer["decisions_total"]) == (2, 3)


def test_the_order_in_which_facts_arrive_does_not_matter():
    facts = many()
    before = world(facts, NO_RULE)
    from intelligence.agent_behavior.facts import fact_order
    random.Random(3).shuffle(facts)
    assert world(sorted(facts, key=fact_order), NO_RULE) == before


def test_one_agent_can_be_asked_about():
    other = [*saw("a", "b", run="run-9", agent="bot-2"), fact("no", "agent_policy_evaluated", 2, run="run-9", decision_ref="d-1", agent="bot-2",
             candidate_ref="b", policy_id="preferred", policy_decision="deny"), chose("a", run="run-9", agent="bot-2")]
    answer = world([*KEPT_OUT, *other], NO_RULE, agent="bot-2")
    assert (answer["counts"]["decisions"], [d["agent"] for d in answer["decisions"]]) == (1, ["bot-2"])


def test_work_that_began_before_what_was_read_is_left_out():
    from .test_choice360_ghosts import BOT
    assert world(KEPT_OUT, NO_RULE, earlier=frozenset({(BOT, "run-1", "d-1")}))["counts"]["decisions"] == 0


def test_a_list_that_was_not_declared_complete_is_marked():
    assert only(KEPT_OUT, NO_RULE)["list_complete"] is False
    whole = [fact("start", "agent_decision_started", 0, run="run-1", decision_ref="d-1"), *KEPT_OUT,
             fact("done", "agent_decision_completed", 8, run="run-1", decision_ref="d-1", attributes={"candidateSetComplete": True})]
    assert only(whole, NO_RULE)["list_complete"] is True


def test_the_evidence_mark_changes_with_the_evidence_and_not_with_the_question():
    mark = world(KEPT_OUT, NO_RULE)["evidence"]
    assert mark == world(KEPT_OUT, Change("option", option="a"))["evidence"]
    assert mark != world([*KEPT_OUT, ran("a", minute=9)], NO_RULE)["evidence"]


def test_what_can_be_asked_comes_from_the_record():
    found = choices([*KEPT_OUT, *saw("c", run="run-2"), price("c", "5", run="run-2"), refused("odd", "c", policy="my own words, at length", run="run-2")], START, END)
    assert found["rules"] == [{"rule": "preferred", "version": "1", "decisions": 1}]
    assert {o["name"]: (o["decisions"], o["refused"]) for o in found["options"]} == {"a": (1, 0), "b": (1, 1), "c": (1, 1)}
    assert found["currencies"] == ["USD"]


# ── The estimate that stands beside it ───────────────────────────────────────

def test_the_estimate_is_locked_until_there_is_enough_and_names_no_single_decision():
    answer = world(KEPT_OUT, NO_RULE)
    assert (answer["estimate"]["state"], answer["estimate"]["reason"]) == ("locked", "too_few")
    assert "share" not in json.dumps(answer["decisions"])


def test_the_estimate_learns_from_what_was_open_and_used():
    facts = []
    for n in range(160):
        bot, best = (("ann", "a"), ("bob", "b"))[n % 2]
        run, when = f"r{n:03d}", {"agent": bot, "run": f"r{n:03d}"}
        rows = [*saw("a", "b", **when), chose(best, **when), ran(best, **when)]
        if n % 8 == 1:
            rows.append(fact(f"{run}-no-a", "agent_policy_evaluated", 2, decision_ref="d-1", candidate_ref="a", policy_id="preferred", policy_decision="deny", **when))
        facts += [replace(f, occurred_at=f.occurred_at.replace("12-10T10", f"12-{1 + n // 24:02d}T{n % 24:02d}")) for f in rows]
    answer = world(facts, NO_RULE)
    assert answer["counts"]["contestable"] == 20
    assert answer["estimate"]["state"] == "unlocked"
    b, a = answer["estimate"]["shares"]
    assert (b["option"], a["option"]) == ("b", "a") and 0.95 < b["share"] < 1


def test_the_fork_counts_what_each_option_was_and_would_have_been():
    facts = [*KEPT_OUT, *saw("a", "b", "c", run="run-2"), refused("no-b", "b", run="run-2"), chose("c", run="run-2"), ran("c", run="run-2")]
    answer = world(facts, NO_RULE)
    assert answer["fork"] == [{"option": "b", "used": 0, "opened": 2, "shut": 0, "stayed": 0}, {"option": "a", "used": 1, "opened": 0, "shut": 0, "stayed": 1},
                              {"option": "c", "used": 1, "opened": 0, "shut": 0, "stayed": 0}]
    gone = world(facts, Change("option", option="a"))["fork"]
    assert gone == [{"option": "a", "used": 1, "opened": 0, "shut": 2, "stayed": 0}, {"option": "c", "used": 1, "opened": 0, "shut": 0, "stayed": 0}]


# ── From the review ──────────────────────────────────────────────────────────

def test_the_counts_of_an_option_seen_once_are_numbers():
    assert "true" not in json.dumps(world(KEPT_OUT, NO_RULE)["fork"])


def test_a_refusal_of_an_option_that_is_not_listed_is_not_a_refusal_of_them_all():
    """Which of the listed options were closed is not known then."""
    facts = [*saw("a", "b"), refused("no-c", "c"), chose("a"), ran("a")]
    for change in (NO_RULE, Change("permission", option="c", allowed=True), Change("option", option="b")):
        answer = world(facts, change)
        assert (answer["not_replayable"]["options_not_recorded"], answer["decisions"]) == (1, [])


def test_a_refusal_without_a_version_could_be_the_version_asked_about():
    facts = [*saw("a", "b"), refused("no-b", "b", version=None), chose("a"), ran("a")]
    answer = world(facts, Change("rule", rule="preferred", version="1"))
    assert (answer["counts"]["unchanged"], answer["not_replayable"]["rule_not_recorded"]) == (0, 1)
    assert only(facts, NO_RULE)["opened"] == ["b"]
    assert world(facts, Change("rule", rule="other", version="1"))["counts"]["unchanged"] == 1


def test_every_option_that_was_used_counts_as_used():
    both = [*saw("a", "b", "c"), refused("no-c", "c"), chose("a"), ran("a"), ran("b", minute=6)]
    answer = world(both, NO_RULE)
    roles = {row["option"]: row for row in answer["fork"]}
    assert (roles["a"]["used"], roles["a"]["stayed"], roles["b"]["used"]) == (1, 0, 1)
    assert (answer["decisions"][0]["used"], answer["decisions"][0]["also_used"]) == ("b", ["a"])


def test_the_latest_price_counts_even_when_it_cannot_be_read():
    spoiled = replace(price("a", "90", minute=6), amount=Decimal("NaN"))
    facts = [*saw("a", "b"), price("a", "90"), price("b", "40"), spoiled, chose("a"), ran("a")]
    answer = world(facts, limit("50"))
    assert (answer["not_replayable"]["price_not_recorded"], answer["decisions"]) == (1, [])


def test_a_refusal_that_gives_no_reason_may_be_a_limit():
    bought = [*saw("a", "b"), refused("no-b", "b"), price("a", 5), price("b", 50), chose("a"), ran("a")]
    raised = world(bought, Change("limit", amount=Decimal(100), currency="USD"))
    assert (raised["counts"]["not_replayable"], raised["not_replayable"]["rule_not_recorded"]) == (1, 1)
    low = world(bought, Change("limit", amount=Decimal(10), currency="USD"))
    assert low["counts"]["unchanged"] == 1          # too dear for the new limit either way
    also = world([*bought, refused("also", "b", policy="region", codes=("region_blocked",))], Change("limit", amount=Decimal(100), currency="USD"))
    assert also["counts"]["unchanged"] == 1         # another rule stops it anyway
