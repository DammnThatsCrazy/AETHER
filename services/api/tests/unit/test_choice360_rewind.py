"""Walking back from work that was taken back, and other decisions of the same shape."""
from __future__ import annotations

import json
import random

from intelligence.agent_choice.rewind import echoes, rewind

from ..agent.test_behavior_attribution import BOT, fact
from .test_choice360_ghosts import END, START, chose, ended, ran, rejected, saw
from .test_choice360_worlds import refused


def back(what="reopened", minute=30, run="run-1", task="t-1", **extra):
    return fact(f"{run}-{what}-{minute}", "agent_outcome_recorded", minute, run=run, task_ref=task, outcome=what, **extra)


def made(*options, used, decision, minute, run="run-1", task="t-1", **extra):
    """A decision of the task ``t-1``, in the minute given."""
    return [*saw(*options, decision=decision, minute=minute, run=run, task_ref=task, **extra),
            chose(used, decision=decision, minute=minute + 1, run=run, task_ref=task, **extra),
            ran(used, decision=decision, minute=minute + 2, run=run, task_ref=task, **extra)]


def look(facts, ref="d-1", agent=BOT, run=None, **kw):
    return rewind(facts, START, END, agent, ref, run=run, **kw)


def forks(answer):
    return [(fork["decision_ref"], fork["others"]) for fork in answer["forks"]]


THREE = [*made("a", used="a", decision="d-1", minute=1), *made("b", "c", used="b", decision="d-2", minute=5),
         *made("d", "e", used="d", decision="d-3", minute=10), ended("completed", 15), back("accepted", 20), back("reopened", 30)]


def test_it_walks_back_and_marks_the_earliest_fork_with_another_open_option():
    for ref in ("d-1", "d-3"):              # wherever in the task somebody starts
        answer = look(THREE, ref)
        assert (answer["state"], answer["ended"]["outcome"]) == ("observed", "reopened")
        assert forks(answer) == [("d-3", ["e"]), ("d-2", ["c"]), ("d-1", [])]
        assert answer["earliest"] == "d-2"


def test_no_answer_says_that_another_option_would_have_worked():
    text = json.dumps(look(THREE)).lower()
    assert not any(word in text for word in ("would", "should", "better", "mistake", "cause", "worked"))


def test_an_option_that_was_refused_or_already_tried_is_not_another_open_one():
    only_refused = [*made("a", "b", used="a", decision="d-1", minute=1), refused("no-b", "b"), back()]
    answer = look(only_refused)
    assert (answer["earliest"], answer["forks"][0]["refused"], answer["forks"][0]["others"]) == (None, ["b"], [])
    tried = [*saw("a", "b", task_ref="t-1"), chose("a"), ran("a", "failed"), chose("b", 5), ran("b", minute=6), back()]
    answer = look(tried)
    assert (answer["earliest"], answer["forks"][0]["tried"], answer["forks"][0]["used"]) == (None, ["a"], ["b"])


def test_a_refusal_of_something_that_is_not_listed_leaves_open_what_was_open_unknown():
    answer = look([*made("a", "b", used="a", decision="d-1", minute=1), refused("no-z", "z"), back()])
    assert (answer["earliest"], answer["forks"][0]["known"]) == (None, False)


def test_decisions_after_it_was_taken_back_and_of_other_work_are_left_out():
    facts = [*THREE, *made("x", "y", used="x", decision="d-4", minute=40), *made("x", "y", used="x", decision="d-5", minute=2, run="run-2")]
    assert [ref for ref, _ in forks(look(facts))] == ["d-3", "d-2", "d-1"]


def test_failed_work_is_walked_back_too_and_other_work_is_not():
    assert look([*made("a", "b", used="a", decision="d-1", minute=1), ended("failed")])["ended"]["outcome"] == "failed"
    assert look(THREE[:-1])["state"] == "not_taken_back"


def test_a_decision_without_recorded_options_is_shown_as_such():
    bare = [fact("bare", "agent_decision_started", 1, run="run-1", decision_ref="d-0", task_ref="t-1"), *THREE]
    last = look(bare)["forks"][-1]
    assert (last["decision_ref"], last["known"], last["others"]) == ("d-0", False, [])


def test_what_was_not_read_or_not_recorded_is_unknown():
    assert look(THREE, "nothing") is None
    assert look(THREE, agent="somebody-else") is None
    cut = look(THREE, "d-3", earlier=frozenset({(BOT, "run-1", "d-1")}))
    assert (cut["state"], cut["complete"]) == ("observed", False)
    no_task = [*saw("a", "b"), chose("a"), ran("a")]
    assert (look(no_task)["state"], look(no_task)["reason"]) == ("unknown", "task_not_recorded")


def test_an_id_that_two_runs_share_needs_the_run():
    facts = [*THREE, *made("a", used="a", decision="d-1", minute=1, run="run-2")]
    answer = look(facts)
    assert (answer["state"], answer["runs"]) == ("ambiguous", ["run-1", "run-2"])
    assert look(facts, run="run-1")["state"] == "observed"


# ── Echoes ───────────────────────────────────────────────────────────────────

def again(n, *options, used="a", agent=BOT, outcome=None, extra=()):
    run = f"r-{n}"
    facts = made(*options, used=used, decision="d-1", minute=1, run=run, agent=agent)
    if outcome:
        facts += [back("accepted", 10, run=run, agent=agent), *([back(outcome, 20, run=run, agent=agent)] if outcome != "accepted" else [])]
    return [*facts, *extra]


LATER = fact("late", "agent_task_started", 1, run="late", task_ref="late")


def later():
    from dataclasses import replace
    return replace(LATER, occurred_at="2026-12-29T00:00:00Z")


def test_an_echo_has_the_same_options_refusals_and_path():
    facts = [*again(1, "a", "b"), *again(2, "b", "a", agent="other", outcome="reopened"), *again(3, "a", "b", outcome="accepted"),
             *again(4, "a", "b", used="b"), *again(5, "a", "b", "c"), *again(6, "a", "b", extra=[refused("no-b", "b", run="r-6")]), later()]
    answer = echoes(facts, START, END, BOT, "d-1", run="r-1")
    assert answer["state"] == "observed"
    assert {(one["agent"], one["run"], one["work"]) for one in answer["found"]} == {("other", "r-2", "taken_back"), (BOT, "r-3", "held")}
    assert answer["total"] == 2 and answer["counts"] == {"held": 1, "taken_back": 1, "failed": 0, "not_over": 0, "unclear": 0, "no_verdict": 0}
    assert answer["shape"] == {"options": ["a", "b"], "refused": [], "tried": [], "used": ["a"], "worked": True}


def test_a_decision_is_not_its_own_echo_and_one_without_options_has_none():
    assert echoes(again(1, "a", "b"), START, END, BOT, "d-1")["total"] == 0
    bare = [fact("bare", "agent_decision_started", 1, run="run-1", decision_ref="d-0")]
    assert (echoes(bare, START, END, BOT, "d-0")["state"], echoes(bare, START, END, BOT, "d-0")["reason"]) == ("unknown", "options_not_recorded")
    assert echoes(bare, START, END, BOT, "zzz") is None


def test_the_list_is_cut_and_the_counts_are_not_and_order_does_not_matter():
    facts = [f for n in range(30) for f in again(n, "a", "b", outcome="accepted" if n % 2 else None)] + [later()]
    answer = echoes(facts, START, END, BOT, "d-1", run="r-0", limit=5)
    assert (len(answer["found"]), answer["total"], sum(answer["counts"].values())) == (5, 29, 29)
    shuffled = facts[:]
    random.Random(1).shuffle(shuffled)
    assert echoes(shuffled, START, END, BOT, "d-1", run="r-0", limit=5) == answer


def test_an_echo_whose_task_failed_says_so_and_does_not_wait_for_a_verdict():
    facts = [*again(1, "a", "b"), *again(2, "a", "b"), later()]
    failed = [*facts, fact("end-2", "agent_task_failed", 5, run="r-2", task_ref="t-1")]
    assert [one["work"] for one in echoes(failed, START, END, BOT, "d-1", run="r-1")["found"]] == ["failed"]
    assert echoes(facts, START, END, BOT, "d-1", run="r-1")["counts"]["no_verdict"] == 1


# ── What the review of this slice found ─────────────────────────────────────

def said(*facts, **kw):
    """What the echoes of the first decision say about the second."""
    answer = echoes([*again(1, "a", "b"), *again(2, "a", "b"), *facts], START, END, BOT, "d-1", run="r-1", **kw)
    return next(one["work"] for one in answer["found"] if one["run"] == "r-2")


def test_an_echo_repeats_what_is_on_record_before_the_seven_days_are_over():
    early = {"as_of": "2026-12-11T00:00:00Z"}
    assert said(back("rejected", 10, run="r-2"), **early) == "taken_back"
    assert said(back("accepted", 10, run="r-2"), back("reopened", 20, run="r-2"), **early) == "taken_back"
    assert said(back("accepted", 10, run="r-2"), **early) == "not_over"
    assert said(back("rejected", 10, run="r-2"), back("accepted", 20, run="r-2"), later()) == "held"
    assert said(**early) == "no_verdict"


def test_an_echo_of_a_decision_that_names_no_task_finds_the_only_task_of_its_run():
    bare = [f if f.decision_ref is None or f.run_id != "r-2" else type(f)(**{**f.__dict__, "task_ref": None}) for f in again(2, "a", "b")]
    facts = [*again(1, "a", "b"), fact("began", "agent_task_started", 0, run="r-2", task_ref="t-1"), *bare, back("accepted", 10, run="r-2"), later()]
    assert [one["work"] for one in echoes(facts, START, END, BOT, "d-1", run="r-1")["found"]] == ["held"]


def test_a_later_acceptance_is_said_beside_what_was_taken_back():
    facts = [*made("a", "b", used="a", decision="d-1", minute=1), ended("completed", 5), back("rejected", 10)]
    assert look(facts)["accepted_later"] is None
    assert look([*facts, back("accepted", 20)])["accepted_later"] == back("accepted", 20).occurred_at


def test_a_task_that_failed_and_then_finished_did_not_fail():
    facts = [*made("a", "b", used="a", decision="d-1", minute=1), fact("try", "agent_task_failed", 5, run="run-1", task_ref="t-1")]
    assert look([*facts, ended("completed", 9)])["state"] == "not_taken_back"
    assert look([*facts, ended("completed", 4)])["ended"]["outcome"] == "failed"


def test_a_taking_back_that_could_belong_to_several_runs_is_unknown():
    facts = [*made("a", "b", used="a", decision="d-1", minute=1), *made("a", "b", used="a", decision="d-9", minute=2, run="run-2"),
             fact("stray", "agent_outcome_recorded", 30, run=None, task_ref="t-1", outcome="reopened")]
    assert (look(facts)["state"], look(facts)["reason"]) == ("unknown", "outcome_not_placed")


def test_a_decision_just_before_the_period_is_part_of_the_way_back():
    answer = rewind(THREE, made("x", used="x", decision="d-0", minute=4)[0].occurred_at, END, BOT, "d-3")
    assert [fork["decision_ref"] for fork in answer["forks"]] == ["d-3", "d-2", "d-1"]


def test_a_task_that_began_before_what_was_read_is_not_complete():
    assert look(THREE, begun=frozenset({(BOT, "run-1", "t-1")}))["complete"] is False
    assert look(THREE)["complete"] is True


def test_an_option_that_was_not_permitted_or_could_not_do_it_was_not_open():
    fork = look([*made("a", "b", "c", "d", used="a", decision="d-1", minute=1), rejected("b", "not_permitted", task_ref="t-1"),
                 rejected("c", "missing_capability", task_ref="t-1"), back()])["forks"][0]
    assert (fork["others"], fork["refused"], fork["unfit"]) == (["d"], ["b"], ["c"])
