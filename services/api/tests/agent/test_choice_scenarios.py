"""The agent-choice addendum's scenarios, by number. Synthetic data only.

Each test arranges what the scenario describes and checks its pass condition.
"""
from __future__ import annotations

import itertools

import pytest

from intelligence.agent_behavior.read_models import decision_detail, human_overrides, profile360_agents
from intelligence.agent_choice.decisions import tracked_decision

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
