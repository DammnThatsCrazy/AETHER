"""Who can close what an agent answer leaves open.

An answer about agents never fills a hole: it says ``withheld``, ``unknown`` or names a gap. This says who can do
something about each one, so that a gap is a next step and not a dead end. A new code without an owner fails
``tests/agent/test_gap_owners.py``.
"""
from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any, Optional

NEXT_STEP = {
    "agent_team": "Whoever runs the agent: send the missing field with its events.",
    "workspace_admin": "A workspace admin: connect the account, or correct the binding, the permission or the model settings.",
    "source_owner": "Whoever runs the other system: its record is missing, incomplete or disagrees.",
    "caller": "You: narrow the question or the period, or ask somebody who may read people.",
    "time": "Nobody: there is not enough to go on yet, so ask again when more has happened.",
    "aether": "Aether support: something could not be read or was cut off on Aether's side.",
}

GAPS: dict[str, frozenset[str]] = {
    "agent_team": frozenset("""
        person_not_recorded several_people_named facts_without_a_run calls_without_a_version run_named_by_its_trace
        no_independent_log log_is_smaller_than_the_record list_not_complete decision_id_reused_across_runs
        call_without_result clock_moved_back permission_without_call report_without_agent step_without_agent
        gaps_at_that_time_not_kept outcome_not_placed dangling_ref cycle no_agent_link unproven_candidates_only
        no_attempts missing_costs missing_receipts no_cost_basis unknown_payer cost_not_complete history_unknown
        in_app_exposure_fields_missing no_signature action_not_granted resource_not_granted before_grant_issued
        """.split()),
    "workspace_admin": frozenset("""
        no_account_binding test_realm_binding correlation_not_configured no_run_for_model active_runs_use_other_models
        spend_coverage_incomplete spend_currencies_differ spend_not_positive no_grant grant_expired grant_revoked
        grantee_mismatch cross_tenant no_linked_accounts some_contacts_are_not_linked_members fill_account_not_linked
        venue_account_link_ownership_ambiguous revoked_grant_fills_excluded source_grant_revoked unadmitted_fills_excluded
        linked_population_changed member_no_longer_linked monthly_case_allowance_exceeded chain_checks_off
        """.split()),
    "source_owner": frozenset("""
        no_matching_observation no_reference unknown_reference_type amount_differs currency_differs ledger_conflict no_order_for_payment
        no_payment_for_order two_charges_one_order no_settlement transfer_accounts_unreported unverifiable_asset
        event_contract_outcome_missing fill_unparseable funding_time_unknown exposure_edge_endpoints_invalid
        lockstep_entry_group shared_onchain_funding_lockstep_entry
        """.split()),
    "caller": frozenset("""
        source_truncated runs_not_read_whole moment_not_read_whole not_in_view max_edges max_nodes hop_limit read_budget candidates_truncated
        withheld fill_history_truncated account_sync_link_scan_capped exposure_edge_scan_capped in_app_exposure_scan_capped
        stored_fill_scan_capped venue_account_link_scan_capped algorithm_changed not_read not_checked
        """.split()),
    "time": frozenset("""
        few_contestable not_better too_few nobody_to_rank_with nobody_qualifies no_decision_qualifies no_task_qualifies follow_up_not_over
        no_case_followed_for_seven_days no_durable_resolution no_accepted_case no_shared_kind_with_enough_cases
        pending_payment_only too_few_opportunities baseline_exposed_group_too_small baseline_unexposed_group_too_small
        baseline_unexposed_rate_zero
        """.split()),
    "aether": frozenset("""
        correlation_read_failed attribution_read_failed graph_read_failed campaign_spend_read_failed
        attributed_revenue_unavailable account_sync_unavailable canonical_graph_authority_unavailable
        fill_grant_authority_unavailable in_app_exposure_store_unavailable stored_fill_authority_unavailable
        venue_account_link_authority_unavailable exposure_edge_evidence_unavailable exposure_edge_scope_mismatch
        exposure_edge_type_unregistered in_app_exposure_scope_mismatch linked_population_unverifiable
        """.split()),
}
#: ``<field>_not_recorded`` is written for whichever field the agent did not send.
OPEN_ENDED = {"_not_recorded": "agent_team"}

_OWNER = {code: owner for owner, codes in GAPS.items() for code in codes}
_HOLDS = re.compile(r"(gaps?|reasons?|withheld|excluded)$")


def owner_of(code: str) -> Optional[str]:
    return _OWNER.get(code) or next((owner for ending, owner in OPEN_ENDED.items() if code.endswith(ending) and code != ending), None)


def _named(value: Any, holds: bool = False) -> Iterator[str]:
    """The codes that stand where an answer names what it leaves open."""
    if isinstance(value, str):
        if holds or value == "withheld":
            yield value
    elif isinstance(value, dict):
        for key, inner in value.items():
            if holds and isinstance(inner, int) and inner:
                yield str(key)                     # counts by code: {"basis_not_recorded": 2}
            yield from _named(inner, bool(_HOLDS.search(str(key))) or (holds and key in ("kind", "code", "type")))
    elif isinstance(value, (list, tuple)):
        for inner in value:
            yield from _named(inner, holds)


def with_owners(answer: dict[str, Any]) -> dict[str, Any]:
    """The answer, and under ``owners`` who can close each thing it leaves open."""
    owners = {code: owner for code in sorted(set(_named(answer))) if (owner := owner_of(code))}
    return {**answer, "owners": {code: {"owner": owner, "next_step": NEXT_STEP[owner]} for code, owner in owners.items()}}
