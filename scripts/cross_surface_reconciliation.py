"""Run the development audit's 19 scenarios, failing if a case is skipped or absent."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
CASES = {
    "Agent": "cross_surface_agent_reconciliation::test_an_unvalidated_agent_claim_is_not_the_persons_zone_or_activity",
    "Execution": "cross_surface_agent_reconciliation::test_an_agent_acting_in_the_persons_own_session_does_not_move_their_zone_or_hour",
    "Profile": "cross_surface_agent_reconciliation::test_activity_identity_and_patterns_read_the_agent_work_as_the_agents",
    "Location": "cross_surface_agent_reconciliation::test_location_the_agent_place_is_the_agents_and_not_the_customers",
    "Risk": "cross_surface_agent_reconciliation::test_risk_inside_the_territory_is_expected_and_the_customer_is_not_assessed",
    "Episode ordering": "cross_surface_fidelity::test_episode_order_matches_profile_after_late_arrival",
    "Identity merges": "identity/test_batch_identify_merge::test_cross_surface_merge_profile_lookup_tracks_survivor",
    "Journey deduplication": "cross_surface_fidelity::test_journey_replay_and_paged_profile_agree",
    "Communication authorship": "experience360_agent_communications_frame::test_agent360_communications_composes_real_providers_over_scoped_sources",
    "Value and FX": "cross_surface_fidelity::test_unpriced_fx_never_appears_as_zero_in_profile_or_campaign",
    "Social activity": "social360_provider::test_agent_social_risk_reader_uses_social360_consent_and_shared_evidence",
    "Campaign reporting windows": "cross_surface_fidelity::test_campaign_window_model_and_restatement",
    "Signals": "signals360_source_lineage_frame::test_signals360_composes_exact_source_inventory_with_evidence",
    "Account activity": "account360_provider::test_account_journeys_join_exact_human_member_frames_with_graph_evidence",
    "Workflow retries": "cross_surface_fidelity::test_workflow_retry_keeps_failure_and_success_separate",
    "Memory expiry": "cross_surface_fidelity::test_expired_memory_excluded_from_projection_and_policy",
    "Commerce": "journey_operation_evidence::test_commerce_value_counts_a_revised_order_once_and_its_refund",
    "Support": "support360_provider::test_canonical_case_joins_only_same_tenant_connection_and_source_case_communications",
    "Choice outcomes": "choice360_provider::test_choice_execution_does_not_invent_a_fulfilled_outcome",
}


def main() -> int:
    nodes = []
    for case in CASES.values():
        module, test = case.split("::")
        if "/" not in module:
            module = f"unit/test_{module}"
        nodes.append(f"services/api/tests/{module}.py::{test}")
    with tempfile.TemporaryDirectory(dir=ROOT) as work:
        report = Path(work) / "results.xml"
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "-n0", "-q", "--tb=short", f"--junitxml={report}", *nodes],
            cwd=ROOT, env={**os.environ, "AETHER_ENV": "local"},
        )
        if not report.exists():
            return 1
        rows = ElementTree.parse(report).findall(".//testcase")
    passed = 0
    for label, case in CASES.items():
        name = case.split("::")[1]
        found = [row for row in rows if row.get("name", "").split("[")[0] == name]
        ok = bool(found) and not any(child.tag in {"error", "failure", "skipped"} for row in found for child in row)
        print(f"{'PASS' if ok else 'FAIL'}  {label}")
        passed += ok
    print(f"{passed}/{len(CASES)} development scenarios passed")
    return int(result.returncode != 0 or passed != len(CASES))


if __name__ == "__main__":
    sys.exit(main())
