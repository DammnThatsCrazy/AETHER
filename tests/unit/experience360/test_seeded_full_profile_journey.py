"""The register of the agent program: every feature on in one stack, and what each says about the same work (WO-38).

A feature that answers with an empty page is as broken as one that errors, so each entry
names something of the seeded work that its answer must hold. The switches that are off
and the missing dependencies are covered by ``services/api/tests/unit/test_agent_switches.py``.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent

SHOWS = {
    "Agent work": ['"state":"found"', '"run_id":"fp-run"', '"decisions":["fp-decision"]'],
    "Made from an event": ['"store":"silver_agent_execution_facts","ids":["fp-paid"]', '"store":"agent_case_files"'],
    "Agent behavior": ['"agent_ref":"fp-agent"', '"identity":{"state":"available"'],
    "Agents of a person": ['"agent_ref":"fp-agent","link_basis":"recorded_grant"', '"agent_mediated_actions":1'],
    "Agent connections": ['"root_agent_ref":"fp-agent"', '"run_count":1'],
    "Deployments": ['"agent_id":"fp-agent"'],
    "One decision": ['"decision_ref":"fp-decision"', "shop-a", "shop-b"],
    "Selection": ['"decisions":1', '"options":["shop-a","shop-b"]'],
    "Standing instructions": ['"name":"weekly"', '"triggers":1'],
    "Corrections": ['"source":"price-list"'],
    "Dependencies": ['"kind":"model","name":"m-1"'],
    "Commitments": ['"commitments_total":1', "job-1"],
    "Who agents work for": ['"bound":1', '"people":1'],
    "Passed-over options": ['"name":"shop-a","used":0,"passed_over":1', '"name":"shop-b","used":1'],
    "Agent weather": ['"kind":"model","name":"m-1"'],
    "Leaderboard": ['"agent":"fp-agent","state":"not_ranked","reason":"too_few"'],
    "Rewind": ['"state":"not_taken_back"'],
    "Echoes": ['"state":"observed"', '"used":["shop-b"]'],
    "Parallel worlds": ['"name":"shop-a","decisions":1'],
    "Case files": ['"decision":"fp-decision"'],
    "People settings": ['"ceiling":"work_only"'],
    "Agent sessions": ['"agent_product":"claude_code"', '"event_count":4'],
    "Agent City": ['"synthetic":true', '"tasks"'],
    "Origin of a request": ['"record_id":"fp-entry"'],
    "Origin coverage": ['"entries_considered":1', '"agent_tasks":1'],
    "Correlation accounts": ['"provider_family":"shopify"'],
    "Correlation timeline": ['"agent_entity_id":"fp-agent"', '"gaps":[]'],
    "One execution": ['"action_id":"fp-buy"', '"state":"complete"'],
    # Reads with nothing to say about this work say so, and do not guess.
    "Observed models": ['"state":"unknown"'],
    "Attribution runs": ['"data":[]'],
    "Spread in a community": ['"run_id":"pr_'],
    "Work evidence": ['"case_id":"fp-case"'],
    "Work outcomes": ['"cases":1'],
    "Work economics": ["known_payer"],
}


@pytest.fixture(scope="module")
def result() -> dict:
    completed = subprocess.run([sys.executable, "-W", "ignore", str(HERE / "seeded_full_profile_journey.py")],
                               capture_output=True, text=True, timeout=600, check=False)
    marker = "SEEDED_JOURNEY_RESULT "
    for line in completed.stdout.splitlines():
        if line.startswith(marker):
            return json.loads(line[len(marker):])
    pytest.fail(f"the journey produced no result\n{completed.stdout[-3000:]}\n{completed.stderr[-3000:]}")


def test_every_seeded_event_is_accepted(result):
    assert (result["batch"]["accepted"], result["batch"]["rejected"]) == (9, 0)


def test_the_register_names_every_read(result):
    assert set(result["answers"]) == set(SHOWS)


@pytest.mark.parametrize("feature", SHOWS)
def test_the_feature_shows_the_seeded_work(result, feature):
    answer = result["answers"][feature]
    assert answer["status"] == 200, answer["body"][:500]
    assert [part for part in SHOWS[feature] if part not in answer["body"]] == [], answer["body"][:1500]
