"""A source that went quiet marks what rests on it, and nothing else."""
from __future__ import annotations

from intelligence.work_evidence.contracts import parse_time
from intelligence.work_evidence.economics.freshness import Freshness

from .test_accounts import day

BOUNDS = [parse_time(day(d), "at") for d in (0, 30, 60, 90)]


def line(system: str, mandate: str, **more) -> dict:
    return {"kind": "line", "source_system": system, "mandate": mandate, **more}


def feeds(**last) -> dict:
    return {name: {"healthy": ok, "last_seen": day(at)} for name, (ok, at) in last.items()}


def test_only_the_permissions_and_periods_behind_the_quiet_source_are_marked():
    found = Freshness([line("stripe", "ma"), line("bank", "mb")], feeds(stripe=(False, 40), bank=(True, 89)), BOUNDS)
    marked = found.read(["ma"])
    assert (marked["state"], marked["since"], marked["periods"]) == ("out_of_date", day(40), [1, 2])
    assert marked["sources"] == [{"source_system": "stripe", "last_seen": day(40)}] and "stripe" in marked["text"]
    assert found.read(["mb"])["state"] == "current"
    assert found.read()["state"] == "out_of_date" and found.read([])["state"] == "current"


def test_silence_after_the_last_period_leaves_every_period_as_it_was():
    found = Freshness([line("stripe", "ma")], feeds(stripe=(False, 95)), BOUNDS).read(["ma"])
    assert (found["state"], found["periods"]) == ("out_of_date", [])


def test_the_checkpoint_is_the_last_moment_when_every_source_reported():
    found = Freshness([line("a", "m"), line("b", "m")], feeds(a=(False, 70), b=(False, 50)), BOUNDS).read(["m"])
    assert found["since"] == day(50)


def test_a_supplier_rests_on_the_source_that_says_it_was_hired_and_a_role_is_no_flow():
    rows = [line("bank", "ma", supplier="mb"), {"kind": "account_link", "source_system": "vault", "mandate": "mb"}]
    found = Freshness(rows, feeds(bank=(False, 10), vault=(False, 1)), BOUNDS).read(["mb"])
    assert [s["source_system"] for s in found["sources"]] == ["bank"]
