"""CI check: an observed ESP email campaign reaches Communications 360 and Campaign 360.

``seeded_comms_journey.py`` drives only public routes under staging flags:
SDK identify and campaign landing page, the ESP profile record and the tenant's
provider identity resolution, the recipient's email opt-in, then the observed
email lifecycle (sent, delivered, opened, clicked) through
``POST /v1/comms/webhook``. It runs in a subprocess so flags apply before
settings import.

What this pins:
- the generic comms webhook admits provider profile records (identity evidence
  only), so a recipient can gain the verified provider identity binding that
  staging's connector consent enforcement needs; all four lifecycle events are
  admitted, none dropped;
- Campaign 360 touchpoints join campaign touchpoints with Communication 360
  evidence, timeline and interactions (provider thread observations);
- the slots ``slot_acceptance.PROOFS["comms"]`` lists read ``available``.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


@pytest.fixture(scope="module")
def journey() -> dict:
    completed = subprocess.run(
        [sys.executable, "-W", "ignore", str(HERE / "seeded_comms_journey.py")],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    marker = "SEEDED_JOURNEY_RESULT "
    for line in completed.stdout.splitlines():
        if line.startswith(marker):
            return json.loads(line[len(marker):])
    pytest.fail(
        "seeded comms journey produced no result\n"
        f"exit={completed.returncode}\nstdout tail:\n{completed.stdout[-3000:]}\n"
        f"stderr tail:\n{completed.stderr[-3000:]}"
    )


def test_every_journey_step_succeeds(journey):
    assert all(step["status"] < 300 for step in journey["steps"]), journey["steps"]
    assert journey["diagnostics"]["sdk_accepted"] == 2


def test_every_lifecycle_event_is_admitted(journey):
    assert journey["diagnostics"]["comms_webhook"] == {
        "accepted": True, "communications": 4, "catalog": 0, "identities": 0, "skipped": 0,
    }


def test_campaign_touchpoints_join_communication_evidence(journey):
    assert journey["diagnostics"]["touchpoint_sections"] == [
        ["campaign360", "evidence", "available"],
        ["campaign360", "state", "available"],
        ["communication360", "evidence", "available"],
        ["communication360", "interactions", "available"],
        ["communication360", "timeline", "available"],
    ]


@pytest.mark.parametrize("key", ["communications360:campaign", "communications360:message"])
def test_message_inventory_and_trace_carry_evidence(journey, key):
    slots = {slot["id"]: slot for slot in journey["frames"][key]}
    assert slots["message_inventory"]["evidenceRefs"] >= 1
    assert slots["evidence_trace"]["evidenceRefs"] >= 1


def test_slot_acceptance_proofs_hold(journey):
    """WO-08: the slots this journey proves stay available (slot_acceptance.PROOFS)."""
    sys.path.insert(0, str(HERE))
    from slot_acceptance import assert_proofs

    assert_proofs("comms", journey["frames"])
