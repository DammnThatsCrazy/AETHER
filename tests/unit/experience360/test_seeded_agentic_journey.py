"""CI check: a seeded agentic tenant's data actually presents on its 360s.

``seeded_agentic_journey.py`` drives a real tenant journey through public
routes with the staging release flag set, then reads Agent 360 and Execution
360 frames over HTTP. It runs in a subprocess so the staging flags are applied
before any settings module is imported, independent of test order.

The tables below are a ratchet. ``MUST_BE_AVAILABLE`` slots must reach
``available``; ``MUST_PRESENT`` slots must at least present content
(``available`` or ``degraded``). Add a slot here when a change makes it
present data; never remove one to get a green run.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
PRESENTING = {"available", "degraded"}
CATALOG_DEFECTS = {
    "projection_section_authority_refs_invalid",
    "invalid_projection_section_binding",
    "section_binding_unresolved",
    "freshness_threshold_not_configured",
}

MUST_BE_AVAILABLE = {
    "agent360": {"tool_usage"},
    "execution360": {"actor_attribution", "plan_steps"},
}
MUST_PRESENT = {
    "agent360": {
        "actor_attribution",
        "authority_envelope",
        "delegation_chain",
        "evidence_trace",
        "execution_history",
        "identity",
        "owner_delegator",
        "policy_boundary",
        "risk_summary",
        "tool_usage",
    },
    "execution360": {
        "actor_attribution",
        "approval_chain",
        "evidence_trace",
        "execution_summary",
        "inputs_outputs",
        "latency_cost",
        "plan_steps",
        "risk_events",
        "tool_calls",
    },
}


@pytest.fixture(scope="module")
def journey() -> dict:
    completed = subprocess.run(
        [sys.executable, "-W", "ignore", str(HERE / "seeded_agentic_journey.py")],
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
        "seeded journey produced no result\n"
        f"exit={completed.returncode}\nstdout tail:\n{completed.stdout[-3000:]}\n"
        f"stderr tail:\n{completed.stderr[-3000:]}"
    )


def _states(journey: dict, surface: str) -> dict[str, dict]:
    return {slot["id"]: slot for slot in journey["frames"][surface]}


def test_every_journey_step_succeeds_and_the_run_is_accepted(journey):
    assert all(step["status"] < 300 for step in journey["steps"]), journey["steps"]
    assert journey["batch_accepted"] == 8


@pytest.mark.parametrize("surface", sorted(MUST_PRESENT))
def test_seeded_slots_present_data(journey, surface):
    slots = _states(journey, surface)
    not_presenting = {
        slot_id: (slots[slot_id]["state"], slots[slot_id]["reasonCodes"])
        for slot_id in MUST_PRESENT[surface]
        if slots[slot_id]["state"] not in PRESENTING
    }
    assert not not_presenting, f"{surface} slots stopped presenting: {not_presenting}"
    not_available = {
        slot_id: slots[slot_id]["state"]
        for slot_id in MUST_BE_AVAILABLE[surface]
        if slots[slot_id]["state"] != "available"
    }
    assert not not_available, f"{surface} slots no longer available: {not_available}"


@pytest.mark.parametrize("surface", sorted(MUST_PRESENT))
def test_seeded_frames_have_no_catalog_defects(journey, surface):
    defects = {
        slot["id"]: sorted(set(slot["reasonCodes"]) & CATALOG_DEFECTS)
        for slot in journey["frames"][surface]
        if set(slot["reasonCodes"]) & CATALOG_DEFECTS
    }
    assert not defects, f"{surface} catalog defects: {defects}"


def test_visiting_agents_are_detected_and_reported_by_proof(journey):
    # An assistant acting for a person and a crawler visit the tenant's site
    # beside a person. A user-agent string is a claim: both report ``declared``
    # proof, and the person's visit is ``other`` — never asserted human.
    assert journey["visits_accepted"] == 3
    visiting = journey["visiting_agents"]
    assert visiting["totals"] == {"agent": 1, "machine": 1, "other": 1}
    rows = [(a["actor_type"], a["provider"], a["product"], a["proof_level"]) for a in visiting["agents"]]
    assert rows == [("agent", "openai", "chatgpt", "declared"), ("machine", "openai", "gptbot", "declared")]


def test_slot_acceptance_proofs_hold(journey):
    """WO-08: the slots this journey proves stay available (slot_acceptance.PROOFS)."""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from slot_acceptance import assert_proofs

    assert_proofs("agentic", journey["frames"])
