---
title: DSR Erasure Coverage — Every Component, Every Store
slug: privacy/dsr-erasure-coverage
section: security
visibility: I
audience: [architect, security, compliance, dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: platform@aether
source_files: [services/api/governance/consent/erasure_jobs.py, services/api/governance/consent/erasure_planes.py, services/api/governance/dsr_propagation/models.py, services/api/value/x402/commerce_store.py, services/api/intelligence/risk360/store.py, services/api/services/social360/evidence_authority.py, services/api/graph/web3/registries.py, services/api/shared/storage/lifecycle.py, config/storage_policies.yaml, scripts/release/check_dsr_coverage.py]
source_hashes:
  "config/storage_policies.yaml": "sha256:846f333e7e2039da2749c156dbcd3b268157e440fb38acc8a06e35246c7d94e5"
  "scripts/release/check_dsr_coverage.py": "sha256:90d75c47faaf4be6fb66522597490c30a588af6b131f89747284047889c21260"
  "services/api/governance/consent/erasure_jobs.py": "sha256:4b3eaf3439dee0577fafdec31e540f926eed6c20a26bda307262fd144106616d"
  "services/api/governance/consent/erasure_planes.py": "sha256:b50cb1a926f4e0dcec748847fdb5567916ae1324ced7b58289d52f159855b7e4"
  "services/api/governance/dsr_propagation/models.py": "sha256:eb377a88d4c1d5d609a3346e4734186b21e0645fc057db514ba9b13c20705f39"
  "services/api/graph/web3/registries.py": "sha256:13f14a786f6da928db1526c5f01d553f21fd388805feb368c4f6c18493ebdffe"
  "services/api/intelligence/risk360/store.py": "sha256:722b5e112ca4126093ccbabb64c81dd209f4f213c61d0b8b436864aed4360894"
  "services/api/services/social360/evidence_authority.py": "sha256:0b4d377d5a8b0316e11f9cabc13f0fa69c62aac9fc4d7ac313e42d1b38647322"
  "services/api/shared/storage/lifecycle.py": "sha256:f68cc010d1ae8375cce76561f1682c35f2657bacb401130b1171edfc0d3bf601"
  "services/api/value/x402/commerce_store.py": "sha256:3d8633f1f9d8c91b89634335b0fe9b1d10433d86d064d549b2830191315f0737"
---

# DSR Erasure Coverage — Every Component, Every Store

A `POST /v1/consent/dsr` erasure opens a DSR propagation record that seeds one
`pending` step per entry of `DSR_COMPONENTS`
(`services/api/governance/dsr_propagation/models.py`) and durably enqueues the
`consent.erasure` job (`services/api/governance/consent/erasure_jobs.py`).
The record only rolls up to `completed` when **every** step is `completed` or
`skipped_legal_hold` — so a component that nothing executes keeps the whole
request `pending` forever, and its store's subject data silently survives.
When the job finishes it also marks the consent request `completed` with a
`completed_at` time, which the request's legal deadline is measured against
(`GET /v1/consent/dsr?overdue=true`), and advances the tenant's revocation epoch
once more (`erasure_completed`), so an export built while the erasure was still
running is refused at download. A failed attempt is marked `failed` without a
`completed_at`: it is retried, and the request stays on the deadline clock.

The `location_facts` step soft-revokes every active **and superseded** location
fact of the subject (a superseded fact is an earlier place, which the place
summary's `observed_in_window` basis shows), and its receipt is the store's own
revoke count. Superseded facts left by an erasure that ran before this covered
them are dropped from history reads: a superseded fact whose subject was erased
at or after the moment it was superseded never counts.

Fifteen components were in exactly that state; Silver facts and the
hash-chained Bronze tier had no component at all. The completeness planes
(`services/api/governance/consent/erasure_planes.py`) now execute every
component, and `scripts/release/check_dsr_coverage.py` fails CI when a
`DSR_COMPONENTS` entry is not referenced by the job.

## Evidence contract

- Every statement is tenant-scoped: the `delete_for_tenant_where` primitives on
  `BaseRepository` and `TypedTableRepository` always carry `tenant_id = $1` and
  refuse an empty tenant; the same `user_id` in another tenant is never touched.
- Each plane is its own isolated try/except. A failure marks that plane's
  components `failed` and fails the job attempt so the worker retries; every
  plane is idempotent (a re-run erases nothing and reports 0).
- A component is marked with its store's **own** receipt (`records_impacted`,
  `artifacts_impacted`, the job id as `audit_event_id`). A retried plane that
  completed in an earlier attempt adds that attempt's committed counts.
- Retained or offline state is never reported as erased: legal retention is
  `skipped_legal_hold` with the retained count and a `policy_decision_id`;
  erasure that needs an operator is `requires_manual_review` with
  `requires_retrain`.
- The storage registry classifies `agent_invocation_claims` and
  `agent_invocation_receipts` as PostgreSQL rows with legal retention and
  `delete_behavior: preserve`. This storage policy is not itself a DSR plane
  receipt; any subject erasure handling must preserve that distinction.

## Subject resolution

The `support_case_subjects` storage policy classifies ticket/conversation case
mappings as standard-retention PostgreSQL metadata with hard deletion and legal
hold support. Its canonical case foreign key cascades case deletion. This policy
and database cascade do not create a separate user-subject DSR erasure receipt
or prove that a DSR request resolved and erased the mapped case.

The DSR names `user_id` (and optionally the SDK `anonymous_id`). Before any
store is touched, `resolve_subject` reads `identity_aliases` for the canonical
entity ids that represent the subject, plus merge tombstones folded into them.
It matches every key the resolver stores an alias under
(`subject_alias_keys`): a `user_id` alias is a tenant-scoped hash of
`<namespace>:<user_id>` for the tenant namespace, each site namespace the id was
seen under, and the bare id; an `anonymous_id` alias is the namespaced raw value;
older rows hold the raw value. (Matching only the raw value found nothing for
current rows and left an erased person resolvable while the step reported
`completed`; the seeded release scenario now proves the person answers `404`
after erasure.) An entity that
owns the `anonymous_id` alias is included only when it carries no `user_id`
alias for a different person (a shared device is never erased as this subject).
The identity planes — which destroy that mapping — run **last**, and only when
every other plane succeeded in the same attempt; otherwise they are marked
`failed` and deferred to the retry, which can still resolve the subject.

## Component → store map

| Component | Store(s) | Action | Evidence |
|---|---|---|---|
| `identity_aliases` | `identity_aliases`, `identity_signal_observations` | hard delete (subject entities + the subject's `user_id` alias keys + unlinked `anonymous_id` aliases; a shared device's alias owned by another person stays) | rows deleted |
| `identity_subjects` | `identity_subjects` (incl. merge tombstones), `identity_clusters_v2`, `identity_clusters`, `entities`, `identity_entity_surfaces` (WO-15); `dsr_subject_index` rows for the subject's refs (run last, once every other plane has completed) | hard delete | rows deleted |
| `graph_edges` | `identity_edges`; graph-store edges incident to the subject's vertices, including the tenant's user vertex `{tenant}:user:{user_id}` and the reported-party vertices `entity:human:<ref>` and `agent:<ref>` (trading observability, derivatives accounts; these shared ids get only their tenant's edges revoked, never a tombstone) | hard delete; governed soft-revoke via `GraphMutationGateway` (`edge_tombstoned`); the subject's own vertices tombstoned (`node_tombstoned`, personal properties blanked); every graph history checkpoint for the tenant deleted (raw replay snapshots, rebuilt from the ledger) | rows deleted + edges revoked + vertices tombstoned + `graph_history_checkpoints_deleted` |
| `profile360_snapshots` | `profiles` (row id `{tenant}:{user_id}`), `behavior_profiles`, `journey_chains` | hard delete | rows deleted |
| `feature_rows` | lake Gold `gold_*` per-entity rows (semantic Gold excluded); ML feature cache | hard delete; cache drop | rows deleted; `artifacts_impacted` = cache keys |
| `training_datasets` | none in the backend (offline `services/ml` parquet) | assessment via `dsr_artifact_index` | `records_impacted` = training-eligible Gold rows erased; `requires_retrain` when any; indexed dataset → `requires_manual_review` |
| `model_artifacts` | none in the backend (artifact root is offline) | assessment via `dsr_artifact_index` | indexed model → `requires_manual_review` + `requires_retrain` |
| `prediction_drift_buffers` | `/v1/ml/predict` prediction cache per (model, entity) | exact key + `:`-delimited versioned prefix drop | keys deleted |
| `exports` | `export_artifacts` (non-audit) whose decoded rows contain a subject identifier; Data Exchange egress mirrors | content purged (checksummed tombstone kept); mirror object deleted + envelope tombstoned | `artifacts_impacted` = artifacts purged; `records_impacted` = mirrors |
| `audit_exports` | `export_artifacts` of type `audit_log` | content purged; the audit ledger itself is `preserve` | artifacts purged |
| `cached_tenant_views` | tenant graph query/facet/replay caches, analytics query cache, subject profile + consent caches | tenant-prefix / exact-key drop | keys deleted |
| `replay_bundles` | `event_envelopes` (+ process hot cache) | hard delete | rows deleted |
| `reward_decisions` | `reward_eligibility_decisions` | retained (`legal` / `preserve`) | `skipped_legal_hold`, retained count, policy pointer |
| `connector_derived_records` | `comms_provider_identities`; `source_identities` + `identity_claims`; `identity_pending_reviews` naming those source identities (identify side, candidate list or evidence) and `provider_identity_evidence_anchors` on them, erased before the source identities; `stablecoin_identity_links` of the subject's entities | tombstone (identifiers cleared, `resolution_status: erased`); hard delete | rows affected, per store in the receipt detail |
| `financial_value_snapshots` | `derivatives_pnl_snapshots` of the subject's trading accounts | hard delete | rows deleted; `artifacts_impacted` = accounts |
| `silver_facts` | every `silver_*` and projector fact table, via the Silver writer's introspected schemas (typed columns and lake JSONB `data`), and facts of another person's event that name the subject in its properties, for example as subject or participant of a financial feed report, signer, payer or approver (`shared/privacy/named_people.py`); semantic memory records are erased by the semantic handler | hard delete | rows deleted |
| `bronze_events` | `bronze_sdk_events` (+ externalized objects), `event_outbox`, including events of another person that name the subject; the erasure fence refuses such an event if it is sent or replayed later | chain-preserving tombstone + re-pack; payload redaction | rows affected |
| `web3_observations` | `web3_observations` | exact subject-ref match in tenant-owned structured fields / payload; hard delete, legal hold respected | rows deleted |
| `x402_commerce` | commerce challenges, approvals, approval decisions, policies, authorizations, receipts, settlements, entitlements, grants, fulfillments, budget policies | hard delete subject-referenced rows; receipts of pending payments are also deleted when their reported agent is the subject; approval decisions are also deleted when their approval is erased or their authenticated `decided_by` is the subject; per-resource legal holds respected | rows deleted by store |
| `journey_handoffs` | cross-device journey handoff rows (source and destination anonymous IDs, token hash only) | hard delete rows where the request `anonymous_id` is either end; a user-id-only request locates nothing, so those rows are bounded by the 90-day `journey_handoff_sweep` | rows deleted by store |
| `risk_poisoning_evidence` | `risk_poisoning_evidence` | hard delete exact tenant rows whose subject or source ID equals a subject ref; legal holds respected | rows deleted |
| `risk_intervention_records` | `risk_intervention_records` | hard delete exact tenant rows whose subject or actor ID equals a subject ref; legal holds respected | rows deleted |
| `social_relationship_evidence_events` | `social_relationship_evidence_events` | hard delete exact tenant assertions naming the subject as the indexed subject, source, target, a path participant, or the authenticated actor; legal holds respected | rows deleted |
| `agent_lineage_projection` | `principal_agent_lineage`, `principal_agent_lineage_summary`, `principal_agent_lineage_clusters`, `agent_lineage_nodes`, `agent_lineage_restatements`, `agent_lineage_runs`, `agent_lineage_fold_checkpoints` (and the checkpoint object), `agent_lineage_principal_bindings` (including signed-in user identity bindings, matched on `claim_ref`), `agent_lineage_adjudications`, `agent_lineage_calibration_labels`, `agent_lineage_investigations` (Kyber cases about the subject as principal or naming it among a hypothesis's sample agents), `agent_suspicious_activity_findings` (WO-13 findings about the subject as principal or naming it as an observed or acting agent), `delegations`, fan-out `risk_signals` | hard delete rows naming a subject ref as principal, agent, grantor or grantee; action-trail runs executed by the subject or whose parent run belongs to it are deleted, and the subject is removed from other runs' spawned-agent lists; the tenant's persisted fold checkpoint is deleted (it holds subject references); `agent_configs` rows owned by the subject keep the agent but lose the owner. Legal holds are checked on each affected row's id and counterparty, and on the subject's refs against every table named here, and any hold skips the plane. `agent_configs` rows naming the subject as the agent are deleted, and `asserted_by_entity_id` and `revoked_by_entity_id` are cleared on rows that stay. The erase bumps `agent_lineage_tenant_state`, so every worker discards its older fold and an in-flight write fails and rebuilds from erased evidence. A full rebuild then runs in the same step, removing derived copies such as parent and root references and cluster labels. The `active_for` delegation cache is invalidated for each affected grantee. `Delegation` graph vertices projected from deleted grants are tombstoned with their parties blanked and their edges revoked | rows deleted across the tables |
| `pattern_discovery` | `discovered_patterns`, `pattern_discovery_runs`, `pattern_viewer_state` | redact exact subject refs (`user:`, `anon:`, `entity:`, `agent:`, `agent_ref:`, `session:` keys or the bare id) from affected entities, evidence details, review history and promotion outcomes, re-derive the evidence fingerprint; patterns left with fewer than two affected entities, run records listing a redacted pattern, and the subject's own viewer last-seen rows are hard deleted. A legal hold on `discovered_patterns` for any subject ref skips the plane. Learned agent contact pairs in `pattern_discovery_baselines` (`agent_peer_pairs`) with the subject at either end (`agent:` or `agent_ref:`) are removed; the rest of the baseline and `pattern_feedback` carry no subject key | patterns redacted + patterns deleted + runs deleted + baseline peer pairs removed |
| `venue_account_links` | `venue_account_links` | for every link row whose `subject_id` is one of the subject refs (wallet-proof, read-only key, OAuth and tenant-push links alike): revoke the link's data-rights grant (no further raw admission for the account), delete its stored credential and close its provider connection, then hard delete the rows. Links hold no secret themselves; wallet links cite ownership evidence, which keeps its own erasure path. An active legal hold on `venue_account_links` for any subject ref skips the plane with `skipped_legal_hold`. The venue's own public account activity is not Aether-held data and is not touched | rows deleted |
| `propagation_runs` | `propagation_runs` | hard delete every saved propagation run that names the subject (as adopter, seed, path end, hop, or coordination member). A run is deleted whole, not redacted, because its metrics and classification were computed with that subject. An active legal hold on `propagation_runs` for any subject ref skips the plane with `skipped_legal_hold` | rows deleted |
| `semantic_facts` | `semantic_facts` | hard delete every canonical semantic fact the subject performed, was acted for (agent on behalf of the subject), or that was about the subject as the object. Facts are derived from Bronze through the U4 normalizers, so the Bronze plane erases their source and a backfill cannot restore them. An active legal hold on `semantic_facts` for any subject ref skips the plane with `skipped_legal_hold` | rows deleted |
| `agentic_observability_records` | `obs_agent_inboxes`, `obs_agent_messages`, `obs_agent_attachments`, `obs_extracted_entities`, `obs_external_accounts` (+ `obs_agent_budgets`), `obs_external_brokerages` (+ `obs_portfolio_snapshots`), `obs_x402_interactions` and every x402 lifecycle table, `trading_observations` (WO-18) | hard delete rows whose agent, sender, recipient, extracted value, signer, or trading actor, principal or owner is an exact subject ref (an agent subject's source refs included), then every row linked to them (inbox → messages → attachments → extracted entities; interaction → challenges, requirements, signatures, verifications, settlements, resource access). Identity is not inferred from an agent the subject owns | rows deleted per table |
| `financial_holdings_records` | `cd_accounts` owned by the subject and their `cd_positions`, `cd_orders`, `cd_executions`, `cd_balances`, `cd_cash_movements`; `cd_business_events`, `cd_identity_links`, `rwa_holders`; `financial_connections` whose `subject_id` equals a subject ref | hard delete, with each connection's stored key removed first; `cd_compliance_actions` are legal retention and stay | rows deleted per table; `requires_recompute` when any |
| `agent_correlation_records` | `agent_correlation_observations` naming the subject anywhere in the stored observation, and their `agent_correlation_keys` and origin records (`agent_origin_records`); any origin record naming the subject anywhere in its stored record, such as a `claimed_user`; `agent_origin_account_mappings` whose `principal_entity_id` is the subject, and every origin record bound through one (`account_mapping_ref`) | hard delete; `agent_correlation_verdicts` are legal retention and stay | rows deleted per table |
| `agent_communication_records` | `agent_communication_observations` naming the subject anywhere in the stored row (sender, recipients, or a resolved canonical Agent), and each one's captured body in `agent_communication_payloads`; every cached translation in `agent_communication_translations` that any of those observations used; every interpretation in `agent_communication_interpretations` that cites one of them; and the tenant's analysis snapshot in `agent_communication_analyses` when it cites one of them. `agent_communication_graph_edges` claim rows hold only a hashed edge key and need no erasure | hard delete; another tenant's rows are never touched | rows deleted per table |
| `agent_session_records` | `agent_session_records` whose `person_id` (the person who imported the session) equals a subject ref | hard delete; another tenant's rows are never touched; legal holds respected. `agent_session_erasures` keeps the hashed ID of each erased session, with no person or content, so the same file cannot be imported again | rows deleted |
| `agent_case_files` | `agent_case_files` whose `person_ref` (the person the agent worked for) equals a subject ref; `agent_case_file_releases` to an address that equals a subject ref | the person's ID and salt are removed and the file is marked `person_erased_at`, which ends every earlier release of it; the sealed text holds only a salted hash of the person, so it stays and its seal still checks. A release to an erased address is deleted. Who sealed or released a file is only in the audit log. An active legal hold for any subject ref on either table skips the plane with `skipped_legal_hold` | rows changed or deleted |
| `agent_world_recipes` | `agent_world_recipes` whose `option`, `agent` or `rule` equals a subject ref | the saved question is deleted. Who saved it is not recorded. An active legal hold on the table for any subject ref, or for another ID in one of those rows, skips the plane with `skipped_legal_hold` | rows deleted |
| `ai_visibility_records` | `ai_visibility_question_sets`, `ai_visibility_answers` | remove every mined buyer question whose `source_ref` is one of the subject refs from every question set of the tenant (the question text is already redacted at mining time), and delete every stored answer that copied such a question; scores, fixes, site checks, source snapshots, harness runs and the budget ledger hold no subject data. An active legal hold on `ai_visibility_question_sets` for any subject ref skips the plane with `skipped_legal_hold`. Tenant offboarding deletes every `ai_visibility_*` table | questions removed |
| `work_evidence_records` | `work_evidence_cases`, `work_evidence_verdicts`, `work_evidence_case_events`, `work_evidence_grants`, `work_evidence_disclosures`, `work_evidence_marketplace_tasks`, `work_evidence_economic_records`, `work_evidence_economic_snapshots` | replace every exact subject ref (and the subject's user id in its `user:<id>` form, as annotating reviewers and disclosure authorizers are recorded) in a person field (case sponsor and requester, verdict reviewer, case-event actor, grantor, disclosure authorizer, and a marketplace task's creator, signing, payout and settlement payer wallets) with `[erased]`, drop the free-text note of a verdict whose reviewer is erased, and mark the row `subject_erased`; every stored revision of an economic record is rewritten the same way, a later report cannot bring the reference back, and a kept result that used one is emptied; the case, its attempts, costs and the case meter hold no person data and stay countable. An active legal hold for any subject ref on any table the plane rewrites (cases, verdicts, case events, grants, disclosures, marketplace tasks, economic records and snapshots) skips the whole plane with `skipped_legal_hold`. Tenant offboarding deletes every `work_evidence_*` table | rows scrubbed |
| `intelligence_subject_findings` | `risk_assessments`, `risk_signals` (every source, not only fan-out), `recommendations` with their `recommendation_feedback`, `outcome_observations`; `fraud_hypotheses`, `fleet_hypotheses`, `exploration_result_snapshots`, `external_outcome_events` naming the subject anywhere | hard delete; an aggregate record naming the subject is deleted whole, because it was computed with that subject | rows deleted per table; `requires_recompute` when any |
| `activity_session_episodes` | episode store (`activity_session` episodes with subject `user:<id>`), `episode_session_index`, `episode_source_event_index`, `episode_conversion_outcome_index` | hard delete the subject's person-session episodes (found through the session index and by subject, so an unindexed one still goes), their `(person, session)` index rows, the source-event index rows pointing at them, and every conversion index row that links one of those episodes; other subjects' and other kinds' episodes stay. An active legal hold on any of `episode_session_index`, `episode_source_event_index` or `episode_conversion_outcome_index` (resource-wide or covering any subject ref) skips the whole plane with `skipped_legal_hold` | rows deleted per store |
| `subject_computed_results` | `computed_results`, `computation_restatements` | hard delete every computed result whose subject is `entity:<id>` for one of the subject's entity refs (active and superseded, such as the commerce value producer's gross, refunds and net), and the restatement rows naming them; other subjects and other tenants stay. An active legal hold on `computed_results` for any subject ref skips the plane with `skipped_legal_hold` | rows deleted per table |
| `subject_app_state` | `noesis_conversations`, `rewards`, `viewer_temporal_preferences` | hard delete the subject's stored Noesis conversations (nothing writes this table today; live conversations are cache entries this component does not delete, and their turns expire after an hour without use) (by the `principal_id` that started them), any conversation naming a subject ref exactly anywhere or as a whole token in a message (`user-7.` and `user-7:` match; `user-77`, `user-7.5` and `user-7:x` do not), reward rows naming a subject ref anywhere, and the subject's own display preferences; other subjects' rows and other tenants stay. An active legal hold on any of the three tables for any subject ref skips the plane with `skipped_legal_hold` | rows deleted per table |
| `audit_subject_pseudonyms` | `consent_audit_log`, `identity_decision_evidence` | **exempt from deletion** (legal retention, `delete_behavior: preserve` / `tombstone`): the rows stay, and every subject ref in a person field (`entity_id`, `executed_by`, `reviewed_by`; `entity_id`, `subject_entity_id`, `operator_id`) is replaced with `erased:` plus a keyed HMAC-SHA256 pseudonym scoped to the tenant, so one subject keeps one pseudonym across the trail and the original cannot be recovered; actions, times, hashes and other people stay, and the row records `subject_pseudonymized_at`. Running it again changes nothing. An active legal hold on either table for any subject ref skips the plane with `skipped_legal_hold`, keeping the rows as recorded | rows pseudonymized per table |

Matching in exports is exact-value (a short id never matches as a substring);
an artifact that cannot be decoded is purged conservatively because it is a
regenerable, 7-day derived copy. The value-semantics snapshot stores
(`value_valuation_snapshots`, `value_rollup_snapshots`,
`value_price_snapshots`, `valuation_snapshots`,
`stablecoin_valuation_snapshots`) record asset and metric valuations with no
subject key; `test_value_snapshot_stores_carry_no_subject_key` pins that. `source_inventory_snapshots` lists a workspace's sources by connection and account id, without labels or a person's name or id; it is erased with the workspace and otherwise after 400 days. `collector_health` holds the newest statement of each collector stream (names, times, state words and counts, no rows, record ids or error texts); it names no person, so it has no DSR component, and it is erased with the workspace. The agent behavior snapshot store (`agent_behavior_snapshots`) is likewise a derived, rebuildable cache: it holds aggregated rates and Silver event ids keyed by tenant, source-reported agent ref and window, with no payloads or person identifiers. It has no DSR component of its own; erasing the underlying Silver facts is followed by recomputation, and a signed-in tenant admin can delete the rows with `DELETE /v1/agent/agents/{agent_ref}/behavior/snapshots`. The behavior job's place in the rotation (`agent_behavior_rotation`) is one platform row with the last tenant and source-reported agent ref; it names no person, is replaced after each agent, and has no DSR component. The source reliability stores (`source_ingestion_outcomes`, `source_reliability_evaluations`) are keyed by tenant, rights-admitted provider source and canonical event id and hold only outcome labels, rejection reason codes and counts, no payloads or person identifiers, so they have no DSR component; the Risk360 signal and assessment they produce likewise name the source subject, not a person. The journey stage definition store (`journey_stage_definitions`) holds only a tenant's declared stage taxonomy (stage ids, names, activity types and source roles) and the declaring API principal; it names no end user, so it has no DSR component. Silver
tables owned by another component are excluded from `silver_facts`:
`silver_campaign_touchpoint_facts` and `canonical_conversions`
(`attribution_records`). The semantic handler owns and hard-deletes
`silver_semantic_observations`, `semantic_memory_records`, entity mentions,
subject links, claims, shadow divergences, sentiment observations, Gold
semantic/sentiment state, and review-queue rows; its returned per-table counts
feed the DSR component receipt.

Deliberately **not** erased (storage policy `preserve`, the lawful audit trail):
`identity_merge_events`, `identity_split_events`, `identity_resolution_audit`,
the graph mutation ledger / fact versions, and the audit ledger.

The identity plane also tombstones the subject's own graph vertices through
`GraphMutationGateway` (`node_tombstoned`, reason `dsr_erasure`). The tombstone,
and every erasure edge revocation, is ledgered in every rollout mode (some
writers ledger personal data even while the global gateway mode is `off`). The
plane verifies that the tombstone row was recorded and fails, so the job retries,
when it was not; a retry repairs a vertex blanked by an earlier unrecorded run.
Delegation vertex tombstones are verified the same way, before the grant rows
that let a retry find them are deleted. Personal
properties are blanked by name; structural ones (ids, type, times) stay. The
preserved ledger still holds earlier versions, but `graph_history_replay` reads
the tombstones and serves every reconstruction of an erased aggregate as
**structure only**. History shows that the vertex, edge or mutation existed,
never its since-erased payload (`docs/architecture/GRAPH-HISTORY.md`).

## Bronze: erasure that keeps the truth chain verifiable

`bronze_sdk_events` rows carry a per-tenant SHA-256 chain (LEDGER M2): each
`integrity_hash` folds `(tenant_id, event_id, schema_version, event_type,
event_timestamp, payload_hash)` with the previous row's hash. None of those
fields identifies the subject, and the payload enters only through its
`payload_hash` digest. So erasure **tombstones** a chained row — payload `{}`,
`user_id` / `anonymous_id` / `entity_id` / `session_id` cleared, `tombstoned`
stamp — and keeps every hashed field and backlink.
`StorageLifecycle.dsr_erase_subject` applies this to every chained row even
though the `bronze_sdk_events` policy says `hard_delete` (a hard delete would
break the chain and read as a regression); pre-cutover rows without an
`integrity_hash` still follow the policy. Externalized payloads are re-packed
without the subject. `chain_verifier.verify_tenant_chain` passes after the
erasure and the row count never regresses. An active legal hold on any of the
subject's identifiers blocks the whole plane with no mutation and marks
`skipped_legal_hold` with the hold id.

`event_outbox` rows are chained the same way (their hash covers
`payload_hash`, not the payload): the subject's rows get payload `{}` and a row
not yet published moves to `dead_letter` (`last_error: dsr_erased`) so the
relay never publishes it. The outbox chain still verifies.

## Open decisions

- The outbox chain hashes `partition_key`, which for SDK events is the raw
  `user_id` or `anonymous_id`. It cannot be cleared without breaking the chain;
  closing it needs either a keyed pseudonymous partition key at write time or
  an erasure attestation the verifier honours.
- `payload_hash` (a digest of the erased payload) is retained as the chain's
  integrity marker.
- The graph backends have no property-drop primitive, so a tombstoned
  vertex's personal properties are blanked to null by name. The keys remain.
- `reward_action_payloads`, ClickHouse Bronze projections, and Data Exchange
  ingress import files are not yet covered.
- `rewards` has no writer under `services/api`; `subject_app_state` erases its
  rows by any exact subject reference, whatever the writer's schema. Noesis
  conversations created before `principal_id` was recorded are found only when
  they name the subject exactly or as a whole token. Consent revocation (as
  opposed to erasure) invalidates none of the five former `FLAG` stores
  (`requires_consent_invalidation: false`).
- Time-based retention (the storage lifecycle sweep, not DSR erasure) can be
  checked against the retention authority under `RIGHTS_RETENTION_ROLLOUT`
  (`off` default, staging `shadow`): the decision is recorded beside each
  sweep scope and, only in `enforce`, a removal it does not allow is skipped.
  Stored events are decided per source and event retention class, so a running
  `financial_7y` window keeps its events.
  DSR erasure is unaffected by this gate; legal holds block it as before.
- The ML training pipeline does not yet record artifacts in
  `dsr_artifact_index`. Until it does, `training_datasets` and `model_artifacts`
  complete on the Gold training-eligibility evidence alone.
- x402 erasure matches direct requester/subject/holder identifiers, and the
  reported agent on the receipt of a pending payment. Wallet
  addresses and settlement proofs without a canonical subject reference remain
  governed by their existing transaction-retention and legal-hold policies;
  erasure does not infer identity from a wallet address.
- Risk poisoning evidence erasure matches only exact tenant-scoped subject and
  source IDs; linked evidence references are removed with the enclosing record.
- Social relationship evidence erasure removes the whole assertion when a
  subject appears in any participant or actor role. It does not infer identity
  from an unrelated assertion's source event or risk signal reference.

## Domain-module stores

The storage-policy gate discovers every `BaseRepository` store in
`services/api`. Each table whose policy marks subject data
(`requires_consent_invalidation: true`) is reached by a component above. The
four domain components are declared in
`services/api/governance/consent/domain_erasure.py`: per table, the record keys
that name a subject, its id fields and its child tables. A row matches only
when a field equals a subject reference exactly, scalar or list member; nested
matching is used only for aggregate records. Every lookup and delete binds the
tenant, rows are read to exhaustion before anything is deleted, and a legal
hold on any table of a component, for any subject reference, skips that
component.

Matching scans the tenant's rows of each table. That is acceptable for a
background DSR job, but its cost grows with the tenant's data in those domains.

`kyber_agent_keys`, `kyber_agent_actions` and `kyber_agent_grants` hold the
platform owner's decisions and are kept as legal evidence, so no component erases them. A requested change
may name a tenant or an id in its path or body; that copy stays with the decision.

Three policies were corrected while closing these gaps:
`agent_correlation_account_bindings` maps the tenant's own provider accounts
(configuration, not subject data), whereas an origin account mapping names a
person and is erased with them; `obs_trade_observations` stores no agent or
person (its intent link is never persisted); `cd_business_events` holds the
user or profile an event concerns and is now erased with the subject.
