"""CI check: Choice 360's slots hold over public routes, and nothing unreported appears.

``seeded_choice_journey.py`` runs in a subprocess so its flags are applied
before any settings module is imported.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from seeded_run import journey_result  # noqa: E402
from slot_acceptance import PROOFS, assert_proofs  # noqa: E402


@pytest.fixture(scope="module")
def journey() -> dict:
    return journey_result("seeded_choice_journey.py", "SEEDED_JOURNEY_RESULT ")


def _slots(journey: dict) -> dict[str, dict]:
    return {slot["id"]: slot for slot in journey["frames"]["choice360"]}


def test_every_step_succeeds_and_every_event_is_accepted(journey):
    assert all(step["status"] < 300 for step in journey["steps"]), journey["steps"]
    assert journey["accepted"] == 5
    assert "choice360" in journey["surfaces"]


def test_slot_acceptance_proofs_hold(journey):
    assert_proofs("choice", journey["frames"])


def test_proven_slots_carry_evidence(journey):
    slots = _slots(journey)
    assert all(slots[slot]["evidenceCount"] > 0 for slot in PROOFS["choice"]["choice360"])


def test_only_the_checked_option_reads_as_permitted(journey):
    facts = journey["decision"]["facts"]
    assert facts["available"]["options"] == ["flight-a", "flight-b"]
    assert facts["permitted"]["options"] == ["flight-a"]
    assert facts["recommended"] == {"state": "claimed", "options": ["flight-a"],
                                    "evidence": facts["selected"]["evidence"]}


def test_what_nobody_reported_stays_unknown(journey):
    slots = _slots(journey)
    for name in ("replaced", "fulfilled"):
        assert slots[name]["state"] == "unknown"
        assert not slots[name]["content"]
        assert not journey["decision"]["facts"][name]["options"]
