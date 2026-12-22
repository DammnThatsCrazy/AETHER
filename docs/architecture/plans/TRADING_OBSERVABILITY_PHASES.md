---
title: WO-18 — Trading Observability
slug: plans/trading-observability-phases
section: architecture
visibility: I
audience: [architect, dev-senior, buyer]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# WO-18 — Trading Observability

People and their AI agents trade through wallets, aggregators, brokers and
prediction markets. WO-18 makes Aether the **observation record for that
trading**: who decided, which agent acted for whom, which platforms an order
went through, which gates a desk ran, and what came of it, with coverage that
shows its own gaps. Aether never trades, signs or moves funds
([ADR-015](../decisions/ADR-015-trading-observability.md),
[ADR-012](../decisions/ADR-012-observation-only-everywhere.md)). The contract
is [TRADING_OBSERVABILITY](../../reference/source-of-truth/TRADING_OBSERVABILITY.md).

## Steps

| Step | What | Where |
|---|---|---|
| S1 | Platform registry: 94 references (88 names, 27 categories, 103 ID keys, 59 hostnames) generated from the evidence workbook; exact normalizers for chain, address, ID and hostname; a catalog that classifies a step or a route of up to 16 steps as `known`, `unknown` or `ambiguous` | `packages/shared/contracts/trading-platform-registry.json`, `services/api/graph/web3/trading_platforms.py` |
| S2 | Observation model: 15 kinds mapped onto existing canonical events, explicit attribution, per-kind detail rules, exact decimals, execution and secret fields refused | `connectors/external_account_observability/trading.py` |
| S3 | Intake, graph and coverage: single and batch (1–100) intake with idempotent replay (`duplicate` on the same digest, `conflict` otherwise), consent per human, spine projection, graph edges, per-source coverage with numerators and denominators | `trading_service.py`, `trading_graph.py`, `trading_coverage.py`, `trading_routes.py` |
| S3b | Label feeds: the tenant's private Dune label queries (grant, schedule, hourly refresh, rollback, revoke) and the operator Olympus Labs feed with per-tenant grants | `connectors/dune_feeder/platform_labels.py`, `scheduler.py` |
| S4 | Surfaces: Profile "Trading & DeFi" activity, Agent 360 trading decisions, the Trading platforms page (coverage dashboard, label sources, search, Dune setup) | `apps/aether-web/src/features/trading/`, `pages/settings/integrations/trading-platforms.tsx`, `@aether/ui` `TradingActivity` |
| S5 | Access Kit reads: `trading.activity`, `trading.agent`, `trading.coverage`, `trading.platforms`, `trading.classify` (CLI and MCP), kept off delegated OAuth sessions | `packages/access-kit/src/trading-*.mjs` |
| S5b | Value 360: an optional `reported_trading` slot over a new Economic360 section; counts by kind and mode, reported fills, positions and results, modes never summed, no computed return | `value/economic/economic360_provider.py`, `intelligence-projection-registry.json` |
| S6 | Fixture journeys: a Solana Phantom → Jupiter → Raydium route with a rejection, an Alpaca paper bracket order with partial fills, a fee and a broker-held stop, and a Hyperliquid testnet perp agent | `services/api/tests/fixtures/trading/`, `tests/unit/test_trading_journeys.py` |
| S7 | Flags on in staging only, storage policies, subject erasure (`trading_observations` in `agentic_observability_records`), registries, docs | `config/release/feature_flags/staging.yaml` |
| S8 (WO-18b) | Review remediation: intake honours erasure markers on replay; a refresh pulls nothing after revoke and revoke stops the schedule; the label scheduler needs the main flag; schedule toggles write only schedule fields; the registry cap counts only new labels; a per-query rollback control on the Trading platforms page | `trading_service.py`, `platform_labels.py`, `scheduler.py`, `trading_routes.py`, `trading-platforms.tsx` |
| S9 (WO-18b) | Seven-gate checklist with explicit reduced sizing for a missing creator history, gate thresholds checked against their own comparison, and broker safeguards (order protection, protection required without a broker-held stop) in the consistency result, reads and UI | `trading.py`, `identity/profile/trading.py`, `@aether/ui` `TradingActivity` |
| S10 (WO-18b) | History windows and reconciliation of reported orders, fills, fees and protective order IDs per portfolio: `GET /v1/profile/{id}/trading-reconciliation`, Access Kit `trading.reconciliation`, and a Profile reconciliation card | `identity/profile/trading.py`, `trading_routes.py`, `packages/access-kit/src/trading-*.mjs`, `features/trading/` |
| S11 (WO-18b) | DSR erasure split for five flagged stores: delete per-subject app state (`subject_app_state`: Noesis conversations, rewards, viewer preferences); pseudonymize the two legal-retention audit stores (`audit_subject_pseudonyms`: `consent_audit_log`, `identity_decision_evidence`) | `governance/consent/domain_erasure.py`, `erasure_planes.py`, `config/storage_policies.yaml` |
| S12 (WO-18c) | QA and bug-fix pass: intake refuses an `observed_at` offset wider than ±14:00 (PostgreSQL refuses ±16:00 and wider in the `timestamptz` cast that reads order and window by, so one such report would fail every read naming its parties); a label row whose `aliases`, `hostnames`, label or chain has the wrong type is a `LabelError` (422 on the tenant registry, `row_invalid` for a Dune result) instead of a crash that aborted the refresh run and left the feed due on every tick. Checked against PostgreSQL 16 and by fuzzing intake and classification | `trading.py`, `graph/web3/trading_platforms.py` |

## Flags

`FEATURE_TRADING_OBSERVABILITY` turns on intake and the reads.
`FEATURE_TRADING_PLATFORM_LABELS` turns on the Dune and Olympus label feeds and
label search. Both default off. Staging turns both on; production stays off.
`AETHER_OLYMPUS_TRADING_PLATFORM_QUERY_IDS` is the operator allowlist for the
shared feed and is empty by default. Intake also needs
`AGENTIC_OBSERVABILITY_ENABLED` and `AGENTIC_EXTERNAL_ACCOUNTS_ENABLED`, which
default on.

## Not in WO-18

- Submitting observations through the Access Kit. The kernel offers reads and
  `/v1/batch` observations only; trading observations go to the REST intake.
- Live provider captures. They run at staging with approval; the journey tests
  use synthetic fixtures in each provider's shape.
- The development → staging promotion and the production flag change. Both
  wait for a staging pass. WO-18b keeps production flags off and does not
  promote.

## Claims check: the findings review

The findings review (six pages, working tree `c83924ad`) and its evidence
workbook were rebuilt here from scratch. Each claim below was checked against
this build: **Holds** (code and a test show it), **Changed** (true, but the
build differs from the review's wording), **Partly** (some of it is true) or
**Not shown** (needs live evidence this build cannot give).

| Claim in the review | Status | Evidence in this build |
|---|---|---|
| 94 references, 88 display names, 27 categories, 103 ID keys with aliases, 59 hostnames; no built-in chain-and-contract pairs | Holds | `trading-platform-registry.json`; `test_builtin_registry_matches_the_reviewed_inventory` |
| 15 observation types, 3 market families, 4 label sources | Holds | `ObservationKind`, `MarketFamily`, `LABEL_SOURCES`; `test_fifteen_kinds_map_onto_canonical_events` |
| Up to 16 route steps, each by ID, exact hostname or chain-qualified contract; EVM case normalized, Solana case kept; missing or conflicting matches stay unknown or ambiguous | Holds | `MAX_ROUTE_STEPS`, `normalize_address`; `test_step_needs_exactly_one_key_and_route_is_bounded`, `test_evm_addresses_normalize_and_solana_keeps_case`, `test_conflicting_sources_stay_ambiguous_and_agreeing_sources_are_listed` |
| Coinbase Exchange and Coinbase Wallet have different IDs | Holds | `coinbase-exchange`, `coinbase-wallet-app` |
| Jupiter, Raydium and the pool show only when the report names those steps; route order is stored | Holds | the Solana journey: the pool contract stays `unknown` |
| Liquidity add, remove and fee collection are separate actions | Holds | the `liquidity` kind rule |
| A market listing alone shows no exposure | Holds | exposure needs a `position` observation |
| Workspace labels stay in that workspace; a tenant key never feeds the Olympus baseline; the worker cannot borrow the Olympus key | Holds | `test_tenant_labels_need_an_approved_grant_and_stay_in_that_workspace`, `test_refresh_uses_only_the_tenant_key_and_keeps_good_labels_on_failure` |
| Olympus labels need operator query IDs (empty by default) and a separate per-tenant grant | Holds | `test_olympus_labels_need_allowlist_and_a_separate_eligibility_grant` |
| Ten tenant queries; snapshots of 1–1,000 rows; a source above 10,000 active rows is withheld; hourly refresh needs `DUNE_BACKEND` and the `dune_polling` worker | Holds | `MAX_TENANT_QUERIES`, `MAX_ROWS_PER_SNAPSHOT`, `MAX_ACTIVE_ROWS_PER_SOURCE`, the scheduler's `_is_live()` check; `test_oversized_source_is_withheld` |
| Only a complete valid snapshot replaces the last one; revocation suppresses later reads; rollback needs the schedule stopped | Holds | `test_only_complete_valid_results_replace_the_snapshot`, `test_revocation_suppresses_reads_and_resync_does_not_reapprove`, `test_rollback_needs_the_schedule_stopped_and_restores_the_prior_snapshot` |
| Setup is in Settings › Integrations › Connectors › Dune Analytics, with "Import private labels now and refresh hourly" and "Save and sync" | Changed | Both controls are on Settings › Integrations › Trading platforms; the Dune connector dialog links there |
| Direct human, autonomous agent and delegated agent modes; human-to-agent and agent-to-agent delegation are distinct; team membership conveys no access | Holds | `test_operating_modes_and_owner`; `DELEGATES_TRADING_TO` vs `DELEGATED_TO`; `seat` observations grant nothing |
| Intake checks consent for the human actor and principal, writes Bronze and an outbox event together, and a relay projects Silver | Holds | `test_consent_is_checked_for_human_actor_and_principal`; the canonical spine writes Bronze and outbox in one call |
| A projection that fails after storage can be replayed | Changed | It could not before this PR: a retry returned `duplicate` and projected nothing. A retry now finishes the missing projection (`test_a_retry_finishes_a_projection_that_failed_after_storage`) |
| Trading & DeFi pairs recent activity with pairs, gas and slippage; Agent 360 adds decisions, strategy, roles and graph context | Holds | Profile `trading-profile` gains `activity`; Agent 360 `trading` |
| Tickets, raw amounts and thesis text stay out of the graph; repeated relationships do not count orders | Holds | `test_graph_relationships_carry_no_amounts_and_are_keyed_per_relationship` |
| Revocation hides activity and blocks new projection; persisted graph mutations remain | Changed | Still true for consent revocation. A subject's erasure now also deletes their observations and revokes their trading edges (`test_identity_plane_revokes_trading_edges_at_reported_party_vertices`) |
| The reader scans up to 51 rows per role and shows at most 50; unavailable, suppressed and empty are separate | Holds | `ROLE_SCAN_LIMIT`, `DISPLAY_LIMIT`; `test_history_is_bounded_and_says_so`, `test_profile_reads_roles_suppression_and_states` |
| A rejection is kept with no fill and no inferred profit | Holds | `test_rejection_creates_no_fill_and_batch_limits` |
| Timeouts or stale gates cannot pass; an approval over a failing gate is flagged | Holds | `review_consistency`; `test_review_consistency_flags_approvals_over_failing_or_stale_gates` |
| A broker-held stop needs an order ID, unlike an intended stop | Holds | the `order` kind rule; the Alpaca journey |
| Backtest, practice, paper, live and unknown modes stay distinct | Holds | every read; Value 360 `reported_trading` never sums across modes |
| The seven-gate checklist and reduced sizing for a missing history | Holds | WO-18b: `checklist: seven_gate` requires all seven named gates (one left out is `missing`); a missing creator history passes only with `sizing: reduced`; a pass beyond the gate's own threshold fails (`test_seven_gate_checklist_counts_a_gate_left_out_as_missing`, `test_a_missing_creator_history_passes_only_with_explicit_reduced_sizing`, `test_a_gate_reported_as_passing_beyond_its_own_threshold_fails`) |
| Broker safeguards: intended against broker-held stop, missing protection | Holds | WO-18b: orders report `consistency.protection`; `protection_required` without a broker-held stop is inconsistent and counted per mode (`test_orders_report_their_protection_and_a_required_stop_must_be_broker_held`) |
| Feed Aether with `aether trading refresh` and `aether trading import`; no trading command in MCP | Changed | The Access Kit has six trading reads in the CLI and MCP and no trading writes (its kernel writes observations only through `/v1/batch`). Observations go to the REST intake; label refresh is the Trading platforms page or the refresh route |
| 607 backend, 82 UI and 59 Access Kit tests passed | Changed | Those counts are from the review's tree. This PR's counts are in its verification evidence |
| Recommended work 1: separation proven with real Olympus and tenant queries and a second tenant | Not shown | Simulated responses only; needs a staging run with live Dune keys |
| Recommended work 2: one Web3 route and one paper account reconciled against receipts, fills, fees and protective order IDs | Partly | WO-18b builds the reconciliation (orders against fills, fees by asset, protective stop IDs, named issues; `test_reconciliation_matches_fills_to_orders_and_names_each_issue`); live captures to reconcile still need staging |
| Recommended work 3: attribution coverage by source | Holds | coverage reports unknown and ambiguous steps, missing actor evidence, data and label age, failed pulls and duplicates per provider with denominators |
| Recommended work 4: complete history, historical reconciliation, deletion of written graph relationships | Holds | Graph relationship deletion on erasure; WO-18b adds windowed reconciliation (`from`, `to`, portfolio; up to 2,000 rows per role, `truncated` past that) with `test_reconciliation_window_portfolio_consent_and_unavailable` |
| No live provider sync, production deployment, verified profitability or exhaustive coverage | Holds | Flags are on in staging only; Aether verifies no reported result |
