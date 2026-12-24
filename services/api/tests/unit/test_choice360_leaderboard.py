"""Work that held after it was accepted, the ranking of agents by it, and what it cost people."""
from __future__ import annotations

import json
import random
from datetime import datetime, timedelta, timezone

import pytest

from intelligence.agent_behavior.facts import AgentFact
from intelligence.agent_choice.held import works
from intelligence.agent_choice.leaderboard import board, effort

DAY = datetime(2026, 3, 1, 9, tzinfo=timezone.utc)
START, END = "2026-02-20T00:00:00Z", "2026-03-31T00:00:00Z"


class Record:
    def __init__(self) -> None:
        self.facts: list[AgentFact] = []

    def add(self, kind: str, agent: str, task: str | None, day: float, run: str | None = "same", **fields) -> "Record":
        at = (DAY + timedelta(days=day)).isoformat().replace("+00:00", "Z")
        self.facts.append(AgentFact(event_id=f"e-{len(self.facts):04d}", event_type=kind, tenant_id="t-1", agent_ref=agent, occurred_at=at,
                                    task_ref=task, run_id=f"r-{task}" if run == "same" else run, **fields))
        return self

    def outcome(self, agent: str, task: str, what: str, day: float, run: str | None = "same") -> "Record":
        return self.add("agent_outcome_recorded", agent, task, day, run, outcome=what)

    def job(self, agent: str, task: str, *, accepted: float | None = 1, back: float | None = None, how: str = "reopened",
            kind: str | None = None, day: float = 0, ok: bool = True) -> "Record":
        self.add("agent_task_started", agent, task, day, attributes={"taskType": kind} if kind else {})
        self.add("agent_task_completed" if ok else "agent_task_failed", agent, task, day + 0.1)
        if accepted is not None:
            self.outcome(agent, task, "accepted", accepted)
        if back is not None:
            self.outcome(agent, task, how, back)
        return self

    def jobs(self, agent: str, held: int, back: int, kind: str | None = None) -> "Record":
        for n in range(held + back):
            self.job(agent, f"{agent}-{kind}-{n}", back=3 if n >= held else None, kind=kind)
        return self

    def later(self) -> "Record":
        """Something is recorded long after, so every follow-up is over."""
        return self.add("agent_task_started", "other", "late", 29)

    def works(self, **kw):
        return works(self.facts, START, END, **kw)

    def board(self):
        return {row["agent"]: row for row in board(self.works())["agents"]}


def one(record: Record, agent: str = "a"):
    return record.later().board()[agent]


def counts(row):
    return {key: row[key] for key in ("accepted", "followed_up", "held", "not_over", "unclear")}


def test_accepted_work_held_unless_it_was_taken_back_within_seven_days():
    for how in ("rejected", "reopened", "reversed", "refunded", "charged_back"):
        assert one(Record().job("a", "1", back=2, how=how))["held"] == 0
    assert one(Record().job("a", "1", back=2, how="praised"))["held"] == 1
    assert one(Record().job("a", "1", back=8))["held"] == 0                    # exactly seven days later still counts
    assert one(Record().job("a", "1", back=8.01))["held"] == 1


def test_a_second_acceptance_does_not_start_the_seven_days_again_and_an_earlier_rejection_is_not_a_taking_back():
    assert one(Record().job("a", "1", accepted=1, back=9).outcome("a", "1", "accepted", 5))["held"] == 1
    row = one(Record().job("a", "1", accepted=2).outcome("a", "1", "rejected", 1))
    assert (row["held"], row["rejected"]) == (1, 1)


def test_work_whose_seven_days_are_not_over_is_left_out_and_counted():
    row = Record().job("a", "1", accepted=1).job("a", "2", accepted=5).add("agent_task_started", "b", "x", 8.5).board()["a"]
    assert counts(row) == {"accepted": 2, "followed_up": 1, "held": 1, "not_over": 1, "unclear": 0}


def test_work_that_was_taken_back_early_still_waits_for_its_seven_days():
    """Counting the bad news first would put every agent too low."""
    row = Record().job("a", "1", accepted=1, back=2).add("agent_task_started", "b", "x", 4).board()["a"]
    assert (row["followed_up"], row["not_over"]) == (0, 1)


def test_an_outcome_without_a_run_belongs_to_the_only_run_or_makes_all_of_them_unclear():
    assert one(Record().job("a", "1", accepted=None).outcome("a", "1", "accepted", 1, run=None))["held"] == 1
    shared = Record().job("a", "1").add("agent_task_started", "a", "1", 0.5, run="second").outcome("a", "1", "reopened", 2, run=None)
    assert counts(one(shared)) == {"accepted": 1, "followed_up": 0, "held": 0, "not_over": 0, "unclear": 1}


def test_work_accepted_outside_the_period_or_begun_before_what_was_read_is_left_out():
    record = Record().job("a", "1").later()
    assert {row["agent"] for row in board(works(record.facts, "2026-03-05T00:00:00Z", END))["agents"]} == {"other"}
    assert {row["agent"] for row in board(record.works(earlier=frozenset({("a", "r-1", "1")})))["agents"]} == {"other"}


def test_twenty_pieces_are_needed():
    record = Record().jobs("a", 19, 0).jobs("b", 20, 0).jobs("c", 10, 10).later().board()
    assert (record["a"]["state"], record["a"]["reason"], record["a"]["rank"]) == ("not_ranked", "too_few", None)
    assert [record[name]["state"] for name in "bc"] == ["ranked", "ranked"]
    assert (record["b"]["rank"], record["c"]["rank"]) == (1, 2)
    assert record["b"]["low"] < 1 and record["b"]["share"] == 1


def test_overlapping_ranges_share_a_rank_in_a_chain_and_the_next_rank_skips():
    record = Record().jobs("a", 36, 4).jobs("b", 31, 9).jobs("c", 26, 14).jobs("d", 4, 36).later().board()
    assert record["a"]["low"] > record["c"]["high"] or record["a"]["low"] <= record["b"]["high"]
    assert [record[name]["rank"] for name in "abcd"] == [1, 1, 1, 4]


def test_an_agent_with_only_hard_work_is_not_put_lower_for_that():
    record = Record()
    for agent, easy, hard in (("easy", 38, 2), ("hard", 2, 38)):
        record.jobs(agent, round(easy * 0.95), easy - round(easy * 0.95), "easy").jobs(agent, round(hard * 0.5), hard - round(hard * 0.5), "hard")
    rows = record.later().board()
    assert rows["easy"]["share"] - rows["hard"]["share"] > 0.35
    assert abs(rows["easy"]["adjusted"] - rows["hard"]["adjusted"]) < 0.08
    assert rows["easy"]["rank"] == rows["hard"]["rank"] == 1


def test_a_kind_of_work_that_only_one_agent_does_compares_with_nothing():
    rows = Record().jobs("a", 25, 0, "taxes").jobs("b", 20, 5, "mail").jobs("c", 22, 3, "mail").later().board()
    assert (rows["a"]["state"], rows["a"]["reason"], rows["a"]["compared"]) == ("not_ranked", "nothing_to_compare", 0)
    assert rows["b"]["state"] == rows["c"]["state"] == "ranked"


def test_one_agent_alone_is_not_ranked():
    rows = Record().jobs("a", 25, 0).jobs("b", 3, 0).later().board()
    assert (rows["a"]["state"], rows["a"]["reason"]) == ("not_ranked", "nobody_to_rank_with")


def test_work_without_a_verdict_and_failed_work_are_shown():
    row = one(Record().job("a", "1").job("a", "2", accepted=None).job("a", "3", accepted=None, ok=False).job("a", "4", accepted=None, back=1, how="rejected"))
    assert (row["finished"], row["failed"], row["no_verdict"], row["rejected"]) == (3, 1, 1, 1)


def test_effort_counts_what_came_back_to_people_by_kind_of_work():
    record = (Record().job("a", "1", back=3, kind="mail").job("b", "2", accepted=None, back=1, how="rejected", kind="mail")
              .add("agent_task_started", "b", "2", 2, run="again", attributes={"taskType": "mail"})
              .add("agent_human_override_observed", "a", "1", 0.05).job("c", "3").job("c", "4", back=2, how="refunded"))
    found = {row["kind"]: row for row in effort(record.works())["kinds"]}
    assert found["mail"] == {"kind": "mail", "works": 3, "reviews": 2, "rejected": 1, "reopened": 1, "reversed": 0, "corrected": 1, "asked_again": 1}
    assert found[None] == {"kind": None, "works": 2, "reviews": 2, "rejected": 0, "reopened": 0, "reversed": 1, "corrected": 0, "asked_again": 0}


def test_a_new_run_before_anything_was_taken_back_is_not_asking_again():
    record = Record().job("a", "1", back=3).add("agent_task_started", "a", "1", 2, run="again")
    assert effort(record.works())["kinds"][0]["asked_again"] == 0


def test_the_order_of_facts_does_not_matter_and_no_answer_names_a_person_or_a_time_taken():
    record = Record().jobs("a", 22, 3).jobs("b", 15, 9).later()
    before = json.dumps([board(record.works()), effort(record.works())])
    random.Random(1).shuffle(record.facts)
    assert json.dumps([board(record.works()), effort(record.works())]) == before
    assert not any(word in before for word in ("person", "minutes", "seconds", "duration", "reviewer"))


def test_a_kind_in_the_agents_own_words_is_not_repeated():
    assert effort(Record().job("a", "1", kind="Tell Robin about the refund").works())["kinds"][0]["kind"] is None


@pytest.mark.parametrize("facts", [[]])
def test_an_empty_record(facts):
    assert board(works(facts, None, None)) == {"agents": [], "needed": 20, "days": 7, "kinds_recorded": 0}
    assert effort([]) == {"kinds": []}


def test_the_seven_days_end_by_the_clock_and_not_by_the_next_event():
    quiet = Record().job("a", "1", accepted=1)
    states = [work.state for at in ("2026-03-08T00:00:00Z", "2026-03-10T00:00:00Z", None) for work in quiet.works(as_of=at)]
    assert states == ["not_over", "held", "not_over"]


def test_an_adjusted_share_never_says_that_all_held_when_some_came_back():
    record = Record().jobs("good", 33, 3, "hard").jobs("poor", 14, 22, "hard").jobs("poor", 30, 0, "easy").jobs("third", 30, 0, "easy").later()
    good, third = record.board()["good"], record.board()["third"]
    assert good["adjusted"] < 0.995 and good["low"] < good["adjusted"] < good["high"] < 1
    assert good["adjusted"] > good["share"] and third["low"] < third["adjusted"] < 1
