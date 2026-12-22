"""One stored session read as a run: order, lanes, attempts, decisions and what is missing."""
from __future__ import annotations

import time
from datetime import timedelta

from intelligence.agent_choice.runs import read_run

from .conftest import NOW, stamp

REF = "a" * 32
HELPER, SECOND = "b" * 32, "c" * 32
START = NOW - timedelta(hours=1)


def call(number: int) -> str:
    return f"{number:032x}"


def start(number, tool="Bash", programs=("ls",), **fields):
    event = {"kind": "tool_started", "tool": tool, "call_ref": call(number), **fields}
    return event if tool != "Bash" else {**event, "programs": list(programs)}


def end(number, kind="tool_finished", tool="Bash", **fields):
    return {"kind": kind, "tool": tool, "call_ref": call(number), "duration_ms": 5, **fields}


def row(*events, arrivals=None, gaps=(), times=None):
    """A stored row. The first event is always the start of the session, one second apart."""
    events = [{"kind": "session_started"}, *events]
    offsets = times or range(len(events))
    events = [{"seq": n, "at": stamp(START + timedelta(seconds=offset)), **event}
              for n, (offset, event) in enumerate(zip(offsets, events), 1)]
    return {
        "arrivals": arrivals or [{"at": stamp(NOW), "events": len(events)}],
        "record": {
            "session_ref": REF, "repository": "acme/app", "agent_product": "claude_code", "environment": "cloud",
            "started_at": events[0]["at"], "last_event_at": events[-1]["at"],
            "ended": events[-1]["kind"] == "session_ended", "events": events,
            "gaps": [{"kind": "built_in_tools_not_recorded", "count": 1}, *gaps],
        },
    }


def gaps(run, kind):
    return [gap for gap in run["gaps"] if gap["kind"] == kind]


def test_marks_keep_file_order_and_name_their_lane():
    run = read_run(row(
        {"kind": "request_received"}, start(1, "Agent"),
        {"kind": "subagent_started", "agent_type": "Explore", "agent_ref": HELPER},
        start(2, agent_ref=HELPER), end(2, agent_ref=HELPER), end(1, tool="Agent"), {"kind": "session_ended"}))
    assert [mark["seq"] for mark in run["marks"]] == list(range(1, 9))
    assert run["lanes"] == [{"lane": "main", "label": "Main agent"}, {"lane": HELPER, "label": "Helper 1 (Explore)"}]
    assert [mark["lane"] for mark in run["marks"]] == ["main"] * 3 + [HELPER] * 3 + ["main"] * 2
    assert run["marks"][4] == {
        "seq": 5, "at": stamp(START + timedelta(seconds=4)), "lane": HELPER, "kind": "tool_started", "basis": "observed",
        "call_ref": call(2), "label": "Bash: ls", "end_seq": 6, "state": "finished"}
    assert (run["session_ref"], run["repository"], run["ended"]) == (REF, "acme/app", True)


def test_two_helpers_at_once_each_have_their_own_lane_and_next_step():
    run = read_run(row(
        start(1, agent_ref=HELPER), start(2, agent_ref=SECOND), end(1, "tool_failed", agent_ref=HELPER),
        start(3, agent_ref=SECOND), start(4, agent_ref=HELPER)))
    assert [lane["label"] for lane in run["lanes"]] == ["Main agent", "Helper 1", "Helper 2"]
    assert run["decisions"] == [
        {"decision_ref": f"{REF}-4", "seq": 4, "lane": HELPER, "trigger": "failed", "next_seq": 6, "no_next": None}]


def test_attempts_say_how_each_call_ended():
    run = read_run(row(
        start(1, programs=["git", "pytest"]), end(1), start(2), end(2, "tool_failed"), start(3),
        {"kind": "permission_denied", "tool": "Bash", "call_ref": call(3)}, start(4)))
    assert [(a["start_seq"], a["end_seq"], a["state"]) for a in run["attempts"]] == [
        (2, 3, "finished"), (4, 5, "failed"), (6, 7, "not_permitted"), (8, None, "no_result")]
    assert run["attempts"][0] == {
        "call_ref": call(1), "lane": "main", "tool": "Bash", "programs": ["git", "pytest"], "unread": False,
        "start_seq": 2, "end_seq": 3, "state": "finished", "duration_ms": 5}


def test_a_failed_call_is_a_decision_with_the_same_agents_next_call():
    run = read_run(row(
        {"kind": "request_received"}, start(1), end(1, "tool_failed"),
        start(2, agent_ref=HELPER), end(2, agent_ref=HELPER), start(3)))
    assert run["decisions"][0] == {"decision_ref": f"{REF}-4", "seq": 4, "lane": "main",
                                   "trigger": "failed", "next_seq": 7, "no_next": None}   # 5 and 6 are a helper's


def test_a_failed_call_then_a_reported_switch_is_one_decision():
    fork = {"kind": "fork_reported", "action": "switched", "reason": "slow", "considered": ["Bash", "curl"]}
    run = read_run(row(
        start(1), end(1, "tool_failed"), start(2, programs=["python3"]), fork, end(2), start(3, "WebFetch")))
    # The command that made the report is not the next step.
    assert run["decisions"] == [
        {"decision_ref": f"{REF}-3", "seq": 3, "lane": "main", "trigger": "switched", "next_seq": 7, "no_next": None}]
    mark = run["marks"][4]
    assert (mark["kind"], mark["basis"], mark["label"]) == ("fork_reported", "claimed", "switched, slow; considered Bash, curl")


def test_a_reported_switch_on_its_own_is_a_decision_in_the_lane_that_reported_it():
    fork = {"kind": "fork_reported", "action": "gave_up", "reason": "cost", "considered": []}
    run = read_run(row(start(1, programs=["python3"], agent_ref=HELPER), fork, end(1, agent_ref=HELPER), start(2)))
    assert run["decisions"] == [
        {"decision_ref": f"{REF}-3", "seq": 3, "lane": HELPER, "trigger": "gave_up", "next_seq": None, "no_next": None}]


def test_a_report_that_two_agents_could_have_made_says_so():
    fork = {"kind": "fork_reported", "action": "switched", "reason": "cost", "considered": []}
    run = read_run(row(start(1, programs=["python3"], agent_ref=HELPER), start(2, programs=["python3"]), fork, start(3)))
    assert gaps(run, "report_without_agent") == [
        {"kind": "report_without_agent", "count": 1, "from_seq": 4, "to_seq": 4}]
    assert run["marks"][3]["lane"] == run["decisions"][0]["lane"] == "unknown"
    assert run["decisions"][0]["next_seq"] is None


def test_a_refusal_is_not_permitted_and_names_no_person():
    denied = {"kind": "permission_denied", "tool": "Bash", "call_ref": call(1)}
    run = read_run(row(start(1), denied, end(1, "tool_failed"), start(2)))
    assert run["decisions"] == [
        {"decision_ref": f"{REF}-3", "seq": 3, "lane": "main", "trigger": "not_permitted", "next_seq": 5, "no_next": None}]
    assert run["attempts"][0]["state"] == run["marks"][1]["state"] == "not_permitted"


def test_a_call_without_a_result_ends_as_no_result_with_a_positioned_gap():
    run = read_run(row(start(1), start(2, agent_ref=HELPER), {"kind": "turn_finished"}, start(3),
                       gaps=[{"kind": "call_without_result", "count": 3}]))
    assert {a["state"] for a in run["attempts"]} == {"no_result"}
    assert gaps(run, "call_without_result") == [
        {"kind": "call_without_result", "count": 1, "from_seq": 2, "to_seq": 4},
        {"kind": "call_without_result", "count": 1, "from_seq": 3, "to_seq": 3},
        {"kind": "call_without_result", "count": 1, "from_seq": 5, "to_seq": 5}]


def test_a_stored_gap_without_a_place_has_null_positions():
    run = read_run(row(start(1), end(1), gaps=[{"kind": "recorder_error", "count": 2}]))
    assert gaps(run, "recorder_error") == [{"kind": "recorder_error", "count": 2, "from_seq": None, "to_seq": None}]
    assert gaps(run, "built_in_tools_not_recorded")[0]["from_seq"] is None


def test_events_left_out_of_the_file_are_a_gap_at_its_end():
    run = read_run(row(start(1), end(1), gaps=[{"kind": "events_not_exported", "count": 40}]))
    assert gaps(run, "events_not_exported") == [{"kind": "events_not_exported", "count": 40, "from_seq": 3, "to_seq": 3}]


def test_acceptance_and_reopening_are_always_named_gaps():
    run = read_run(row(start(1), end(1)))
    assert {"acceptance_not_recorded", "reopening_not_recorded"} <= {g["kind"] for g in run["gaps"]}


def test_an_earlier_moment_shows_only_events_that_had_arrived():
    first, second = NOW - timedelta(minutes=30), NOW - timedelta(minutes=10)
    stored = row(start(1), end(1), start(2), end(2), {"kind": "session_ended"},
                 arrivals=[{"at": stamp(first), "events": 4}, {"at": stamp(second), "events": 6}],
                 gaps=[{"kind": "recorder_error", "count": 1}])
    then = read_run(stored, as_of=second - timedelta(milliseconds=1))
    assert [mark["seq"] for mark in then["marks"]] == [1, 2, 3, 4]
    assert then["ended"] is False and then["last_event_at"] == then["marks"][-1]["at"]
    assert then["attempts"][-1]["state"] == "no_result"     # its result had not arrived
    assert then["knowledge"] == {"as_of": stamp(second - timedelta(milliseconds=1)),
                                 "arrivals": stored["arrivals"], "known_events": 4, "total_events": 6}
    assert gaps(then, "gaps_at_that_time_not_kept") and not gaps(then, "recorder_error")
    now = read_run(stored, as_of=second)
    assert len(now["marks"]) == 6 and now["ended"]
    assert gaps(now, "recorder_error") and not gaps(now, "gaps_at_that_time_not_kept")


PULL_REQUEST = {"kind": "pull_request", "action": "opened", "number": 12}


def test_what_a_helpers_command_produced_is_in_that_helpers_lane():
    named = read_run(row(start(1, agent_ref=HELPER), start(2), end(1, agent_ref=HELPER), end(2),
                         {**PULL_REQUEST, "call_ref": call(1)}))
    assert named["marks"][-1]["lane"] == HELPER
    # Files from before the call was named: written with the end of its command, at the same moment.
    older = read_run(row(start(1, agent_ref=HELPER), end(1, agent_ref=HELPER), PULL_REQUEST, times=[0, 1, 2, 2]))
    assert older["marks"][-1]["lane"] == HELPER and not gaps(older, "step_without_agent")


def test_a_step_that_names_no_agent_is_never_given_to_the_main_agent():
    run = read_run(row(start(1, agent_ref=HELPER), start(2), end(2), PULL_REQUEST))
    assert run["marks"][-1]["lane"] == "unknown"
    assert run["lanes"][-1] == {"lane": "unknown", "label": "Agent not known"}
    assert gaps(run, "step_without_agent") == [{"kind": "step_without_agent", "count": 1, "from_seq": 5, "to_seq": 5}]
    alone = read_run(row(start(1), end(1), PULL_REQUEST))
    assert alone["marks"][-1]["lane"] == "main" and not gaps(alone, "step_without_agent")


def test_a_moment_before_the_first_import_knows_nothing():
    run = read_run(row(start(1), end(1)), as_of=NOW - timedelta(seconds=1))
    assert run["marks"] == [] and run["knowledge"]["known_events"] == 0
    assert run["lanes"] == run["attempts"] == run["decisions"] == []
    assert run["started_at"] is run["last_event_at"] is None and run["ended"] is False


def test_a_clock_that_moves_back_keeps_file_order_and_is_marked():
    run = read_run(row(start(1), end(1), start(2), end(2), start(3), end(3), times=[0, 10, 20, 5, 6, 30, 31]))
    assert [mark["seq"] for mark in run["marks"]] == [1, 2, 3, 4, 5, 6, 7]
    assert gaps(run, "clock_moved_back") == [{"kind": "clock_moved_back", "count": 1, "from_seq": 3, "to_seq": 6}]


def test_two_hooks_that_finish_out_of_step_are_not_a_clock_change():
    run = read_run(row(start(1), start(2), times=[0, 1.02, 1.0]))
    assert gaps(run, "clock_moved_back") == []


def test_a_longer_file_keeps_every_earlier_decision_ref():
    fork = {"kind": "fork_reported", "action": "switched", "reason": "slow", "considered": []}
    events = [start(1), end(1, "tool_failed"), start(2, programs=["python3"]), fork, end(2), start(3),
              {"kind": "permission_denied", "tool": "Bash", "call_ref": call(3)}, start(4), end(4, "tool_failed")]
    earlier: set[str] = set()
    for length in range(1, len(events) + 1):
        refs = {decision["decision_ref"] for decision in read_run(row(*events[:length]))["decisions"]}
        assert earlier <= refs
        earlier = refs
    assert len(earlier) == 3


def test_a_file_from_the_real_recorder_reads_as_a_run(make_record):
    record = make_record(["ls", "FAIL pytest", "gh pr create"], end=True)
    run = read_run({"record": record, "arrivals": [{"at": stamp(NOW), "events": len(record["events"])}]})
    assert len(run["marks"]) == len(record["events"])
    assert [decision["trigger"] for decision in run["decisions"]] == ["failed"]
    assert "#12 opened" in [mark["label"] for mark in run["marks"]]


def test_twenty_thousand_events_read_in_under_one_second():
    events = []
    for number in range(9999):
        lane = {} if number % 3 else {"agent_ref": call(number % 12 + 1)}
        events += [start(number, **lane), end(number, "tool_finished" if number % 5 else "tool_failed", **lane)]
    stored = row(*events)
    began = time.perf_counter()
    run = read_run(stored)
    assert time.perf_counter() - began < 1
    assert len(run["marks"]) == 19_999


def test_helpers_that_only_finished_share_one_lane_and_a_named_gap():
    def finished(agent):
        return {"kind": "subagent_finished", "agent_type": "custom", "agent_ref": agent}

    run = read_run(row(finished(HELPER), finished(SECOND), start(1, agent_ref=call(77)), finished(call(77))))
    assert [lane["label"] for lane in run["lanes"]] == ["Main agent", "Helpers with no recorded start", "Helper 1"]
    assert gaps(run, "helper_start_not_recorded") == [
        {"kind": "helper_start_not_recorded", "count": 2, "from_seq": None, "to_seq": None}]


def test_a_run_says_why_a_decision_has_no_next_step():
    def why(*events, **kwargs):
        [found] = [d for d in read_run(row(*events, **kwargs))["decisions"] if d["seq"] == 3]
        return found["next_seq"], found["no_next"]

    failed, turn_over, request = [start(1), end(1, "tool_failed")], {"kind": "turn_finished"}, {"kind": "request_received"}
    assert why(*failed) == (None, None)
    assert why(*failed, turn_over, request, start(2, "Read")) == (None, "stopped")
    assert why(*failed, request, start(2, "Read")) == (None, "new_request")         # interrupted: no end of turn
    helper = [start(1, agent_ref=HELPER), end(1, "tool_failed", agent_ref=HELPER)]
    over = {"kind": "subagent_finished", "agent_ref": HELPER, "agent_type": "Explore"}
    assert why(*helper, over, start(2, "Read", agent_ref=HELPER)) == (None, "stopped")
    assert why(*helper, turn_over, start(2, "Read", agent_ref=HELPER)) == (5, None)


def test_a_call_that_fails_after_its_turn_ended_is_not_answered_by_the_next_request():
    run = read_run(row(start(1), {"kind": "turn_finished"}, end(1, "tool_failed"), {"kind": "request_received"}, start(2)))
    assert (run["decisions"][0]["next_seq"], run["decisions"][0]["no_next"]) == (None, "stopped")
    run = read_run(row(start(1), {"kind": "request_received"}, end(1, "tool_failed"), start(2)))
    assert (run["decisions"][0]["next_seq"], run["decisions"][0]["no_next"]) == (None, "new_request")


def test_a_report_is_nobodys_when_another_agent_runs_a_command_that_was_not_read():
    run = read_run(row(start(1, programs=[]), start(2, programs=["python3"], agent_ref=HELPER),
                       {"kind": "fork_reported", "action": "switched", "reason": "failed", "considered": []}))
    assert run["decisions"][0]["lane"] == "unknown"
