"""The agent-choice addendum's scenarios, by number. Synthetic data only.

Each test arranges what the scenario describes and checks its pass condition.
"""
from __future__ import annotations

import dataclasses
import itertools

import pytest

from intelligence.agent_behavior.read_models import decision_detail, human_overrides, profile360_agents
from intelligence.agent_choice.decisions import tracked_decision
from intelligence.agent_choice.measures import measures

from .test_behavior_attribution import BOT, SAM_GRANT, T, fact

PAT_GRANT = {**SAM_GRANT, "delegation_id": "del-pat", "grantor_entity_id": "pat"}
GRANTS = [SAM_GRANT, PAT_GRANT]


def task(person, *, minute=0, decision="7", outcome="agent_execution_succeeded", amount="20"):
    """One person's task for the shared worker, reported with its own local ids."""
    from decimal import Decimal

    ref = {"run": f"run-{person}", "decision_ref": decision}
    who = {"principal_id": person, "delegation_id": f"del-{person}"}
    return [
        fact(f"{person}-a", "agent_candidate_considered", minute, candidate_ref="a", **ref),
        fact(f"{person}-b", "agent_candidate_considered", minute + 1, candidate_ref="b", **ref),
        fact(f"{person}-pick", "agent_action_selected", minute + 2, candidate_ref="a", **ref, **who),
        fact(f"{person}-pay", "agent_transaction_settled", minute + 3, candidate_ref="a", action_ref="act-1",
             amount=Decimal(amount), currency="USD", status="settled", **ref, **who),
        fact(f"{person}-end", outcome, minute + 4, candidate_ref="a", **ref),
    ]


# ── S01: a reused decision ID ────────────────────────────────────────────────

def test_s01_a_second_persons_task_changes_nothing_about_the_first():
    sam, both = task("sam"), task("sam") + task("pat", minute=10, outcome="agent_execution_failed", amount="70")
    one = decision_detail(sam, "7", grants=GRANTS, run_id="run-sam")
    other = decision_detail(both, "7", grants=GRANTS, run_id="run-sam")
    for part in ("envelope", "assignment", "permission", "responsibility", "later", "switches"):
        assert other[part] == one[part], part
    assert profile360_agents("sam", both, GRANTS) == profile360_agents("sam", sam, GRANTS)
    assert one["assignment"]["person"]["value"] == "sam"
    assert one["assignment"]["grant"] == {"state": "applied", "ref": "del-sam", "evidence": ["sam-pick", "sam-pay"]}


def test_s01_an_ambiguous_lookup_returns_no_composite():
    found = decision_detail(task("sam") + task("pat", minute=10), "7", grants=GRANTS)
    assert found["state"] == "ambiguous" and found["envelope"] is None
    assert "assignment" not in found


# ── S02: an override stays on its own task ───────────────────────────────────

def _override_story():
    return [
        fact("a-pick", "agent_action_selected", 1, run="run-a", decision_ref="a", task_ref="task-a"),
        fact("a-over", "agent_human_override_observed", 2, run="run-a", decision_ref="a", task_ref="task-a"),
        fact("b-pick", "agent_action_selected", 3, run="run-b", decision_ref="b", task_ref="task-b"),
        fact("b-ok", "agent_execution_succeeded", 4, run="run-b", decision_ref="b", task_ref="task-b"),
    ]


def test_s02_an_override_waits_for_its_own_outcome_in_every_arrival_order():
    late = fact("a-fail", "agent_execution_failed", 9, run="run-a", decision_ref="a", task_ref="task-a")
    for order in itertools.permutations(_override_story()):
        [open_] = human_overrides(order)
        assert (open_["outcome_state"], open_["outcome_after"]) == ("open", None)
    for order in itertools.permutations([*_override_story(), late]):
        [closed] = human_overrides(order)
        assert closed["outcome_state"] == "linked" and closed["outcome_evidence"] == ["a-fail"]


# ── Who a decision was for ───────────────────────────────────────────────────

def assignment(facts, grants=GRANTS, decision="d"):
    return decision_detail(facts, decision, grants=grants)["assignment"]


def pick(minute=2, **extra):
    return fact("pick", "agent_action_selected", minute, decision_ref="d", candidate_ref="a", **extra)


def test_a_person_named_only_when_the_decision_opened_is_kept():
    found = assignment([fact("open", "agent_decision_started", 1, decision_ref="d", principal_id="sam"), pick()])
    assert (found["state"], found["person"]["value"], found["person"]["evidence"]) == ("bound", "sam", ["open"])
    assert found["grant"]["state"] == "not_cited"


def test_a_cited_grant_names_the_person_who_gave_it():
    found = assignment([pick(delegation_id="del-sam")])
    assert (found["state"], found["person"]["value"], found["person"]["basis"]) == ("bound", "sam", "resolved")


def test_two_people_on_one_decision_assign_it_to_nobody():
    facts = [fact("open", "agent_decision_started", 1, decision_ref="d", principal_id="sam"),
             pick(delegation_id="del-pat")]
    found = assignment(facts)
    assert found["state"] == "ambiguous" and found["person"]["value"] is None
    assert sorted(found["person"]["evidence"]) == ["open", "pick"]
    shown = tracked_decision(decision_detail(facts, "d", grants=GRANTS), show_people=True)
    assert shown["asked_by"][0] == {"kind": "person", "ref": None, "state": "ambiguous"}


def test_a_person_is_never_guessed_from_a_grant_nobody_cited():
    found = assignment([pick()], [SAM_GRANT])
    assert (found["state"], found["person"]["value"], found["grant"]["state"]) == ("unassigned", None, "not_cited")


def test_a_person_named_on_the_same_task_is_derived_and_another_run_is_not_read():
    asked = fact("ask", "agent_objective_created", 0, task_ref="t", principal_id="sam")
    found = assignment([asked, pick(task_ref="t")])
    assert (found["person"]["value"], found["person"]["basis"]) == ("sam", "derived")
    elsewhere = fact("ask", "agent_objective_created", 0, run="run-pat", task_ref="t", principal_id="pat")
    assert assignment([elsewhere, pick(task_ref="t")])["state"] == "unassigned"


@pytest.mark.parametrize("change, state", [
    ({"revoked_at": "2026-12-10T10:01:00Z"}, "not_in_force"),
    ({"revoked_at": "2026-12-10T11:00:00Z"}, "applied"),           # revoked afterwards
    ({"starts_at": "2026-12-11T00:00:00Z"}, "not_in_force"),
    ({"grantee_entity_id": "another-agent"}, "for_another_agent"),
    ({"ends_at": "soon"}, "unknown"),
    ({"delegation_id": "del-other"}, "not_on_record"),
])
def test_the_grant_is_judged_as_it_stood_at_the_time(change, state):
    found = assignment([pick(delegation_id="del-sam")], [{**SAM_GRANT, **change}])
    assert found["grant"]["state"] == state
    assert (found["person"]["value"] == "sam") is (state == "applied")


def test_the_worst_answer_wins_when_the_grant_ended_during_the_decision():
    facts = [fact("open", "agent_decision_started", 1, decision_ref="d", delegation_id="del-sam"),
             pick(minute=5, delegation_id="del-sam")]
    found = assignment(facts, [{**SAM_GRANT, "revoked_at": "2026-12-10T10:03:00Z"}])
    assert found["grant"]["state"] == "not_in_force" and found["person"]["value"] == "sam"


def test_a_withheld_person_stays_withheld_and_a_conflict_is_not_revealed():
    facts = [fact("open", "agent_decision_started", 1, decision_ref="d", principal_id="sam"),
             pick(delegation_id="del-pat")]
    shown = tracked_decision(decision_detail(facts, "d", grants=GRANTS), show_people=False)
    assert shown["asked_by"][0]["state"] == "withheld"
    assert "sam" not in str(shown) and "del-pat" not in str(shown)


# ── S03 to S05: a choice, a route and a replacement ──────────────────────────

FROM, TO = "2026-12-01T00:00:00Z", "2026-12-31T00:00:00Z"


def listed(run, *options, proven=True, minute=1, **extra):
    """Options on a decision's list, each with a reference to the check that found it eligible."""
    proof = {"attributes": {"eligibility": "eligible", "eligibilityRef": "check-1", "offerId": "o", "offerVersion": "3"}} if proven else {}
    return [fact(f"{run}-{name}", "agent_candidate_considered", minute, run=run, decision_ref="d", candidate_ref=name, **proof, **extra)
            for name in options]


def opened(run):
    return fact(f"{run}-open", "agent_decision_started", 0, run=run, decision_ref="d")


def picked(run, name, minute=3, **said):
    return fact(f"{run}-pick-{name}", "agent_action_selected", minute, run=run, decision_ref="d", candidate_ref=name, attributes=said)


def closed(run, minute=8, complete=True):
    return fact(f"{run}-close", "agent_decision_completed", minute, run=run, decision_ref="d",
                attributes={"candidateSetComplete": True} if complete else {})


FREE = {"selectionActor": "agent", "routeBasis": "discretionary"}


def three_runs():
    denied = fact("r1-no", "agent_policy_evaluated", 2, run="r1", decision_ref="d", candidate_ref="a", policy_decision="deny")
    return [
        opened("r1"), *listed("r1", "a", "b"), denied, picked("r1", "b"), closed("r1"),
        opened("r2"), *listed("r2", "a", "b"), picked("r2", "b", selectionActor="policy", routeBasis="required"), closed("r2"),
        opened("r3"), *listed("r3", "a", "b"), picked("r3", "b", **FREE), closed("r3"),
    ]


def rate(facts, option, **more):
    return measures(facts, FROM, TO, option=option, **more)["selection"]


def basis(facts, run):
    return tracked_decision(decision_detail(facts, "d", run_id=run), show_people=True)["selection"]


def test_s03_only_the_agents_own_choice_enters_the_rate():
    found = rate(three_runs(), "b")
    assert (found["numerator"], found["denominator"], found["rate"]) == (1, 1, 1.0)
    assert found["excluded"] == {"forced": 1, "only_eligible": 1}
    assert [basis(three_runs(), run)["basis"] for run in ("r1", "r2", "r3")] == ["only_eligible", "forced", "discretionary"]
    assert rate(three_runs(), "a")["numerator"] == 0


def test_s03_a_claim_of_a_free_choice_does_not_outweigh_a_refusal():
    facts = three_runs()[:4] + [picked("r1", "b", **FREE), closed("r1")]
    assert basis(facts, "r1")["basis"] == "only_eligible"
    assert rate(facts, "b")["denominator"] == 0


@pytest.mark.parametrize("about", ["a", None])
def test_s03_a_refusal_after_the_choice_does_not_rewrite_what_could_be_chosen(about):
    target = {"candidate_ref": about} if about else {}
    late = fact("late-no", "agent_policy_evaluated", 30, run="r3", decision_ref="d", policy_decision="deny", **target)
    facts = [*three_runs(), late]
    assert basis(facts, "r3") == basis(three_runs(), "r3")
    assert rate(facts, "b") == rate(three_runs(), "b")


@pytest.mark.parametrize("deployment, checker, confirmed", [
    ("d1", "child", False), ("d1", "bot/child", False), ("d1", "bot", True), ("d1", "shop", True), (None, "child", True)])
def test_a_sub_agent_cannot_confirm_its_own_work_under_its_short_name(deployment, checker, confirmed):
    done = dataclasses.replace(fact("ok", "agent_execution_succeeded", 9, run="r3", decision_ref="d", candidate_ref="b"),
                               agent_ref="bot/child", deployment_id=deployment, attributes={"verifiedBy": checker})
    assert (done.other_checker is not None) is confirmed


def test_s04_incomplete_evidence_shows_what_was_seen_and_withholds_the_rate():
    started = [opened("r1"), *listed("r1", "a", "b")]
    unproven = [opened("r2"), *listed("r2", "a", "b", proven=False), picked("r2", "a", **FREE), closed("r2")]
    found = rate(started + unproven, "a")
    assert (found["rate"], found["withheld"]) == (None, "no_decision_qualifies")
    assert found["excluded"] == {"eligibility_not_recorded": 1, "not_decided": 1}
    shown = tracked_decision(decision_detail(started, "d", run_id="r1"), show_people=True)
    assert [option["name"] for option in shown["options"]] == ["a", "b"]
    assert basis(unproven, "r2")["eligible"] == []          # no denial is not a permission


def fallback():
    def tool(event, kind, minute, name="a", **extra):
        return fact(event, kind, minute, run="r", decision_ref="d", candidate_ref=name, tool_name=name, **extra)

    return [
        opened("r"), *listed("r", "a", "b"), picked("r", "a", **FREE),
        tool("t1", "agent_tool_invocation_observed", 4, status="failed"),
        tool("t2", "agent_tool_retried", 5), tool("t3", "agent_tool_retried", 6),
        fact("sw", "agent_tool_switched", 7, run="r", decision_ref="d", previous_tool_name="a", tool_name="b",
             attributes={"reasonCode": "failed"}),
        tool("ok", "agent_execution_succeeded", 8, "b", status="succeeded", action_ref="act", attributes={"verifiedBy": "case-system"}),
        closed("r", 9),
    ]


def test_s05_a_retry_is_not_a_switch_and_the_first_choice_stays_the_first():
    decision = tracked_decision(decision_detail(fallback(), "d", run_id="r"), show_people=True)
    assert decision["selection"]["first"] == "a"
    assert decision["selection"]["attempts"] == {"a": 3, "b": 1}
    assert decision["selection"]["switches"] == [{"from": "a", "to": "b", "reason": "failed", "evidence": ["sw"]}]
    assert decision["facts"]["fulfilled"] == {"state": "observed", "options": ["b"], "evidence": ["ok"]}
    found = measures(fallback(), FROM, TO, option="a")
    assert (found["selection"]["numerator"], found["selection"]["denominator"]) == (1, 1)
    substituted = found["substitution"]
    assert (substituted["numerator"], substituted["denominator"], substituted["reasons"]) == (1, 1, {"failed": 1})
    assert substituted["recovered"] == 1
    assert measures(fallback(), FROM, TO, option="b")["selection"]["numerator"] == 0
    assert measures(fallback(), FROM, TO, option="b")["fulfilled"] == 1 and found["fulfilled"] == 0


def test_s05_only_a_replacement_that_worked_after_the_switch_is_a_recovery():
    def recovered(name, minute):
        done = fact("ok", "agent_execution_succeeded", minute, run="r", decision_ref="d", candidate_ref=name, tool_name=name,
                    status="succeeded", action_ref="act", attributes={"verifiedBy": "case-system"})
        facts = [f for f in fallback() if f.event_id != "ok"] + [done]
        return measures(facts, FROM, TO, option="a")["substitution"]["recovered"]

    assert recovered("b", 8) == 1
    assert recovered("b", 6) == 0         # it had worked before it took over
    assert recovered("c", 8) == 0           # it replaced nothing


def test_s05_a_retry_alone_is_never_a_substitution():
    facts = [f for f in fallback() if f.event_id not in ("sw", "ok")]
    found = measures(facts, FROM, TO, option="a")["substitution"]
    assert (found["numerator"], found["denominator"]) == (0, 1)


# ── What else the measures must keep apart ───────────────────────────────────

def test_a_success_that_the_agent_vouched_for_itself_is_not_fulfilment():
    facts = [dataclasses.replace(f, attributes={"verifiedBy": BOT}) if f.event_id == "ok" else f for f in fallback()]
    assert tracked_decision(decision_detail(facts, "d", run_id="r"), show_people=True)["facts"]["fulfilled"]["state"] == "unknown"


def paid(event, kind, minute, name, **extra):
    """A payment step names the payment as its object, and the option that it was for."""
    return fact(event, kind, minute, run="r", decision_ref="d", candidate_ref=name, object_type="payment",
                object_id=f"p-{event}", action_ref=event, **extra)


def test_a_payment_that_names_its_own_object_still_counts_for_the_option_it_was_for():
    ok = paid("ok", "agent_transaction_settled", 6, "a", status="settled", attributes={"verifiedBy": "bank"})
    found = tracked_decision(decision_detail([opened("r"), *listed("r", "a", "b"), picked("r", "a", **FREE), ok, closed("r", 9)],
                                             "d", run_id="r"), show_people=True)
    assert found["facts"]["fulfilled"]["state"] != "unknown"
    lost = paid("lost", "agent_transaction_failed", 5, "a", status="failed")
    second = dataclasses.replace(picked("r", "b", 6, **FREE), event_id="second")
    again = basis([opened("r"), *listed("r", "a", "b"), picked("r", "a", **FREE), lost, second, closed("r", 9)], "r")
    assert again["excluded"] is None and again["attempts"] == {"a": 1}


def test_a_check_made_after_the_choice_does_not_show_what_was_eligible_then():
    facts = [opened("r"), picked("r", "a", 2, **FREE), *listed("r", "a", "b", minute=5), closed("r")]
    assert basis(facts, "r")["eligible"] == []


def test_two_picks_without_a_reason_to_move_are_a_multiple_choice():
    facts = [opened("r"), *listed("r", "a", "b"), picked("r", "a", **FREE), picked("r", "b", 4, **FREE), closed("r")]
    assert rate(facts, "a")["excluded"] == {"several_chosen": 1}


def test_a_free_abstention_counts_as_a_decision_that_did_not_select():
    end = dataclasses.replace(closed("r"), outcome="abstained", attributes={"candidateSetComplete": True, **FREE})
    found = rate([opened("r"), *listed("r", "a", "b"), end], "a")
    assert (found["numerator"], found["denominator"]) == (0, 1)


def test_an_unknown_word_is_not_repeated_and_counts_as_not_recorded():
    facts = [opened("r"), *listed("r", "a", "b"), picked("r", "a", selectionActor="Bob from sales", routeBasis="because"), closed("r")]
    assert "Bob" not in str(basis(facts, "r")) and basis(facts, "r")["basis"] == "unknown"
    assert rate(facts, "a")["excluded"] == {"basis_not_recorded": 1}


def test_coverage_needs_the_agents_own_log():
    found = measures(three_runs(), FROM, TO)["coverage"]
    assert (found["rate"], found["withheld"], found["denominator"]) == (None, "no_independent_log", None)
    found = measures(three_runs(), FROM, TO, logged=6)["coverage"]
    assert (found["numerator"], found["denominator"], found["rate"]) == (3, 6, 0.5)
    assert measures(three_runs(), FROM, TO, logged=2)["coverage"]["withheld"] == "log_is_smaller_than_the_record"


def test_a_switch_without_enough_follow_up_is_left_out_and_counted():
    facts = [f for f in fallback() if f.event_id not in ("ok", "r-close")]
    found = measures(facts, FROM, TO, option="a")["substitution"]
    assert (found["denominator"], found["excluded"]) == (0, {"follow_up_not_recorded": 1})


def test_a_reason_is_a_known_word_or_unknown():
    facts = [dataclasses.replace(f, attributes={"reasonCode": "Bob said so"}) if f.event_id == "sw" else f for f in fallback()]
    assert measures(facts, FROM, TO, option="a")["substitution"]["reasons"] == {"unknown": 1}


def test_the_order_in_which_facts_arrive_changes_nothing():
    assert measures(fallback()[::-1], FROM, TO, option="a") == measures(fallback(), FROM, TO, option="a")


def test_a_cut_short_read_withholds_every_rate():
    found = measures(three_runs(), FROM, TO, option="b", truncated=True)
    assert found["selection"]["rate"] is None and found["selection"]["withheld"] == "source_truncated"
