---
title: Agent attribution and choice — work-order status
slug: architecture/plans/agent-attribution-work-order-status
section: architecture
visibility: I
audience: [architect, dev-senior]
status: experimental
since_version: 0.1.0-alpha.0
---

# Agent attribution and choice: where each work order stands

Checked order by order on 25 December 2026 against the acceptance text in the master
package. It covers the 82 orders in scope and scenarios S01–S15. WO-39 to WO-44
(staging and production) are out of scope until the owner says otherwise.

This is development evidence with synthetic data. It is not a readiness claim:
`scripts/production_status.py` stays the authority for that.

- **Built**: development tests cover what the acceptance text asks of this repository.
  A known limit may stand in the last column.
- **Partly**: the main part works and is tested. The last column says what is missing.
- **Outside**: what is missing needs something this repository cannot supply, such as
  a hosted environment, a device, a partner or a real bill.

| | Orders |
| --- | --- |
| Built | 69 |
| Partly | 0 |
| Outside | 13 |

`T/` stands for `services/api/tests/`.

## Release baseline and runtime

| Order | Status | Evidence | Still missing, or a known limit |
| --- | --- | --- | --- |
| WO-01 | Built | The trees are compared by patch and by test [below](#the-three-trees) | The comparison is repeated before any promotion |
| WO-02 | Built | [Milestone 1](AGENT_ATTRIBUTION_MILESTONE_1_PLAN.md); the suites run in CI | |
| WO-03 | Built | `config/agent_switches.yaml`, `scripts/validate_agent_switches.py`, `T/unit/test_agent_switches.py` | |
| WO-04 | Outside | `config/runtime_deployment.yaml`, `tests/unit/test_runtime_topology.py` | A drift report from each running role |
| WO-05 | Outside | Key rotation: `T/agent_correlation/origin/test_receipts.py` | Keys and accounts per environment. The `maintenance` role has no `AGENT_CORRELATION_TOKEN_KEYS` in any environment |
| WO-06 | Built | `T/repositories/test_upgrade_from_deployed_baselines.py`, `T/repositories/test_on_conflict_targets_postgres.py`, `T/unit/test_migration_safety.py` | Run on empty and seeded databases, not on a copy of a hosted one |
| WO-13 | Outside | Lag alarms and repairs: `tests/unit/test_agent_attribution_alerts.py`, `T/agent/test_agent_behavior_scheduler.py`, `T/agent_correlation/test_repair.py` | Proof on the hosted broker and storage |

## Origins, roles and capture

| Order | Status | Evidence | Still missing, or a known limit |
| --- | --- | --- | --- |
| WO-07 | Built | `packages/sdk/server/src/origin.test.ts`, `packages/sdk/python/aether_agentic/test_origin.py`, `T/agent_correlation/origin/test_ingest.py` | Helpers exist for Node and Python |
| WO-08 | Built | `T/agent/test_who_the_work_was_for.py`, `T/agent_correlation/origin/test_resolver.py`, `T/agent/test_choice_scenarios.py` | |
| WO-09 | Built | One reporter sends the whole chain: `T/agent_correlation/origin/test_sdk_reporter.py`, `T/agent_correlation/origin/test_receipts.py` | An application has to use the reporter |
| WO-10 | Outside | `packages/shared/contracts/agent-name-registry.json`, `T/agent_correlation/origin/test_name_registry.py` | A live run of each combination. Claude Code is the only agent with a passed trust check |
| WO-11 | Outside | `T/unit/test_device_inventory.py`, `T/unit/test_shared_device_context.py` | Physical devices and a mobile release decision |
| WO-12 | Built | `tests/unit/experience360/test_seeded_ways_in_journey.py`, `docs/architecture/ORIGIN-ATTRIBUTION.md` | |
| WO-14 | Built | `T/agent_correlation/test_mappers_and_routes.py`, `T/unit/test_agent_correlation_venue_mappers.py`, `T/providers/test_shopify_plugin.py` | A provider that does not say test or live stays `unknown`. A shop connected as a whole as a test account still counts in its workspace |
| WO-15 | Built | `T/agent_correlation/origin/test_states.py`, `T/agent_correlation/origin/test_resolver.py`, `T/agent_correlation/test_projection_and_mcp.py` | |
| WO-63 | Outside | `T/agent_correlation/origin/test_name_registry.py` | Field-level coverage from real runs of each product |

## Graph, history and authority

| Order | Status | Evidence | Still missing, or a known limit |
| --- | --- | --- | --- |
| WO-16 | Built | `T/unit/test_attribution_graph.py`, `T/agent_correlation/test_projection_and_mcp.py` | |
| WO-17 | Built | `T/agent_correlation/test_repair.py` | |
| WO-18 | Built | `T/unit/test_edge_meaning.py`, `T/unit/test_cluster_links_are_not_contact.py` | |
| WO-19 | Built | `T/agent/test_shopping_run_over_time.py`, `T/graph/test_graph_replay.py` | |
| WO-20 | Built | `T/agent/test_work_lookup.py`, `T/agent_correlation/test_work_lookup_postgres.py`, `apps/aether-web/src/pages/agent-work/agent-work-page.test.tsx` | A payment ID is found only where the agent reported it |
| WO-21 | Built | `T/unit/test_agent_attribution_timeline.py` | |
| WO-23 | Built | A missing attribution run is found by a job: `T/agent_correlation/test_failures_are_noticed.py`, `T/unit/test_attribution_parity.py` | |
| WO-24 | Built | `T/agent_correlation/test_query_counts.py`, `T/agent_correlation/test_batched_reads_postgres.py` | |
| WO-57 | Built | `T/agent/test_who_the_work_was_for.py`, `T/agent_lineage/test_deployment_scoped_agents.py` | Few sources report which running copy did the work |
| WO-58 | Built | `T/agent/test_who_the_work_was_for.py`, `T/agent/test_agent_behavior_authority.py` | |
| WO-59 | Built | `T/agent_correlation/test_signed_handoffs.py`, `T/agent/test_behavior_attribution.py` | The two clients in the test are made up |
| WO-73 | Built | `config/agent_fact_readers.yaml`, `tests/unit/test_agent_fact_readers.py`, `T/unit/test_edge_meaning.py` | |
| WO-74 | Built | `T/agent_correlation/test_query_counts.py`, `T/agent/test_multi_agent_attribution_scenarios.py` | |
| WO-75 | Built | `T/agent/test_agent_behavior_authority.py` | |
| WO-76 | Built | `T/unit/test_edge_meaning.py`, `T/unit/test_cluster_links_are_not_contact.py` | |
| WO-77 | Built | `T/unit/test_cluster_membership_at_a_time.py`, `T/unit/test_cluster_membership_reads.py` | |
| WO-83 | Built | `T/agent/test_agent_behavior_snapshots.py`, `T/dsr/test_late_events_after_erasure.py` | |
| WO-84 | Built | `T/unit/test_delegation_grant_reads.py`, `T/agent/test_agent_behavior_authority.py` | |
| WO-87 | Built | `T/agent/test_person_work_limits.py`, `T/agent_correlation/test_batched_reads_postgres.py` | |
| WO-88 | Built | `T/agent/test_agent_behavior_scheduler.py`, `tests/unit/test_agent_attribution_alerts.py` | A day over its reading limit is left out, counted and alerted on |

## What people see

| Order | Status | Evidence | Still missing, or a known limit |
| --- | --- | --- | --- |
| WO-22 | Built | `T/agent/test_one_shopping_run.py`, `T/unit/test_execution_explain.py` | |
| WO-25 | Built | `T/agent_correlation/origin/test_coverage.py`, `tests/unit/test_agent_attribution_alerts.py` | The alert no longer waits for somebody to open the page |
| WO-26 | Built | `T/unit/test_attribution_graph.py`, `T/unit/test_attribution_focus.py`, `apps/aether-web/src/features/campaigns/attribution-graph-panel.test.tsx` | |
| WO-27 | Built | `apps/aether-web/src/pages/agent-work/agent-work-page.test.tsx`, `apps/aether-web/src/pages/executions/execution-explain-page.test.tsx` | |
| WO-28 | Built | One stored answer read by all: `tests/fixtures/runtime/`, `T/unit/test_access_kit_attribution_reads.py`, `packages/access-kit/test/runtime-reads.test.mjs` | |
| WO-29 | Built | `T/unit/test_experience360_surface_matrix.py`, `T/unit/test_profile360_provider.py`, `T/unit/test_support360_provider.py` | |
| WO-30 | Built | `T/unit/test_work_evidence_outcomes.py`, `T/unit/test_work_evidence_durable.py` | |
| WO-31 | Built | `T/agent_correlation/test_attribution_proof.py`, `T/unit/test_risk360_exposure.py`, `T/agent/test_path_kinds.py` | |
| WO-60 | Built | `T/agent/test_person_work_limits.py`, `T/unit/test_agent_attribution_timeline.py` | More than the read limit of one person's own work is marked as partial |
| WO-61 | Built | `T/agent/test_assignments.py`, `T/agent/test_person_work_limits.py` | A run and task ID used again in two deployments can be listed as begun earlier |
| WO-62 | Built | `T/agent/test_isolation_matrix.py`, `T/unit/test_choice_scenarios_recovery.py` | |
| WO-70 | Built | `T/agent/test_work_lookup.py`, `T/agent/test_choice_scenarios_work.py` | Few sources report a model's version |
| WO-79 | Built | `T/agent/test_isolation_matrix.py`, `T/agent/test_one_shopping_run.py`, `config/agent_fact_readers.yaml` | |

## Models, usage and money

| Order | Status | Evidence | Still missing, or a known limit |
| --- | --- | --- | --- |
| WO-45 | Built | `T/value/test_flow_trace.py` | |
| WO-46 | Built | `T/value/test_path_evidence.py`, `T/value/test_flow_trace.py` | |
| WO-47 | Outside | `T/payment_rails/test_canonical_outbox.py`, `T/agent_correlation/test_attribution_proof.py` | A record from each live rail |
| WO-64 | Built | `T/model_runtime/test_observed_models.py` | |
| WO-65 | Built | `T/model_runtime/test_model_evidence.py`, `T/model_runtime/test_observed_models.py` | Vendor lists were read from recorded answers, not live |
| WO-66 | Built | `T/model_runtime/test_model_evidence.py`, `T/model_runtime/test_adapters.py` | |
| WO-67 | Built | `T/model_runtime/test_adapters.py`, `T/agent_economics/test_platform_and_counts.py` | |
| WO-68 | Built | `T/model_runtime/test_model_evidence.py`, `T/agent_correlation/origin/test_resolver.py` | |
| WO-69 | Outside | `T/agent_economics/test_bills.py`, `T/agent_economics/test_cash.py` | A real bill to reconcile against |
| WO-80 | Built | `T/agent/test_isolation_matrix.py`, `T/unit/test_work_evidence_durable.py` | |
| WO-85 | Built | `T/agent/test_shared_limits.py`, `T/agent/test_one_shopping_run.py`, `T/agent/test_agent_behavior_authority.py` | |

## Spread, exposure and effect

| Order | Status | Evidence | Still missing, or a known limit |
| --- | --- | --- | --- |
| WO-48 | Built | `T/social/test_content_evidence.py`, `T/social/test_silver_social_facts_write_path.py` | A source that sends no revision leaves it `unknown` |
| WO-49 | Built | `T/unit/test_attribution_focus.py`, `T/unit/test_attribution_graph.py` | |
| WO-50 | Built | `T/propagation/test_propagation_service.py`, `apps/aether-web/src/pages/derivatives/propagation-page.test.tsx` | |
| WO-51 | Built | `T/propagation/test_relationship_and_recompute.py`, `T/unit/test_choice360_weather.py` | |
| WO-52 | Built | `T/value/test_path_evidence.py`, `T/unit/test_risk360_round_trip_transfers.py` | |
| WO-53 | Built | `T/measurement/test_experiment_effect.py`, `T/measurement/test_experiment_routes.py` | Aether measures a test somebody else ran; it never assigns the groups |
| WO-54 | Built | `T/unit/test_attribution_focus.py`, `T/unit/test_attribution_graph.py` | |
| WO-55 | Built | `T/propagation/test_relationship_and_recompute.py` | |
| WO-56 | Built | `T/agent/test_path_kinds.py`, `T/agent/test_gap_owners.py`, S01–S15 below | |
| WO-78 | Built | The unused calculation was removed; what is left does not depend on order: `T/propagation/test_propagation_engine.py`, `T/agent/test_choice_scenarios_work.py` | |
| WO-86 | Built | R11–R13 pass: `T/propagation/test_propagation_engine.py` | |

## Rights, recompute and release

| Order | Status | Evidence | Still missing, or a known limit |
| --- | --- | --- | --- |
| WO-32 | Outside | `T/unit/test_work_evidence_durable.py` | Approved live provider accounts |
| WO-33 | Built | `T/dsr/test_late_events_after_erasure.py`, `T/agent/test_isolation_matrix.py`, `T/dsr/test_dsr_erasure_completeness.py` | |
| WO-81 | Built | `T/agent/test_event_effects.py`, `config/agent_derived_records.yaml`, `tests/unit/test_agent_derived_records.py` | |
| WO-71 | Built | `T/agent_correlation/test_pauses.py`, `T/model_runtime/test_observed_models.py` | |
| WO-72 | Outside | The trust check of Claude Code, in the program | An authorized run of each product and version |
| WO-82 | Outside | 21 of the 23 regression checks pass. G02 and G03 tested a calculation nobody used, which was removed. An unlisted reader, record, edge kind or job stops the check: `config/agent_fact_readers.yaml`, `config/agent_derived_records.yaml`, `T/unit/test_edge_meaning.py`, `T/unit/test_agent_switches.py` | The same list repeated after each release |
| WO-34 | Built | `T/agent/test_one_shopping_run.py`, `T/agent/test_shopping_run_over_time.py` | |
| WO-35 | Outside | `scripts/agent_lineage_scale_proof.py` | Load, cost and recovery figures from a hosted environment |
| WO-36 | Built | `T/agent_correlation/test_failures_are_noticed.py`, `tests/unit/test_alerts_can_fire.py` | The alerts have not fired in a hosted environment |
| WO-37 | Outside | `docs/operations/BACKUP-RESTORE.md`, `docs/operations/ROLLBACK-RUNBOOK.md` | A rehearsal on a restored copy |
| WO-38 | Built | All switches on in one stack, with 34 reads that each show the same work: `tests/unit/experience360/test_seeded_full_profile_journey.py`; off and missing parts: `T/unit/test_agent_switches.py` | The stack is one process with memory stores; the Postgres tests run apart |

## The three trees

Compared on 25 December 2026 (WO-01).

| Branch | Commit | Files in `services/api/alembic/versions` |
| --- | --- | --- |
| `development` | `4a7961387` | 215 |
| `main` | `316d75118` | 211 |
| `staging` | `952cd6ea6` | 197 |

All three carry platform version `0.1.0-alpha.0`, also for the web app, the Access
Kit and the SDKs. The latest `staging` deployment on record is of `952cd6ea6`.

- `main` holds nothing that `development` lacks.
- `staging` holds one commit that `development` lacks: #911, per-person sessions, the
  two-step admin reset and code-gated CLI sign-in. It is a merge commit, and its second
  parent `22e4fe082` is already part of `development`.
- By patch: its tree is identical to `22e4fe082`, so it adds nothing. All 224 files that #911 touched exist on `development`, and
  the files for sessions, admin reset and CLI sign-in keep every line it added.
- By test: the server and Access Kit tests of that commit still hold every line, and pass.

So a promotion can take `development` as it is, and has nothing to pick from `staging`.

## Scenarios S01–S15

Each runs on synthetic data in the normal test suites.

| Scenario | What it shows | Test |
| --- | --- | --- |
| S01, S02 | A second person's task, and an override | `T/agent/test_choice_scenarios.py` |
| S03, S04, S05 | A free choice, incomplete evidence, a retry against a switch | `T/agent/test_choice_scenarios.py` |
| S06, S15 | A test question is not a customer; the same rules on a paper and a live account | `T/unit/test_choice_scenarios_markets.py` |
| S07, S11, S12, S13, S14 | Reopened work, one instruction, a correction, a shared cause, an outside job | `T/agent/test_choice_scenarios_work.py` |
| S08 | One payment with its refund | `T/unit/test_work_evidence_durable.py` |
| S09, S10 | An erased person, and a restarted worker | `T/unit/test_choice_scenarios_recovery.py` |

None has run against live data. The live halves of S06, S14 and S15 wait for a partner,
an outside marketplace and a broker account.
