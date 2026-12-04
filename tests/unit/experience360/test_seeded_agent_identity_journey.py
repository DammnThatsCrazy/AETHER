"""CI check for the seeded Agent360 identity and authority journey (WO-08).

A canonical Agent bound to the deployment it reports from, with a scoped
delegation from its owner and an MCP tool call observed as an installation,
reads ``identity`` and ``authority_envelope`` available, beside its execution
history and tool usage. The run's start names the action it requests, so
AETHER records its own delegation-engine decision for that run and Execution360
``authority_check`` reads available.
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


@pytest.fixture(scope="module")
def journey() -> dict:
    completed = subprocess.run(
        [sys.executable, "-W", "ignore", str(HERE / "seeded_agent_identity_journey.py")],
        capture_output=True, text=True, timeout=600, check=False,
    )
    marker = "SEEDED_JOURNEY_RESULT "
    for line in completed.stdout.splitlines():
        if line.startswith(marker):
            return json.loads(line[len(marker):])
    pytest.fail(f"agent identity journey produced no result\nexit={completed.returncode}\n"
                f"stdout tail:\n{completed.stdout[-3000:]}\nstderr tail:\n{completed.stderr[-3000:]}")


def test_every_agent_event_is_accepted(journey):
    assert all(step["status"] < 300 for step in journey["steps"]), journey["steps"]
    assert journey["accepted"] == 10


def test_agent360_identity_and_authority_are_proven(journey):
    assert_proofs("agent_identity", journey["frames"])


def test_the_run_records_the_delegation_decision_for_its_requested_action(journey):
    slots = {slot["id"]: slot for slot in journey["frames"]["execution360:ai-shopping-agent"]}
    assert slots["authority_check"]["state"] == "available"


def test_the_agent_episode_links_the_execution_its_event_triggered(journey):
    # The agent's own search opened its episode and is the denied step's
    # trigger; the handoff is linked by that exact event and the grant.
    assert journey["episode_ids"], "the agent search opened no episode"
    slots = {slot["id"]: slot for slot in journey["frames"]["episode360"]}
    assert slots["agent_handoffs"]["state"] == "available"
