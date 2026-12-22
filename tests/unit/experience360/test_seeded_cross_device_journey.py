"""CI check for v4 acceptance scenario 1: the cross-device delegated trace (WO-05).

``seeded_cross_device_journey.py`` drives the journey through public routes with
the staging release flags set and reports what the platform recorded. This file
asserts the linkage, not just that the routes answered:

* one person across devices: the iOS session hands off to the web session
  through an explicit, redeemed handoff, and the identify on both resolves to one
  canonical person;
* the orchestrator acts for the person under a delegation, and its child agents
  are scoped inside its deployment, each run linked to the orchestrator's run;
* at every level the actual actor stays distinct from the root principal: the
  person is the principal in lineage and never the agent of any execution.

It runs in a subprocess so the staging flags apply before settings import.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
PERSON = "xd-person-1"
ORCH, ORCH_SOURCE, ORCH_RUN = "xd-orchestrator", "xd-orchestrator-src", "xd-run-orch"
CHILDREN = ("xd-child-a", "xd-child-b")


@pytest.fixture(scope="module")
def journey() -> dict:
    completed = subprocess.run(
        [sys.executable, "-W", "ignore", str(HERE / "seeded_cross_device_journey.py")],
        capture_output=True, text=True, timeout=600, check=False,
    )
    marker = "SEEDED_JOURNEY_RESULT "
    for line in completed.stdout.splitlines():
        if line.startswith(marker):
            return json.loads(line[len(marker):])
    pytest.fail(
        "cross-device journey produced no result\n"
        f"exit={completed.returncode}\nstdout tail:\n{completed.stdout[-3000:]}\n"
        f"stderr tail:\n{completed.stderr[-3000:]}"
    )


def test_every_step_succeeds_and_every_agent_event_is_accepted(journey):
    assert all(step["status"] < 300 for step in journey["steps"]), journey["steps"]
    assert journey["agent_batch_accepted"] == 10
    assert all(e["status"] == "accepted" for e in journey["agent_batch_events"])


def test_the_mobile_session_hands_off_to_the_web_explicitly(journey):
    items = journey["handoff"]["data"]["items"]
    assert len(items) == 1
    handoff = items[0]
    assert handoff["state"] == "redeemed" and handoff["link_basis"] == "explicit_handoff"
    assert (handoff["from_platform"], handoff["to_platform"]) == ("ios", "web")
    assert (handoff["from_session_id"], handoff["to_session_id"]) == ("xd-session-ios", "xd-session-web")


def test_one_person_resolves_across_both_devices(journey):
    assert journey["profile_id"]


def test_children_run_inside_the_orchestrators_deployment_linked_to_its_run(journey):
    rows = journey["executions"]
    for child in CHILDREN:
        scoped = f"{ORCH_SOURCE}/{child}"
        child_rows = [r for r in rows if r["agent_id"] == scoped]
        assert {r["event_name"] for r in child_rows} == {
            "agent_execution_started", "agent_tool_invocation_observed", "agent_execution_succeeded"}
        assert {r["parent_run_id"] for r in child_rows} == {ORCH_RUN}
        assert {r["source_run_id"] for r in child_rows} == {f"xd-run-{child}"}
        delegated = [r for r in rows if r["event_name"] == "agent_delegated_task"
                     and r["delegated_to_ref"] == scoped]
        assert len(delegated) == 1 and delegated[0]["agent_id"] == ORCH_SOURCE


def test_the_actor_is_never_the_root_principal(journey):
    # The person is the principal the work was done for; no execution names
    # them as the acting agent.
    agents = {r["agent_id"] for r in journey["executions"]}
    assert PERSON not in agents and agents <= {ORCH_SOURCE, *(f"{ORCH_SOURCE}/{c}" for c in CHILDREN)}
    items = journey["lineage_agents"]["data"]["items"]
    orchestrator = [i for i in items if i["agent_entity_id"] == ORCH]
    assert orchestrator and orchestrator[0]["principal_entity_id"] == PERSON
    assert orchestrator[0]["relationship_type"] == "PRINCIPAL_OF"
    assert orchestrator[0]["agent_entity_id"] != orchestrator[0]["principal_entity_id"]
    tree = journey["lineage_tree"]["data"]["items"]
    assert [(n["agent_entity_id"], n["descendant_count"]) for n in tree] == [(ORCH, len(CHILDREN))]


def test_the_360s_present_the_trace(journey):
    states = {surface: {s["id"]: s["state"] for s in slots} for surface, slots in journey["frames"].items()}
    assert states[f"agent360:{ORCH}"]["tool_usage"] == "available"
    assert states[f"agent360:{ORCH}"]["execution_history"] == "available"
    # WO-08 decision: sub-agents enter through delegated tasks inside the
    # orchestrator's deployment and are read from the lineage fold.
    assert states[f"agent360:{ORCH}"]["spawned_agents"] == "available"
    assert states[f"execution360:{ORCH}"]["actor_attribution"] == "available"
    assert states[f"execution360:{ORCH}"]["plan_steps"] == "available"
    profile = states[f"profile360:{journey['profile_id']}"]
    assert profile["evidence_trace"] == "available"


def test_slot_acceptance_proofs_hold(journey):
    """WO-08: the slots this journey proves stay available (slot_acceptance.PROOFS)."""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from slot_acceptance import assert_proofs

    assert_proofs("cross_device", journey["frames"])
