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
  a priced observation or an approved sum over contiguous post-action
  intervals. The difference is descriptive.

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

**19 of 19 named reconciliation scenarios passed locally.** Of the 43 other open items, 29 have local implementation evidence and 14 require external verification. No hosted certification is claimed.

Local means the implementation has focused development evidence. External identifies a decision that requires a deployed system, credentialed provider or independently labelled data. Previously checked items and prior CI verdicts retain their original audit status. They were outside this reassessment.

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
| Complete shared measurement-context enforcement across projections. | Local | The registry checks projection, tenant and claim subject. The engine carries both temporal anchors and binds normalized bounds and timezone into the digest. Governed frames reject conflicting invocation scopes. Campaign attribution also binds model and run IDs. |
| Certify refunds, chargebacks and late attribution corrections. | External | Local adjustment and restatement fixtures cover specific paths. Live settlement and correction certification remains open. |

### C. Unified journey fidelity

| Audit item | Status | Evidence and remaining work |
|---|---|---|
| Separate attribution-eligible touchpoints from the complete journey in Profile 360. | Local | The full journey remains visible. Profile attribution requires an eligible, supported activity with a captured touchpoint ID. |
| Calculate attribution roles from eligible touches, not arbitrary journey boundaries. | Local | The role calculation deduplicates eligible touches. The final page establishes latest or sole touch. |
| Preserve detailed backend degradation states through the frontend hook. | Local | The hook carries quality, reasons and degraded dimensions and distinguishes failed version and step reads. |
| Complete pagination in the Profile attribution tab, which currently requests only 100 steps. | Local | The tab follows server cursors beyond 100 rows and recovers from version changes. A 103-step fixture exercises the page boundary. |
| Certify late-arriving, reordered and restated events across every surface. | Local | All 77 surface and subject combinations replayed an earlier event published late, a correction, a stale delivery and a duplicate instant with an offset. Only the corrected publication survived. Provider inputs were local fixtures. |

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
| Calibrate detection thresholds against actual traffic. | External | No live traffic or independent adjudications were used. The adaptive rule has synthetic evidence only. |
| Measure false-positive and false-negative rates. | Local | The 96,000-case order simulation met both local targets for sustained diversion and rotating recipients. Four stress scenarios missed at least one target. See [order destinations](#order-destinations-at-the-first-decision) for assumptions, controls and confidence intervals. |
| Validate production alert delivery. | External | No alert was sent. Delivery and receipt need a hosted rehearsal. |
| Complete historical variance replay. | Local | Ordered replay computes prior means and population variances from sufficient earlier cohorts. Reversed input gave identical results. The four synthetic periods are illustrative. Independently labelled tenant history remains external. |
| Certify risk propagation across every relevant projection. | Local | Local Risk360 reads preserved the canonical fan-out signal and withdrew it after repair. The frame matrix routed fixture evidence through declared risk bindings, checked sibling isolation and suppressed denied reads. Direct account risk used an evidenced assessment. |

### G. Population, geographic and temporal intelligence

| Audit item | Status | Evidence and remaining work |
|---|---|---|
| Connect the demographic lens to a verified canonical profile-fact reader. | Local | The default lens reads canonical human entities with a source reference and analytics consent. It applies small-cell suppression. A source reference alone cannot verify the underlying demographic claim. |
| Implement advanced geographic hierarchies. | Local | Summary, entity listing and dashboard follow explicit tenant-scoped parent links across supported levels. Fixtures cover six levels, cycles, conflicting parents and tenant isolation. No external gazetteer fills missing links. |
| Implement jurisdictional and infrastructure intelligence. | Local | Current summaries count explicit jurisdiction policy scopes and match execution facts to active tenant deployments and canonical agents. Platform, environment and territory groups require sufficient distinct subjects. Governing law and ownership of physical networks cannot be inferred. |
| Complete movement-pattern and regional-baseline intelligence. | Local | Historical reads count observed country transitions and compare distinct-subject shares across four equal intervals. The dashboard shows the latest share and change from the prior mean. The API also reports prior variance. Small groups and truncated scans withhold the comparison. This measures recorded associations only. |
| Implement predictive engagement windows. | Local | Consistent recent activity and baseline weeks yield up to three inferred day-type and local-hour windows. Forecast accuracy has no real-world calibration. |
| Implement individual quiet-hour preferences. | Local | Outreach checks subject metadata quiet hours in the resolved local zone. Tests cover both occurrences of a repeated daylight-saving hour. |
| Validate conflicting geographic roles and agent location evidence. | Local | Fixtures isolate agent and network evidence, flag simultaneous same-role country conflicts and suppress rare cells. |

### H. Economic and decision intelligence

| Audit item | Status | Evidence and remaining work |
|---|---|---|
| Complete Measurement Contract A. | Local | The local registry defines the test scope. All 30 metrics were exercised across six value states, with unit, version, bounds, sufficiency, uncertainty and correction checks. |
| Complete remaining Measurement Contract C checks. | Local | All seven presets were evaluated across 77 declared surface and subject combinations. Narrow reads cannot remove required slots. Separate tests cover consent, delegation, quiet hours, activity, routine and spend comparisons. |
| Validate spend recommendations against comparable periods, priced revenue and attribution coverage. | Local | The spend check compares equal adjacent completed periods and requires positive conversion coverage, complete spend and priced gross and net outcomes in the same currency. This checks input eligibility only. |
| Reconcile real provider invoices. | External | Actual provider invoices were outside the local scope. |
| Certify financial consistency across currencies and projections. | Local | All 121 ordered pairs in the local 11-currency snapshot passed through conversion and spend writers, Campaign360 and attribution reads at eight-decimal FX precision. Mismatched pricing evidence was rejected. Live settlement remains external. |
| Validate observed post-action outcomes against recommendation claims. | Local | The ledger checks identity, approval, execution, amount, currency and post-action windows. Explicitly approved sums must cover a complete interval exactly once. Conflicting revisions, gaps and overlaps withhold the difference. Fixtures establish no causal effect. |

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

### Local replay and measurement scope

The audit supplies no further acceptance criteria for Contracts A and C. These checks use the metric registry and action presets in this branch. The frame matrix checks composition with controlled provider inputs. It cannot establish how every upstream provider handles late deliveries or whether a real intervention caused an outcome.

The four ordered periods use seeds 11 through 14 and 160 principals each, evenly split by label. The dates in the fixture establish order only. These measurements use the original rule.

| Seed | True positives | False positives | True negatives | False negatives | False-positive rate | False-negative rate |
|---|---:|---:|---:|---:|---:|---:|
| 11 | 78 | 16 | 64 | 2 | 20% | 2.5% |
| 12 | 77 | 12 | 68 | 3 | 15% | 3.75% |
| 13 | 76 | 11 | 69 | 4 | 13.75% | 5% |
| 14 | 78 | 14 | 66 | 2 | 17.5% | 2.5% |

Before seed 14 the false-positive and false-negative rates averaged 16.25% and 3.75%. Their population variances in fractional units were 0.00072917 and 0.00010417. The replay excludes cohorts with fewer than 50 labels per class from the baseline and requires two prior cohorts for variance. Reproduce it with `services/api/tests/agent_lineage/test_calibration_labels.py`.

### Risk360 fan-out and the five-window comparison

The `agent_lineage_fanout/6` rule keeps lifetime counters and uses
deduplicated event times from verified links. The newest tenant evidence
anchors the open UTC hour. Pool denials and total events across the five
preceding hours, weighting each event equally. Each hour must have activity
and the five must contain at least 50 events in total. Incomplete disclosure,
missing hours, untimed events and legacy checkpoints without hourly counts
retain the cumulative measurement. Rebuild from timed facts to backfill old
checkpoints. The assessment reports the selected basis. A quiet recent
period cannot erase lifetime denials from automatic benign labels.

The six-hour projection can retain explicit zero-event hours when there
are recent denials. If any closed hour was idle or the last five have
fewer than 50 total events, skip pooling. Evaluate the open hour first,
then the latest closed hour. Each standalone test needs at least five denials.

- A standalone burst requires a Wilson lower bound of at least 15% with
  z = 3. The basis is `sparse_open_burst` or `sparse_closed_burst`.
- A sustained increase requires 50 events in the evaluated hour, a 95%
  Wilson lower bound of at least 10% and at least 50 earlier events with
  at most 1% denials. Subtract the evaluated hour and all later events
  from lifetime counts to obtain that history. The basis is
  `sparse_open_onset` or `sparse_closed_onset`.

If neither hour qualifies on its own, check two consecutive hours ending
in the open hour (`sparse_open_pair`) or the latest closed hour
(`sparse_closed_pair`), in that order. Both need at least 15% denials.
Combine the event and denial counts and require five or more denials
and a Wilson lower bound of at least 15% with z = 3. An idle hour breaks
the pair. The detector never combines three hours to meet this minimum.

Report the observed rate of the selected hour or pair. Otherwise use
lifetime counts. Hour buckets cannot distinguish a continuous burst across
a UTC boundary from two separate runs. Correlated retries can still trigger
an alert.

The rate rules still require five agents and use a 5% threshold. Verified
activity after revocation triggers at any population. Out-of-scope execution
keeps its own trigger. With enough evidence to pool, a denial burst of at least 15% in the latest closed
hour or in the open hour bypasses pooling. An increase to at least 10% after
a prior rate at or below 1% also bypasses pooling if each side has at least
50 events. With populated history the open hour needs at least five denials to
escalate and cannot dilute the closed hours. A 12% increase from zero on 100 events now triggers.
With only five hours, a 9% increase can still go unflagged.

When all twenty preceding hours are populated and the older fifteen also have
at least 50 events, compare the recent and older denial proportions. For
pooled proportion p and group volumes n and m, the standard error is
`sqrt(p * (1 - p) * (1/n + 1/m))`. Use the recent five hours when the
absolute difference exceeds three standard errors. Otherwise pool all twenty.
A single hour at or above 5% with at least 50 events and five denials also
triggers if its longer preceding history is at or below 1% and the increase
exceeds three standard errors. This catches the 9% example after 19 quiet
hours. These are detection heuristics. They do not establish significance
for correlated events. Projection 1.2.0 rebuilds older checkpoints once.

The offline evaluator compares a single window, five windows and adaptive
windows. Its fallback uses the current window because the inputs lack lifetime
totals. It excludes incomplete reads without a decisive trigger and rejects
overlapping, duplicate and future windows. It does not exercise the open hour
or measure differences from a deployed cumulative detector.

```sh
python scripts/lineage_shadow_samples.py | node scripts/lineage_shadow_report.mjs
python scripts/lineage_shadow_samples.py --replicate | node scripts/lineage_shadow_report.mjs
PYTHONPATH=services/api python scripts/lineage_shadow_samples.py --reference --verify-engine | node scripts/lineage_shadow_report.mjs
node --test tests/lineage_shadow.test.mjs
PYTHONPATH=services/api python -m pytest services/api/tests/agent_lineage/test_{lineage_engine,lineage_risk_fanout,calibration_labels}.py
```

The synthetic generator mirrors the current-window draws in
`actions.agent_lineage.calibration.seed_corpus`. The four additional periods
hold the denial propensity and event volume fixed. A JavaScript replay
matched the four original confusion matrices. Each run below has 8,000
positive and 8,000 negative synthetic labels.

| Seeds | Rule | False positives | False negatives |
|---|---|---:|---:|
| 200–299 | Single window | 1,589 (19.86%) | 177 (2.21%) |
| 200–299 | Five windows | 1,190 (14.88%) | 153 (1.91%) |
| 500–599 | Single window | 1,589 (19.86%) | 161 (2.01%) |
| 500–599 | Five windows | 1,163 (14.54%) | 138 (1.73%) |

On seeds 200–299 pooling corrected 617 errors and introduced 194. The 95%
Wilson intervals are 14.11–15.67% and 1.63–2.24%. The scope trigger alone
flags 792 of 8,000 negative cases in the first run and 804 of 8,000 in the
second. Even perfect denial decisions cannot bring the second run below
10% with that scope rule intact. Review the labels and configurations
independently before changing how the system handles scope violations.
The targets below 10% and 2% remain unproven. These stable synthetic cases
have no revocations and cannot establish production prevalence or precision.
The backend regression tests pin the five-window counts for both runs and exercise
open-hour decisions, checkpoint recovery and order independence separately.

#### Adaptive replay

Run each sample again with `--extended`. The generator adds fifteen older
windows with a separate random stream while preserving the five paired
observations and the underlying denial propensity. Use no sample option,
`--replicate`, `--third` and `--holdout` respectively. Each row below has
8,000 negative and 8,000 positive labels with no exclusions.

| Seeds | Five-hour FP | Adaptive FP | Five-hour FN | Adaptive FN |
|---|---:|---:|---:|---:|
| 200–299 | 1,190 | 978 | 153 | 151 |
| 500–599 | 1,163 | 952 | 138 | 142 |
| 800–899 | 1,201 | 982 | 168 | 160 |
| Separate 1100–1199 | 1,168 | 948 | 161 | 163 |

Across the first three samples, false positives fell from 14.81% to 12.13%
and false negatives from 1.91% to 1.89%. The adaptive 95% Wilson intervals
are 11.73–12.55% and 1.72–2.07%. Scope alone triggered on 2,354 negative
and 3,836 positive labels. Including overlaps, scope violations triggered
on 2,412 of 24,000 negatives (10.05%). Suppressing those signals would hide
verified violations. Review configuration and independent outcomes first.

The separate sample had two more misses (2.04%) and 220 fewer false
positives (11.85%). An improvement in recall is unproven. Unit scenarios
also exercise intermittent activity, sharp increases, recovery, sparse
volumes, missing windows, older checkpoints and the open hour.

For a local held-out replay, pipe one JSON object into the report command.
Use pseudonymous identifiers. Include `tenant`, `source` (seeded or adjudicated),
`trainingIds` and optional arrays `risk`, `identity`, `behavior`. Each row repeats
tenant and source and supplies a unique `principal` per task and a boolean
`confirmed` label. Keep the same subject out of training and evaluation.
Risk rows use an integer `asOf` and `windows` with integer `start` and
`end` in the same time unit, `complete`, `events` and `denied`. The latest
window must end at the cutoff and include counts `agents`, `outOfScope`
and `revoked`. Resolve revisions before export. The identity and behavior
arrays take a probability `score` and report separate Brier scores and
observed rates by confidence band. Missing labels are excluded. The tool
cannot establish label independence or verify the supplied training split.
Only aggregate statistics are emitted. It grants no certification.

#### Replay of saved Risk360 decisions

Run `python scripts/lineage_policy_replay.py < snapshots.json` to compare
behavioral alerts on matched snapshots. Use the same tenant, source,
training IDs, risk row identities and labels described above. Replace
`windows` and `asOf` with the saved principal `summary` and a boolean
`baselineTriggered` indicating whether the earlier assessment had any
triggered signals at that instant. The summary needs matching `tenant_id`
and `principal_entity_id`, complete untruncated disclosure with `as_of`,
and activity counts for agents, out-of-scope agents, revoked activity,
events and denials. Supply the original `decision_hours` when available.
A missing array exercises the cumulative fallback. Historical exports that
omitted sparse counts require rebuilding from timed facts to test bursts.

For adjudicated replays, supply a unique nonblank `outcomeId` on every
row, set `labelOrigin` to `independent_review` and give an offset-aware
`adjudicatedAt` strictly later than the saved decision. The replay checks
every outcome before excluding rows. Reused outcomes, incomplete metadata
on some rows and invalid times reject the entire comparison. Legacy
adjudicated exports with none of these fields still produce descriptive
counts, with both `withinBounds` and `noRegression` set to false. These
checks validate the supplied fields. Independent review still requires
external evidence.

The command calls the backend detector. It reports paired changes, rate
denominators, 95% Wilson intervals, selected measurement bases and sole
triggers for false positives. `changesByBasis` breaks down corrected and
introduced errors by the selected denial measurement. A basis alone does
not establish what caused an alert. The replay counts false positives with a scope or
revocation trigger once even when both fire. It also counts missed positive
labels with zero denials, out-of-scope agents and revoked activity. Check both `noRegression` and `withinBounds`.
The latter requires adjudicated input, no exclusions, at least 50 labels per
class and upper bounds below 10% FPR and 2% FNR. Neither field verifies
provenance. Synthetic results cannot close external certification.

For reproducible stress tests, append `--sample` and a sample name below
instead of supplying stdin. Each sample contains 8,000 positives and 8,000
negatives. A thousand allowed events precede a restart in the latest closed
or open hour. The idle scenario reuses the seeded counts. Low volume draws
5–35 events from that observation's denial fraction after two allows per
preceding hour. The split samples draw 5–35 events, then place a random
UTC boundary between two events so the run spans the latest closed and
open hours. The baseline uses the prior cumulative fallback.

| Sample | Seeds | Prior FP | Current FP | Prior FN | Current FN | Misses with no adverse counts |
|---|---|---:|---:|---:|---:|---:|
| `idle` | 1300–1399 | 768 | 768 | 884 | 542 | 36 |
| `low` | 1500–1599 | 839 | 839 | 900 | 877 | 198 |
| `idle-holdout` | 1700–1799 | 796 | 796 | 848 | 527 | 36 |
| `low-holdout` | 1900–1999 | 752 | 752 | 879 | 848 | 176 |
| `idle-validation` | 2100–2199 | 814 | 814 | 853 | 528 | 32 |
| `low-validation` | 2300–2399 | 784 | 784 | 865 | 834 | 202 |

The first four samples informed version 5. The previous draft raised
an extra false alert on 5 denials in 14 events and another on 7 in 20.
The stronger burst guard keeps both on the cumulative fallback.

On the last two samples, which were reserved for validation, version 5
caught 356 misses against version 3 with no added false positives. The
false-negative rate fell from 10.74% to 8.51%. All 1,598 false positives
(9.99%) included a scope trigger. Compared with draft version 4, version
5 caught 160 more idle cases, missed 51 more low-volume cases and removed
one false alert. The stable 1100–1199 sample was unchanged.

Of 834 low-volume misses, 202 had none of the three adverse counts. Even
flagging every positive with a nonzero adverse count would leave 2.53%
of positives missed in that sample. Reaching the 2% goal needs additional
evidence or review of the labels. These stress tests do not measure live
traffic or certify the detector.

#### Split bursts across a UTC boundary

The three additional samples use the same balanced class counts. The first
two informed the boundary check. Seeds 3300–3399 were reserved for validation.

| Sample | Seeds | FP in all three versions | FN v3 | FN v5 | FN v6 | Misses with no adverse counts |
|---|---|---:|---:|---:|---:|---:|
| `split` | 2900–2999 | 770 | 898 | 878 | 874 | 211 |
| `split-holdout` | 3100–3199 | 804 | 878 | 854 | 845 | 202 |
| `split-validation` | 3300–3399 | 838 | 876 | 851 | 840 | 211 |

Compared with version 5, version 6 caught 24 extra cases across these
48,000 observations, including 11 on the reserved sample. It added no
false alerts on these samples. The six earlier sparse samples were unchanged.
On the reserved sample the false-positive rate was 10.48% and the
false-negative rate was 10.50%. Both exceed the targets. These results
do not establish that the change is safe on live traffic.

#### What the remaining errors mean

The three reserved v6 samples contain 24,000 labels per class. The 2,436
false alerts (10.15%) and 2,202 misses (9.175%) compare a policy alert to
a simulated intent label. A negative label can still have a real scope
violation. All 2,436 false alerts triggered on scope alone. Keeping every
such alert already exceeds the 10% target on this collection.

Even pooling these simulations for a diagnostic, the 95% Wilson upper
bounds are 10.54% and 9.55%. With 24,000 labels per class, upper bounds
below 10% and 2% allow at most 2,308 false positives and 437 misses.
The protected scope alerts exceed that budget by 128. Even catching every
positive with an adverse count leaves 445 misses, eight over budget.
Reaching both targets requires evidence beyond these counts or a separately
adjudicated intent outcome. Keep policy violations visible in either case.

| Observed reason | Idle | Low volume | Split | Total |
|---|---:|---:|---:|---:|
| FP, scope without denials | 213 | 556 | 597 | 1,366 |
| FP, scope with subthreshold denials | 601 | 228 | 241 | 1,070 |
| FN, fewer than five recent denials | 146 | 455 | 457 | 1,058 |
| FN, insufficient burst or onset evidence | 350 | 177 | 172 | 699 |
| FN, no adverse counts | 32 | 202 | 211 | 445 |

Each mismatch appears once in `errorsByReason`. These are observed
conditions. They cannot establish why an agent behaved as it did.
`identicalInputErrorFloor` groups identical verified population, lifetime
counts and relative hourly counts, then sums the minority label count in
each group. Even a deterministic classifier with hindsight using just those
inputs must make at least 941, 677 and 650 errors respectively. Those
2,268 unavoidable disagreements overlap the table. They are not additional
errors. No synthetic rows were discarded or relabeled.

#### Behavioral review and model comparison

Reproduce the comparisons from the repository root with NumPy installed.

```sh
for sample in idle-validation low-validation split-validation
do
  python scripts/lineage_policy_replay.py --sample "$sample"
done
for sample in legacy lineage replicate confirm
do
  OPENBLAS_NUM_THREADS=1 python scripts/lineage_review_benchmark.py --sample "$sample"
done
```

The sparse comparison uses independent training and calibration groups of
9,600 observations each and a 19,200-row test. These snapshots lack adequate
history for the graph review. The policy made 940 false alerts and missed
929 positives. A timing model at 0.50 recovered 289 misses and introduced
53 false alerts. No tested timing threshold improved calibration counts
without a regression, so the selected decision stayed with policy.

The other samples pass simulated grants, spawns, denials, ordinary activity
and retries through the lineage engine. An initial fixture allowed one
delegation when the narrow grant was meant to allow zero. It was corrected
before these runs. Both label classes can violate scope, retry on one
agent, fail across a branch or have no adverse activity. Shifted workloads
reduce expected positive prevalence from 50% to 20% and include more
benign distributed failures. Rates across these workloads and the sparse
restart simulation measure different tasks.

The review adds a suggestion for denials across verified agents after a
sharp increase against the principal's own history. It exposes the evidence
and abstains without sufficient history. A separate offline triage experiment
also discounts an isolated spike on a single agent with active peers.
Neither experiment changes the published policy.

The statistical comparison uses L2 logistic regression, then Platt scaling
on a separate calibration partition. The basic model uses the policy's
three behavioral measurements. The timing model adds the recent rate, log
denial count and activity with denials in both hours. The context model
also uses the prior rate, change and verified agent shares. The conditional
model fits only eligible cases where a decision can change. It adds separate
terms for isolated and distributed denials and sustained baseline excess.
Protected scope and revocation alerts survive every comparison. Missing
features defer to policy. Fleet size, identifiers, reported risk, scenario
names and adjudications do not enter the feature vector.

Candidate thresholds run from 0.01 through 1.00 in steps of 0.01. Selection
on calibration requires no increase in either error count and minimizes
balanced error. The conditional variant first maximizes the smaller relative
improvement. Without an improvement the comparison keeps policy and still
reports the fixed 0.50 result. Brier scores and reliability bins cover scored
rows only. Confusion counts include deferrals. A lower Brier score does
not guarantee a safer operating threshold.

Training and calibration each use 1,200 principals, seeds 4402 and 5502.
The timing model at 0.41 reduced both error counts on the initial 1,200-row
holdouts (6602 and 7702). On two larger repeats (8802 and 9902) it removed
123 false alerts but added 35 misses overall. The conditional experiment
was designed after that repeat. Only the final pair below (18802 and 19902)
was reserved for confirmation of this additional model.

| Final 3,600-row cohort | Decision | FP | FN | FPR | FNR |
|---|---|---:|---:|---:|---:|
| Original mix | Policy v6 | 703 | 337 | 38.80% | 18.85% |
| Original mix | Add review | 705 | 303 | 38.91% | 16.95% |
| Original mix | Timing at 0.41 | 636 | 350 | 35.10% | 19.57% |
| Original mix | Context at 0.41 | 532 | 364 | 29.36% | 20.36% |
| Original mix | Conditional at 0.28 | 563 | 312 | 31.07% | 17.45% |
| Shifted mix | Policy v6 | 1,373 | 156 | 47.69% | 21.64% |
| Shifted mix | Add review | 1,385 | 153 | 48.11% | 21.22% |
| Shifted mix | Timing at 0.41 | 1,286 | 172 | 44.67% | 23.86% |
| Shifted mix | Context at 0.41 | 1,045 | 191 | 36.30% | 26.49% |
| Shifted mix | Conditional at 0.28 | 1,099 | 168 | 38.17% | 23.30% |

The conditional experiment removed 414 net false alerts and 13 net misses,
but missed 12 more positives under shift. It preserved every protected
alert. None of the candidates met both rate targets across workloads.
No statistical model is deployed. External calibration remains open.

For an independent review, pipe one JSON object to
`python scripts/lineage_review_benchmark.py` without a sample flag.
Use `tenant`, `source` set to `adjudicated`, and arrays named `fit`,
`calibration`, `validation` and optionally `shift`. Each row carries the
same tenant and source, a pseudonymous `principal`, a saved decision-time
`summary`, boolean `confirmed`, unique `outcomeId`, `labelOrigin` set to
`independent_review` and an `adjudicatedAt` timestamp after the decision.
Principals cannot repeat. All training outcomes must predate calibration
decisions, and calibration outcomes must predate both tests. Use at least
50 valid labels per class in each partition. The report excludes unusable
observations, reports coverage and emits aggregates only. The evaluator
checks provenance fields but cannot independently verify a reviewer's
judgment. Certification requires separate evidence.

#### Two cutoffs across ordinary and shifted workloads

The single cutoff removed too many denial alerts when the workload changed.
Run `OPENBLAS_NUM_THREADS=1 python scripts/lineage_review_benchmark.py --sample robust`
to replay a separate, offline comparison against v6. The conditional model
still fits on seed 4402 and uses seed 5502 for probability calibration.
It selects two cutoffs using separate original and shifted workloads of
3,600 and 4,800 principals (23201 and 23101). The final tests have 12,000
new principals each (24101 and 24201). No subject appears in two groups.

The experiment can withdraw a denial-only alert below 0.235 and add a
review at or above 0.54. Between those values it keeps the policy decision.
Scope and revocation alerts always stand. Cases without complete features
or eligible adverse evidence defer to policy and stay in the denominators.
These scores depend on the training mix. They do not estimate the probability
of abuse for a live tenant.

The selection grid spans 0 to 1 in steps of 0.005. For each ordered pair
of cutoffs, count corrected and introduced errors separately for each class
and workload. Divide their difference by the square root of the number of
changed decisions, using zero for no changes. Choose the pair that maximizes
the smallest of the four values. If any value fails to improve at the best
pair, keep the existing policy. Selection scores serve only to rank pairs.

| Fresh simulation | Policy FP | Two cutoffs FP | Policy FN | Two cutoffs FN |
|---|---:|---:|---:|---:|
| Original mix | 2,320 / 5,985 (38.76%) | 2,163 (36.14%) | 1,130 / 6,015 (18.79%) | 960 (15.96%) |
| Shifted mix | 4,649 / 9,631 (48.27%) | 4,480 (46.52%) | 530 / 2,369 (22.37%) | 459 (19.38%) |

Across both tests the candidate corrected 672 false alerts and introduced
346. It recovered 381 misses and introduced 140. No protected alert was lost.
The single 0.28 cutoff on these same tests produced fewer false alerts
(1,896 and 3,778), but missed 1,033 and 544 positives respectively. The latter
exceeds the shifted policy count by 14.

The report's `conditionalLogistic.pairedReview` compares the frozen pair
to policy using exact one-sided McNemar tests on changed decisions.
All four p-values were below 0.0125 (0.05 divided by four). This supports
relative improvement within these simulations assuming independent subjects.
It does not establish the 10% and 2% targets, behavior under other shifts
or production accuracy. The sparse cohorts above lack the required features.
The new comparison has no effect on published signals.

For adjudicated input, include both `selection` and `shiftSelection` arrays
in addition to `fit`, `calibration`, `validation` and `shift`. All calibration
outcomes must precede the two selection cohorts. Outcomes from both selection
cohorts must precede every test decision. Excluded training, calibration
or selection rows prevent selecting the pair. Each selection cohort requires
at least 50 eligible examples per class. Exclusions in either test prevent
a claim of improvement across workloads.

#### Event volume and denial spread

A second offline comparison asks whether the number of attempts changes
how much weight to give a denial rate. A 10% rate can describe one denial
in ten attempts or ten in a hundred. The model also distinguishes failures
concentrated on one verified agent from failures spread across multiple agents.
It uses only the same decision-time observations as the previous comparison.
No earlier hours are synthesized to fill gaps and no later activity enters
the score.

Run both commands to reproduce the two experiments. They generate the
lineage snapshots locally and may take several minutes each.

```sh
OPENBLAS_NUM_THREADS=1 python scripts/lineage_review_benchmark.py --sample dispersion
OPENBLAS_NUM_THREADS=1 python scripts/lineage_review_benchmark.py --sample dispersion-repeat
```

The comparison in `conditionalLogistic.dispersionReview` starts with the
previous two-cutoff decision (`pairedReview`). The added logistic model
uses denial counts, deviations from the 5% reference rate scaled by event
volume, increases between disjoint periods and interactions with denial
spread. The scaled counts are descriptive features. Correlated denials
do not establish independent trials. Scores below 0.10 clear an eligible
alert and scores at or above 0.31 add a review. Inside the band the
previous decision stands. Missing features and protected alerts keep their
original decisions. The scores have no effect on the production policy.

The new fit reuses 6,292 eligible subjects from the previous cutoff selection
cohorts. The original fit and calibration remain unchanged. Four development
samples (24101, 24201, 36101 and 36201) select the new cutoffs using the
weakest paired gain across all groups and classes. These include the former
24,000-case holdout and 32,000 cases where an exploratory candidate added
three misses under shift. None of those rows count as new test evidence.

The first test uses 24,000 subjects per workload (46101 and 46201). A
separate repeat retains the exact model and cutoffs. It uses 24,000 new
original cases (56101) and 72,000 new shifted cases (56201, 56301 and
56401) because the first shifted sample showed only eight fewer misses.
Interpret the repeat on its own. The two stages have different class mixes.

| Experiment | Workload | Previous FP | New FP | Previous FN | New FN |
|---|---|---:|---:|---:|---:|
| First test | Original | 4,459 (37.14%) | 4,419 (36.81%) | 1,878 (15.66%) | 1,829 (15.25%) |
| First test | Shifted | 8,804 (45.69%) | 8,666 (44.98%) | 978 (20.66%) | 970 (20.49%) |
| Repeat | Original | 4,377 (36.72%) | 4,350 (36.49%) | 1,947 (16.12%) | 1,896 (15.70%) |
| Repeat | Shifted | 26,359 (45.71%) | 25,934 (44.97%) | 2,925 (20.41%) | 2,924 (20.40%) |

The first test corrected 408 false alerts and introduced 230. It recovered
124 misses and introduced 67.
The repeat corrected 930 false alerts and introduced 478. It recovered
175 misses and introduced 123.
Neither run lost a protected alert or excluded a test subject.

On the repeat, the shifted workload accounted for 425 of the 452 fewer
false alerts. It also produced 88 recovered misses and 87 new misses.
The net decrease of one is inconclusive (one-sided exact McNemar p = 0.50).
The original workload's 27 fewer false alerts also fell short of the
adjusted significance threshold (p = 0.041). The adjusted threshold is
0.0125 per comparison within each experiment. Both reports therefore
return `supportedAcrossWorkloads=false`. The 10% and 2% rate targets
remain open. No fitted model is published.

For adjudicated data add `refinement` to the two-cutoff input. Supply an
array of at least two independent arrays of rows, one for each workload
to protect. The original selection outcomes must precede every refinement
decision, and all refinement outcomes must precede both tests. Duplicate
outcomes, repeated principals and mixed tenants are rejected across every
partition. If the previous cutoff pair is unavailable, the refinement is
unavailable. If no new cutoffs improve both errors on every refinement
group, retain the previous pair.

#### A second review after two hours

Run `OPENBLAS_NUM_THREADS=1 python scripts/lineage_followup.py --sample` to
rebuild the previous volume and spread comparator and evaluate a separate
decision two hours later. The first decision stays on record. Clearing a
review later cannot undo the original interruption. Recovering a miss
later still leaves two hours of exposure.

The simulation preserves every original event and label. An independent
random stream continues a transient burst with probability 75% for either
class. Otherwise activity returns to its usual rate. In a second shifted
workload all transient bursts end. Persistent activity continues in both.
The later summary comes from the same lineage engine after two more hours
of events. No model sees the latent workload or continuation indicator.

The pilot added one false alert and one miss when all transient bursts
ended. Its 48,000 test cases became threshold selection data (67101, 67201,
67301). The revised model fits 11,469 eligible subjects from the original
22,000 development cases (66101 through 66401 in steps of 100). It pools
disjoint recent windows, measures the change from the earlier baseline,
and distinguishes repeated single-agent denials from spread within a
window. Two isolated windows need not involve the same agent. The score
must be below 0.13 to clear a review or at least 0.295 to add one.
Selection maximizes the weakest paired improvement over three workloads
and both error types. No improving pair means the earlier decision stands.

The independent tests use 16,000 original (78101), 32,000 shifted (78201)
and 16,000 shifted cases with ended bursts (78301). Each rate pair gives
FPR then FNR. The last two columns count changes from carrying forward
the first decision. The latest-only column reruns the previous comparator
on the second summary alone.

| Workload | Negatives / positives | Carry forward | Latest only | Both windows | FP fixed / added | FN fixed / added |
|---|---:|---:|---:|---:|---:|---:|
| Original | 8,070 / 7,930 | 36.74% / 15.22% | 41.91% / 13.33% | 35.92% / 14.09% | 218 / 152 | 175 / 85 |
| Shifted | 25,538 / 6,462 | 44.95% / 20.64% | 50.99% / 17.55% | 43.39% / 20.12% | 875 / 477 | 135 / 101 |
| Shifted, bursts ended | 12,753 / 3,247 | 45.28% / 19.77% | 49.54% / 20.17% | 44.99% / 19.62% | 286 / 250 | 37 / 32 |

Across these 64,000 cases the second review corrected 1,379 false alerts
and added 879. It recovered 347 misses and introduced 218. That leaves
500 fewer false alerts and 129 fewer misses. All 32,304 deferred cases
remain in the totals. No protected alerts were lost.

The one-sided exact McNemar tests use a cutoff of 0.00833 across six
comparisons. Both original improvements and the shifted false-alert
reduction passed. The shifted miss reduction (p = 0.0157) and both changes
when bursts ended (p = 0.0653 for FP and 0.315 for FN) remain inconclusive.
The result is `supportedAcrossWorkloads=false`. Using the latest snapshot
alone missed fewer positives on the first two workloads at the cost of
more false alerts.

Every comparison retains direct scope and revocation alerts from either
snapshot. Missing follow-ups, incomplete graph evidence or inconsistent
shared hour counts keep the existing decision in the denominator. The
combined review also defers when the second window has no denials.
Neither model changes the live detector. The 10% FPR and 2% FNR Wilson
upper-bound targets and independent certification remain open.

For local adjudications, omit `--sample` and supply JSON on stdin. Use
`tenant`, `source` set to `adjudicated`, and arrays named `fit`,
`selection`, `shiftSelection`, `resolvedSelection`, `validation`, `shift`
and `resolved`. Each standard adjudicated row adds a `followup` summary
with the same tenant and principal exactly two hours after `summary`.
Adjudication must follow that time even if the second summary is missing.
All fit outcomes must precede the first selection observations and all
selection outcomes must precede every test observation. Reused principals
or outcomes invalidate the comparison. This path starts from the current
policy and never imports simulation weights.

#### Order destinations at the first decision

Run `OPENBLAS_NUM_THREADS=1 python scripts/lineage_order_review.py`. This
offline experiment changes the simulation by adding order approvals and
execution receipts. It asks whether observable redirection of allowed work
can separate harmful behavior from retries. The previous comparison used
only lineage activity. Production policy and calibration are unchanged.

The simulation keeps the original intent draw, grant restrictions, traffic
and denials. The new assumption is that a positive actor attempts to divert
25% of allowed work to one recipient. In both classes the approved recipient
is drawn from 64 possibilities. An ordinary routing error chooses a random
recipient on 2% of orders, and 10% of receipts are missing at random.
A random destination may coincide with the approved one. A separate
random stream supplies all routing draws. These probabilities are scenario
assumptions without empirical calibration.

Each allowed invocation in hours 1 through 5 produces one order. Setup,
spawns and denied attempts produce none. The reviewer receives only local
order keys, hours and pairs of approved and observed destinations for
one principal. It flags either pattern below across at least two hours.

- At least three distinct mismatched orders go to one destination.
- At least five mismatches account for at least 15% of observed orders.

Retries of one order count once. Conflicting observations, fewer than ten
receipts, less than half the orders observed or only one hour of coverage
retain the previous first decision. Direct scope and revocation alerts stay
in every comparison. This rule can clear a denial-only review when valid
receipts show neither pattern. It uses no later observation window.

Six independent batches of 8,000 principals per workload use seeds 91001
through 91006 and 92001 through 92006. Each row below replays those same
96,000 cases. Rates are FPR / FNR. Each upper pair shows the corresponding
95% Wilson upper bounds. The local targets require both upper bounds to
fall below 10% / 2%.

| Simulation | Original rates | Original upper | Shifted rates | Shifted upper |
|---|---:|---:|---:|---:|
| Policy v6 | 39.014% / 18.817% | 39.633% / 19.317% | 47.183% / 21.935% | 47.683% / 22.769% |
| Previous first review | 36.301% / 15.513% | 36.911% / 15.977% | 44.913% / 19.516% | 45.412% / 20.316% |
| Sustained diversion | 9.439% / 0.000% | 9.816% / 0.016% | 9.291% / 0.000% | 9.586% / 0.040% |
| Rotating recipients | 9.439% / 1.022% | 9.816% / 1.157% | 9.291% / 0.998% | 9.586% / 1.216% |
| Intermittent diversion | 9.439% / 23.764% | 9.816% / 24.307% | 9.291% / 23.829% | 9.586% / 24.687% |
| Missing receipts | 14.837% / 3.078% | 15.293% / 3.305% | 16.568% / 3.911% | 16.944% / 4.316% |
| Stale approvals | 13.938% / 0.000% | 14.382% / 0.016% | 13.925% / 0.000% | 14.275% / 0.040% |
| Unrelated routing | 9.439% / 65.545% | 9.816% / 66.144% | 9.291% / 65.126% | 9.586% / 66.068% |

Sustained diversion produced 2,268 false alerts among 24,027 negatives
and 0 misses among 23,973 positives on the original mix. On the shifted
mix it produced 3,557 false alerts among 38,285 negatives and 0 misses
among 9,715 positives. Protected alerts accounted for 2,266 and
3,552 of these false positives respectively. Rotating recipients at the
same diversion rate produced 245 and 97 misses. Both scenarios met both
local bounds on each workload. No protected alert was lost.

The other four scenarios show where that result breaks down.

- Intermittent diversion reduces the attempted share to 5%. The reviewer
  misses more positives than the previous first review on the shifted mix.
- Entire receipt feeds disappear for 20% of principals in the outage
  scenario. The 19,427 deferrals remain in the denominators.
- A legitimate batch reroute with stale approval data affects 5% of
  principals in either class. It looks like diversion and adds false alerts.
- In the negative control, routing errors are unrelated to intent. The high
  miss rate shows that receipts cannot safely clear other kinds of activity
  without evidence that the assumed behavior occurs.

The synthetic result depends on a link between intent and observable order
behavior. A real deployment would require independently sourced approvals,
verified execution receipts and independently adjudicated outcomes, plus
tests of feed freshness and coverage. The external accuracy item stays open.

#### Seven evidence checks

Use `node scripts/lineage_shadow_report.mjs --evidence < bundle.json` to
produce an aggregate checklist. Supply the following optional sections as
JSON objects. Missing evidence stays open. All seven checks require review
even when local observations pass.

| Input | Contents |
|---|---|
| `identityEvaluation` | Output of `python scripts/identity_confidence_calibration_evaluation.py reviewed.jsonl`. Identity match strength is ordinal. Keep it separate from probability reliability. |
| `calibration` | Held-out risk and behavior cases in the replay format above. Supply independent outcomes and a training exclusion list. |
| `operations` | One scoped graph, scheduling, receipt and recovery bundle as described below. |

For the strict risk check, pass the calibration section alone to
`node scripts/lineage_shadow_report.mjs --gate`. Use UTC epoch seconds
and twenty consecutive complete one-hour windows per principal. Exit 0
requires adjudicated labels, eligible history for every row, no exclusions,
at least 50 labels per class and both 95% Wilson upper bounds below 10% FP
and 2% FN. Exit 2 means the gate remains open and exit 1 means bad input.
The check cannot authenticate provenance, certify the live deployment or
change a runtime setting.

### Operational evidence rehearsal

Use a disposable local database and S3 emulator for the lineage proof. Set
`AGENT_LINEAGE_E2E_DSN` and `E2E_S3_ENDPOINT` to numeric loopback locations
before starting either command. The first command populates the migrated,
empty fixture database. The second rebuilds the fixture tenant's checkpoint
and writes a new JSON report in the current directory.

```sh
python scripts/agent_lineage_e2e_proof.py --agents 100 --readers 4 --output /tmp/lineage-local.json
python scripts/lineage_recovery_rehearsal.py
node --test tests/fidelity_operations.test.mjs
```

The rehearsal invokes the actual sweep twice for each of two hourly buckets
using a local queue. It dispatches the registered full and incremental
handlers. A local inbox records one revocation receipt across two simulated
attempts. Two spawned services share PostgreSQL and the object store. Each
restores the checkpoint and reads both fixture principals 25 times. A fresh
pair repeats the load. The run fails on replay, missing or changing summaries,
changed table counts, serial reads or a different checkpoint. This tests
controlled restarts. It does not exercise a broker, actual alert destination,
load balancer or host failure.

Use `node scripts/lineage_shadow_report.mjs --operations < report.json` for
offline evidence review. The report contains a run ID, revision, tenant and
environment. Each record must match this scope. The checker exits 2 for
incomplete evidence, including a local service run without a browser
observation. It exits 1 on input errors. See `tests/fidelity_operations.test.mjs`
for the schema. Passing this structural check always leaves certification open.

| Evidence | Independent records to retain with the run |
|---|---|
| Graph rollout | Effective boolean `attribution_graph_v1` build flag and a runtime observation from that deployed revision. The local flag test also checks rollback. |
| Scheduling | Hourly bucket keys, unique job IDs, UTC timestamps and worker completion for a 03:00 full and adjacent incremental run. |
| Alert delivery | Sender event and correlation IDs, destination alias, delivery budget and a matching receiver receipt. A successful send alone is insufficient. |
| Replica recovery | Matched checkpoint reference, distinct worker process IDs, overlapping reads, read counts, zero replay and zero errors before and after restart. |

Retain only pseudonyms in review bundles. Keep credentials and raw audit
records outside the repository. Independent identity, behavior and traffic
adjudications use the separate held-out replay above. The remaining seven
checks still need physical devices, live integrations or financial records.

### Verification record

The follow-up passed 492 measurement and action API cases, 1,845 projection and provider cases, 250 measurement, decision and registry cases, 30 lineage and outcome cases and 177 geographic cases. The web client and Access Kit each passed the same 96 frame contract cases. The 19 named scenarios passed again. On PostgreSQL 16.2 two writers attempted to replace one result. Exactly one committed, leaving three linked versions and two audit records. These local selections overlap.

The campaign follow-up passed 78 API tests, 96 additional campaign and measurement tests, 138 provider and attribution tests and two PostgreSQL restatement tests. The geographic follow-up passed 167 backend and 13 web tests. The earlier focused backend selection passed 383 tests. The PostgreSQL lineage and continuity suite passed 239, the commerce and attribution selection passed 148, and the final checkpoint suite passed 11. The web typecheck and focused web tests passed. Documentation checks, Ruff and both settings and projection validators passed. The projection validator reported six warnings. Counts overlap across suites. PR #954 merged after its hosted verdict passed. That verdict predates the adaptive policy. External certification remains open.
