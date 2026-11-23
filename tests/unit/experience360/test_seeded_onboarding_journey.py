"""CI check: a new tenant goes from activation to first data on the staging flags.

``seeded_onboarding_journey.py`` walks the self-serve activation flow
(``AETHER_ACTIVATION_ENABLED`` is on in staging), sends the dashboard test event
exactly as the onboarding page does, then sends the first events with only the
newly created SDK key, and reads Profile 360 for the identified person. It runs
in a subprocess so the staging flags apply before settings import.

The ``MUST_PRESENT`` table is a ratchet: add a slot when it starts presenting;
never remove one to get a green run.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
PRESENTING = {"available", "degraded"}
MUST_PRESENT = {
    "entity_identity",
    "evidence_and_limitations",
    "evidence_trace",
    "identity_spine",
    "observed_state_and_activity",
    "session_history",
}


@pytest.fixture(scope="module")
def journey() -> dict:
    completed = subprocess.run(
        [sys.executable, "-W", "ignore", str(HERE / "seeded_onboarding_journey.py")],
        capture_output=True, text=True, timeout=600, check=False,
    )
    marker = "SEEDED_JOURNEY_RESULT "
    for line in completed.stdout.splitlines():
        if line.startswith(marker):
            return json.loads(line[len(marker):])
    pytest.fail(
        "seeded journey produced no result\n"
        f"exit={completed.returncode}\nstdout tail:\n{completed.stdout[-3000:]}\n"
        f"stderr tail:\n{completed.stderr[-3000:]}"
    )


def test_every_step_succeeds_on_the_staging_flags(journey):
    assert all(step["status"] < 300 for step in journey["steps"]), journey["steps"]


def test_the_onboarding_test_event_is_accepted(journey):
    # The onboarding page's "Send test event": envelope stamped, the synthetic
    # visitor's consent recorded, a registered event type.
    assert journey["test_event"]["results"] == [{"status": "accepted"}]


def test_the_created_sdk_key_authenticates_and_its_events_are_accepted(journey):
    assert journey["key_count"] == 1
    assert journey["sdk_accepted"] == 2
    assert journey["first_sdk_event"] is True


def test_activation_reaches_first_value_and_completes(journey):
    assert journey["status_before"] != "complete"
    assert journey["first_value"] == {"state": "first_value_ready", "ready": True}
    assert journey["completed"] == "complete" and journey["status_after"] == "complete"


def test_the_identified_person_has_a_profile_that_presents(journey):
    assert journey["profile_id"]
    slots = {slot["id"]: slot["state"] for slot in journey["profile360"]}
    not_presenting = {s: slots.get(s) for s in MUST_PRESENT if slots.get(s) not in PRESENTING}
    assert not not_presenting, not_presenting
