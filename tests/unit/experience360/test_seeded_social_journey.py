"""CI check (WO-08): tenant social records reach Social360 over public routes."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from slot_acceptance import PROOFS, assert_proofs  # noqa: E402


@pytest.fixture(scope="module")
def journey() -> dict:
    completed = subprocess.run(
        [sys.executable, "-W", "ignore", str(HERE / "seeded_social_journey.py")],
        capture_output=True, text=True, timeout=600, check=False,
    )
    for line in completed.stdout.splitlines():
        if line.startswith("SEEDED_SOCIAL_RESULT "):
            return json.loads(line[len("SEEDED_SOCIAL_RESULT "):])
    pytest.fail(f"seeded social journey produced no result\nexit={completed.returncode}\n"
                f"stdout:\n{completed.stdout[-3000:]}\nstderr:\n{completed.stderr[-3000:]}")


def test_every_record_is_accepted_and_both_identities_bind(journey):
    assert all(step["status"] < 300 for step in journey["steps"]), journey["steps"]
    assert journey["ingest"]["accepted"] == 12
    # The development session is a server-held credential and both people exist.
    assert journey["ingest"]["identity_bindings_kept"] == 3
    assert journey["ingest"]["identity_bindings_dropped"] == 0
    assert journey["ingest"]["follows_promoted"] == 3


def test_every_influence_path_hop_carries_a_bound_fidelity_measurement(journey):
    slots = {slot["id"]: slot for slot in journey["frames"]["social360"]}
    influence = slots["influence_paths"]
    # Available only when every hop's persisted M7 vector cites that edge's own
    # follow evidence; completeness, freshness and causality stay disclosed.
    assert influence["state"] == "available", influence["reasonCodes"]
    assert influence["evidenceCount"] > 0
    assert not any(code.startswith("relationship_fidelity") for code in influence["reasonCodes"])
    assert "slot_disclosed_limitations" in influence["reasonCodes"]


def test_slot_acceptance_proofs_hold(journey):
    assert_proofs("social", journey["frames"])


def test_proven_slots_carry_evidence(journey):
    slots = {slot["id"]: slot for slot in journey["frames"]["social360"]}
    slots["risk_edges"] = _shared_device_slot(journey)
    for slot_id in PROOFS["social"]["social360"]:
        assert slots[slot_id]["evidenceCount"] > 0, slot_id


def test_the_operator_trust_assertion_is_a_directional_trust_edge(journey):
    slots = {slot["id"]: slot for slot in journey["frames"]["social360"]}
    trust = slots["trust_edges"]
    assert trust["state"] == "available"
    assert trust["evidenceCount"] > 0
    # Trust semantics, score, completeness and freshness stay disclosed.
    assert "slot_disclosed_limitations" in trust["reasonCodes"]


def _shared_device_slot(journey):
    return {slot["id"]: slot for slot in journey["frames"]["social360:shared_device"]}["risk_edges"]


def test_two_people_on_one_device_from_two_surfaces_share_a_risk_edge(journey):
    # Both device users resolve to distinct canonical people.
    first, second = journey["device_people"]
    assert first and second and first != second
    risk = _shared_device_slot(journey)
    # The edge plus each person's identity signal citing the edge's sign-ins.
    assert risk["state"] == "available", risk["reasonCodes"]
    assert risk["evidenceCount"] > 0
    # Correlated context only: trust, propagation and causality stay disclosed.
    assert "slot_disclosed_limitations" in risk["reasonCodes"]
    # Alice shares no device, so her own risk edges stay empty.
    alice = {slot["id"]: slot for slot in journey["frames"]["social360"]}["risk_edges"]
    assert alice["state"] != "available"
