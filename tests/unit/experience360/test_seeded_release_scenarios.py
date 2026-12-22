"""CI check for v4 acceptance scenario 3: release tests on one seeded tenant (WO-12).

``seeded_release_scenarios.py`` drives each case through public routes with
the staging flags and rights enforcement on governed reads; this file asserts
what the platform did. Cases the script does not drive have their own named
proofs (see ``RELEASE_CASE_PROOFS``), so every release case maps to a test.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

#: Release cases proven elsewhere, by test node id. Each must exist.
RELEASE_CASE_PROOFS = {
    "conflicting_claims": [
        "services/api/tests/agent_lineage/test_suspicious_fleet_scenario.py::"
        "test_an_inferred_cluster_never_becomes_verified_control_by_review",
    ],
    "stale_projection": [
        "tests/unit/geo/test_location_authority.py::"
        "test_a_retry_finishes_a_projection_that_failed_after_the_store_write",
    ],
    "reconstruction_after_failure": [
        "services/api/tests/agent_lineage/test_action_trail.py::"
        "test_a_checkpoint_without_the_parent_index_rebuilds_it",
    ],
}


@pytest.fixture(scope="module")
def run() -> dict:
    completed = subprocess.run(
        [sys.executable, "-W", "ignore", str(HERE / "seeded_release_scenarios.py")],
        capture_output=True, text=True, timeout=600, check=False,
    )
    marker = "SEEDED_RELEASE_RESULT "
    for line in completed.stdout.splitlines():
        if line.startswith(marker):
            return json.loads(line[len(marker):])
    pytest.fail(f"release scenarios produced no result\nexit={completed.returncode}\n"
                f"stdout tail:\n{completed.stdout[-3000:]}\nstderr tail:\n{completed.stderr[-3000:]}")


def test_success_resolves_the_person_and_serves_profile360(run):
    assert run["success"]["resolve"]["status"] == 200 and run["success"]["resolve"]["canonical_entity_id"]
    assert run["success"]["profile_frame"]["status"] == 200
    assert run["success"]["profile_frame"]["slots"]


def test_missing_evidence_is_disclosed_never_fabricated(run):
    frame = run["missing_evidence"]
    assert frame["status"] == 200
    for slot in frame["slots"]:
        assert slot["state"] not in ("ready", "available"), slot["id"]
        assert slot["reasonCodes"] or slot["limitations"], slot["id"]


def test_one_browser_identifying_as_two_people_does_not_merge_them(run):
    a, b = run["ambiguous_identity"]["a"], run["ambiguous_identity"]["b"]
    assert a["canonical_entity_id"] and b["canonical_entity_id"]
    assert a["canonical_entity_id"] != b["canonical_entity_id"]


def test_another_tenant_cannot_resolve_or_read_the_person(run):
    cross = run["cross_tenant"]
    assert cross["resolve"]["status"] == 404
    assert not any(s["has_content"] for s in cross["profile_frame"]["slots"])
    assert cross["record_ready_sections"] == []


def test_revoking_the_source_turns_an_allowed_read_into_rights_restricted(run):
    rights = run["rights"]
    assert rights["with_grant"]["status"] == 200
    for denied in (rights["after_revocation"], rights["record_after_revocation"]):
        assert denied["status"] == 403
        assert denied["detail"]["code"] == "rights_restricted"
        assert denied["detail"]["restricted_sources"] == ["rs-source-crm"]


def test_erasure_leaves_the_person_unresolvable(run):
    erasure = run["erasure"]
    assert erasure["job_status"] == "succeeded"
    assert erasure["resolve_after"]["status"] == 404
    assert erasure["aliases_remaining"] == 0


def test_every_release_case_without_a_seeded_step_has_a_named_proof():
    for case, node_ids in RELEASE_CASE_PROOFS.items():
        for node_id in node_ids:
            path, _, name = node_id.partition("::")
            source = (ROOT / path).read_text(encoding="utf-8")
            assert f"def {name}(" in source, f"{case}: {node_id} not found"
