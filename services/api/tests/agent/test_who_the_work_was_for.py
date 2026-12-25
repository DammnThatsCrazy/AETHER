"""The person who gave a grant, the party it was given for, what it was given for, and which running copy acted."""
from __future__ import annotations

import pytest

from identity.identity.agent_identity import agent_continuity
from intelligence.agent_behavior.facts import normalize_rows
from intelligence.agent_behavior.read_models import decision_detail
from intelligence.agent_choice.decisions import tracked_decision

from .test_behavior_attribution import BOT, SAM_GRANT, T, fact

FOR_ACME = {**SAM_GRANT, "on_behalf_of_entity_id": "acme", "purpose": "office supplies"}


def picked(grants, **extra):
    facts = [fact("pick", "agent_action_selected", 2, decision_ref="d", candidate_ref="a", **extra)]
    return decision_detail(facts, "d", grants=grants)


def test_the_party_a_grant_was_given_for_is_kept_apart_from_the_person_who_gave_it():
    found = picked([FOR_ACME], delegation_id="del-sam")["assignment"]
    assert found["person"]["value"] == "sam"
    assert (found["represented"]["value"], found["represented"]["basis"], found["represented"]["evidence"]) == (
        "acme", "declared", ["pick"])
    assert found["purpose"]["value"] == "office supplies"


@pytest.mark.parametrize("grants, extra, reason", [
    ([SAM_GRANT], {"delegation_id": "del-sam"}, "the cited grant does not say"),
    ([FOR_ACME], {}, "no grant that applied then was cited"),
    ([{**FOR_ACME, "revoked_at": "2026-12-10T10:01:00Z"}], {"delegation_id": "del-sam"}, "no grant that applied then was cited"),
    ([{**FOR_ACME, "grantee_entity_id": "another-agent"}], {"delegation_id": "del-sam"}, "no grant that applied then was cited"),
])
def test_neither_is_guessed_when_no_grant_that_applied_says_so(grants, extra, reason):
    found = picked(grants, **extra)["assignment"]
    for part in ("represented", "purpose"):
        assert (found[part]["value"], found[part]["reason"]) == (None, reason)


def test_two_grants_for_two_parties_name_neither():
    facts = [fact("one", "agent_decision_started", 1, decision_ref="d", delegation_id="del-sam"),
             fact("pick", "agent_action_selected", 2, decision_ref="d", candidate_ref="a", delegation_id="del-2")]
    grants = [FOR_ACME, {**FOR_ACME, "delegation_id": "del-2", "on_behalf_of_entity_id": "globex"}]
    found = decision_detail(facts, "d", grants=grants)["assignment"]
    assert found["represented"]["value"] is None and found["purpose"]["value"] == "office supplies"


def test_the_represented_party_is_withheld_with_the_person():
    detail = picked([FOR_ACME], delegation_id="del-sam")
    shown = tracked_decision(detail, show_people=True)
    assert shown["on_behalf_of"] == {"ref": "acme", "state": "known"} and shown["purpose"] == "office supplies"
    hidden = tracked_decision(detail, show_people=False)
    assert hidden["on_behalf_of"] == {"ref": None, "state": "withheld"} and hidden["purpose"] is None
    assert "acme" not in str(hidden) and "supplies" not in str(hidden)
    # A reader without the right cannot tell whether the grant names anybody.
    assert tracked_decision(picked([SAM_GRANT], delegation_id="del-sam"), show_people=False)["on_behalf_of"] == hidden["on_behalf_of"]


# ── Running copies of one agent ──────────────────────────────────────────────

def copies(*rows):
    base = {"tenant_id": T, "agent_id": BOT, "source_event_type": "agent_tool_called"}
    facts = normalize_rows([{**base, "source_event_id": f"e{n}", "occurred_at": f"2026-12-10T10:{n:02d}:00Z",
                             "deployment_id": dep, "agent_instance_id": copy, "run_id": run}
                            for n, (dep, copy, run) in enumerate(rows)], T)
    return agent_continuity(tenant_id=T, agent_ref=BOT, facts=facts)["running_instances"]


def test_two_copies_at_the_same_time_stay_two_and_a_reused_copy_stays_one():
    found = copies(("d1", "i-1", "r1"), ("d1", "i-2", "r2"), ("d1", "i-1", "r3"), ("d1", "i-2", "r2"))
    assert [(i["instance_ref"], i["runs"], i["reused"]) for i in found["observed"]] == [
        ("i-1", ["r1", "r3"], True), ("i-2", ["r2"], False)]
    assert found["runs_without_instance"] == []


def test_the_same_name_in_two_deployments_is_two_copies():
    found = copies(("d1", "worker-0", "r1"), ("d2", "worker-0", "r2"))
    assert [(i["deployment_id"], i["runs"]) for i in found["observed"]] == [("d1", ["r1"]), ("d2", ["r2"])]


def test_a_run_that_names_no_copy_stays_unresolved():
    found = copies(("d1", "i-1", "r1"), ("d1", None, "r2"), ("d1", None, "r1"))
    assert [i["runs"] for i in found["observed"]] == [["r1"]] and found["runs_without_instance"] == ["r2"]
