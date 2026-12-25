"""A signature never shows who chose, and only a stated move joins two versions of one agent."""
from __future__ import annotations

import pytest

from intelligence.work_evidence.contracts import ContractError, parse_time
from intelligence.work_evidence.economics.continuity import moves, who_chose
from intelligence.work_evidence.economics.contracts import parse_record

from .conftest import cut_of
from .test_accounts import day, mandate, row, spend

NOW = parse_time(day(40), "now")


def decision(key="d", **fields):
    return row("decision", key, **{"operation": "op", "at": day(9), "chosen_by": "model", **fields})


def move(**fields):
    return row("move", "m", **{"actor_ref": "a", "what": "host", "before": "h1", "after": "h2", "at": day(20),
                               "proof": "provider_record", **fields})


def chose(*rows):
    return who_chose(cut_of([mandate("ma", "a"), spend("op", "ma"), *rows]), "op")


def test_a_payment_alone_never_says_who_chose_it():
    found = chose()
    assert (found["state"], found["chosen_by"]) == ("unknown", None) and "signature" in found["text"]


def test_a_supported_record_answers_and_a_claim_does_not():
    found = chose(decision(approval="person_approved", approver_ref="lee"))
    assert (found["state"], found["chosen_by"], found["approver_ref"]) == ("answered", "model", "lee")
    claimed = chose(decision(verification="claimed"))
    assert (claimed["state"], claimed["chosen_by"]) == ("claimed", None)


def test_records_that_disagree_are_disputed_and_a_known_unknown_stays_unknown():
    assert chose(decision(), decision("e", chosen_by="person"))["state"] == "disputed"
    assert chose(decision(chosen_by="unknown"))["state"] == "unknown"


def test_a_move_shows_both_sides_and_claims_no_cause():
    rows = [mandate("ma", "a"), spend("old", "ma", at=day(10), category="x"), move(),
            spend("new", "ma", at=day(25), category="y")]
    [found] = moves(cut_of(rows, unit="USDC", decimals=6), ["ma"], now=NOW)
    assert (found["spend_before"]["amount"], found["spend_after"]["amount"]) == ("80000", "80000")
    assert (found["spend_before"]["days"], found["spend_after"]["days"]) == (20, 20)
    assert (found["new_payees"], found["payees_no_longer_used"]) == (["y"], ["x"])
    assert found["permissions_still_open"] == ["ma"] and "do not show" in found["note"]


def test_two_agents_without_a_move_stay_two_agents():
    rows = [mandate("ma", "a"), mandate("mb", "a2", valid_from=day(20))]
    assert moves(cut_of(rows), ["ma", "mb"], now=NOW) == []


def test_a_future_or_failed_move_is_left_out_and_a_claimed_one_is_marked():
    def states(**fields):
        return [m["state"] for m in moves(cut_of([mandate("ma", "a"), move(**fields)]), ["ma"], now=NOW)]

    assert (states(at=day(50)), states(verification="failed"), states(verification="claimed")) == ([], [], ["claimed"])


def test_a_move_needs_two_different_values():
    with pytest.raises(ContractError):
        parse_record(move(after="h1"))
