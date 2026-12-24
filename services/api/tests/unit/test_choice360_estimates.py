"""When may a choice be estimated? Only where it beats the plain guess on decisions that were held back."""
from __future__ import annotations

import json
import random
from itertools import product

from intelligence.agent_choice.estimates import MIN_SCORED, MIN_SHARED, estimate


def decided(n, agent, used, open_=("a", "b"), at=None, used_at=None):
    at = at or f"2026-12-{1 + n // 24:02d}T{n % 24:02d}:00:00Z"
    return {"at": at, "used_at": used_at or at, "agent": agent, "open": list(open_), "used": used}


def habits(count=160):
    """Two agents that each always use their own favorite. The workspace as a whole has none."""
    return [decided(n, ("ann", "bob")[n % 2], ("a", "b")[n % 2]) for n in range(count)]


CONTESTED = [{"agent": "ann", "open": ["a", "b"]}] * 9 + [{"agent": "bob", "open": ["a", "b"]}] * 3


def test_steady_habits_that_differ_from_the_workspace_unlock_it():
    answer = estimate(habits(), CONTESTED)
    assert (answer["state"], answer["reason"], answer["score"]) == ("unlocked", None, 1.0)
    assert answer["baseline"] < 0.6 and answer["scored"] >= MIN_SCORED
    assert [share["option"] for share in answer["shares"]] == ["a", "b"]
    assert abs(answer["shares"][0]["share"] - 0.75) < 0.02 and abs(sum(share["share"] for share in answer["shares"]) - 1) < 0.002
    assert (answer["estimated"], answer["not_estimated"]) == (12, 0)


def test_too_few_decisions_lock_it():
    answer = estimate(habits(40), CONTESTED)
    assert (answer["state"], answer["reason"], answer["shares"]) == ("locked", "too_few", [])
    assert (answer["scored"], answer["needed"], answer["score"], answer["baseline"]) == (12, MIN_SCORED, None, None)


def test_only_beating_the_baseline_unlocks_it():
    same = [decided(n, ("ann", "bob")[n % 2], "a") for n in range(200)]             # a tie: both are always right
    answer = estimate(same, CONTESTED)
    assert (answer["state"], answer["reason"], answer["score"], answer["baseline"]) == ("locked", "not_better", 1.0, 1.0)
    assert answer["shares"] == []


def test_random_choices_seldom_unlock_it():
    unlocked = 0
    for seed in range(60):
        rng = random.Random(seed)
        unlocked += estimate([decided(n, rng.choice(("ann", "bob", "cy")), rng.choice("ab")) for n in range(200)], CONTESTED)["state"] == "unlocked"
    assert unlocked <= 7            # one-sided at 5 percent


def test_only_a_choice_between_open_options_is_scored():
    empty = [decided(n, "ann", used, open_) for n, (used, open_) in enumerate(product((None, "z", "a"), (("a",), ("a", "b"))))]
    assert estimate([*habits(40), *(d for d in empty if (d["used"], len(d["open"])) != ("a", 2))], CONTESTED)["scored"] == 12


def test_nothing_as_new_as_a_scored_decision_is_learned_from():
    tied = [decided(n, "ann", "a", at="2026-12-01T00:00:00Z") for n in range(100)]
    answer = estimate(tied, CONTESTED)
    assert (answer["reason"], answer["scored"]) == ("not_better", 100)              # all of it is held back


def test_an_option_that_was_never_open_is_not_estimated():
    fresh = [{"agent": "ann", "open": ["a", "new"]}] * 5
    answer = estimate(habits(), [*CONTESTED, *fresh])
    assert (answer["estimated"], answer["not_estimated"]) == (12, 5)
    assert all(share["option"] != "new" for share in answer["shares"])


def test_a_few_decisions_get_no_shares_since_that_would_be_a_pick():
    answer = estimate(habits(), CONTESTED[:MIN_SHARED - 1])
    assert (answer["state"], answer["reason"], answer["shares"]) == ("locked", "few_contestable", [])


def test_the_order_of_the_facts_changes_nothing():
    past = habits() + [decided(n, "cy", "b", ("a", "b", "c")) for n in range(30)]
    first = json.dumps(estimate(past, CONTESTED))
    random.Random(1).shuffle(past)
    assert json.dumps(estimate(past, CONTESTED[::-1])) == first


def test_a_share_is_no_larger_than_the_habit_behind_it():
    """An agent that uses b in 6 of 10 decisions does not get 100 percent."""
    past = [decided(n, "ann", "a" if n % 10 else "b") if n % 2 else decided(n, "bob", "b" if n // 2 % 10 < 6 else "a") for n in range(600)]
    past = [{**one, "at": f"2026-12-{1 + n // 24:02d}T{n % 24:02d}:00:00Z"} for n, one in enumerate(past)]
    answer = estimate(past, [{"agent": "bob", "open": ["a", "b"]}] * 12)
    assert answer["state"] == "unlocked"
    share = {row["option"]: row["share"] for row in answer["shares"]}
    assert 0.55 < share["b"] < 0.65


def test_a_habit_among_three_options_keeps_its_size():
    past = [decided(n, ("ann", "bob")[n % 2], ("a", "b")[n % 2], ("a", "b", "c")) for n in range(400)]
    answer = estimate(past, [{"agent": "ann", "open": ["a", "b", "c"]}] * 12)
    assert answer["shares"][0]["option"] == "a" and answer["shares"][0]["share"] > 0.9


def test_a_choice_made_after_the_scored_decisions_is_not_learned_from():
    late = [decided(n, ("ann", "bob")[n % 2], ("a", "b")[n % 2], used_at="2026-12-28T00:00:00Z") for n in range(112)]
    answer = estimate([*late, *habits()[112:]], CONTESTED)
    assert (answer["scored"], answer["reason"]) == (48, "not_better")
