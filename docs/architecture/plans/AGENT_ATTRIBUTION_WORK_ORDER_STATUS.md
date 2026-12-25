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

- **Built**: development tests cover the acceptance text.
- **Partly**: the main part works and is tested. The last column says what is missing.
- **Outside**: what is missing needs something this repository cannot supply, such as
  a hosted environment, a device, a partner or a real bill.

| | Orders |
| --- | --- |
| Built | 10 |
| Partly | 61 |
| Outside | 11 |

`T/` stands for `services/api/tests/`.

## Release baseline and runtime

| Order | Status | Evidence | Still missing |
| --- | --- | --- | --- |
| WO-01 | Partly | The tree is pinned in the [program](AGENT_ATTRIBUTION_AND_CHOICE_PROGRAM.md) | The staging-only history is reconciled only at a promotion, and none is planned |
| WO-02 | Built | [Milestone 1](AGENT_ATTRIBUTION_MILESTONE_1_PLAN.md); the suites run in CI | |
| WO-03 | Partly | `config/capability_matrix.yaml`, `tests/unit/test_settings_flags.py`, `tests/unit/test_capability_matrix_join.py` | One test that turns each switch on and one that turns it off |
| WO-04 | Outside | `config/runtime_deployment.yaml`, `tests/unit/test_runtime_topology.py` | A drift report from each running role |
| WO-05 | Outside | Key rotation: `T/agent_correlation/origin/test_receipts.py` | Keys and accounts per environment. The `maintenance` role has no `AGENT_CORRELATION_TOKEN_KEYS` in any environment |
| WO-06 | Partly | `T/unit/test_migration_safety.py`, `T/unit/test_migration_head_integrity.py`, `T/ingestion/test_silver_replay_keys.py` | An upgrade from both target baselines, and an old image reading the new schema |
| WO-13 | Partly | Missed days are filled in: `T/agent/test_agent_behavior_scheduler.py`; links are repaired: `T/agent_correlation/test_repair.py` | A lag alarm for each consumer, and proof on the hosted broker and storage |

## Origins, roles and capture

| Order | Status | Evidence | Still missing |
| --- | --- | --- | --- |
| WO-07 | Partly | `T/agent_correlation/origin/test_ingest.py`, `T/agent_correlation/origin/test_states.py` | Typed helpers in the SDKs |
| WO-08 | Partly | `T/agent_correlation/origin/test_resolver.py`, `T/unit/test_agent_attribution_timeline.py`; two people, revoked grants: `T/agent/test_choice_scenarios.py`; several bindings: `T/agent/test_agent_behavior_canonical_crosswalk.py` | A represented party recorded apart from the person who gave the grant. `AGENT_IDENTITY_RESOLUTION_ENABLED`, which nothing read, was retired |
| WO-09 | Partly | Response receipts: `T/agent_correlation/origin/test_receipts.py` | An SDK that sends the whole chain by itself. Today a source posts its origin records |
| WO-10 | Outside | `packages/shared/contracts/agent-name-registry.json`, `T/agent_correlation/origin/test_name_registry.py` | A live run of each combination. Claude Code is the only agent with a passed trust check |
| WO-11 | Outside | `T/unit/test_device_inventory.py`, `T/unit/test_shared_device_context.py` | Physical devices and a mobile release decision |
| WO-12 | Partly | `docs/architecture/ORIGIN-ATTRIBUTION.md`, `T/ingestion/test_event_ids_are_text.py` | One trace from accepted to readable for every way in |
| WO-14 | Partly | `T/agent_correlation/test_attribution_proof.py`, `T/agent_correlation/test_mappers_and_routes.py` | Live and test objects for providers other than Stripe and Shopify |
| WO-15 | Built | `T/agent_correlation/origin/test_states.py`, `T/agent_correlation/origin/test_resolver.py`, `T/agent_correlation/test_projection_and_mcp.py` | |
| WO-63 | Outside | `T/agent_correlation/origin/test_name_registry.py` | Field-level coverage from real runs of each product |

## Graph, history and authority

| Order | Status | Evidence | Still missing |
| --- | --- | --- | --- |
| WO-16 | Built | `T/unit/test_attribution_graph.py`, `T/agent_correlation/test_projection_and_mcp.py` | |
| WO-17 | Built | `T/agent_correlation/test_repair.py` | |
| WO-18 | Partly | `T/unit/test_attribution_graph.py`, `T/unit/test_cluster_links_are_not_contact.py` | A check of every edge kind that carries a counted interaction |
| WO-19 | Partly | `T/unit/test_choice_scenarios_recovery.py`, `T/graph/test_graph_replay.py` | One replay test across reassignment, expiry, late webhook, refund and deletion |
| WO-20 | Partly | `T/unit/test_execution_explain.py`, `T/agent_correlation/origin/test_resolver.py` | A reverse lookup from an effect to its run on every surface |
| WO-21 | Built | `T/unit/test_agent_attribution_timeline.py` | |
| WO-23 | Partly | `T/unit/test_attribution_reader.py`, `T/unit/test_attribution_parity.py` | A job that notices a missing attribution run by itself |
| WO-24 | Partly | Stable pages: `T/unit/test_attribution_graph.py` | Counts of queries at 1, 10 and 100 records for every read |
| WO-57 | Partly | `T/agent/test_behavior_attribution.py`, `T/agent_lineage/test_deployment_scoped_agents.py` | Independent running instances, which few sources report |
| WO-58 | Partly | `T/agent/test_agent_behavior_authority.py`, `T/agent/test_choice_scenarios.py` | A purpose on each assignment |
| WO-59 | Partly | `T/agent/test_behavior_attribution.py`, `tests/unit/test_agent_session_recorder.py` | A signed hand-off between two clients of different makers |
| WO-73 | Partly | `config/agent_fact_readers.yaml`, `tests/unit/test_agent_fact_readers.py` | The same list for graph edges, predicates and web sections |
| WO-74 | Partly | `T/agent/test_choice_scenarios.py`, `T/agent/test_multi_agent_attribution_scenarios.py` | One batched, indexed read used by every caller |
| WO-75 | Built | `T/agent/test_agent_behavior_authority.py` | |
| WO-76 | Partly | `T/unit/test_cluster_links_are_not_contact.py` | A recorded decision for all edge kinds and predicates |
| WO-77 | Partly | `T/unit/test_cluster_membership_reads.py` | Agreement with a ledger replay at the same time |
| WO-83 | Partly | R01 and R02 pass: `T/agent/test_agent_behavior_snapshots.py` | A tombstone that keeps a rebuild from bringing a deleted day back |
| WO-84 | Partly | R03, R04, R07, R08 and R10 pass: `T/unit/test_delegation_grant_reads.py`, `T/agent/test_agent_behavior_authority.py` | The same checks repeated with a warm cache |
| WO-87 | Partly | R14–R18 pass: `T/agent/test_behavior_attribution.py`, `T/unit/test_agent_attribution_timeline.py` | One batched read. A person's own tasks are searched among an agent's newest 5,000, and more than that is marked as partial |
| WO-88 | Partly | `T/agent/test_agent_behavior_scheduler.py`; an alert on days still pending: `tests/unit/test_agent_attribution_alerts.py` | A single day with more than 20,000 facts for one agent is left out and counted. Facts more than three days late do not reopen their day |

## What people see

| Order | Status | Evidence | Still missing |
| --- | --- | --- | --- |
| WO-22 | Partly | `T/unit/test_execution_explain.py`, `T/unit/test_agent_attribution_timeline.py` | The same run opened from all three pages in one test |
| WO-25 | Partly | `T/agent_correlation/origin/test_coverage.py`, `tests/unit/test_agent_attribution_alerts.py` | The same count for provider outcomes. Its alert is counted only when somebody opens coverage |
| WO-26 | Partly | `T/unit/test_attribution_graph.py`, `T/unit/test_attribution_parity.py` | One saved view behind graph, table and inspector |
| WO-27 | Partly | Run pages link to the reason for each choice: `apps/aether-web/src/pages/executions/execution-explain-page.test.tsx` | A tested way from a payment to its run and back |
| WO-28 | Partly | `T/unit/test_access_kit_attribution_reads.py`, `packages/access-kit/test/runtime-reads.test.mjs` | One equality test over web, HTTP, command line, Node and MCP |
| WO-29 | Partly | `T/unit/test_support360_provider.py`, `T/unit/test_communication360_metric_parity.py` | A denied and a deliberately unlinked record for each surface |
| WO-30 | Partly | `T/unit/test_work_evidence_durable.py`, `T/agent/test_value360_agent_activity.py` | Campaign and commerce rows for agent work |
| WO-31 | Partly | `T/unit/test_risk360_exposure.py`, `T/unit/test_choice_scenarios_markets.py` | Controls for disputed memory and location known only by address |
| WO-60 | Partly | `T/unit/test_agent_attribution_timeline.py` | An index by person. Today an agent's newest 5,000 tasks are searched, so other people's work no longer uses up a person's 200 |
| WO-61 | Partly | `T/agent/test_choice_scenarios_work.py`, `T/agent_lineage/test_suspicious_fleet_scenario.py` | The 100 plus 100 overlap case as a graph |
| WO-62 | Partly | `T/unit/test_choice_scenarios_recovery.py` | The full matrix of isolation cases |
| WO-70 | Partly | Model, revision and listing on each call: `T/unit/test_execution_explain.py`, `T/agent/test_choice_scenarios_work.py` (a model or its version, with the tasks that ran on it) | The same search on the run pages. Few sources report a model's version |
| WO-79 | Partly | `config/agent_fact_readers.yaml`, `T/unit/test_choice_scenarios_recovery.py` | The same check on every surface that shows an agent |

## Models, usage and money

| Order | Status | Evidence | Still missing |
| --- | --- | --- | --- |
| WO-45 | Built | `T/value/test_flow_trace.py` | |
| WO-46 | Partly | `T/value/test_flow_trace.py` | Risk 360 evidence resolved by the same path |
| WO-47 | Outside | `T/payment_rails/test_canonical_outbox.py`, `T/agent_correlation/test_attribution_proof.py` | A record from each live rail |
| WO-64 | Built | `T/model_runtime/test_observed_models.py` | |
| WO-65 | Partly | The 15 supplied records, a rename and an outage: `T/model_runtime/test_observed_models.py` | Vendors' own model lists, and a way for a workspace to send its private list |
| WO-66 | Partly | The asked and the returned model are both kept: `T/unit/test_execution_explain.py`, `T/model_runtime/test_adapters.py` | The wire protocol and the provider's own response ID |
| WO-67 | Partly | `T/agent_economics/test_platform_and_counts.py` | Totals per category for batched calls |
| WO-68 | Partly | `T/model_runtime/test_observed_models.py`, `T/agent_correlation/origin/test_resolver.py` | A verified local model file tied to a call |
| WO-69 | Outside | `T/agent_economics/test_bills.py`, `T/agent_economics/test_cash.py` | A real bill to reconcile against |
| WO-80 | Partly | `T/unit/test_work_evidence_durable.py` | One effect reached through two groups and several paths |
| WO-85 | Partly | R05, R06 and R09 pass: `T/agent/test_agent_behavior_authority.py` | Agreement between behavior, Value 360, Risk 360 and raw receipts |

## Spread, exposure and effect

| Order | Status | Evidence | Still missing |
| --- | --- | --- | --- |
| WO-48 | Partly | `T/social/test_silver_social_facts_write_path.py` | A click or share tied to the exact revision of a post |
| WO-49 | Partly | `T/unit/test_attribution_graph.py` | A post, incident or payment as the starting point |
| WO-50 | Partly | `T/propagation/test_propagation_engine.py` | A graph that draws every possible route. The list of them is on the page |
| WO-51 | Partly | A change of version, before and after: `T/unit/test_choice360_weather.py` | The same comparison for a relationship |
| WO-52 | Partly | `T/unit/test_risk360_round_trip_transfers.py` | One dispute shown on two paths without counting its loss twice |
| WO-53 | Partly | What-if results are marked as estimates: `T/unit/test_choice360_estimates.py` | An experiment with a control group behind any claim of effect |
| WO-54 | Partly | `T/unit/test_attribution_graph.py` | A page for one event with its edges compared |
| WO-55 | Partly | Restricted pages stop at once: `T/unit/test_choice_scenarios_recovery.py` | Recomputing only the paths one post touches |
| WO-56 | Partly | S01–S15 below | The remaining cases, which wait for WO-49 to WO-55 |
| WO-78 | Built | The unused calculation was removed; what is left does not depend on order: `T/propagation/test_propagation_engine.py`, `T/agent/test_choice_scenarios_work.py` | |
| WO-86 | Built | R11–R13 pass: `T/propagation/test_propagation_engine.py` | |

## Rights, recompute and release

| Order | Status | Evidence | Still missing |
| --- | --- | --- | --- |
| WO-32 | Outside | `T/unit/test_work_evidence_durable.py` | Approved live provider accounts |
| WO-33 | Partly | `T/dsr/test_named_people_erasure.py`, `T/dsr/test_dsr_erasure_completeness.py` | Deletion while a person is paging, for every read |
| WO-81 | Partly | `T/propagation/test_propagation_service.py`, `T/dsr/test_subject_computed_results_erasure.py` | One index from a source event to everything computed from it |
| WO-71 | Partly | A stale list or an outage keeps the last good record: `T/model_runtime/test_observed_models.py` | Emergency switches per part, rehearsed |
| WO-72 | Outside | The trust check of Claude Code, in the program | An authorized run of each product and version |
| WO-82 | Partly | 21 of the 23 regression checks pass. G02 and G03 tested a calculation nobody used, which was removed. `config/agent_fact_readers.yaml` | The whole list repeated after a release |
| WO-34 | Partly | `T/agent_correlation/test_end_to_end.py`, `T/agent_correlation/test_work_evidence_journey.py` | One shopping run with a child retry, a model change and a refund |
| WO-35 | Outside | `scripts/agent_lineage_scale_proof.py` | Load, cost and recovery figures from a hosted environment |
| WO-36 | Partly | `T/unit/test_observability_fleet_health.py` | A failure injected at each stage, with its alert |
| WO-37 | Outside | `docs/operations/BACKUP-RESTORE.md`, `docs/operations/ROLLBACK-RUNBOOK.md` | A rehearsal on a restored copy |
| WO-38 | Partly | This page and the normal pull-request checks | The full profile running in one isolated stack |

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
