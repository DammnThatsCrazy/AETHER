"""Agent Weather: which tasks met a new version, and how they ended."""
from __future__ import annotations

import itertools
import json
from dataclasses import replace

from intelligence.agent_choice.weather import session_weather, weather

from ..agent.test_behavior_attribution import BOT, fact

START, END = "2026-12-01T00:00:00Z", "2026-12-31T00:00:00Z"
_IDS = itertools.count()


def use(task, minute, version="2", tool="relay", status="succeeded", **extra):
    return fact(f"use-{next(_IDS)}", "agent_tool_invocation_observed", minute, run=f"r-{task}", task_ref=f"t-{task}", tool_name=tool,
                status=status, attributes={"providerVersion": version} if version else {}, **extra)


def step(task, minute, event="agent_task_started", **extra):
    return fact(f"step-{next(_IDS)}", event, minute, run=f"r-{task}", task_ref=f"t-{task}", **extra)


def done(task, minute, state="completed", **extra):
    return step(task, minute, f"agent_task_{state}", **extra)


def look(facts, version="2", kind="provider", name="relay", **more):
    return weather(facts, START, END, front=(kind, name, version), **more)["front"]


def ends(front, group="exposed"):
    return {end: count for end, count in front[group]["ends"].items() if count}


# ── Changes ──────────────────────────────────────────────────────────────────

def test_a_change_is_the_first_use_of_a_version_and_names_the_one_before():
    facts = [use("a", 1, "1"), use("b", 5, "2"), use("c", 3, "1"), use("d", 9, "2")]
    for order in (facts, facts[::-1]):
        seen = {c["version"]: c for c in weather(order, START, END)["changes"]}
        assert (seen["1"]["previous"], seen["2"]["previous"]) == (None, "1")
        assert (seen["2"]["first_seen"], seen["2"]["last_seen"]) == ("2026-12-10T10:05:00Z", "2026-12-10T10:09:00Z")
        assert (seen["2"]["tasks"], seen["2"]["agents"]) == (2, 1)


def test_the_newest_change_comes_first_and_a_version_in_use_before_the_window_is_no_change():
    facts = [use("a", 1, "1"), use("b", 5, "2")]
    assert [c["version"] for c in weather(facts, START, END)["changes"]] == ["2", "1"]
    assert [c["version"] for c in weather(facts, "2026-12-10T10:03:00Z", END)["changes"]] == ["2"]
    assert weather(facts, START, "2026-12-10T10:03:00Z")["changes"][0]["version"] == "1"


def test_going_back_to_an_older_version_is_not_a_new_one():
    facts = [use("a", 1, "1"), use("b", 5, "2"), use("c", 9, "1")]
    seen = {c["version"]: c for c in weather(facts, START, END)["changes"]}
    assert set(seen) == {"1", "2"} and seen["2"]["previous"] == "1"
    assert weather(facts, START, END)["now"][0]["version"] == "1"


def test_a_provider_without_a_version_is_no_change_but_something_depends_on_it():
    answer = weather([use("a", 1, None)], START, END)
    assert answer["changes"] == []
    assert [(d["kind"], d["name"], d["version"]) for d in answer["now"]] == [("provider", "relay", None)]


def test_models_and_rules_are_dependencies_too():
    facts = [use("a", 1, None, model_id="model-1"),
             step("b", 2, "agent_policy_evaluated", policy_id="spend", policy_version="4", policy_decision="deny")]
    assert {(c["kind"], c["name"], c["version"]) for c in weather(facts, START, END)["changes"]} == {
        ("model", "model-1", None), ("rule", "spend", "4")}
    assert look(facts, None, "model", "model-1")["exposed"]["tasks"] == 1


# ── How the tasks ended ──────────────────────────────────────────────────────

LATER = replace(fact("later", "agent_task_started", 1, run="r-later", task_ref="t-later", tool_name="other"), occurred_at="2026-12-20T10:00:00Z")


def test_each_task_that_met_it_has_one_end():
    facts = [
        use("fine", 1), done("fine", 2),
        use("switched", 1, status="failed"), step("switched", 2, "agent_tool_switched", previous_tool_name="relay", tool_name="mail"), done("switched", 4),
        use("again", 1, status="failed"), use("again", 2), done("again", 3),
        use("broke", 1, status="failed"), done("broke", 2, "failed"),
        use("quiet", 1, status="invoked"), LATER]
    front = look(facts)
    assert ends(front) == {"finished": 1, "recovered": 2, "failed": 1, "stalled": 1}
    by_task = {t["task"]: t for t in front["exposed"]["list"]}
    assert (by_task["t-switched"]["switched_to"], by_task["t-again"]["switched_to"]) == ("mail", None)
    assert by_task["t-quiet"]["met_at"] == "2026-12-10T10:01:00Z"
    assert by_task["t-quiet"]["ended_at"] is None


def test_a_task_without_an_end_is_open_until_a_day_has_passed():
    assert ends(look([use("quiet", 1)])) == {"open": 1}


def test_a_failure_of_something_else_is_not_a_problem_with_this():
    front = look([use("a", 1), use("a", 2, None, tool="mail", status="failed"), done("a", 3),
                  use("b", 1), use("b", 2, status="failed"), done("b", 3)])
    # Both sides of the comparison count any problem. Whether it was with this is said for each task.
    assert ends(front) == {"recovered": 2}
    assert {t["task"]: t["problem_with_it"] for t in front["exposed"]["list"]} == {"t-a": False, "t-b": True}


def test_a_problem_before_it_met_the_version_does_not_count():
    front = look([use("a", 1, "1", status="failed"), use("a", 2, "2"), done("a", 3)])
    assert [t["problem_with_it"] for t in front["exposed"]["list"]] == [False]


def test_a_task_that_used_both_versions_met_it_once():
    front = look([use("a", 1, "1"), use("a", 2, "2"), use("a", 3, "2"), done("a", 4)])
    assert front["exposed"]["tasks"] == 1 and front["not_exposed"]["tasks"] == 0


def test_two_agents_with_one_task_id_are_two_tasks():
    assert look([use("a", 1), use("a", 1, agent="second")])["exposed"]["tasks"] == 2


# ── Beside it ────────────────────────────────────────────────────────────────

def test_tasks_at_the_same_time_stand_beside_it():
    facts = [
        use("before", 1, "1"), done("before", 2),
        use("met", 5), done("met", 6),
        use("other", 5, "9", tool="mail"), done("other", 7, "failed"),
        use("old", 6, "1"), done("old", 7),
        use("unsaid", 6, None), done("unsaid", 7),
        step("nothing", 6), done("nothing", 7)]
    front = look(facts)
    assert front["exposed"]["tasks"] == 1
    assert ends(front, "not_exposed") == {"failed": 1, "finished": 1}
    assert front["unknown"] == {"tasks": 2, "version_not_recorded": 1, "nothing_recorded": 1, "start_not_read": 0}


def test_the_comparison_ends_when_the_next_version_arrives():
    facts = [use("met", 5), use("next", 8, "3"), use("later", 9, "3")]
    front = look(facts)
    assert (front["until"], front["not_exposed"]["tasks"]) == ("2026-12-10T10:08:00Z", 0)
    assert look(facts, "3")["until"] == END


def test_a_version_that_nobody_used_is_not_observed_or_unknown():
    assert weather([use("a", 1)], START, END, front=("provider", "relay", "7"))["front"] == {"state": "not_observed"}
    assert weather([use("a", 1)], START, END, front=("provider", "relay", "7"), truncated=True)["front"] == {"state": "unknown"}


def test_a_long_list_is_cut_and_says_so():
    front = look([use(str(n), 1) for n in range(130)])
    assert (front["exposed"]["tasks"], len(front["exposed"]["list"])) == (130, 100)


# ── Now ──────────────────────────────────────────────────────────────────────

def test_what_depends_on_what_now_is_each_agents_latest_version():
    facts = [use("a", 1, "1"), use("b", 1, "1", agent="slow"), use("c", 5, "2")]
    now = {d["version"]: d for d in weather(facts, START, END)["now"]}
    assert (now["2"]["agents"], now["1"]["agents"]) == ([BOT], ["slow"])
    assert (now["2"]["later_version"], now["1"]["later_version"]) == (False, True)


def test_nothing_says_cause_and_no_person_is_named():
    text = json.dumps(weather([use("a", 1, principal_id="sam")], START, END,
                              front=("provider", "relay", "2")))
    assert "cause" not in text and "sam" not in text.replace(BOT, "")


# ── Own sessions ─────────────────────────────────────────────────────────────

def session(version, models, calls, failed, ended=True, at="2026-12-01T00:00:00Z"):
    return {"agent_product": "claude-code", "agent_version": version, "models": models, "tools": [{"name": "Bash", "count": calls - 1}, {"name": "Read", "count": 1}],
            "failures": failed, "ended": ended, "started_at": at, "gaps": [{"kind": "clock_went_back", "count": 1}]}


def test_own_sessions_are_counted_by_program_version_and_model():
    answer = session_weather([
        session("2.1.0", ["m-1"], 10, 1), session("2.2.0", ["m-1", "m-2"], 20, 5, ended=False, at="2026-12-05T00:00:00Z"), session(None, [], 3, 0)])
    rows = {(r["kind"], r["version"]): r for r in answer["dependencies"] if r["name"] in ("claude-code", "m-1")}
    assert rows[("program", "2.1.0")] == {"kind": "program", "name": "claude-code", "version": "2.1.0", "sessions": 1, "not_ended": 0, "calls": 10, "failed_calls": 1,
                                          "first_seen": "2026-12-01T00:00:00Z", "last_seen": "2026-12-01T00:00:00Z"}
    assert rows[("model", None)]["sessions"] == 2 and rows[("program", None)]["sessions"] == 1
    assert (answer["sessions"], [r["version"] for r in answer["dependencies"] if r["kind"] == "program"]) == (3, ["2.2.0", "2.1.0", None])
    assert answer["gaps"] == [{"kind": "clock_went_back", "count": 3}]


def test_an_agents_own_words_are_not_taken_for_a_version():
    assert weather([use("a", 1, "the one Robin told me to use")], START, END)["changes"] == []


def test_leaving_it_for_another_is_a_problem_with_it_and_not_a_use_of_the_other():
    facts = [use("a", 1), step("a", 2, "agent_tool_switched", previous_tool_name="relay", tool_name="mail"), done("a", 3)]
    assert ends(look(facts)) == {"recovered": 1}
    assert [d["name"] for d in weather(facts, START, END)["now"]] == ["relay"]


def test_work_that_a_rule_stopped_and_that_still_finished_recovered():
    facts = [step("b", 2, "agent_policy_evaluated", policy_id="spend", policy_version="4", policy_decision="deny"), done("b", 3)]
    assert ends(look(facts, "4", "rule", "spend")) == {"recovered": 1}


def test_a_task_that_began_after_the_next_version_is_not_beside_it():
    facts = [use("met", 1), use("next", 5, "3"), use("late", 9, None, tool="mail"), step("nothing", 9)]
    assert (look(facts)["not_exposed"]["tasks"], look(facts)["unknown"]["tasks"]) == (0, 0)


def test_the_order_in_which_facts_arrive_changes_nothing():
    facts = [use("a", 1, "1"), use("b", 2, "1"), use("a", 3, "2"), use("b", 4, "2", status="failed"), use("a", 5, None),
             done("b", 6), use("a", 8, "2")]
    answers = [json.dumps(weather(order, START, END, front=("provider", "relay", "2"))) for order in (facts, facts[::-1], facts[3:] + facts[:3])]
    assert len(set(answers)) == 1
    answer = json.loads(answers[0])
    assert answer["front"]["first_seen"] == "2026-12-10T10:03:00Z" and ends(answer["front"]) == {"recovered": 1, "open": 1}
    assert answer["now"] == [{"kind": "provider", "name": "relay", "version": "2", "agents": [BOT], "agents_total": 1, "tasks": 2,
                              "last_seen": "2026-12-10T10:08:00Z", "later_version": False}]


def test_a_later_step_without_a_version_does_not_hide_the_one_that_is_known():
    assert [d["version"] for d in weather([use("a", 1, "2"), use("b", 5, None)], START, END)["now"]] == ["2"]


# ── Which facts are one task ─────────────────────────────────────────────────

def test_an_end_that_leaves_out_its_run_ends_the_task():
    front = look([use("a", 1), replace(done("a", 2), run_id=None), use("other", 1, "1")])
    assert ends(front) == {"finished": 1} and front["unknown"]["tasks"] == 0
    twice = [use("a", 1), replace(use("a", 1), event_id="z", run_id="r-again"), replace(done("a", 2), run_id=None)]
    assert look(twice)["exposed"]["tasks"] == 2             # it could be either, so it ends neither
    assert ends(look(twice)) == {"open": 2}


def test_a_step_that_names_only_its_run_belongs_to_the_runs_one_task():
    front = look([step("a", 0), replace(use("a", 1), task_ref=None), done("a", 2)])
    assert (front["exposed"]["tasks"], [t["task"] for t in front["exposed"]["list"]], ends(front)) == (1, ["t-a"], {"finished": 1})


def test_a_run_that_names_no_task_and_nothing_it_used_is_not_a_task():
    memory = fact("m", "agent_memory_retrieved", 5, run="r-m")
    assert look([use("a", 5), memory])["unknown"]["tasks"] == 0
    assert look([replace(use("a", 5), task_ref=None)])["exposed"]["tasks"] == 1


# ── Any problem counts, and only what it was with is named ───────────────────

def test_any_problem_counts_whatever_it_names():
    for problem in (step("a", 2, "agent_execution_failed", status="failed"), step("a", 2, "agent_execution_aborted"),
                    step("a", 2, "agent_authorization_denied"), done("a", 2, "failed"), step("a", 2, "agent_transaction_failed")):
        front = look([use("a", 1), problem, done("a", 3)])
        assert ends(front) == {"recovered": 1}, problem.event_type
        assert front["exposed"]["list"][0]["problem_with_it"] is False


def test_what_people_did_after_the_end_is_no_problem_of_the_task():
    assert ends(look([use("a", 1), done("a", 2), step("a", 9, "agent_outcome_recorded", status="failed")])) == {"finished": 1}


def test_a_tool_that_failed_is_not_blamed_on_the_model_or_the_rule_beside_it():
    facts = [use("a", 1, tool="mail", status="failed", model_id="m-9", policy_id="spend", policy_version="1"), done("a", 3)]
    for kind, name, version, blamed in (("model", "m-9", None, False), ("rule", "spend", "1", False), ("provider", "mail", "2", True)):
        assert look(facts, version, kind, name)["exposed"]["list"][0]["problem_with_it"] is blamed, kind
    stopped = [use("a", 1, model_id="m-9", policy_id="spend", policy_version="1", policy_decision="Deny"), done("a", 3)]
    assert look(stopped, "1", "rule", "spend")["exposed"]["list"][0]["problem_with_it"] is True
    assert look(stopped)["exposed"]["list"][0]["problem_with_it"] is False


def test_leaving_an_older_version_is_not_leaving_this_one():
    left = step("a", 2, "agent_tool_switched", previous_tool_name="relay", tool_name="mail")
    facts = [use("a", 1, "1", status="failed"), left, use("a", 4, "2"), done("a", 5)]
    (now,), (then,) = look(facts)["exposed"]["list"], look(facts, "1")["exposed"]["list"]
    assert (now["switched_to"], now["problem_with_it"]) == (None, False)
    assert (then["switched_to"], then["problem_with_it"]) == ("mail", True)


def test_an_option_that_was_only_named_was_not_used():
    named = [step("a", n, kind, tool_name="relay", attributes={"providerVersion": "2"}, policy_decision=decision) for n, (kind, decision) in enumerate(
        (("agent_candidate_considered", None), ("agent_candidate_rejected", None), ("agent_policy_evaluated", "deny"), ("agent_action_selected", None)), 1)]
    assert weather(named, START, END)["changes"] == []


# ── The same time ────────────────────────────────────────────────────────────

def test_work_that_had_ended_before_is_not_at_the_same_time_though_people_came_back_to_it():
    facts = [use("old", 1, "1"), done("old", 2), step("old", 8, "agent_outcome_recorded", outcome="accepted"), use("met", 5), done("met", 6),
             step("met", 30, "agent_outcome_recorded", outcome="accepted")]
    front = look(facts)
    assert front["not_exposed"]["tasks"] == 0
    assert front["exposed"]["list"][0]["last_at"] == "2026-12-10T10:06:00Z"


def test_both_groups_cover_the_same_time_after_a_roll_back():
    facts = [use("a", 1, "1"), done("a", 2), use("b", 5, "2"), done("b", 6), use("c", 9, "1"), done("c", 10), use("z", 9, None, tool="mail")]
    front = look(facts, "1")
    assert (front["exposed"]["tasks"], front["exposed"]["compared"], ends(front)) == (2, 1, {"finished": 1})
    assert len(front["exposed"]["list"]) == 2 and front["not_exposed"]["tasks"] == 0


def test_a_day_of_silence_is_measured_from_when_it_is_asked():
    facts = [step("a", 1), use("a", 2)]
    assert ends(look(facts)) == {"open": 1}
    assert ends(look(facts, as_of="2026-12-10T20:00:00Z")) == {"open": 1}
    assert ends(look(facts, as_of="2026-12-23T00:00:00Z")) == {"stalled": 1}


# ── What the start of the record can say ─────────────────────────────────────

def test_what_was_in_use_before_the_period_says_so():
    facts = [use("a", 1, None, model_id="m-1"), use("b", 9, None, model_id="m-1")]
    assert look(facts, None, "model", "m-1")["before"] == "no"
    front = weather(facts, "2026-12-10T10:05:00Z", END, front=("model", "m-1", None))["front"]
    assert (front["before"], front["compared_from"]) == ("yes", "2026-12-10T10:05:00Z")
    assert front["exposed"]["compared"] == 1                 # nothing shows the first at work by then


def test_what_is_first_seen_where_the_reading_was_cut_is_no_change():
    facts = [use("a", 1), use("b", 40, "3")]
    start, end = "2026-12-10T10:00:00Z", "2026-12-10T11:00:00Z"
    cut = weather(facts, start, end, truncated=True, front=("provider", "relay", "2"))
    assert [c["version"] for c in cut["changes"]] == ["3"] and cut["front"]["before"] == "unknown"
    assert [c["version"] for c in weather(facts, start, end)["changes"]] == ["3", "2"]


def test_a_task_whose_start_was_not_read_is_unknown_and_not_unexposed():
    facts = [use("met", 1), use("late", 2, None, tool="mail"), done("late", 3)]
    front = look(facts, earlier=frozenset({(BOT, "r-late", "t-late")}))
    assert (front["not_exposed"]["tasks"], front["unknown"]["start_not_read"]) == (0, 1)


def test_a_version_first_used_later_is_said_of_the_version_and_not_of_an_agent():
    facts = [use("a", 1, "2", agent="ahead"), use("b", 5, "1", agent="late"), use("c", 9, "2", agent="ahead")]
    now = {d["version"]: d["later_version"] for d in weather(facts, START, END)["now"]}
    assert now == {"2": True, "1": False}


def test_counts_leave_out_what_came_after_the_period():
    answer = weather([use("a", 1), use("b", 20)], START, "2026-12-10T10:10:00Z", front=("provider", "relay", "2"))
    assert (answer["changes"][0]["tasks"], answer["now"][0]["tasks"], answer["front"]["exposed"]["tasks"]) == (1, 1, 1)


def test_a_task_that_also_used_it_without_a_version_is_unknown():
    front = look([use("met", 1), use("mixed", 1, "1"), use("mixed", 2, None)])
    assert (front["not_exposed"]["tasks"], front["unknown"]["version_not_recorded"]) == (0, 1)


def test_a_version_may_hold_a_plus():
    assert weather([use("a", 1, "2.1.0+45")], START, END)["changes"][0]["version"] == "2.1.0+45"


# ── Instructions ─────────────────────────────────────────────────────────────

def told(task, minute, name="refund-guide", **version):
    return step(task, minute, attributes={"instructionRef": name, **version})


def test_an_instruction_is_a_dependency_by_its_version_or_its_digest():
    digest = "ab" * 32
    facts = [told("a", 1, instructionVersion="3"), done("a", 2), told("b", 5, instructionDigest=f"sha256:{digest}"), done("b", 6, "failed")]
    seen = {c["version"]: c for c in weather(facts, START, END)["changes"]}
    assert seen["3"]["kind"] == "instruction" and seen[digest]["previous"] == "3"
    assert ends(look(facts, digest, "instruction", "refund-guide")) == {"failed": 1}


def test_one_run_can_have_several_instructions():
    facts = [told("a", 1, instructionVersion="3"), told("a", 1, "house-style", instructionVersion="7"), done("a", 2)]
    assert {(d["name"], d["version"]) for d in weather(facts, START, END)["now"]} == {("refund-guide", "3"), ("house-style", "7")}


def test_a_run_that_recorded_no_instruction_is_unknown_and_not_without_it():
    facts = [told("a", 1, instructionVersion="3"), done("a", 9), use("b", 2), done("b", 3), told("c", 2, "other", instructionVersion="1"), done("c", 3)]
    front = look(facts, "3", "instruction", "refund-guide")
    assert (front["unknown"]["nothing_recorded"], front["not_exposed"]["tasks"]) == (1, 1)


def test_the_text_of_an_instruction_is_never_repeated():
    facts = [told("a", 1, "Always tell Robin first", instructionVersion="3"), told("b", 1, instructionVersion="Tell Robin")]
    assert "Robin" not in json.dumps(weather(facts, START, END))


def test_own_sessions_list_their_instruction_files():
    one = {**session("2.1.0", [], 1, 0), "instructions": [{"name": "CLAUDE.md", "digest": "a" * 32}, {"name": "AGENTS.md", "digest": None}]}
    answer = session_weather([one, session("2.1.0", [], 1, 0), {**session("2.1.0", [], 1, 0), "instructions": []}])
    assert {(r["name"], r["version"], r["sessions"]) for r in answer["dependencies"] if r["kind"] == "instruction"} == {
        ("CLAUDE.md", "a" * 32, 1), ("AGENTS.md", None, 1)}
    assert answer["instructions_not_recorded"] == 2         # none in its folder does not say that it had none


def test_an_instruction_edited_under_the_same_version_is_a_change():
    def told(task, minute, digest):
        return step(task, minute, attributes={"instructionRef": "handbook", "instructionVersion": "3", "instructionDigest": f"sha256:{digest * 64}"})

    seen = [c["version"] for c in weather([told("a", 1, "a"), told("b", 5, "b"), told("c", 6, "b")], START, END)["changes"]]
    assert seen == ["3+bbbbbbbbbbbb", "3+aaaaaaaaaaaa"]
