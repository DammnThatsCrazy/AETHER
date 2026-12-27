---
title: Development fidelity checks
slug: source-of-truth/development-fidelity
section: reference
visibility: I
audience: [dev-senior]
status: stable
since_version: 0.1.0
source_files: [scripts/cross_surface_reconciliation.py, services/api/tests/unit/test_cross_surface_fidelity.py, services/api/tests/unit/test_fidelity_outcomes.py]
---

# Development fidelity checks

Run `python scripts/cross_surface_reconciliation.py` from the repository root.
The script selects 19 named scenarios. It fails on a missing case, a skipped
case, a failed parameter or an unsuccessful pytest exit. The first five cover
agent, execution, profile, location and risk. The remaining cases cover
episode ordering, identity merges, deduplication, message authorship, FX,
social data, campaign reporting, signals, accounts, retries, memory expiry,
commerce, support and choice outcomes.

This is local fixture evidence. Some cases exercise the boundary between
provider sections, others compare two readers. A passing run cannot establish
hosted routing, physical-device continuity or provider completeness.

## Reading evidence

- `POST /v1/experience360/frames?explain=true` uses the normal frame request
  and policy checks. It returns slot use, reason codes and permitted evidence.
  It omits raw content. The surface matrix exercises allowed and denied reads.
- Profile attribution pages through eligible touchpoints. The full journey
  retains its other events. A missing actor, eligibility or conflict signal
  cannot establish human eligibility or a clean classification.
- Campaign overview carries an immutable reporting context and a separate
  weight check across the entire active run. A weight reconciliation says
  nothing about the completeness of the underlying provider read.
- A spend action requires priced gross and net outcomes, complete spend and
  positive conversion coverage in the same currency for two adjacent windows
  of equal duration. A failed check blocks the action.
- Continuity decisions and canonical Agent bindings are separate authorities.
  The behavior panel shows conflicts and unresolved bindings.
- A human demographic observation requires a tenant-owned canonical entity,
  analytics consent and a source reference in `metadata.profile_facts`.
  Small-cell suppression applies after filtering. This does not validate the
  source's factual accuracy. Quiet hours use local `HH:MM` start and end in
  `metadata.quiet_hours`. Recurrence forecasts are inferred.
- Place summaries expose explicit hierarchy links, suppressed jurisdiction
  and infrastructure counts, and regional shares. Historical presence
  transitions exclude simultaneous conflicting observations. They describe
  observations and cannot prove physical travel.
- Risk replay reports separately labelled cohorts. The outcome ledger checks
  a single priced post-action observation and makes no causal claim.

## Replaying lineage

Run `python scripts/agent_lineage_scale_proof.py --one-tier 10000` for the
in-process fixture. For the API path use a disposable, migrated PostgreSQL
database and set `AGENT_LINEAGE_E2E_DSN` for
`python scripts/agent_lineage_e2e_proof.py --agents 10000 --readers 4 --output /tmp/lineage-proof.json`.
The latter uses an in-process handoff and defaults to shared process memory for objects. Set `E2E_S3_ENDPOINT` to a local S3 emulator for cross-process recovery. Capture the
database durability settings and distinguish quiet reads from reads during
writes. Large folds use checksummed partition objects. Restore still
materializes the engine in memory. A clock advance can require a full
activity refresh.

## December 26 audit disposition

The baseline was `development` at `0a7009c9`.

**19 of 19 named reconciliation scenarios passed locally.** Of the 43 other open items, 19 have local implementation evidence, 10 have partial coverage and 14 require external verification. No hosted certification is claimed.

Local means the implementation has focused development evidence. Partial identifies narrower coverage or remaining engineering work. External identifies a decision that requires a deployed system, credentialed provider or independently labelled data. Previously checked items and prior CI verdicts retain their original audit status. They were outside this reassessment.

### Release checks

| Target | Local evidence |
|---|---|
| Cross-360 reconciliation | 19/19 named scenarios passed. The runner executed 20 test cases and rejects skipped or missing cases. |
| Synthetic fidelity | Zero errors on the 10K scale tier with 9,673 expected and resolved agents, 26,500 facts and 519 fixture replays. |
| Tenant isolation | 265 foreign facts rejected. No leakage observed in the exercised paths. Platform-wide certification remains open. |
| Missing values | Selected journey, campaign and ledger reads keep unknown amounts null. An exhaustive missing-value audit remains open. |
| Credit conservation | Selected runs sum all campaign shares with absolute tolerance 0.001. Tests distinguish the tolerance boundary, a mismatch and missing evidence. A 40/60 split reconciled on PostgreSQL. No global 100% reconciliation claim. |
| Standard projection p95 below 500 ms | Open. The baseline covers lineage routes only and cannot establish the general projection target. |
| Investigation p95 below 2 s | Missed on the quiet baseline. The slowest trail route took 2.61 s at p95 over nine reads. Wider validation remains open. |
| Replay divergence | Zero replay, restatement and incremental-versus-rebuild divergence on the synthetic tier. |
| Hosted recovery | Open. Only a local restart was exercised. |
| Credentialed source-to-360 | Open. No external credentials were used. |
| Flag and runtime drift | Local flag tests cover activation and fallback. Deployed configuration, workers and drift remain open. |

### Local performance evidence

The scale fixture and API run exercise different workloads. The API run used PostgreSQL 16 with fsync, synchronous commits and full-page writes enabled. It used a direct broker handoff, a single application process and four readers. Other local checks ran concurrently. The API process started before the final incremental rollup and Silver batching edits. Treat its timings as a local baseline. The later scale fixture exercised the updated engine.

- Initial ingestion accepted 20,333 of 20,333 events at 121 per second. Silver relayed 20,333 at 17 per second with 0 dead letters.
- Full reconciliation took 55.21 s. Restart mode was `full` and took 32.6 s with 20333 facts applied. Incremental reconciliation took 22.19 s.
- Reader errors totaled 0 while quiet and 0 under writes.
- Quiet, the slowest sampled lineage route had p95 of 2613.36 ms.
- Under writes, the slowest sampled lineage route had p95 of 1862.93 ms.

Large checkpoint fields are written and restored in independently checked parts. The full engine still resides in memory. A fixed evidence clock allows rollups to visit affected trees. A changed clock can require a full refresh. Consecutive Silver rows with identical columns batch in order. The 50K and 250K tiers, sustained throughput improvement and multi-replica recovery remain open.

#### Recovery follow-up

The initial API run failed to write its checkpoint and fell back to a full replay. The proof now records its storage backend and returns a failure when restart replays data. Two follow-ups exercised the final 20,947 facts, including 614 later events.

| Storage and worker boundary | Full reconcile | Restore | Replayed facts |
|---|---:|---:|---:|
| Shared memory, fresh service | 19.54 s | 4.87 s | 0 |
| Local S3 emulator, separate Python processes | 19.08 s | 5.34 s | 0 |

The second process used the PostgreSQL index and the same local object service. It retained 10,000 nodes and 10,200 runs. The object service itself was never restarted. Hosted recovery and simultaneous application replicas remain open.

A fresh 100-agent API smoke test also restored with zero replayed facts using the proof's local default. It accepted 201 initial events and 33 subsequent events.

### A. Identity and Profile 360

| Audit item | Status | Evidence and remaining work |
|---|---|---|
| Certify physical mobile-to-web identity continuity. | External | Physical devices and credentialed SDK handoffs are outside this run. The local merge fixture checks survivor lookup. |
| Complete agent continuity review-to-resolution workflow. | Local | The reviewer can confirm or reject, follow deployment links and see whether explicit tenant-admin bindings resolve the decision. The review has no merge authority. |
| Calibrate identity confidence using independently adjudicated samples. | External | Independent identity labels and a held-out evaluation are required. |
| Verify all profile dimensions against live provider data. | External | No live provider records were supplied. |

### B. Campaign 360 and attribution

| Audit item | Status | Evidence and remaining work |
|---|---|---|
| Reconcile conversion summary, spend, touchpoints and credits against the same immutable context and run. | Local | A PostgreSQL 16 test committed a restatement between the spend and population queries. The overview retained the original spend, subjects and active run, then read the new version on the next request. The same credits supply conversion totals. The context distinguishes requested and contributing runs. |
| Verify attribution graph feature activation in the target environment. | External | Local tests exercise off, malformed and true values. The hosted flag remains unverified. |
| Validate conversion explanations across all supported providers. | Local | The explanation path proved Stripe payments and charges plus Shopify REST and GraphQL orders in fixtures. The other six registered correlation families retained credits without acquiring commerce proof from lookalike IDs. PostgreSQL replay preserved the winning references. This covers the local correlation registry only. Live provider certification remains open. |
| Complete shared measurement-context enforcement across projections. | Partial | Overview and attribution responses carry campaign, model, window, run IDs and a stable context hash. The remaining projections need matching context enforcement. |
| Certify refunds, chargebacks and late attribution corrections. | External | Local adjustment and restatement fixtures cover specific paths. Live settlement and correction certification remains open. |

### C. Unified journey fidelity

| Audit item | Status | Evidence and remaining work |
|---|---|---|
| Separate attribution-eligible touchpoints from the complete journey in Profile 360. | Local | The full journey remains visible. Profile attribution requires an eligible, supported activity with a captured touchpoint ID. |
| Calculate attribution roles from eligible touches, not arbitrary journey boundaries. | Local | The role calculation deduplicates eligible touches. The final page establishes latest or sole touch. |
| Preserve detailed backend degradation states through the frontend hook. | Local | The hook carries quality, reasons and degraded dimensions and distinguishes failed version and step reads. |
| Complete pagination in the Profile attribution tab, which currently requests only 100 steps. | Local | The tab follows server cursors beyond 100 rows and recovers from version changes. A 103-step fixture exercises the page boundary. |
| Certify late-arriving, reordered and restated events across every surface. | Partial | Ordering uses UTC instants. Episode, Profile, campaign and lineage fixtures exercise replay or corrections. A full late-event matrix is still open. |

### D. Evidence and explainability

| Audit item | Status | Evidence and remaining work |
|---|---|---|
| Remove frontend-derived classification defaults where actual backend evidence is required. | Local | Inspector classification fields come from captured evidence. Missing fields remain unknown. |
| Distinguish unknown machine activity from confirmed human eligibility. | Local | Human eligibility requires positive evidence for both the actor and eligibility. |
| Distinguish missing conflict information from confirmed absence of conflicts. | Local | Missing conflict evidence and an empty conflict list render separately. |
| Separate referral mediation from marketing medium. | Local | Medium and mediation are separate fields. |
| Complete a common explanation contract across remaining 360 projections. | Local | The governed frame supports ?explain=true across the product catalog. It returns permitted evidence, claim state, provenance, usage limits and reasons. Provider evidence quality can still vary. |

### E. Agent 360, delegation and lineage

| Audit item | Status | Evidence and remaining work |
|---|---|---|
| Certify additional external agent platforms. | External | Additional external runtimes need platform credentials. |
| Verify origin reporters in real applications. | External | Application owners need to exercise deployed origin reporters. |
| Calibrate behavioral models against labeled outcomes. | External | The seed corpus cannot establish behavioral model accuracy. |
| Verify hosted alerting and scheduled workers. | External | No hosted scheduler, alert destination or worker telemetry was used. |
| Validate real provider bills and payment records. | External | No actual invoices or payment records were used. |
| Complete multi-replica load and recovery testing. | External | The local API workload has four readers and one application process. The PostgreSQL tests also exercise competing reconcilers. Multiple hosted replicas remain untested. |

### F. Risk 360

| Audit item | Status | Evidence and remaining work |
|---|---|---|
| Calibrate detection thresholds against actual traffic. | External | No live traffic or independent adjudications were used. No policy threshold changed. |
| Measure false-positive and false-negative rates. | Partial | At the 5% rate threshold two seeded 160-principal cohorts gave false-positive rates of 20% and 15%, and false-negative rates of 2.5% and 3.75%. These figures cover the rate rule alone. |
| Validate production alert delivery. | External | No alert was sent. Delivery and receipt need a hosted rehearsal. |
| Complete historical variance replay. | Partial | The replay helper orders labelled cohorts, excludes missing measurements and reports rate changes. Historical tenant data remains untested. |
| Certify risk propagation across every relevant projection. | Partial | The risk, social and location cases exercise selected paths. Catalog permission checks cannot prove full signal propagation. |

### G. Population, geographic and temporal intelligence

| Audit item | Status | Evidence and remaining work |
|---|---|---|
| Connect the demographic lens to a verified canonical profile-fact reader. | Local | The default lens reads canonical human entities with a source reference and analytics consent. It applies small-cell suppression. A source reference alone cannot verify the underlying demographic claim. |
| Implement advanced geographic hierarchies. | Local | Summary, entity listing and dashboard follow explicit tenant-scoped parent links across supported levels. Fixtures cover six levels, cycles, conflicting parents and tenant isolation. No external gazetteer fills missing links. |
| Implement jurisdictional and infrastructure intelligence. | Partial | Jurisdiction-only facts count globally. Infrastructure breakdowns require country, role and jurisdiction on the same fact and suppress small groups. Governing law and infrastructure ownership remain unresolved. |
| Complete movement-pattern and regional-baseline intelligence. | Local | Historical reads count observed country transitions and compare distinct-subject shares across four equal intervals. The dashboard shows the latest share and change from the prior mean. The API also reports prior variance. Small groups and truncated scans withhold the comparison. This measures recorded associations only. |
| Implement predictive engagement windows. | Local | Consistent recent activity and baseline weeks yield up to three inferred day-type and local-hour windows. Forecast accuracy has no real-world calibration. |
| Implement individual quiet-hour preferences. | Local | Outreach checks subject metadata quiet hours in the resolved local zone. Tests cover both occurrences of a repeated daylight-saving hour. |
| Validate conflicting geographic roles and agent location evidence. | Local | Fixtures isolate agent and network evidence, flag simultaneous same-role country conflicts and suppress rare cells. |

### H. Economic and decision intelligence

| Audit item | Status | Evidence and remaining work |
|---|---|---|
| Complete Measurement Contract A. | Partial | The audit identifies Contract A as partial without exhaustive acceptance criteria. Campaign scope, pricing and conservation checks are implemented. A universal measurement conformance result is still open. |
| Complete remaining Measurement Contract C checks. | Partial | The action preset now includes a dedicated spend comparison. Exhaustive action and projection coverage remains open. |
| Validate spend recommendations against comparable periods, priced revenue and attribution coverage. | Local | The spend check compares equal adjacent completed periods and requires positive conversion coverage, complete spend and priced gross and net outcomes in the same currency. This checks input eligibility only. |
| Reconcile real provider invoices. | External | Actual provider invoices were outside the local scope. |
| Certify financial consistency across currencies and projections. | Partial | Fixtures cover unavailable pricing, mixed currencies and FX. Financial certification across all projection and currency pairs remains open. |
| Validate observed post-action outcomes against recommendation claims. | Partial | The ledger verifies a single scoped observation after an approved, executed action and reports the signed difference without claiming causality. Multiple or unmatched observations stay unresolved. Real outcomes remain open. |

### I. Cross-360 reconciliation

Run `python scripts/cross_surface_reconciliation.py` at the worktree root. The first five scenarios cover the original group. The following 14 map to the outstanding audit rows. Some use existing integration fixtures. The workflow case checks failed and successful attempts for one action, and the commerce case checks a revised order and refund. These are bounded fixture checks.

| Scenario | Local result | Test function |
|---|---|---|
| Agent | Pass | `test_an_unvalidated_agent_claim_is_not_the_persons_zone_or_activity` |
| Execution | Pass | `test_an_agent_acting_in_the_persons_own_session_does_not_move_their_zone_or_hour` |
| Profile | Pass | `test_activity_identity_and_patterns_read_the_agent_work_as_the_agents` |
| Location | Pass | `test_location_the_agent_place_is_the_agents_and_not_the_customers` |
| Risk | Pass | `test_risk_inside_the_territory_is_expected_and_the_customer_is_not_assessed` |
| Episode ordering | Pass | `test_episode_order_matches_profile_after_late_arrival` |
| Identity merges | Pass | `test_cross_surface_merge_profile_lookup_tracks_survivor` |
| Journey deduplication | Pass | `test_journey_replay_and_paged_profile_agree` |
| Communication authorship | Pass | `test_agent360_communications_composes_real_providers_over_scoped_sources` |
| Value and FX | Pass | `test_unpriced_fx_never_appears_as_zero_in_profile_or_campaign` |
| Social activity | Pass | `test_agent_social_risk_reader_uses_social360_consent_and_shared_evidence` |
| Campaign reporting windows | Pass | `test_campaign_window_model_and_restatement` |
| Signals | Pass | `test_signals360_composes_exact_source_inventory_with_evidence` |
| Account activity | Pass | `test_account_journeys_join_exact_human_member_frames_with_graph_evidence` |
| Workflow retries | Pass | `test_workflow_retry_keeps_failure_and_success_separate` |
| Memory expiry | Pass | `test_expired_memory_excluded_from_projection_and_policy` |
| Commerce | Pass | `test_commerce_value_counts_a_revised_order_once_and_its_refund` |
| Support | Pass | `test_canonical_case_joins_only_same_tenant_connection_and_source_case_communications` |
| Choice outcomes | Pass | `test_choice_execution_does_not_invent_a_fulfilled_outcome` |

### Verification record

The campaign follow-up passed 78 API tests, 96 additional campaign and measurement tests, 138 provider and attribution tests and two PostgreSQL restatement tests. The geographic follow-up passed 167 backend and 13 web tests. The earlier focused backend selection passed 383 tests. The PostgreSQL lineage and continuity suite passed 239, the commerce and attribution selection passed 148, and the final checkpoint suite passed 11. The web typecheck and focused web tests passed. Documentation checks, Ruff and both settings and projection validators passed. The projection validator reported six warnings. Counts overlap across suites. The PR remains in draft. Hosted CI and release gates are open.
