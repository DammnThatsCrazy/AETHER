"""One session decision, explained. What the file does not say is never filled in."""
from __future__ import annotations

import pytest

from intelligence.agent_choice.decisions import FACTS, session_decision
from intelligence.agent_choice.runs import read_run

from .test_runs import HELPER, REF, call, end, row, start


def fork(action="switched", reason="failed", considered=()):
    return {"kind": "fork_reported", "action": action, "reason": reason, "considered": list(considered)}


def refused(number, tool="Bash"):
    return {"kind": "permission_denied", "tool": tool, "call_ref": call(number)}


def reported(number, report, **fields):
    """The command an agent runs to report a change, with the report inside it."""
    return start(number, programs=["python3"], **fields), report, end(number, **fields)


def explain(*events, seq=None, **kwargs):
    run = read_run(row(*events, **kwargs))
    ref = f"{REF}-{seq}" if seq else run["decisions"][0]["decision_ref"]
    return session_decision(run, ref)


def option(decision, name):
    return next(item for item in decision["options"] if item["name"] == name)


def test_a_decision_the_run_does_not_hold_is_none():
    assert session_decision(read_run(row(start(1), end(1))), f"{REF}-99") is None


def test_there_are_exactly_seven_separate_facts():
    decision = explain(start(1), end(1, "tool_failed"), start(2, "WebFetch"), end(2, tool="WebFetch"))
    assert tuple(decision["facts"]) == FACTS == (
        "available", "permitted", "recommended", "selected", "attempted", "replaced", "fulfilled")
    assert all(set(fact) == {"state", "options", "evidence"} for fact in decision["facts"].values())
    assert decision["facts"]["recommended"] == {"state": "not_recorded", "options": [], "evidence": []}


def test_what_was_available_is_partial_and_never_complete():
    decision = explain(start(1), end(1, "tool_failed"), start(2, "WebFetch"), end(2, tool="WebFetch"))
    assert decision["facts"]["available"] == {"state": "partial", "options": ["Bash: ls", "WebFetch"], "evidence": [2, 4]}
    assert "built_in_tools_not_recorded" in [gap["kind"] for gap in decision["gaps"]]


def test_a_considered_tool_that_was_never_tried_is_claimed_and_not_attempted():
    decision = explain(start(1), end(1, "tool_failed"), *reported(2, fork(considered=["Bash", "curl"])), start(3, "WebFetch"))
    assert option(decision, "curl") == {"name": "curl", "known": "claimed", "result": "not_attempted", "evidence": [5]}
    assert [item["name"] for item in decision["options"]] == ["Bash: ls", "WebFetch", "curl"]     # Bash was tried
    assert "curl" not in decision["facts"]["available"]["options"] + decision["facts"]["attempted"]["options"]


def test_trying_the_same_tool_again_is_a_retry_not_a_replacement():
    decision = explain(start(1), end(1, "tool_failed"), start(2), end(2))
    assert decision["facts"]["replaced"] == {"state": "observed", "options": [], "evidence": [2, 4]}
    assert [step["repeat"] for step in decision["path"]] == [False, True]
    assert (decision["fingerprint"]["retries"], decision["fingerprint"]["switches"]) == (1, 0)


def test_a_reported_switch_to_the_same_tool_is_not_a_replacement():
    decision = explain(start(1), end(1, "tool_failed"), *reported(2, fork()), start(3), end(3))
    assert decision["facts"]["replaced"]["state"] == "unknown"        # the claim and the record disagree
    assert decision["facts"]["replaced"]["options"] == []


def test_a_different_tool_after_a_failure_without_a_report_is_the_next_attempt_not_a_switch():
    decision = explain(start(1), end(1, "tool_failed"), start(2, "WebFetch"), end(2, tool="WebFetch"))
    assert decision["facts"]["replaced"] == {"state": "unknown", "options": [], "evidence": []}
    assert decision["facts"]["selected"] == {"state": "observed", "options": ["WebFetch"], "evidence": [4]}
    assert (decision["reason"], decision["fingerprint"]["switches"]) == (None, 0)


def test_a_command_whose_program_was_not_read_is_never_called_a_retry():
    decision = explain(start(1, programs=[]), end(1, "tool_failed"), start(2, programs=[]), end(2))
    assert decision["facts"]["replaced"]["state"] == "unknown"
    assert decision["fingerprint"]["retries"] == 0


def test_a_reported_switch_names_what_replaced_it():
    decision = explain(start(1), end(1, "tool_failed"), *reported(2, fork(considered=["Bash", "WebFetch"])), start(3, "WebFetch"),
                       end(3, tool="WebFetch"))
    assert decision["facts"]["replaced"] == {"state": "claimed", "options": ["Bash: ls"], "evidence": [2, 5, 7]}
    assert option(decision, "Bash: ls")["replaced_by"] == "WebFetch"
    assert decision["fingerprint"]["switches"] == 1


def test_a_denied_call_is_not_permitted_and_names_no_person():
    decision = explain(start(1), refused(1), end(1, "tool_failed"), start(2, "Read"), end(2, tool="Read"))
    assert option(decision, "Bash: ls")["result"] == "not_permitted"
    assert decision["facts"]["permitted"] == {"state": "partial", "options": ["Read"], "evidence": [5]}
    assert decision["asked_by"] == [{"kind": "person", "ref": None, "state": "unknown"},
                                    {"kind": "agent", "ref": "claude_code", "state": "known"}]


def test_a_helpers_decision_names_the_chain():
    decision = explain(start(1, agent_ref=HELPER), end(1, "tool_failed", agent_ref=HELPER))
    assert decision["asked_by"][2] == {"kind": "child_agent", "ref": "Helper 1", "state": "known"}


BEFORE = {"finished": [end(1)], "failed": [end(1, "tool_failed")], "not_permitted": [refused(1), end(1, "tool_failed")]}


@pytest.mark.parametrize("reason, before, verdict", [
    ("failed", "failed", "supported"), ("failed", "finished", "contradicted"),
    ("not_permitted", "not_permitted", "supported"), ("not_permitted", "finished", "contradicted"),
    ("slow", "finished", "unproven"), ("cost", "failed", "unproven"),
    ("failed", "not_permitted", "unproven"), ("not_permitted", "failed", "unproven"),
])
def test_a_stated_reason_is_checked_against_the_record(reason, before, verdict):
    run = read_run(row(start(1), *BEFORE[before], *reported(2, fork(reason=reason)), start(3, "WebFetch")))
    decision = session_decision(run, run["decisions"][0]["decision_ref"])
    assert (decision["reason"]["category"], decision["reason"]["verdict"]) == (reason, verdict)
    report = next(mark["seq"] for mark in run["marks"] if mark["kind"] == "fork_reported")
    assert report in decision["reason"]["evidence"]


def test_an_earlier_failure_keeps_a_stated_failure_from_being_called_false():
    decision = explain(start(1), end(1, "tool_failed"), start(2, programs=["cat"]), end(2), *reported(3, fork()), seq=7)
    assert decision["reason"]["verdict"] == "unproven"


def test_a_failed_test_in_the_last_call_supports_a_stated_failure():
    result = {"kind": "test_result", "program": "pytest", "result": "failed", "call_ref": call(1)}
    decision = explain(start(1, programs=["pytest"]), end(1), result, *reported(2, fork()))
    assert (decision["reason"]["verdict"], 4 in decision["reason"]["evidence"]) == ("supported", True)


def test_calls_that_ran_at_the_same_time_and_ended_differently_prove_nothing():
    decision = explain(start(1), start(2, "Read"), end(1), end(2, tool="Read"), start(3), start(4, "Read"),
                       *reported(5, fork()))
    assert decision["reason"]["verdict"] == "unproven"                  # two calls had no result yet


def test_a_reason_is_unproven_when_two_agents_were_active():
    decision = explain(start(9), end(9, "tool_failed"), start(1, programs=["python3"], agent_ref=HELPER),
                       start(2, programs=["python3"]), fork(), start(3), seq=6)
    assert decision["reason"]["verdict"] == "unproven"
    assert decision["asked_by"][-1] == {"kind": "agent", "ref": None, "state": "unknown"}
    assert decision["facts"]["attempted"]["state"] == decision["facts"]["selected"]["state"] == "unknown"


def test_whether_the_work_held_is_not_recorded():
    result = {"kind": "test_result", "program": "pytest", "result": "passed", "call_ref": call(2)}
    opened = {"kind": "pull_request", "action": "opened", "number": 7}
    decision = explain(start(1), end(1, "tool_failed"), start(2, programs=["pytest"]), end(2), result,
                       start(3), end(3), opened)
    assert decision["result"] == {"state": "finished", "tests": ["pytest passed"], "pull_request": None, "held": "not_recorded", "later": []}
    assert decision["facts"]["fulfilled"] == {"state": "not_recorded", "options": [], "evidence": []}


def test_nothing_after_the_decision_is_not_recorded_rather_than_nothing_chosen():
    decision = explain(start(1), end(1, "tool_failed"))
    assert decision["facts"]["selected"] == {"state": "not_recorded", "options": [], "evidence": []}
    assert decision["result"]["state"] == "not_recorded"


def test_evidence_counts_only_what_was_observed():
    decision = explain(start(1), end(1, "tool_failed"), start(2, "WebFetch"), end(2, tool="WebFetch"))
    # Seven facts, who asked, and whether it held. Observed: selected and attempted.
    assert decision["evidence_count"] == {"present": 2, "expected": 9}


def test_the_same_shape_gives_the_same_fingerprint_and_names_change_nothing():
    one = explain(start(1), end(1, "tool_failed"), start(2), end(2, "tool_failed"), start(3, "WebFetch"), seq=5)
    other = explain(start(1, "Read"), end(1, "tool_failed", tool="Read"), start(2, "Read"),
                    end(2, "tool_failed", tool="Read"), start(3, "Glob"), seq=5)
    assert one["fingerprint"] == other["fingerprint"] == {
        "version": 1, "options": 2, "retries": 1, "switches": 0, "reversals": 0}


def test_going_back_to_the_option_before_is_a_reversal():
    decision = explain(start(1), end(1, "tool_failed"), start(2, "Read"), end(2, "tool_failed", tool="Read"), start(3), seq=5)
    assert [step["option"] for step in decision["path"]] == ["Bash: ls", "Read", "Bash: ls"]
    assert decision["fingerprint"]["reversals"] == 1


def test_a_run_lists_each_report_with_the_decision_it_belongs_to():
    run = read_run(row(start(1), end(1, "tool_failed"), *reported(2, fork(considered=["curl"]))))
    assert run["reports"] == [{"seq": 5, "decision_ref": f"{REF}-3", "action": "switched", "reason": "failed",
                               "considered": ["curl"]}]


def test_going_back_after_several_tries_is_still_one_reversal():
    decision = explain(start(1), end(1, "tool_failed"), start(2, "Read"), end(2, "tool_failed", tool="Read"),
                       start(3, "Read"), end(3, "tool_failed", tool="Read"), start(4), seq=7)
    assert (decision["fingerprint"]["retries"], decision["fingerprint"]["reversals"]) == (1, 1)


def test_a_switch_does_not_name_an_unrelated_last_call_as_what_was_replaced():
    decision = explain(start(1), end(1, "tool_failed"), start(2, "Read"), end(2, tool="Read"),
                       *reported(3, fork(considered=["Bash", "curl"])), start(4, "Agent"), seq=7)
    assert decision["facts"]["replaced"] == {"state": "claimed", "options": [], "evidence": [7, 9]}
    assert decision["facts"]["attempted"]["options"] == ["Agent"]                # Read is not part of this decision
    assert option(decision, "Bash") == {"name": "Bash", "known": "claimed", "result": "tried_earlier", "evidence": [2, 7]}
    assert option(decision, "curl")["result"] == "not_attempted"


def test_a_switch_names_the_last_call_when_the_agent_considered_it():
    decision = explain(start(1), end(1), *reported(2, fork(reason="slow", considered=["Bash"])), start(3, "Read"))
    assert decision["facts"]["replaced"]["options"] == ["Bash: ls"]


def test_calls_that_ran_at_the_same_time_are_not_tries_of_one_another():
    """Three reads start together and all fail. The second did not follow from the first failing."""
    together = [start(n, "Read") for n in (1, 2, 3)] + [end(n, "tool_failed", tool="Read") for n in (1, 2, 3)]
    decision = explain(*together, start(4, "Read"), end(4, tool="Read"), seq=7)
    assert [(step["seq"], step["repeat"]) for step in decision["path"]] == [(4, False), (8, True)]
    assert decision["fingerprint"]["retries"] == 1


def test_what_an_agent_does_after_ending_its_turn_does_not_answer_an_earlier_failure():
    decision = explain(start(1), end(1, "tool_failed"), {"kind": "turn_finished"}, {"kind": "request_received"},
                       start(2, "Read"), end(2, tool="Read"))
    assert decision["facts"]["selected"] == {"state": "not_recorded", "options": [], "evidence": []}
    assert [step["option"] for step in decision["path"]] == ["Bash: ls"]
    assert decision["result"]["state"] == "not_recorded"


def test_a_helper_still_working_when_the_main_agent_ends_its_turn_keeps_its_next_step():
    decision = explain(start(1, agent_ref=HELPER), end(1, "tool_failed", agent_ref=HELPER), {"kind": "turn_finished"},
                       start(2, "Read", agent_ref=HELPER))
    assert decision["facts"]["selected"]["options"] == ["Read"]


def test_a_report_that_names_other_tools_does_not_say_which_one_was_replaced():
    decision = explain(start(1), end(1, "tool_failed"), *reported(2, fork(considered=["npm"])), start(3, "WebFetch"))
    assert decision["facts"]["replaced"] == {"state": "claimed", "options": [], "evidence": [2, 5, 7]}
    assert (decision["fingerprint"]["switches"], decision["reason"]["verdict"]) == (0, "supported")
    named = explain(start(1), end(1, "tool_failed"), *reported(2, fork()), start(3, "WebFetch"))
    assert named["facts"]["replaced"]["options"] == ["Bash: ls"]        # nothing it says is against it


@pytest.mark.parametrize("events, kwargs", [
    # A refusal that names no call.
    ([start(1), end(1), {"kind": "permission_denied", "tool": "Bash"}, *reported(2, fork(reason="not_permitted"))], {}),
    # A failure whose start was not recorded.
    ([start(1), end(1), end(9, "tool_failed"), *reported(2, fork())], {}),
    # A helper's call failed, and the main agent says so.
    ([start(1, "Agent"), start(3, agent_ref=HELPER), end(3, "tool_failed", agent_ref=HELPER), end(1, tool="Agent"),
      *reported(2, fork())], {}),
    # A helper's call had not ended.
    ([start(3, agent_ref=HELPER), start(1), end(1), *reported(2, fork())], {}),
    # Some steps were lost.
    ([start(1), end(1), *reported(2, fork())], {"gaps": [{"kind": "recorder_error", "count": 3}]}),
])
def test_a_reason_is_not_contradicted_when_the_record_may_hold_what_was_meant(events, kwargs):
    run = read_run(row(*events, **kwargs))
    [report] = run["reports"]
    assert session_decision(run, report["decision_ref"])["reason"]["verdict"] == "unproven"


def test_the_replacement_is_named_only_when_the_agent_named_it():
    failed = [start(1), end(1, "tool_failed")]
    decision = explain(*failed, *reported(2, fork(considered=["Bash", "WebFetch"])), start(3, "ToolSearch"),
                       end(3, tool="ToolSearch"), start(4, "WebFetch"))
    assert decision["facts"]["replaced"]["options"] == ["Bash: ls"]
    assert "replaced_by" not in option(decision, "Bash: ls")
    assert option(decision, "WebFetch")["result"] == "tried_later"
    decision = explain(*failed, *reported(2, fork(considered=["Bash", "WebFetch"])), start(3, "WebFetch"))
    assert option(decision, "Bash: ls")["replaced_by"] == "WebFetch"


def test_a_considered_tool_is_not_called_untried_when_the_record_cannot_tell():
    report = reported(2, fork(considered=["curl"]))
    unread = explain(start(1), end(1, "tool_failed"), *report, start(3, programs=[]))
    assert option(unread, "curl")["result"] == "unknown"
    lost = explain(start(1), end(1, "tool_failed"), *report, gaps=[{"kind": "recorder_error", "count": 1}])
    assert option(lost, "curl")["result"] == "unknown"
    whose = explain(start(1, agent_ref=HELPER, programs=["python3"]), start(2, programs=["python3"]), fork(considered=["curl"]))
    assert option(whose, "curl")["result"] == "unknown"


def test_a_call_from_an_earlier_request_is_not_an_earlier_try():
    decision = explain(start(1), end(1), {"kind": "turn_finished"}, {"kind": "request_received"},
                       start(2), end(2, "tool_failed"), start(3, "Read"))
    assert [step["seq"] for step in decision["path"]] == [6, 8]


@pytest.mark.parametrize("tool", ["other", "mcp__github__other"])
def test_two_tools_recorded_without_their_names_are_not_called_the_same(tool):
    decision = explain(start(1, tool), end(1, "tool_failed", tool=tool), start(2, tool), end(2, tool=tool))
    assert decision["facts"]["replaced"]["state"] == "unknown"
    assert decision["fingerprint"]["retries"] == 0


def test_a_switch_that_may_already_have_happened_does_not_name_what_was_left():
    # Bash failed, Read worked, and then the agent says it switched between the two: Read is what it went to.
    steps = [start(1), end(1, "tool_failed"), start(2, "Read"), end(2, tool="Read"),
             *reported(3, fork(considered=["Bash", "Read"]))]
    for following in ("Agent", "Bash"):
        decision = explain(*steps, start(4, following), end(4, tool=following), seq=7)
        assert decision["trigger"] == "switched"
        assert decision["facts"]["replaced"]["options"] == [], following
        assert not any("replaced_by" in item for item in decision["options"]), following
    # In an earlier request, the use of Bash says nothing about this switch.
    decision = explain(start(1), end(1), {"kind": "turn_finished"}, {"kind": "request_received"}, start(2, "Read"),
                       end(2, "tool_failed", tool="Read"), *reported(3, fork(considered=["Bash", "Read"])), start(4))
    assert decision["facts"]["replaced"]["options"] == ["Read"]


def test_a_second_clear_switch_between_the_same_tools_names_both():
    names = fork(considered=["Bash", "Read"])
    decision = explain(start(1), end(1, "tool_failed"), *reported(2, names), start(3, "Read"), end(3, tool="Read"),
                       start(4), end(4, "tool_failed"), *reported(5, names), start(6, "Read"), seq=10)
    assert option(decision, "Bash: ls")["replaced_by"] == "Read"
