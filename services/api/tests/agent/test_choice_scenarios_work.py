"""The agent-choice addendum's scenarios S07 and S11 to S14, by number. Synthetic data only."""
from __future__ import annotations

import dataclasses
from datetime import datetime, timedelta, timezone

from intelligence.agent_choice.commitments import commitments
from intelligence.agent_choice.corrections import corrections
from intelligence.agent_choice.exposure import exposure
from intelligence.agent_choice.held import works
from intelligence.agent_choice.standing import standing
from intelligence.work_evidence.durable import case_history, durable_acceptance

from .test_behavior_attribution import SAM_GRANT, fact

FROM, TO = "2026-12-01T00:00:00Z", "2026-12-31T00:00:00Z"
DAY = datetime(2026, 12, 10, 10, tzinfo=timezone.utc)


def on(day, event, kind, **extra):
    """A fact ``day`` days after the tenth of December."""
    return dataclasses.replace(fact(event, kind, 0, **extra), occurred_at=(DAY + timedelta(days=day)).isoformat())


# ── S07: accepted, then reopened on day six ──────────────────────────────────

OPENED = {"c1": "2026-12-01T09:00:00Z"}


def reviewed(*more):
    return [
        {"case_id": "c1", "kind": "accepted", "at": "2026-12-01T10:00:00Z", "id": "v1", "source": "case_tool"},
        {"case_id": "c1", "kind": "reopened", "at": "2026-12-07T10:00:00Z", "id": "e1", "source": "case_tool"}, *more]


def test_s07_the_view_of_day_three_shows_an_acceptance_that_day_seven_does_not_hold():
    record = reviewed(reviewed()[1])                # the reopening is delivered twice, and first
    early = durable_acceptance(OPENED, record[::-1], as_of="2026-12-04T10:00:00Z")
    late = durable_acceptance(OPENED, record[::-1], as_of="2026-12-09T10:00:00Z")
    assert early["cases"] == [{"case_id": "c1", "state": "pending", "accepted_at": "2026-12-01T10:00:00Z", "lost_to": None}]
    assert (early["rate"], early["withheld"], early["pending"]) == (None, "no_case_followed_for_seven_days", 1)
    assert late["cases"][0]["state"] == "taken_back" and late["cases"][0]["lost_to"] == "reopened"
    assert (late["numerator"], late["denominator"], late["rate"]) == (0, 1, 0.0)


def test_s07_silence_is_not_proof_when_the_case_tool_stopped_reporting():
    quiet = reviewed()[:1]
    found = durable_acceptance(OPENED, quiet, as_of="2026-12-20T10:00:00Z")
    assert found["cases"][0]["state"] == "unknown" and found["denominator"] == 0
    other = {"case_id": "c2", "kind": "opened", "at": "2026-12-10T10:00:00Z", "id": "e9", "source": "case_tool"}
    assert durable_acceptance(OPENED, [*quiet, other], as_of="2026-12-20T10:00:00Z")["cases"][0]["state"] == "held"


def test_s07_a_reopening_after_the_seventh_day_does_not_change_day_seven():
    late = [reviewed()[0], {**reviewed()[1], "at": "2026-12-09T10:00:00Z"}]
    assert durable_acceptance(OPENED, late, as_of="2026-12-20T10:00:00Z")["cases"][0]["state"] == "held"


def test_s07_a_later_word_of_the_case_tool_does_not_rewrite_an_earlier_day():
    noted = {"attempt_id": "a1", "verdict": "accepted", "at": "2026-12-01T10:00:00Z", "verdict_id": "v1", "source": "annotated"}
    tool = {"attempt_id": "a1", "verdict": "returned", "at": "2026-12-10T10:00:00Z", "verdict_id": "v2", "source": "case_tool"}

    def on_day(day):
        return durable_acceptance(OPENED, case_history([], [noted, tool], {"a1": "c1"}, as_of=day), as_of=day)["cases"][0]["state"]

    assert on_day("2026-12-04T10:00:00Z") == "pending"
    assert on_day("2026-12-11T10:00:00Z") == "open"       # from then on, only the case tool counts


def test_s07_the_same_holds_for_work_that_agents_report():
    facts = [on(0, "s", "agent_task_started", task_ref="t"), on(0.1, "e", "agent_task_completed", task_ref="t"),
             on(1, "ok", "agent_outcome_recorded", task_ref="t", outcome="accepted"),
             on(6, "back", "agent_outcome_recorded", task_ref="t", outcome="reopened")]
    early, = works(facts, FROM, TO, as_of=(DAY + timedelta(days=4)).isoformat())
    late, = works(facts, FROM, TO, as_of=TO)
    assert (early.state, early.taken_back) == ("not_over", [])
    assert late.state == "taken_back"


# ── S11: one instruction, ten triggers ───────────────────────────────────────

def scheduled(number, *, grant="del-sam", **more):
    who = {"run": f"r{number}", "task_ref": f"t{number}", "delegation_id": grant}
    said = {"instructionRef": "weekly-refunds", "instructionVersion": "1", "triggerId": f"tick-{number}", "triggerType": "schedule", **more}
    return [on(number, f"s{number}", "agent_task_started", attributes=said, **who),
            on(number + 0.1, f"e{number}", "agent_task_completed", **who)]


REVOKED = {**SAM_GRANT, "revoked_at": (DAY + timedelta(days=8.5)).isoformat()}


def test_s11_ten_triggers_of_one_instruction_and_the_last_without_a_grant():
    facts = [f for number in range(10) for f in scheduled(number)]
    facts += [on(3, "loose", "agent_task_started", run="other", task_ref="other")]
    found = standing(facts, FROM, TO, grants=[REVOKED], as_of=TO)
    one, = found["instructions"]
    assert (one["name"], one["triggers"], one["runs"]) == ("weekly-refunds", 10, 10)
    assert one["grants"] == {"applied": 9, "not_in_force": 1}
    assert [run["grant"] for run in one["list"]][0] == "not_in_force"       # newest first
    assert found["unlinked"] == 1


def test_s11_a_retry_of_a_trigger_is_not_a_trigger():
    facts = [*scheduled(1), *[dataclasses.replace(f, event_id=f"{f.event_id}x", run_id="again") for f in scheduled(1)]]
    one, = standing(facts, FROM, TO, grants=[SAM_GRANT], as_of=TO)["instructions"]
    assert (one["triggers"], one["runs"]) == (1, 2)


def test_s11_a_pause_is_reported_and_runs_after_it_are_counted():
    pause = on(4.5, "stop", "agent_objective_modified", run=None, attributes={"instructionRef": "weekly-refunds", "instructionState": "paused"})
    facts = [f for number in range(1, 7) for f in scheduled(number)]
    one, = standing([*facts, pause], FROM, TO, grants=[SAM_GRANT], as_of=TO)["instructions"]
    assert (one["state"], one["after_stop"]) == ("paused", 2)


def test_a_repeat_is_a_new_request_and_not_a_schedule_a_retry_or_a_helper():
    def ask(day, task, person, run=None, **extra):
        return on(day, f"{task}-{run}", "agent_task_started", run=run or task, task_ref=task, principal_id=person,
                  attributes={"taskType": "refund", **extra.pop("said", {})}, **extra)

    facts = [ask(0, "t1", "sam"), ask(1, "t1", "sam", run="retry"), ask(2, "t2", "sam", parent_agent_ref="boss"),
             ask(3, "t3", "sam", said={"triggerType": "schedule"}), ask(0, "p1", "pat"), ask(5, "p2", "pat"), ask(18, "z1", "zoe")]
    found = standing(facts, FROM, "2027-01-20T00:00:00Z", as_of="2027-01-20T00:00:00Z")["repeat"]
    assert (found["numerator"], found["denominator"], found["days"]) == (1, 2, 30)
    assert found["excluded"] == {"follow_up_not_over": 1}
    assert "sam" not in str(found) and "pat" not in str(found)


def test_a_repeat_after_the_period_but_within_thirty_days_counts():
    def ask(day, task):
        return on(day, task, "agent_task_started", run=task, task_ref=task, principal_id="sam", attributes={"taskType": "refund"})

    def found(second, as_of="2027-01-20T00:00:00Z"):
        out = standing([ask(0, "p1"), ask(second, "p2")], FROM, "2026-12-15T00:00:00Z", as_of=as_of)["repeat"]
        return out["numerator"], out["denominator"], out["excluded"]

    assert found(10) == (1, 1, {})
    assert found(31) == (0, 1, {})
    assert found(10, as_of="2026-12-16T00:00:00Z") == (0, 0, {"follow_up_not_over": 1})   # not known yet on that day


def test_one_who_repeated_early_waits_for_the_end_of_the_thirty_days_like_everybody_else():
    def ask(day, task, person):
        return on(day, task, "agent_task_started", run=task, task_ref=task, principal_id=person, attributes={"taskType": "refund"})

    facts = [ask(-9, "s1", "sam"), ask(-4, "s2", "sam"), ask(-9, "p1", "pat")]
    early = standing(facts, FROM, TO, as_of="2026-12-10T12:00:00Z")["repeat"]
    assert (early["rate"], early["denominator"], early["excluded"]) == (None, 0, {"follow_up_not_over": 2})
    late = standing(facts, FROM, TO, as_of="2027-01-20T00:00:00Z")["repeat"]
    assert (late["numerator"], late["denominator"]) == (1, 2)


def test_work_that_began_before_what_was_read_is_not_new_in_the_period():
    old = [on(0, "old", "agent_tool_called", run="r-old", task_ref="t-old", tool_name="relay", principal_id="sam",
              attributes={"taskType": "refund", "instructionRef": "weekly-refunds"})]
    begun = frozenset({("assistant", "r-old", "t-old")})
    found = standing(old, FROM, TO, as_of="2027-01-20T00:00:00Z", begun=begun)
    assert (found["instructions"], found["unlinked"], found["began_earlier"], found["repeat"]["denominator"]) == ([], 0, 1, 0)
    shared = exposure([*old, *worker(1)], FROM, TO, as_of=TO, begun=begun)
    assert shared["tasks"] == {"all": 1, "known": 1, "unknown": 0, "began_earlier": 1}
    assert exposure(worker(1), FROM, TO, as_of=TO)["tasks"]["began_earlier"] == 0                # control


def test_a_grant_to_the_bound_agent_explains_only_the_deployment_it_is_bound_in():
    facts = scheduled(1)
    bound = {**SAM_GRANT, "bound_deployment": facts[0].deployment_id}
    assert standing(facts, FROM, TO, grants=[bound], as_of=TO)["instructions"][0]["grants"] == {"applied": 1}
    elsewhere = standing(facts, FROM, TO, grants=[{**bound, "bound_deployment": "other"}], as_of=TO)
    assert elsewhere["instructions"][0]["grants"] == {"not_on_record": 1}


def _in(facts, deployment, **more):
    return [dataclasses.replace(f, event_id=f"{f.event_id}-{deployment}", deployment_id=deployment, **more) for f in facts]


def test_a_run_id_two_deployments_share_is_two_runs():
    east = _in(scheduled(1), "east")
    west = [dataclasses.replace(f, run_id="r1", task_ref="t-west") for f in _in(scheduled(3, grant=None), "west")]
    one, = standing([*east, *west], FROM, TO, grants=[SAM_GRANT], as_of=TO)["instructions"]
    assert (one["runs"], one["grants"]) == (2, {"applied": 1, "not_cited": 1})
    later, = standing([*east, *west], (DAY + timedelta(days=2)).isoformat(), TO, grants=[SAM_GRANT], as_of=TO)["instructions"]
    assert [run["task"] for run in later["list"]] == ["t-west"]
    unplaced = [dataclasses.replace(east[1], deployment_id=None)]        # a step that leaves it out belongs to the only one
    assert standing([east[0], *unplaced], FROM, TO, grants=[SAM_GRANT], as_of=TO)["instructions"][0]["runs"] == 1


def test_two_agents_bound_to_one_agent_each_keep_its_grant():
    first, other = scheduled(1), _in(scheduled(2), scheduled(2)[0].deployment_id, agent_ref="second")
    grants = [{**SAM_GRANT, "grantee_entity_id": agent, "bound_deployment": first[0].deployment_id} for agent in (first[0].agent_ref, "second")]
    for order in (grants, grants[::-1]):
        one, = standing([*first, *other], FROM, TO, grants=order, as_of=TO)["instructions"]
        assert one["grants"] == {"applied": 2}


# ── S12: a correction ────────────────────────────────────────────────────────

def met(agent, day, version, level, **extra):
    kind = {"used": "agent_source_consulted", "retrieved": "agent_information_retrieved", "available": "agent_context_received"}[level]
    said = {"sourceVersion": version, **({"reliedOn": True} if level == "used" else {}), **extra}
    return on(day, f"{agent}-{day}-{level}", kind, agent=agent, run=f"run-{agent}", task_ref=f"t-{agent}",
              information_source_ref="price-list", attributes=said)


def corrected():
    return [met("a", 0, "1", "used"), met("b", 0, "1", "retrieved"), met("c", 0, "1", "available"),
            met("desk", 2, "2", "retrieved", supersedesVersion="1")]


def test_s12_use_retrieval_and_access_are_told_apart():
    one, = corrections(corrected(), FROM, TO)["sources"]
    old = next(each for each in one["versions"] if each["version"] == "1")
    assert (old["used"], old["retrieved"], old["available"]) == (1, 1, 1)
    assert (old["superseded_by"], old["used_after"]) == ("2", 0)
    assert old["list"][0]["agent"] == "a"           # whoever relied on it comes first
    assert (one["reach"]["denominator"], one["reach"]["withheld"]) == (0, "no_task_qualifies")
    assert one["reach"]["excluded"] == {"no_follow_up": 1, "retrieved_only": 1}


def test_s12_later_use_of_the_old_version_is_shown_and_of_the_new_one_is_reach():
    again = corrections([*corrected(), met("a", 3, "1", "used")], FROM, TO)["sources"][0]
    assert next(each for each in again["versions"] if each["version"] == "1")["used_after"] == 1
    assert (again["reach"]["numerator"], again["reach"]["denominator"]) == (0, 1)
    moved = corrections([*corrected(), met("a", 3, "2", "used")], FROM, TO)["sources"][0]
    assert (moved["reach"]["numerator"], moved["reach"]["denominator"]) == (1, 1)


def test_s12_a_task_id_used_again_in_another_run_is_other_work():
    def used(day, version, run, **more):
        return dataclasses.replace(met("a", day, version, "used"), run_id=run, **more)

    first, fix = used(0, "1", "r1"), corrected()[-1]
    apart = corrections([first, fix, used(3, "2", "r2")], FROM, TO)["sources"][0]["reach"]
    assert (apart["numerator"], apart["denominator"], apart["excluded"]) == (0, 0, {"no_follow_up": 1})
    helper = corrections([first, fix, used(3, "2", "r2", parent_run_id="r1")], FROM, TO)["sources"][0]["reach"]
    assert (helper["numerator"], helper["denominator"]) == (1, 1)
    placed = corrections([dataclasses.replace(first, deployment_id="d1"), fix, used(3, "2", "r1", deployment_id="d2")], FROM, TO)
    assert placed["sources"][0]["reach"]["denominator"] == 0
    bare = corrections([dataclasses.replace(first, deployment_id="d1"), fix, used(3, "2", None, deployment_id=None)], FROM, TO)["sources"][0]["reach"]
    assert (bare["numerator"], bare["denominator"]) == (1, 1)      # it names no run, and only one fits


def test_s12_a_source_whose_name_could_hold_text_is_counted_and_not_shown():
    odd = dataclasses.replace(met("a", 0, "1", "used"), information_source_ref="https://x.test/?token=abc")
    found = corrections([odd], FROM, TO)
    assert found["sources"] == [] and found["not_named"] == 1 and "token" not in str(found)


# ── S13: a common cause ──────────────────────────────────────────────────────

def worker(number, **extra):
    who = {"agent": f"w{number}", "run": f"r{number}", "task_ref": f"t{number}"}
    return [on(0, f"w{number}-call", "agent_tool_called", tool_name="relay", attributes={"toolVersion": "2"}, **who, **extra),
            on(0.1, f"w{number}-end", "agent_task_completed", **who)]


def test_s13_ten_workers_on_one_update_are_one_shared_exposure():
    facts = [f for number in range(10) for f in worker(number)] + [on(0, "dark", "agent_task_started", agent="x", run="x", task_ref="x")]
    found = exposure(facts, FROM, TO, as_of=TO)
    one, = found["dependencies"]
    assert (one["name"], one["version"], one["agents"], one["paths"]) == ("relay", "2", 10, [])
    assert (one["share"]["numerator"], one["share"]["denominator"]) == (10, 10)
    assert found["tasks"] == {"all": 11, "known": 10, "unknown": 1, "began_earlier": 0}


def test_s13_only_the_evidenced_handoff_is_a_path():
    handoff = on(0.05, "hand", "agent_handoff", agent="w1", run="r1", task_ref="t1", delegated_to_ref="w2")
    facts = [f for number in range(10) for f in worker(number, **({"parent_agent_ref": "w1"} if number == 2 else {}))]
    one, = exposure([*facts, handoff], FROM, TO, as_of=TO)["dependencies"]
    assert one["paths"] == [{"from": "w1", "to": "w2", "state": "both_sides", "evidence": ["hand"]}]
    alone = [f for number in range(10) for f in worker(number)]
    one, = exposure([*alone, handoff], FROM, TO, as_of=TO)["dependencies"]
    assert one["paths"][0]["state"] == "one_side"


def test_s13_a_run_id_two_agents_share_confirms_neither_unless_the_child_names_one():
    def handed(giver):
        return on(0.05, f"hand-{giver}", "agent_handoff", agent=giver, run="r1", task_ref=f"t-{giver}", delegated_to_ref="w3")

    def states(**child):
        facts = [*worker(1), *(dataclasses.replace(f, run_id="r1") for f in worker(2)), *worker(3, parent_run_id="r1", **child)]
        one, = exposure([*facts, handed("w1"), handed("w2")], FROM, TO, as_of=TO)["dependencies"]
        return {path["from"]: path["state"] for path in one["paths"]}

    assert states(parent_agent_ref="w1") == {"w1": "both_sides", "w2": "one_side"}
    assert states() == {"w1": "one_side", "w2": "one_side"}


def model(number, version, name="glm-5"):
    who = {"agent": f"m{number}", "run": f"r{number}", "task_ref": f"t{number}"}
    return [on(number / 100, f"m{number}-call", "agent_model_called", model_id=name, attributes={"modelVersion": version}, **who)]


def test_the_work_done_on_one_model_revision_can_be_found():
    facts = [f for number, version in enumerate(("0711", "0711", "0801")) for f in model(number, version)]
    found = exposure(facts, FROM, TO, as_of=TO, used="GLM-5 0711")
    one, = found["dependencies"]
    assert (one["kind"], one["name"], one["version"]) == ("model", "glm-5", "0711") and found["dependencies_total"] == 1
    assert [(w["agent"], w["run"], w["task"], w["end"]) for w in one["work"]] == [("m1", "r1", "t1", None), ("m0", "r0", "t0", None)]
    assert one["share"]["denominator"] == 3                     # a search narrows the list, never the base of a rate
    assert len(exposure(facts, FROM, TO, as_of=TO, used="glm")["dependencies"]) == 2
    assert exposure(facts, FROM, TO, as_of=TO, used="other")["dependencies"] == []


def test_a_long_list_of_work_shows_the_newest_and_counts_the_rest():
    one, = exposure([f for number in range(30) for f in model(number, "1")], FROM, TO, as_of=TO)["dependencies"]
    assert len(one["work"]) == 20 and one["work"][0]["agent"] == "m29" and one["share"]["numerator"] == 30


# ── S14: an outside job ──────────────────────────────────────────────────────

def job(event, kind, day, **extra):
    said = {"commitmentId": "job-1", **extra.pop("said", {})}
    return on(day, event, kind, attributes=said, **extra)


def outside():
    return [
        job("q1", "agent_quote_received", 0, said={"offerId": "north", "offerVersion": "1"}),
        job("q2", "agent_quote_received", 0, said={"offerId": "south", "offerVersion": "1"}),
        job("q3", "agent_quote_received", 1, said={"offerId": "south", "offerVersion": "2"}),
        job("take", "agent_action_selected", 2, said={"offerId": "south", "offerVersion": "2", "payerRef": "acct-9", "workerRef": "south-bot"}),
        job("done", "agent_execution_succeeded", 3, agent="south-bot"),
        job("no", "agent_outcome_recorded", 4, outcome="disputed"),
        job("paid", "agent_transaction_settled", 5, agent="south-bot"),
    ]


def test_s14_one_commitment_keeps_delivery_acceptance_dispute_and_settlement_apart():
    one, = commitments(outside(), FROM, TO)["commitments"]
    assert (one["bids"], one["revised"], one["accepted_offer"]) == (2, 1, {"offer": "south", "version": "2"})
    assert {part: one[part]["state"] for part in ("delivery", "acceptance", "dispute", "settlement")} == {
        "delivery": "claimed", "acceptance": "not_recorded", "dispute": "open", "settlement": "claimed"}
    assert one["roles"] == {"creator": "not_recorded", "worker": "recorded", "signer": "not_recorded", "payer": "recorded",
                            "beneficiary": "not_recorded"}
    assert "acct-9" not in str(one)


def test_s14_an_agent_card_proves_nothing_and_somebody_elses_check_does():
    card = job("card", "agent_registered", 0, said={"skills": "delivery"})
    one, = commitments([card, outside()[3]], FROM, TO)["commitments"]
    assert one["delivery"]["state"] == "not_recorded"
    checked = [dataclasses.replace(f, attributes={**f.attributes, "verifiedBy": "case-system"}) if f.event_id == "done" else f for f in outside()]
    one, = commitments(checked, FROM, TO)["commitments"]
    assert (one["delivery"]["state"], one["acceptance"]["state"]) == ("confirmed", "not_recorded")


def test_s14_two_accepted_offers_are_a_conflict_and_none_is_picked():
    second = job("take2", "agent_action_selected", 2, said={"offerId": "north", "offerVersion": "1"})
    one, = commitments([*outside(), second], FROM, TO)["commitments"]
    assert (one["accepted_offer"], one["conflict"]) == (None, True)
