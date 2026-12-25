"""One relationship before and after, and a recompute that touches only what changed."""
from __future__ import annotations

import dataclasses

import pytest

from intelligence.propagation.contracts import DiffusionEpisode, _plain, from_plain
from intelligence.propagation.engine import EpisodeCache, compute_propagation, episode_key
from intelligence.propagation.exposure import exposures_from_edges
from intelligence.propagation.relationship import compare_relationship

from .test_propagation_engine import T, adopt, at, follows, query

DAY = 24 * 60
Q = query(window_start=at(-40 * DAY), window_end=at(40 * DAY))


def edge(follower, followed, start, end=None):
    found = follows(follower, followed, start=start)
    if end is not None:
        found["properties"]["valid_to"] = at(end)
        found["properties"]["idempotency_key"] += f":{start}"
    return found


def moves(n_before, n_during, answered_before, answered_during, *, first=0):
    """ana enters many instruments; bob follows some of them two hours later."""
    out = []
    for i in range(n_before + n_during):
        minute = (-9 + i * 0.5 if i < n_before else 1 + (i - n_before) * 0.5) * DAY
        out.append(adopt("ana", minute, instrument=f"i{i}"))
        if (i < answered_before) if i < n_before else (i - n_before < answered_during):
            out.append(adopt("bob", minute + 120, instrument=f"i{i}"))
    return out


def compare(adoptions, edges, *, days=10, q=Q, people=("ana", "bob", "cat", "dee")):
    exposures, _ = exposures_from_edges(T, edges)
    return compare_relationship(q, adoptions, exposures, people, source="ana", recipient="bob", days=days)


def test_a_new_relationship_is_compared_with_the_same_length_of_time_before_it():
    found = compare(moves(10, 10, 1, 6), [edge("bob", "ana", 0)])
    before, during = found["periods"]
    assert (before["opportunities"], before["responses"]) == (10, 1) and (during["opportunities"], during["responses"]) == (10, 6)
    assert found["state"] == "new" and found["change"] == 0.5 and found["reasons"] == []
    assert during["median_lag_seconds"] == 7200 and before["whole"] and during["whole"]
    assert found["claim"] == "association_only" and "ev:bob:ana" in found["evidence"]


def test_few_opportunities_or_a_cut_period_give_no_change():
    few = compare(moves(3, 3, 0, 3), [edge("bob", "ana", 0)])
    assert few["change"] is None and few["reasons"] == ["too_few_opportunities"] and few["periods"][0]["response_rate"] is None
    cut = compare(moves(10, 10, 1, 6), [edge("bob", "ana", 0)], q=query(window_start=at(-5 * DAY), window_end=at(40 * DAY)))
    assert cut["change"] is None and "before_period_is_partial" in cut["reasons"]


@pytest.mark.parametrize("edges, state", [
    ([edge("bob", "ana", 0, 12 * DAY)], "ended"),
    ([edge("bob", "ana", -20 * DAY, -10 * DAY), edge("bob", "ana", 0)], "reactivated"),
    ([edge("bob", "ana", -30 * DAY, 5 * DAY), edge("bob", "ana", 0)], "new"),        # two records of one stretch
    ([edge("bob", "ana", -60 * DAY)], "dormant"),
    ([], "unknown"),
])
def test_what_became_of_the_relationship(edges, state):
    assert compare(moves(10, 10, 1, 6), edges)["state"] == state


def test_a_relationship_that_still_carries_entries_is_unchanged():
    assert compare([adopt("ana", 35 * DAY)], [edge("bob", "ana", -60 * DAY)])["state"] == "unchanged"


def test_after_the_end_is_its_own_period_and_answers_back_are_counted():
    found = compare([*moves(0, 10, 0, 5), adopt("bob", 2 * DAY, instrument="z"), adopt("ana", 2 * DAY + 60, instrument="z")],
                    [edge("bob", "ana", 0, 12 * DAY), edge("bob", "cat", 0)])
    assert [p["name"] for p in found["periods"]] == ["before", "during", "after"]
    during = found["periods"][1]
    assert (during["responses_back"], during["others_seen"]) == (1, 1)


def test_reach_adds_up_and_people_outside_the_linked_members_are_only_mentioned():
    edges = [edge("bob", "ana", 0), edge("cat", "ana", 0), edge("cat", "bob", 0), edge("dee", "bob", 0), edge("stranger", "bob", 0)]
    found = compare(moves(10, 10, 1, 6), edges)
    reach = found["reach"]
    assert reach == {"source": 1, "recipient": 2, "both": 1, "together": 2, "only_through_recipient": 1}
    assert reach["together"] == reach["source"] + reach["recipient"] - reach["both"]
    assert "some_contacts_are_not_linked_members" in found["reasons"] and "stranger" not in str(found)


def test_what_came_after_the_period_asked_for_changes_nothing():
    entries, q = moves(10, 10, 1, 6), query(window_start=at(-40 * DAY), window_end=at(20 * DAY))
    then = compare(entries, [edge("bob", "ana", 0, 12 * DAY)], q=q)
    assert then["state"] == "ended"
    for later in (20, 30):
        assert compare(entries, [edge("bob", "ana", 0, 12 * DAY), edge("bob", "ana", later * DAY)], q=q) == then
    ends_later, open_ended = compare(entries, [edge("bob", "ana", 0, 25 * DAY)], q=q), compare(entries, [edge("bob", "ana", 0)], q=q)
    assert (ends_later["state"], ends_later["periods"]) == (open_ended["state"], open_ended["periods"])
    assert "no_relationship_on_record" in compare(entries, [edge("bob", "ana", 30 * DAY)], q=q)["reasons"]


# ── recompute ────────────────────────────────────────────────────────────────

PEOPLE = ["u1", "u2", "u3", "u4"]
ENTRIES = [adopt("u1", 0, instrument="A"), adopt("u2", 30, instrument="A"), adopt("u3", 0, instrument="B"), adopt("u4", 30, instrument="B")]
EDGES = [follows("u2", "u1"), follows("u4", "u3")]


def work_out(entries, edges, cache, people=PEOPLE):
    exposures, _ = exposures_from_edges(T, edges)
    return compute_propagation(query(), entries, exposures, people, computed_at=at(0), cache=cache)


def saved(run, cache):
    """As the store keeps it: plain JSON, read back into contract objects."""
    return EpisodeCache(inputs=dict(cache.inputs), episodes={
        episode_key(e["instrument_key"], e["side"]): from_plain(DiffusionEpisode, e) for e in run.to_dict()["episodes"]})


def test_a_change_works_out_only_the_episodes_it_touches():
    cache = EpisodeCache()
    first = work_out(ENTRIES, EDGES, cache)
    assert (cache.reused, cache.computed) == (0, 2)
    again = saved(first, cache)
    assert work_out(ENTRIES, EDGES, again) == first and (again.reused, again.computed) == (2, 0)

    moved = saved(first, cache)
    entries = [dataclasses.replace(e, adopted_at=at(45)) if e.subject_id == "u4" else e for e in ENTRIES]
    changed = work_out(entries, EDGES, moved)
    assert (moved.reused, moved.computed) == (1, 1)
    assert changed == work_out(entries, EDGES, None)                       # the same answer as from nothing

    cut = saved(first, cache)
    assert work_out(ENTRIES, EDGES[1:], cut) == work_out(ENTRIES, EDGES[1:], None) and cut.computed == 1


def test_a_new_member_or_another_question_works_out_everything():
    cache = EpisodeCache()
    first = work_out(ENTRIES, EDGES, cache)
    wider = saved(first, cache)
    assert work_out(ENTRIES, EDGES, wider, [*PEOPLE, "u5"]) == work_out(ENTRIES, EDGES, None, [*PEOPLE, "u5"])
    assert wider.reused == 0


def test_a_saved_episode_reads_back_as_it_was():
    for episode in work_out(ENTRIES, EDGES, None).episodes:
        assert from_plain(DiffusionEpisode, _plain(dataclasses.asdict(episode))) == episode
