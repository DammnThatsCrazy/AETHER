"""Each way a record reaches Aether, step by step, and what sending it again changes (WO-12).

A step a path does not have is asserted as absent: an origin record has no raw event
and is not handed on by the relay, because its own table is the durable record.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


@pytest.fixture(scope="module")
def rounds() -> list[dict]:
    completed = subprocess.run([sys.executable, "-W", "ignore", str(HERE / "seeded_ways_in_journey.py")],
                               capture_output=True, text=True, timeout=600, check=False)
    marker = "SEEDED_JOURNEY_RESULT "
    for line in completed.stdout.splitlines():
        if line.startswith(marker):
            return json.loads(line[len(marker):])["rounds"]
    pytest.fail(f"the journey produced no result\n{completed.stdout[-3000:]}\n{completed.stderr[-3000:]}")


def test_an_sdk_event_is_stored_handed_on_and_read(rounds):
    assert [r["sdk_event"].pop("receipt") for r in rounds] == [
        {"accepted": 1, "duplicates": 0}, {"accepted": 0, "duplicates": 1}, {"accepted": 0, "duplicates": 1}]
    assert all(r["sdk_event"] == {"bronze": 1, "outbox": ["published"], "made": 1, "read": True} for r in rounds)


def test_an_origin_record_is_its_own_durable_record(rounds):
    receipts = [r["origin_record"].pop("receipt") for r in rounds]
    assert [r["duplicate"] for r in receipts] == [False, True, True]
    assert len({r["observation_id"] for r in receipts}) == 1
    assert all(r["origin_record"] == {"bronze": 0, "outbox": [], "stored": 1, "made": 1, "read": ["application_entry"]}
               for r in rounds)


def test_a_record_from_another_system_is_stored_once(rounds):
    receipts = [r["other_system"].pop("receipt") for r in rounds]
    assert [[o["duplicate"] for o in r] for r in receipts] == [[False], [True], [True]]
    assert all(r["other_system"] == {"bronze": 0, "outbox": [], "stored": 1} for r in rounds)


def test_a_provider_order_counts_once_however_often_it_arrives(rounds):
    assert [r["provider_order"].pop("receipt") for r in rounds] == [1, 0, 0]
    assert all(r["provider_order"] == {"bronze": 1, "outbox": ["published"], "made": ["20.0"], "read": 1}
               for r in rounds)


def test_an_imported_session_is_kept_once_and_stays_out_of_the_event_store(rounds):
    assert [r["agent_session"] for r in rounds] == [
        {"receipt": said, "bronze": 0, "read": 1} for said in ("imported", "unchanged", "unchanged")]
