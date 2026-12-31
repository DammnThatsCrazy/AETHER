"""Ghost Market: every option an agent could see and did not end up using."""
from __future__ import annotations

import asyncio
import json
import random
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from actions.agent import behavior_read_model
from intelligence.agent_behavior import decisions as behavior_decisions
from intelligence.agent_choice import ghosts

from ..agent.test_behavior_attribution import BOT, fact

START, END = "2026-12-01T00:00:00Z", "2026-12-31T00:00:00Z"


def saw(*options, run="run-1", decision="d-1", minute=1, **extra):
    return [fact(f"{run}-{decision}-saw-{name}", "agent_candidate_considered", minute, run=run, decision_ref=decision,
                 candidate_ref=name, **extra) for name in options]


def chose(name, minute=3, run="run-1", decision="d-1", **extra):
    return fact(f"{run}-{decision}-chose-{name}-{minute}", "agent_action_selected", minute, run=run, decision_ref=decision,
                candidate_ref=name, **extra)


def ran(name, state="succeeded", minute=4, run="run-1", decision="d-1", **extra):
    return fact(f"{run}-{decision}-ran-{name}-{minute}", f"agent_execution_{state}", minute, run=run, decision_ref=decision,
                candidate_ref=name, status=state, **extra)


def ended(state, minute=9, run="run-1", **extra):
    return fact(f"{run}-end", f"agent_task_{state}", minute, run=run, task_ref="t-1", **extra)


def market(facts, **ask):
    return ghosts.market(facts, START, END, **ask)


def found(facts, **ask):
    return {g["option"]: (g["kind"], g["reason"], g["winner"]) for g in market(facts, **ask)["ghosts"]}


# ── The three kinds ──────────────────────────────────────────────────────────

def test_an_option_that_was_not_chosen_is_passed_over_with_its_reason_or_none():
    facts = [*saw("a", "b", "c"), fact("no-c", "agent_candidate_rejected", 2, run="run-1", decision_ref="d-1", candidate_ref="c",
                                       attributes={"rejectionReason": "cost"}), chose("a"), ran("a")]
    assert found(facts) == {"b": ("passed_over", None, "a"), "c": ("passed_over", "cost", "a")}
    answer = market(facts)
    assert answer["decisions"] == {"read": 1, "settled": 1, "not_settled": 0}
    assert {o["name"]: (o["used"], o["passed_over"], o["blocked"], o["tried"]) for o in answer["options"]} == {
        "a": (1, 0, 0, 0), "b": (0, 1, 0, 0), "c": (0, 1, 0, 0)}
    ghost = answer["ghosts"][0]
    assert (ghost["decision_ref"], ghost["agent"], ghost["run"], ghost["at"]) == ("d-1", BOT, "run-1", "2026-12-10T10:01:00Z")


def rule(target=None, codes=("preferred_supplier_only",), policy="preferred-supplier"):
    return fact("rule", "agent_policy_evaluated", 2, run="run-1", decision_ref="d-1", candidate_ref=target, policy_id=policy,
                policy_decision="deny", policy_reason_codes=codes)


def test_a_rule_that_stopped_an_option_is_named():
    (ghost,) = market([*saw("a", "b"), rule("b"), chose("a"), ran("a")])["ghosts"]
    assert (ghost["option"], ghost["kind"], ghost["winner"]) == ("b", "blocked", "a")
    assert ghost["rule"] == {"policy": "preferred-supplier", "codes": ["preferred_supplier_only"]}
    assert set(ghost["evidence"]) == {"run-1-d-1-saw-b", "rule"}


def test_a_rule_without_an_option_stops_every_option_that_was_not_used():
    assert found([*saw("a", "b"), rule()]) == {"a": ("blocked", None, None), "b": ("blocked", None, None)}
    assert found([*saw("a", "b"), rule(), chose("a"), ran("a")]) == {"b": ("blocked", None, "a")}


def test_a_rule_that_stopped_what_was_chosen_makes_it_blocked_not_used():
    assert found([*saw("a", "b"), chose("a", 2), rule("a"), chose("b", 5), ran("b", minute=6)]) == {"a": ("blocked", None, "b")}
    assert found([*saw("a"), chose("a"), rule("a")]) == {"a": ("blocked", None, None)}


def test_an_option_that_failed_was_tried():
    facts = [*saw("a", "b"), chose("a", 2), ran("a", "failed", 3), chose("b", 4), ran("b", minute=5)]
    assert found(facts) == {"a": ("tried", "failed", "b")}
    assert found([*saw("a"), chose("a"), ran("a", "failed")]) == {"a": ("tried", "failed", None)}


def test_an_option_that_was_left_for_another_was_tried_even_if_nothing_says_how_it_ended():
    switch = fact("sw", "agent_tool_switched", 4, run="run-1", decision_ref="d-1", previous_tool_name="a", tool_name="b")
    assert found([*saw("a", "b"), chose("a", 2), switch, chose("b", 5), ran("b", minute=6)]) == {"a": ("tried", None, "b")}
    assert found([*saw("a", "b"), chose("a", 2), chose("b", 5)]) == {"a": ("tried", None, "b")}


# ── What is no ghost ─────────────────────────────────────────────────────────

def test_two_options_that_both_worked_leave_no_ghost():
    facts = [*saw("a", "b"), chose("a", 2), ran("a", minute=3), chose("b", 4), ran("b", minute=5)]
    answer = market(facts)
    assert answer["ghosts"] == [] and {o["name"]: o["used"] for o in answer["options"]} == {"a": 1, "b": 1}


def test_an_option_that_failed_once_and_then_worked_is_used():
    assert found([*saw("a"), chose("a", 2), ran("a", "failed", 3), ran("a", "succeeded", 5)]) == {}


def test_nothing_is_a_ghost_while_the_agent_has_not_decided():
    answer = market(saw("a", "b"))
    assert (answer["ghosts"], answer["decisions"]) == ([], {"read": 1, "settled": 0, "not_settled": 1})


def test_a_decision_without_any_option_is_not_counted():
    late = fact("late", "agent_outcome_recorded", 9, run="run-9", decision_ref="d-9", outcome="reopened")
    assert market([late])["decisions"]["read"] == 0


def test_an_agents_own_words_are_not_repeated():
    facts = [*saw("a", "b"), fact("no", "agent_candidate_rejected", 2, run="run-1", decision_ref="d-1", candidate_ref="b",
                                  attributes={"rejectionReason": "Robin said so"}), chose("a"), ran("a")]
    assert found(facts) == {"b": ("passed_over", "other", "a")}
    assert "Robin" not in json.dumps(market(facts))
    (ghost,) = market([*saw("a", "b"), rule("b", codes=("Robin said so", "ok_code"), policy="see Robin"), chose("a")])["ghosts"]
    assert ghost["rule"] == {"policy": None, "codes": ["ok_code"]}


def test_no_person_and_no_money_is_in_the_answer():
    facts = [*saw("a", "b", principal_id="sam"), chose("a", principal_id="sam", amount=Decimal("41.5"), currency="USD"),
             ran("a", principal_id="sam", amount=Decimal("41.5"), currency="USD")]
    text = json.dumps(market(facts))
    assert "sam" not in text.replace(BOT, "") and "41.5" not in text and "USD" not in text


# ── Asking about one option ──────────────────────────────────────────────────

def test_an_option_is_observed_or_not_or_unknown():
    facts = [*saw("a", "b"), chose("a"), ran("a")]
    assert market(facts)["asked"] is None
    assert market(facts, option="b")["asked"] == {"option": "b", "agent": None, "state": "observed", "decisions": 1}
    assert market(facts, option="z")["asked"] == {"option": "z", "agent": None, "state": "not_observed", "decisions": 0}
    assert market(facts, option="z", truncated=True)["asked"]["state"] == "unknown"
    assert [o["name"] for o in market(facts, option="b")["options"]] == ["b"]


def test_the_list_can_be_narrowed_and_says_what_it_leaves_out():
    facts = [*saw("a", "b", "c"), rule("c"), chose("a"), ran("a")]
    assert set(found(facts, kind="blocked")) == {"c"}
    other = market(facts, agent="another")
    assert (other["decisions"]["read"], other["agents"]) == (0, [BOT])       # so that a person can pick again
    answer = market(facts, limit=1)
    assert (len(answer["ghosts"]), answer["ghosts_total"]) == (1, 2)


def test_the_newest_ghost_comes_first():
    facts = [*saw("a", "b", minute=1), chose("a", 2), *saw("a", "c", run="run-2", decision="d-2", minute=5), chose("a", 6, "run-2", "d-2")]
    assert [g["option"] for g in market(facts)["ghosts"]] == ["c", "b"]


# ── Empty ground ─────────────────────────────────────────────────────────────

def test_a_task_that_nothing_completed_is_empty_ground():
    task = {"task_ref": "t-1"}
    failed = [*saw("a", **task), chose("a", **task), ran("a", "failed", **task), ended("failed")]
    ground = market(failed)["empty_ground"]
    assert (ground["failed"], ground["no_result"]) == (1, 0)
    assert ground["groups"][0]["reason"] is None and ground["groups"][0]["tasks"][0]["options"] == ["a"]
    stopped = market([*saw("a", **task), chose("a", **task)])["empty_ground"]
    assert (stopped["failed"], stopped["no_result"]) == (0, 1)
    assert market([*saw("a", **task), chose("a", **task), ran("a", **task)])["empty_ground"]["groups"] == []
    assert market([*saw("a", **task), chose("a", **task), ended("completed")])["empty_ground"]["groups"] == []


def test_empty_ground_is_grouped_by_the_missing_capability():
    task = {"task_ref": "t-1"}
    facts = [*saw("a", **task), fact("no", "agent_candidate_rejected", 2, run="run-1", decision_ref="d-1", candidate_ref="a",
                                     attributes={"rejectionReason": "missing_capability"}, **task), ended("failed")]
    (group,) = market(facts)["empty_ground"]["groups"]
    assert (group["reason"], group["failed"]) == ("missing_capability", 1)


# ── The reader ───────────────────────────────────────────────────────────────

class Silver:
    """Newest first, in pages, like the real store."""

    def __init__(self, times, page=2, earlier=()):
        self.rows, self.page, self.asked = [{"occurred_at": at, "n": n} for n, at in enumerate(times)], page, 0
        self.earlier = set(earlier)

    async def agent_work_before(self, tenant_id, before, *, decisions=(), tasks=()):
        assert tenant_id == "t-1"
        self.looked = (before.isoformat(), sorted(decisions), sorted(tasks))
        return self.earlier

    async def query_silver_page(self, table, filters, *, limit, cursor=None):
        assert filters == {"tenant_id": "t-1"}
        self.asked += 1
        at = int(cursor or 0)
        rows = self.rows[at:at + self.page]
        more = at + self.page < len(self.rows)
        return rows, str(at + self.page) if more else None, more


def read(silver, monkeypatch, start=None, end=None):
    from intelligence.agent_behavior import facts as fact_module

    monkeypatch.setattr(fact_module, "normalize_rows", lambda rows, tenant: list(rows))
    return asyncio.run(behavior_read_model.load_tenant_facts("t-1", start, end, analytics=silver))


def test_the_window_is_thirty_days_up_to_the_newest_fact(monkeypatch):
    got = read(Silver(["2026-03-08T12:00:00Z", "2026-03-01T00:00:00Z", "2026-02-06T13:00:00Z", "2026-02-05T00:00:00Z", "2026-01-01T00:00:00Z"]), monkeypatch)
    assert (got.start, got.end, got.truncated) == ("2026-02-06T12:00:00.000000Z", "2026-03-08T12:00:00.000000Z", False)
    assert len(got.facts) == 3


def test_an_empty_workspace_has_no_window(monkeypatch):
    got = read(Silver([]), monkeypatch)
    assert (got.facts, got.start, got.end, got.truncated) == ([], None, None, False)


def test_reading_stops_after_the_window_and_says_when_it_was_cut(monkeypatch):
    times = [f"2026-03-{day:02d}T00:00:00Z" for day in range(28, 0, -1)]
    silver = Silver(times)
    got = read(silver, monkeypatch, start="2026-03-25T00:00:00Z")
    assert silver.asked <= 4 and not got.truncated
    monkeypatch.setattr(behavior_read_model, "WINDOW_FACT_MAX_PAGES", 2)
    assert read(Silver(times), monkeypatch, start="2026-03-01T00:00:00Z").truncated


def test_objectives_are_worked_out_once(monkeypatch):
    seen = []
    real = behavior_decisions.reconstruct_objectives
    monkeypatch.setattr(behavior_decisions, "reconstruct_objectives", lambda facts: seen.append(1) or real(facts))
    facts = [f for n in range(5) for f in saw("a", run=f"run-{n}", decision=f"d-{n}")]
    assert len(behavior_decisions.project_decisions(facts)["decisions"]) == 5 and len(seen) == 1


# ── Own sessions ─────────────────────────────────────────────────────────────

def decision(options, selected=(), replaced=()):
    return {"decision_ref": "s-1", "decided_at": "2026-12-10T10:00:00Z", "options": options,
            "facts": {"selected": {"options": list(selected)}, "replaced": {"options": list(replaced)}},
            "reason": {"category": "slow", "verdict": "unproven", "evidence": [1]}}


def test_a_claimed_option_is_counted_apart_from_a_recorded_one():
    answer = ghosts.session_ghosts([{"decisions": [decision([
        {"name": "Read", "known": "observed", "result": "failed", "evidence": [1]},
        {"name": "Bash", "known": "observed", "result": "finished", "evidence": [2]},
        {"name": "Grep", "known": "claimed", "result": "not_attempted", "evidence": [3]},
        {"name": "Glob", "known": "claimed", "result": "tried_earlier", "evidence": [3]}], ["Bash"])],
        "gaps": [{"kind": "clock_went_back", "count": 2}]}], more=True)
    assert [(g["option"], g["kind"], g["known"], g["winner"]) for g in answer["ghosts"]] == [
        ("Read", "tried", "observed", "Bash"), ("Grep", "passed_over", "claimed", "Bash")]
    assert (answer["recorded"], answer["claimed"], answer["sessions"], answer["more"]) == (1, 1, 1, True)
    assert answer["gaps"] == [{"kind": "clock_went_back", "count": 2}]


@pytest.mark.parametrize("result, kind", [("not_permitted", "blocked"), ("no_result", "tried"), ("finished", None)])
def test_what_became_of_a_used_tool(result, kind):
    option = {"name": "Read", "known": "observed", "result": result, "evidence": [1]}
    got = ghosts.session_ghosts([{"decisions": [decision([option], ["Bash"], ["Read"])], "gaps": []}])["ghosts"]
    assert [g["kind"] for g in got] == ([kind] if kind else [])


def test_a_decision_from_before_the_window_is_left_out():
    facts = [*saw("a", "b"), chose("a"), ran("a")]
    assert ghosts.market(facts, "2026-12-10T10:01:30Z", END)["decisions"]["read"] == 0
    assert ghosts.market(facts, START, "2026-12-10T10:01:00Z")["decisions"]["read"] == 1


def test_an_option_the_agent_says_it_left_was_tried_though_it_was_the_last_one_chosen():
    switch = fact("sw", "agent_tool_switched", 4, run="run-1", decision_ref="d-1", previous_tool_name="a", tool_name="b")
    assert found([*saw("a", "b"), chose("a", 2), switch]) == {"a": ("tried", None, "b")}


def test_a_chosen_tool_whose_end_is_not_recorded_is_not_dropped():
    option = {"name": "Read", "known": "observed", "result": "no_result", "evidence": [1]}
    assert ghosts.session_ghosts([{"decisions": [decision([option], ["Read"])], "gaps": []}])["ghosts"] == []


# ── What the review found ────────────────────────────────────────────────────

def outcome(word, minute=8, **extra):
    return fact(f"out-{minute}", "agent_outcome_recorded", minute, run="run-1", decision_ref="d-1", outcome=word, **extra)


def rejected(name, why, minute=2, **extra):
    return fact(f"no-{name}", "agent_candidate_rejected", minute, run="run-1", decision_ref="d-1", candidate_ref=name,
                attributes={"rejectionReason": why}, **extra)


def switched(a, b, minute):
    return fact(f"sw-{minute}", "agent_tool_switched", minute, run="run-1", decision_ref="d-1", previous_tool_name=a, tool_name=b)


def started(name, minute=5):
    return fact(f"start-{name}", "agent_execution_started", minute, run="run-1", decision_ref="d-1", candidate_ref=name, status="started")


@pytest.mark.parametrize("why", [{"code": "cost"}, ["cost"], 7])
def test_a_reason_that_is_not_text_does_not_break_the_screen(why):
    assert found([*saw("a", "b"), rejected("b", why), chose("a")]) == {"b": ("passed_over", "other", "a")}


@pytest.mark.parametrize("word", ["delivered", "fulfilled", "success", "purchased"])
def test_what_ran_well_was_used_whatever_the_outcome_is_called(word):
    task = {"task_ref": "t-1"}
    facts = [*saw("a", "b", **task), chose("a", **task), ran("a", **task), outcome(word, **task)]
    assert found(facts) == {"b": ("passed_over", None, "a")} and market(facts)["empty_ground"]["groups"] == []
    assert found([rule(), *facts]) == {"b": ("blocked", None, "a")}


def test_what_failed_was_tried_whatever_the_outcome_is_called():
    assert found([*saw("a"), chose("a"), ran("a", "failed"), outcome("refused")]) == {"a": ("tried", "failed", None)}


def test_a_rule_that_came_before_the_run_did_not_stop_it():
    assert found([*saw("a", "b"), rule("a"), chose("a"), started("a")]) == {"b": ("passed_over", None, "a")}


def test_a_run_that_has_not_ended_is_no_ghost():
    assert found([*saw("a", "b"), started("a")]) == {"b": ("passed_over", None, "a")}


def test_an_option_the_agent_went_back_to_is_used():
    facts = [*saw("a", "b"), chose("a", 2), switched("a", "b", 3), chose("b", 4), switched("b", "a", 5), chose("a", 6)]
    assert found(facts) == {"b": ("tried", None, "a")}


def test_an_option_chosen_again_after_it_failed_is_in_use():
    assert found([*saw("a"), chose("a", 2), ran("a", "failed", 3), fact("again", "agent_action_selected", 5, run="run-1", decision_ref="d-1", candidate_ref="a")]) == {}


def test_asking_about_one_option_invents_no_empty_ground():
    task = {"task_ref": "t-1"}
    facts = [*saw("a", **task), chose("a", 2, **task), ran("a", "failed", 3, **task), *saw("b", decision="d-2", minute=5, **task),
             chose("b", 6, decision="d-2", **task), ran("b", minute=7, decision="d-2", **task)]
    assert market(facts)["empty_ground"]["groups"] == market(facts, option="a")["empty_ground"]["groups"] == []
    failed = [*saw("a", **task), chose("a", **task), ended("failed")]
    assert (market(failed, option="a")["empty_ground"]["failed"], market(failed, option="z")["empty_ground"]["failed"],
            market(failed, agent="other")["empty_ground"]["failed"]) == (1, 0, 0)


def test_not_observed_names_the_agent_that_was_asked_about():
    facts = [*saw("a", "b"), chose("a")]
    assert market(facts, option="b", agent="other")["asked"] == {"option": "b", "agent": "other", "state": "not_observed", "decisions": 0}


def test_a_decision_that_began_before_the_facts_that_were_read_is_left_out():
    facts = [*saw("a", "b"), chose("a"), *saw("a", run="run-2")]
    answer = market(facts, earlier=frozenset({(BOT, "run-1", "d-1")}))
    assert answer["decisions"] == {"read": 1, "settled": 0, "not_settled": 1}       # the same reference in another run stays
    answer = market([*saw("a", decision=None, task_ref="t-1"), chose("a", decision=None, task_ref="t-1")], earlier=frozenset({(BOT, "run-1", "t-1")}))
    assert answer["decisions"]["read"] == 0


def test_a_recorded_missing_capability_is_kept_when_the_option_also_failed():
    task = {"task_ref": "t-1"}
    for more in ([chose("a", **task), ran("a", "failed", **task)], [rule("a")]):
        (group,) = market([*saw("a", **task), *more, rejected("a", "missing_capability", 5, **task), ended("failed")])["empty_ground"]["groups"]
        assert group["reason"] == "missing_capability"


def test_a_task_with_very_many_options_names_a_few():
    # Comparisons of option names are counted rather than timed, so a busy machine changes nothing.
    compared = 0

    class Name(str):
        def __eq__(self, other):
            nonlocal compared
            compared += 1
            return str.__eq__(self, other)

        __hash__ = str.__hash__

    task = {"task_ref": "t-1"}
    names = [Name(f"option-{n:04d}") for n in range(3000)]
    answer = market([*saw(*names, **task), *(chose(name, **task) for name in names[:300]), ended("failed")])
    (shown,) = answer["empty_ground"]["groups"][0]["tasks"]
    assert (len(shown["options"]), shown["options_total"]) == (5, 3000)
    # Each of the 300 choices may look through the options once; each option may not.
    assert compared <= 400 * len(names), compared


def test_the_reader_asks_what_began_before_it(monkeypatch):
    silver = Silver(["2026-03-28T00:00:00Z"], earlier={("a", "r", "d")})
    got = read(silver, monkeypatch)
    assert (got.earlier, silver.looked[0]) == (frozenset({("a", "r", "d")}), "2026-02-25T00:00:00+00:00")
    monkeypatch.setattr(behavior_read_model, "WINDOW_FACT_MAX_PAGES", 2)
    silver = Silver([f"2026-03-{day:02d}T00:00:00Z" for day in range(28, 0, -1)])
    got = read(silver, monkeypatch, start="2026-03-01T00:00:00Z")
    assert (got.truncated, got.start, silver.looked[0]) == (True, "2026-03-26T00:00:00.000000Z", "2026-03-26T00:00:00+00:00")


def test_one_failed_call_is_counted_once():
    def step(first, then, ref):
        options = [{"name": name, "known": "observed", "result": result, "evidence": [seq]} for name, result, seq in (first, then)]
        return {**decision(options, [then[0]]), "decision_ref": ref, "reason": None}

    pytest_, npm, git = ("pytest", "failed", 1), ("npm", "failed", 3), ("git", "finished", 5)
    for order in ([step(pytest_, npm, "s-1"), step(npm, git, "s-2")], [step(npm, git, "s-2"), step(pytest_, npm, "s-1")]):
        got = ghosts.session_ghosts([{"decisions": order, "gaps": []}])
        assert sorted((g["option"], g["winner"]) for g in got["ghosts"]) == [("npm", "git"), ("pytest", None)] and got["recorded"] == 2


def test_the_agents_reason_belongs_to_the_tool_it_left():
    options = [{"name": "Read", "known": "observed", "result": "failed", "evidence": [1]}, {"name": "Grep", "known": "claimed", "result": "not_attempted", "evidence": [3]}]
    got = ghosts.session_ghosts([{"decisions": [decision(options, ["Bash"], ["Read"])], "gaps": []}])["ghosts"]
    assert {g["option"]: g["reason"] for g in got} == {"Read": "slow", "Grep": None}


def test_ghost_market_and_choice_360_agree_on_every_kind_of_decision():
    """Many made-up decisions: what ran well is never dropped, and what is dropped never ran well there either."""
    from intelligence.agent_behavior.read_models import decision_detail
    from intelligence.agent_choice.decisions import tracked_decision

    dice = random.Random(7)
    for _ in range(400):
        facts = saw("a", "b")
        for minute in range(2, 2 + dice.randint(0, 6)):
            name = dice.choice("ab")
            facts.append(dice.choice([
                lambda: chose(name, minute), lambda: ran(name, "succeeded", minute), lambda: ran(name, "failed", minute),
                lambda: replace(started(name, minute), event_id=f"s-{minute}"), lambda: replace(rule(name), event_id=f"r-{minute}", occurred_at=f"2026-12-10T10:{minute:02d}:00Z"),
                lambda: switched(name, "b" if name == "a" else "a", minute)])())
        answer = market(facts)
        detail = tracked_decision(decision_detail(facts, "d-1"), show_people=False)
        used = {o["name"] for o in answer["options"] if o["used"]}
        latest = {o["name"]: o["result"] for o in detail["options"]}
        for name in "ab":
            if latest[name] == "succeeded":
                assert name in used, facts
            # Choice 360 shows a switch as the agent's claim; here it also says what was used instead.
            if latest[name] in ("not_permitted", "not_chosen", "passed_over") and not any(f.tool_name == name for f in facts):
                assert name not in used, facts


def test_older_work_is_looked_up_by_agent_run_and_reference(monkeypatch):
    from ingestion.silver import writer
    from repositories.repos import AnalyticsRepository

    def row(tenant, at, decision=None, task="t-1", run="r-1"):
        return {"tenant_id": tenant, "agent_id": "bot", "run_id": run, "decision_ref": decision, "task_ref": task, "occurred_at": f"2026-03-{at:02d}T00:00:00Z"}

    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setitem(writer._local_tables, "silver_agent_execution_facts", dict(enumerate([
        row("t-1", 1, "d-1"), row("t-1", 5, "d-1", run="r-2"), row("t-1", 9, "d-2"), row("other", 1, "d-2"), row("t-1", 2), row("t-1", 3, "d-3", "t-2")])))
    look = AnalyticsRepository(None).agent_work_before("t-1", datetime(2026, 3, 5, tzinfo=timezone.utc), decisions=["d-1", "d-2"], tasks=["t-1", "t-2"])
    assert asyncio.run(look) == {("bot", "r-1", "d-1"), ("bot", "r-1", "t-1")}


# ── Small corrections ────────────────────────────────────────────────────────

@pytest.mark.parametrize("again", [{"run": "run-2"}, {"run": "run-2", "agent": "other"}])
def test_a_task_that_a_later_run_completed_is_not_empty_ground(again):
    task = {"task_ref": "t-1"}
    failed = [*saw("a", **task), chose("a", **task), ended("failed")]
    assert market([*failed, *saw("a", decision="d-2", minute=11, **again, **task), ended("completed", 15, **again)])["empty_ground"]["groups"] == []
    earlier = market([*failed, *saw("a", decision="d-2", minute=1, **again, **task), ended("completed", 2, **again)])["empty_ground"]
    assert earlier["failed"] == 1                   # it failed after that, so nothing covers it


def test_a_refusal_of_an_option_that_is_not_listed_blocks_no_other():
    unlisted = rule("z")
    assert "b" not in {g["option"] for g in market([*saw("a", "b"), unlisted])["ghosts"]}
    assert found([*saw("a", "b"), unlisted, chose("a", 4), ran("a", minute=5)]) == {"b": ("passed_over", None, "a")}


def test_a_window_that_starts_after_the_newest_fact_does_not_end_before_it(monkeypatch):
    got = read(Silver(["2026-03-08T12:00:00Z"]), monkeypatch, start="2026-03-20T00:00:00Z")
    assert (got.start, got.end) == ("2026-03-20T00:00:00.000000Z", "2026-03-20T00:00:00.000000Z") and got.facts == []
