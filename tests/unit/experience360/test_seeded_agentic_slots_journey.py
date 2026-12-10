"""CI check (WO-08): the agentic group's seeded slot proofs hold over public routes.

``seeded_agentic_slots_journey.py`` drives a failed agent run and two searches
about the agent through the SDK intake with the staging release flags set, then
reads Execution 360 and Memory 360 over HTTP. It runs in a subprocess so the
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

from slot_acceptance import assert_proofs  # noqa: E402

CATALOG_DEFECTS = {
    "projection_section_authority_refs_invalid",
    "invalid_projection_section_binding",
    "section_binding_unresolved",
    "freshness_threshold_not_configured",
}


@pytest.fixture(scope="module")
def journey() -> dict:
    completed = subprocess.run(
        [sys.executable, "-W", "ignore", str(HERE / "seeded_agentic_slots_journey.py")],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    marker = "SEEDED_AGENTIC_SLOTS_RESULT "
    for line in completed.stdout.splitlines():
        if line.startswith(marker):
            return json.loads(line[len(marker):])
    pytest.fail(
        "seeded agentic slots journey produced no result\n"
        f"exit={completed.returncode}\nstdout tail:\n{completed.stdout[-3000:]}\n"
        f"stderr tail:\n{completed.stderr[-3000:]}"
    )


def _slots(journey: dict, surface: str) -> dict[str, dict]:
    return {slot["id"]: slot for slot in journey["frames"][surface]}


def test_every_step_succeeds_and_both_batches_are_accepted(journey):
    assert all(step["status"] < 300 for step in journey["steps"]), journey["steps"]
    assert journey["run_accepted"] == 4
    assert journey["searches_accepted"] == 2


def test_slot_acceptance_proofs_hold(journey):
    assert_proofs("agentic_slots", journey["frames"])


def test_proven_slots_carry_evidence(journey):
    from slot_acceptance import PROOFS

    for surface, slot_ids in PROOFS["agentic_slots"].items():
        slots = _slots(journey, surface)
        assert all(slots[slot_id]["evidenceCount"] > 0 for slot_id in slot_ids), surface


def test_failed_run_is_listed_and_claimed_as_source_reported(journey):
    facts = journey["facts"]
    assert facts["failure_claims"] == ["source_reported_run_failure"]
    assert facts["unlinked_failures"] == ["agent_execution_failed"]


def test_memory_slots_are_reproduced_from_the_reducer_and_joined_to_bronze(journey):
    facts = journey["facts"]
    # Fifteen days apart under the reducer's 30-day half-life.
    assert facts["decay_weights"] == [round(0.5 ** 0.5, 6), 1.0]
    assert facts["decay_anchor"] == "newest_active_source_observation"
    assert facts["conflict_sides"] == [["opposed", "supportive"]]
    assert facts["source_links_joined"] == [True, True]
    assert facts["source_record_join_state"] == "complete"
    assert "agent" in facts["topics"]


@pytest.mark.parametrize("surface", ["execution360", "memory360"])
def test_frames_have_no_catalog_defects(journey, surface):
    defects = {
        slot["id"]: sorted(set(slot["reasonCodes"]) & CATALOG_DEFECTS)
        for slot in journey["frames"][surface]
        if set(slot["reasonCodes"]) & CATALOG_DEFECTS
    }
    assert not defects, f"{surface} catalog defects: {defects}"


def test_memory_writes_cite_a_write_time_consent_decision(journey):
    facts = journey["facts"]
    assert facts["memory_source_count"] == 2
    assert facts["memory_policy_bound"] is True


def test_reported_agent_risk_reads_back_as_current_policy_flags(journey):
    slot = _slots(journey, "risk360")["policy_flags"]
    assert slot["state"] == "available"
    assert slot["evidenceCount"] > 0
    assert "slot_disclosed_limitations" in slot["reasonCodes"]


def test_delegated_transfer_fanout_reads_as_agent_amplification(journey):
    """The agent's five transfers under its delegation reach five recipients:
    Risk360 agent_amplification is available, citing the grant and each transfer."""
    slot = {s["id"]: s for s in journey["frames"]["risk360"]}["agent_amplification"]
    assert slot["state"] == "available", slot
    assert slot["evidenceCount"] >= 6
    assert "slot_partial_implementation" not in slot["reasonCodes"]
