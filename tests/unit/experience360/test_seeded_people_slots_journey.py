"""CI check (WO-08): people-surface seeded slot proofs hold over public routes.

``seeded_people_slots_journey.py`` identifies a visitor through the Web SDK,
records the person's location consent and declared address, then identifies
the same browser as a different user with the same email, and reads Profile
360, Identity 360 and Location 360 over HTTP. It runs in a subprocess so the
staging flags are applied before any settings module is imported.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from slot_acceptance import PROOFS, assert_proofs  # noqa: E402

CATALOG_DEFECTS = {
    "projection_section_authority_refs_invalid",
    "invalid_projection_section_binding",
    "section_binding_unresolved",
    "freshness_threshold_not_configured",
}


@pytest.fixture(scope="module")
def journey() -> dict:
    completed = subprocess.run(
        [sys.executable, "-W", "ignore", str(HERE / "seeded_people_slots_journey.py")],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    marker = "SEEDED_PEOPLE_SLOTS_RESULT "
    for line in completed.stdout.splitlines():
        if line.startswith(marker):
            return json.loads(line[len(marker):])
    pytest.fail(
        "seeded people slots journey produced no result\n"
        f"exit={completed.returncode}\nstdout tail:\n{completed.stdout[-3000:]}\n"
        f"stderr tail:\n{completed.stderr[-3000:]}"
    )


def test_every_step_succeeds(journey):
    assert all(step["status"] < 300 for step in journey["steps"]), journey["steps"]
    assert journey["visit_accepted"] == 3
    assert journey["conflict_accepted"] == 1
    assert journey["facts"]["declared_address"] == {"recorded": True, "graph_precision": "city"}


def test_slot_acceptance_proofs_hold(journey):
    assert_proofs("people_slots", journey["frames"])


def test_proven_slots_carry_evidence(journey):
    for surface, slot_ids in PROOFS["people_slots"].items():
        slots = {slot["id"]: slot for slot in journey["frames"][surface]}
        assert all(slots[slot_id]["evidenceCount"] > 0 for slot_id in slot_ids), surface


def test_contradictory_user_binding_is_held_as_an_open_conflict(journey):
    assert {"type": "conflicting_strong_alias", "status": "open"} in journey["facts"]["identity_conflicts"]


@pytest.mark.parametrize("surface", ["profile360", "identity360", "location360"])
def test_frames_have_no_catalog_defects(journey, surface):
    defects = {
        slot["id"]: sorted(set(slot["reasonCodes"]) & CATALOG_DEFECTS)
        for slot in journey["frames"][surface]
        if set(slot["reasonCodes"]) & CATALOG_DEFECTS
    }
    assert not defects, f"{surface} catalog defects: {defects}"
