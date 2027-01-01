---
title: PostgreSQL / Repository Subsystem
slug: data/postgres
section: architecture
visibility: P
audience: [dev-senior, architect, ops]
status: stable
since_version: 0.1.0
source_files:
  - services/api/repositories/repos.py
  - services/api/repositories/tenant_row_keys.py
  - services/api/repositories/lake.py
  - services/api/repositories/commerce_repos.py
  - services/api/actions/agent/user_agents.py
  - services/api/value/economic/ai_aggregation.py
  - services/api/intelligence/workflow/workflow360_provider.py
  - services/api/value/x402/commerce_store.py
  - services/api/intelligence/risk360/store.py
  - services/api/actions/agent_marketplace/identity_binding.py
  - services/api/alembic/versions/20261011_agent_deployment_identity_bindings.py
  - services/api/alembic/versions/20261011_agent_delegated_to_namespace.py
  - services/api/alembic/versions/20261022_execution_approval_decisions.py
  - services/api/alembic/versions/20261022_risk_poisoning_evidence.py
  - services/api/alembic/versions/20261024_risk_intervention_records.py
  - services/api/alembic/versions/20261030_agent_invocation_receipts.py
  - services/api/alembic/versions/20261030_model_governance_evaluations_approvals.py
  - services/api/alembic/versions/20261030_merge_authority_heads.py
  - services/api/alembic/versions/20261104_merge_value_behavior_heads.py
  - services/api/alembic/versions/20261124_agent_lineage_fold_checkpoints.py
  - services/api/alembic/versions/20261125_agent_lineage_runs.py
  - services/api/alembic/versions/20261126_delegations_jsonb_table.py
  - services/api/alembic/versions/20261127_agent_exec_dropped_columns.py
  - services/api/alembic/versions/20261128_ingestion_chain_tail_indexes.py
  - services/api/alembic/versions/20261129_semantic_facts.py
  - services/api/alembic/versions/20261130_agent_lineage_corrections.py
  - services/api/alembic/versions/20261201_spend_exchange_rate_nullable.py
  - services/api/alembic/versions/20261202_runtime_history_lineage_tables.py
  - services/api/alembic/versions/20261203_rights_projection_read_shadow.py
  - services/api/alembic/versions/20261204_graph_history_parity_status.py
  - services/api/alembic/versions/20261205_agent_lineage_fleet_investigations.py
  - services/api/actions/agent/invocation_receipts.py
  - services/api/intelligence/model_governance/evaluations.py
  - services/api/value/economic/attribution_model_validation.py
  - config/storage_policies.yaml
canonical_owner: backend@aether
estimated_read_minutes: 5
toc_depth: 3
reviewed_source_commits:
  - {'commit': '54eaac5d', 'reason': 'Reviewed the staging first-admin bootstrap change; repository and database behavior remain unchanged.'}
  - {'commit': '30d10ccb6', 'reason': 'Reviewed CSV import rights-lineage persistence. The body now documents the additive Bronze metadata and silver_import_facts JSONB refs/record IDs; other repository and database dispatch behavior is unchanged.'}
  - {'commit': 'fa28339e9', 'reason': 'Reviewed fa28339e9 and 9b7d55daa: Workflow360 rejects padded action-edge join identifiers and requires exact persisted Tool identity evidence; the database persistence model is unchanged. Added read and coverage behavior below.'}
  - {'commit': '9b7d55daa', 'reason': 'Reviewed exact Tool identity validation and incomplete Workflow360 action-read handling; no schema or repository persistence change.'}
  - {'commit': '1a34c58c', 'reason': 'Reviewed 5f221db1 and 1a34c58c: Profile360 slot freshness from per-tenant source watermarks (freshnessPolicy.slots in the projection registry, frame runtime evaluation) and watermark-advancing decorators on existing repository writes. Write semantics, return values and endpoints are unchanged; this document needs no other change.'}
  - {'commit': '90ee04bf', 'reason': 'Reviewed Codex fixes on 90ee04bf: chargeback buyer from the matched purchase, persisted adjustment on replay, conditional decision-id reservation, silver_journey_step_facts storage policy'}
source_hashes:
  "config/storage_policies.yaml": "sha256:846f333e7e2039da2749c156dbcd3b268157e440fb38acc8a06e35246c7d94e5"
  "services/api/actions/agent/invocation_receipts.py": "sha256:03396ce4fa7f262f12cc8acaa36805c8bd644e961e6e3423a45383327e991de2"
  "services/api/actions/agent/user_agents.py": "sha256:4f1239d86ba107dbbde4e0bea3f14bc7c2de427372a1d90064da4d6cc2fe3976"
  "services/api/actions/agent_marketplace/identity_binding.py": "sha256:1738b9c6391dc8890a6766e09ecd479c3b2b703933790200ba818d503e34dcca"
  "services/api/alembic/versions/20261011_agent_delegated_to_namespace.py": "sha256:446edfe924829cc75d627af169fb12c975f11f2ab13cf17b735ff14a8fed1c10"
  "services/api/alembic/versions/20261011_agent_deployment_identity_bindings.py": "sha256:ab8553556c2c9d6e0e46fe55899132946dcfef9c432b8aed72d394da8e5a3269"
  "services/api/alembic/versions/20261022_execution_approval_decisions.py": "sha256:6f3c2ff0235a78fd144f0b26bb76a36556c23a1bc5a8285e58588608e9fa7fb6"
  "services/api/alembic/versions/20261022_risk_poisoning_evidence.py": "sha256:6ec173f0cf27ea51b0538bf1276e1afc7058e40c882c07bed61de6f44a84bc72"
  "services/api/alembic/versions/20261024_risk_intervention_records.py": "sha256:f3fadd1672c15560cab018906246e307438035404f4fcbcb84c976cae9bdc3b7"
  "services/api/alembic/versions/20261030_agent_invocation_receipts.py": "sha256:fe1186d525ae2a2923dacccbbb1eae5a76f96407ed6243b85f2a94244e672537"
  "services/api/alembic/versions/20261030_merge_authority_heads.py": "sha256:62aa6a6049c5f58b668cb788c36529902541581944d4dc5593f15105a4e539f2"
  "services/api/alembic/versions/20261030_model_governance_evaluations_approvals.py": "sha256:bb313b4f28028cca340689dbd67154cd9c02810ba08d31c3a0b8a48a98a3e842"
  "services/api/alembic/versions/20261104_merge_value_behavior_heads.py": "sha256:1a84e8f75dfc529b50d8d82f4dc83de87fe5499c4370b2d2580b4f315e39d52c"
  "services/api/alembic/versions/20261124_agent_lineage_fold_checkpoints.py": "sha256:5d5b9ca33c9b3a6d3fc5446d22ad436de145d1cb5f5e5cc7208061955922d9fe"
  "services/api/alembic/versions/20261125_agent_lineage_runs.py": "sha256:afde1fd5a14463ec039862d13f4a88b714ef376d11c1fad26980bf7219ff0b38"
  "services/api/alembic/versions/20261126_delegations_jsonb_table.py": "sha256:a9b7d2e645a399af514532ed32de553afc52b1a327b820331b94818c2f564476"
  "services/api/alembic/versions/20261127_agent_exec_dropped_columns.py": "sha256:a81bfd342d090bd27244a4b182d3bdaed8d870be0c7cd5378ec9f7f5d980cff4"
  "services/api/alembic/versions/20261128_ingestion_chain_tail_indexes.py": "sha256:fa1e63ee1d0bdcc5491ab5951f2aeae31a60b31f714d9d0215de3e9f920d0a8c"
  "services/api/alembic/versions/20261129_semantic_facts.py": "sha256:60e4d50d41a05179bcc851d667eeb914a590855da2ad72487eb518ae91788150"
  "services/api/alembic/versions/20261130_agent_lineage_corrections.py": "sha256:0c3f713249ef6fabc9bae52ff2a0048a60b631919f9f0ece7793a9c9370781f5"
  "services/api/alembic/versions/20261201_spend_exchange_rate_nullable.py": "sha256:4701aa8d562f5cc8db50ed4a3fad9a66a55dec83a3df99f7318fb058ca1ec802"
  "services/api/alembic/versions/20261202_runtime_history_lineage_tables.py": "sha256:70eb8e44866029ead6f3fdd9bd8f2b0cb2f262d7276a0893d2bce13071aa4f21"
  "services/api/alembic/versions/20261203_rights_projection_read_shadow.py": "sha256:c8fdd5f92334b367ef8e77bd607c1d14d7d4c91d6376ed6ca87e8253727e3142"
  "services/api/alembic/versions/20261204_graph_history_parity_status.py": "sha256:bd7db75e0acb7b07a8e5fa8c9e7520501873e5bf7aea31826dfbe7afc76c7a40"
  "services/api/alembic/versions/20261205_agent_lineage_fleet_investigations.py": "sha256:48bac5ae22ee78641c75e12020add6784fa60b11658b35b4f3b6f73989597d73"
  "services/api/intelligence/model_governance/evaluations.py": "sha256:687b5fb2d1e263a4ed921a1e76a5e74c1462ff3f1905b7ca9e9cedc2b10d07e3"
  "services/api/intelligence/risk360/store.py": "sha256:722b5e112ca4126093ccbabb64c81dd209f4f213c61d0b8b436864aed4360894"
  "services/api/intelligence/workflow/workflow360_provider.py": "sha256:b0f6b3d0c5db8795d6016c4d106af0598699fad8cf8d9ca00e3951756d07fd14"
  "services/api/repositories/commerce_repos.py": "sha256:8c49d39ce010798b1bc1bd959d3845dddace8d33135c4f98c1d604eed120612e"
  "services/api/repositories/lake.py": "sha256:3d0b1519ee680daf4a5eb21dd5ec9361c1a1e9b0c5c424017536d14f570e9964"
  "services/api/repositories/repos.py": "sha256:f8487c964200d563bfd258b17742d2f91e1ff779c8db05f8bdcdb558fa7a3ea6"
  "services/api/repositories/tenant_row_keys.py": "sha256:e2da7b934edd8738e078817b9f01d52040624242f0f2d78c113bf76dc7fcf4e0"
  "services/api/value/economic/ai_aggregation.py": "sha256:1c9a65985225dc3c25bb5f628610390cde15271dc320c0af6e0a2bbedd98c82f"
  "services/api/value/economic/attribution_model_validation.py": "sha256:d2ea75981effed3f2aaba070ddcf29c9156acbab9a285a6601cb045a48774719"
  "services/api/value/x402/commerce_store.py": "sha256:3d8633f1f9d8c91b89634335b0fe9b1d10433d86d064d549b2830191315f0737"
---

# PostgreSQL / Repository Subsystem

## Architecture

All relational data is stored via the repository pattern in `repositories/repos.py`. Each service uses typed repository classes that abstract query logic.

**Backend selection:**
- `AETHER_ENV=local` → in-memory Python dicts
- `AETHER_ENV=staging/production` → PostgreSQL via `asyncpg`

## Schema

`support_case_subjects` stores immutable authenticated ticket and conversation
identities linked by a tenant/case/connection foreign key to `support_cases`.
Uniqueness binds the provider account and source subject, and separately the
account and source event, to prevent remapping or conflicting replay. Case
deletion cascades these metadata-only mappings. The storage policy uses standard
retention and hard deletion with legal-hold support; deployment requires the
`20261105_support_case_subjects` migration. A mapping is not proof of upstream
authorship or an independent business outcome.

All tables use a JSONB document model with auto-creation:

```sql
CREATE TABLE IF NOT EXISTS {table_name} (
    id TEXT PRIMARY KEY,
    data JSONB NOT NULL DEFAULT '{}',
    tenant_id TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_{table_name}_tenant
ON {table_name} (tenant_id);
```

Tables are created automatically on first access when no migration has
created them. Most tables are now owned by Alembic migrations; runtime
auto-creation is only a bootstrap fallback for a table that doesn't exist yet:

- `_ensure_table` runs under a per-table transaction-scoped advisory lock
  (`pg_advisory_xact_lock(hashtextextended('aether.base_repository.ensure_table:<table>', 0))`).
  Postgres `CREATE TABLE/INDEX IF NOT EXISTS` is not safe under concurrency:
  the API and each worker loop build their own repository instances, and they
  used to fail with `duplicate key value violates unique constraint
  "pg_class_relname_nsp_index"` on a fresh database.
- If the table already exists (for example `reward_delivery_jobs` from
  `20260828_reward_delivery_tables`), no DDL is issued. The table keeps the
  schema and indexes the migration gave it, and doesn't gain a duplicate
  runtime `idx_<table>_tenant` index.

### Explicit-column repositories

Repositories whose migration creates named columns instead of a `data` JSONB
column set `_jsonb_mode = False`. This applies to
`NotificationIntelligenceRepository`, `OperatorActionRepository`,
`TenantNotificationConfigRepository`, `UserNotificationChannelRepository`,
`SlackOAuthStateRepository`, and the ten identity-resolution stores in
`services/api/identity/identity/repository.py`. For these tables the repository reads the column
set and each column's `data_type` from `information_schema.columns` once per
table and caches it. Writes and filters are then bound to the migrated types:

- `find_many()` without `sort_by` orders by the repository's `_default_sort`.
  `notification_intelligence_events` has `detected_at` and no `created_at`, so
  it sorts by `detected_at`. If a caller asks for a sort column the table
  doesn't have, the query falls back to `_default_sort`.
- `insert()`/`update()` drop the `created_at`/`updated_at` stamps when the table
  has no such column.
- ISO-8601 strings for `timestamptz` columns are bound as aware UTC datetimes.
  This uses the lenient rule in `shared.temporal.instant.coerce_utc_lenient`.
- Only `json`/`jsonb` columns get a JSON cast. Array columns such as `text[]`
  receive the Python list.
- Boolean filters are bound as booleans.
- json/jsonb columns are decoded on read. `AnalyticsRepository.query_silver` and
  `query_silver_page` do the same for Silver fact tables. `before` starts a paged
  read at an instant, so newer facts are never read.
- A `None` for a `NOT NULL` column that has a server default is left out of
  the write, so the default or the existing value applies.
- `_payload_column` (optional) names a JSONB column that holds record keys the
  table has no column for. On read it is unpacked back into the flat record,
  and filters on those keys use `<payload>->>'key'`. Without it, an unknown key
  still fails loudly in Postgres.
- `_column_renames` (optional) maps a historical record key to the migrated
  column name. Reads expose both names.

## Tables

| Table | Repository Class | Used By |
|-------|-----------------|---------|
| `profiles` | `IdentityRepository` | Identity service |
| `events` | `AnalyticsRepository` | Analytics service, Profile 360 timeline — one row per processed SDK event, written by the `analytics_event_recorder` stream projector |
| `sessions` | `AnalyticsRepository` (rows with `record_type = analytics_session`), `SessionRepository` (fraud) | Analytics session rollup written by `analytics_event_recorder` (with the session's `user_id`, `anonymous_id`, valid IANA `device_timezone`, latest `platform` and `device_id`, and `automated_event_count`); fraud detectors read their own rows by `entity_id` |
| `campaigns` | `CampaignRepository` | Campaign service |
| `consent_records` | `ConsentRepository` | Consent service |
| `webhooks` | `WebhookRepository` | Notification service (legacy) |
| `alerts` | `AlertRepository` | Notification service (legacy) |
| `tenants` | `AdminRepository` | Admin service |
| `users` | `UserRepository` | Auth (email+password signup, OTP, SSO via Auth0) |
| `api_keys` | `APIKeyRepository` | Admin service |
| `first_admin_bootstrap` | `FirstAdminBootstrapRepository` | Durable staging first-admin claim (key hash + request binding; identical retries only) |
| `provider_usage` | `UsageMeter` | Provider gateway |
| `investigations` | `InvestigationRepository` | Investigation service |
| `agent_case_files` | `CaseFileRepository` | Sealed agent decisions: the exact text, its digest and, apart from it, the person |
| `agent_case_file_releases` | `CaseFileReleaseRepository` | Which named outside person may open a case file, and until when |
| `web3_campaign_policies` | `Web3PolicyRepository` | One row per tenant: the on-chain actions that count for its campaigns, the check interval and the last result |
| `financial_connections` | `FinancialConnectionRepository` | Accounts Aether reads for a tenant: provider, owner, progress and gaps per source. The key is in the credential store, never here |
| `source_inventory_snapshots` | `SourceSnapshotRepository` | The source inventory of one workspace on one day, without labels. Kept for 400 days, erased with the workspace |
| `collector_health` | `CollectorHealthRepository` | The newest statement of each collector stream the tenant runs: state, times and counts. Erased with the workspace |
| `agent_world_recipes` | `WorldRecipeRepository` | Saved Parallel Worlds questions and their period: no answer and no user ID |
| `governance_choice_people_rules` | `PeopleRuleRepository` | One row per tenant: how far Choice 360 may show people and the smallest group it may name |
| `governance_decisions` | `GovernanceRepository` | Governance service |
| `event_replay_jobs` | `EventReplayRepository` | Events replay worker |
| `event_envelopes` | `EventEnvelopeRepository` (rows keyed `{tenant}:{envelope id}`) | Events service |
| `providers` | `ProvidersRepository` | BYOK vault — encrypted channel credentials |
| `notification_intelligence_events` | `NotificationIntelligenceRepository` | Notification intelligence pipeline |
| `tenant_notification_configs` | `TenantNotificationConfigRepository` | Per-tenant notification routing config |
| `operator_actions` | `OperatorActionRepository` | Operator approve/suppress/escalate/annotate audit |
| `user_notification_channels` | `UserNotificationChannelRepository` | End-user Slack/Discord/Telegram/Webhook registrations |
| `slack_oauth_states` | `SlackOAuthStateRepository` | Slack OAuth 2.0 CSRF state nonces (10-min TTL) |
| `silver_journey_step_facts` | Silver writer (`JourneyLifecycleProjector`) | Journey lifecycle steps (started/paused/resumed/continued/completed/abandoned/checkpoint); `journey_abandoned` steps become Journey360 dropoffs. Storage policy: Postgres row, standard retention, hard delete, consent invalidation |
| `agent_executions` | `AgentExecutionRepository` | Per-execution reasoning, policy and workflow references; optional validated caller associations to journey intents or risk decisions record a request without proving dispatch |
| `commerce_approval_decisions` | `ApprovalDecisionsRepository` | Historical (pre-ADR-012) insert-once tenant-scoped x402 decision history with exact execution references and optional recorded human permission checks |
| `observed_approval_decisions` | shared key-value store (`actions.agent.observed_approvals`) | Tenant-reported approval decisions (`approval_resolved`), keyed `tenant:decision_id`, each naming its exact execution and source event; observation only, never an Aether approval |
| `risk_poisoning_evidence` | `RiskPoisoningEvidenceRepository` | Typed tenant-scoped risk evidence and append-only lifecycle/restatement history |
| `risk_intervention_records` | `RiskInterventionRepository` | Exact tenant/subject intervention decision and reported outcome records; the row alone does not prove action execution |
| `workflow_definition_revisions` | workflow definition authority | Immutable tenant-scoped revisions and idempotent content replay; persisted creation time is returned on replay. A bounded exact-tenant history read selects the highest revision created and effective by an `asOf` instant, with malformed or truncated history unknown. |
| `delegations` | `DelegationRepository` | Scoped, time-bound, revocable entity-to-entity delegations, always read from the table so that an ended grant stops at once. JSONB table owned by `20261126_delegations_jsonb_table`, with expression indexes on `(tenant_id, grantee_entity_id)` and `(tenant_id, grantor_entity_id)` |
| `actor_delegations` | none (unused) | The initial schema's actor-trust delegation table (uuid actors, `text[]` scope, signature), renamed from `delegations` by `20261126_delegations_jsonb_table` because it collided with `DelegationRepository`; rows, indexes and constraints are kept under `actor_` names |
| `payment_intents` | `PaymentIntentRepository` | Pre-execution economic decisions: quotes, retries, budget eval, authorizations, settlements — full intent-to-outcome chain, tenant-scoped; authorization and execution references are retained on the source row when explicitly supplied |
| `settlement_events` | `SettlementEventRepository` | Settlement attempts and terminal outcomes for PaymentIntent records, tenant-scoped |
| `economic_resources` | `EconomicResourceRepository` | Purchasable capabilities: inference, GPU compute, APIs, data, memory |
| `facilitators` | `FacilitatorRepository` | x402 facilitators, trust brokers, and authorization rails |
| `agent_economic_identities` | `AgentEconomicIdentityRepository` | Derived long-running economic identity per agent, keyed as `{tenant_id}:{agent_id}:economic_identity` |
| `agent_deployment_identity_bindings` | `AgentDeploymentIdentityBindingRepository` | Explicit tenant-admin binding from source namespace/reference to a same-tenant canonical Agent; uniquely scoped by tenant + namespace + source reference |
| `venue_account_links` | `VenueAccountLinkRepository` | Tenant subject to read-only venue account links (wallet proof, read-only key reference, OAuth reference, tenant push) with consent receipt and revocation state; no secret is stored; each link also carries its provider connection, source id, grant id and sync checkpoint; erased by the `venue_account_links` DSR plane |
| `agent_behavior_rotation` | `BehaviorRotationRepository` | One platform-owned row: the last tenant and agent ref the daily agent behavior job finished, with its turn, so the next pass continues there. Replaced only by the job that read the place it replaces |
| `observed_model_history` | `ObservedModelRepository` | What a public model listing (or a workspace's own) said about a model, one row per state with `valid_from` and `last_seen_at`. What a row says is never changed (only `last_seen_at` moves); a rename or removal adds a row. Model IDs, revisions, licences and file digests only; a row in the namespace `file:sha256` says which model revision lists a file |
| `propagation_runs` | `PropagationRunRepository` | Saved propagation runs: query, computed run, the grants of the fills used and a digest of the linked population (for staleness), and the subjects the run names; erased whole by the `propagation_runs` DSR plane when it names the subject |
| `ai_visibility_question_sets`, `ai_visibility_brand_facts`, `ai_visibility_probe_runs`, `ai_visibility_answers`, `ai_visibility_site_checks`, `ai_visibility_source_snapshots`, `ai_visibility_fixes`, `ai_visibility_harness_runs`, `ai_visibility_budget_ledger` | `intelligence/ai_visibility/store.py` repositories | AI visibility (WO-16): question sets (consented, redacted mined questions), the tenant's facts, probe runs (scheduled runs admitted once per cadence period by an atomic insert), engine answers with their analysis, site checks, read-only source snapshots (no secrets; credentials live in the broker), drafted fixes, harness runs and the per-tenant monthly budget ledger (answers and spend reserved at run admission by compare-and-set, released when the run finishes). All erased by the `ai_visibility_records` DSR component; a mined question is removed from its set by a revision-checked write, re-read and retried if the set changed meanwhile, and the component fails (so the job retries) rather than report success if it keeps changing |
| `work_evidence_cases`, `work_evidence_grants`, `work_evidence_attempts`, `work_evidence_verdicts`, `work_evidence_case_events`, `work_evidence_costs`, `work_evidence_disclosures`, `work_evidence_marketplace_tasks`, `work_evidence_case_meter` | `intelligence/work_evidence/store.py` repositories | Work evidence (WO-17, ADR-014): payment-exception cases and their revisions, grants observed in the tenant's identity system, agent attempts with their actions, verdicts from the case tool or Aether annotations, case-tool timestamps, reported costs, authorized disclosures, read-only marketplace task snapshots, and the once-per-revision case meter. Row ids are scoped to the tenant; person references are scrubbed by the `work_evidence_records` DSR component |
| `work_evidence_economic_records`, `work_evidence_economic_snapshots` | `intelligence/work_evidence/economics/store.py` repositories | Agent economics (WO-17): append-only revisions of twelve reported record kinds (mandates, account roles, orders, amounts, coverage, balances, commitments, route legs, groups, data rights, decisions, moves) and of the reviews Aether writes when a person opens or closes one, each with the time it was learned, and results a tenant kept with the exact revisions they used. A withdrawal empties the record and every kept result that used it. Person references are scrubbed by the `work_evidence_records` DSR component; records past a tenant's own retention right are deleted by the daily retention worker |
| `trading_observations`, `trading_intake_stats`, `trading_platform_label_snapshots`, `trading_platform_label_grants`, `trading_platform_label_feeds`, `trading_platform_tenant_registry` | `connectors/external_account_observability/trading_service.py`, `connectors/dune_feeder/platform_labels.py` repositories | Trading observability (WO-18, ADR-015): reported trading observations keyed by a digest (duplicate or conflict on replay), per-source daily intake counters, and the tenant's Dune and Olympus label snapshots, grants, feed schedules and tenant registry rows. Observations naming a subject as actor, principal or owner are erased by the `agentic_observability_records` DSR component; the other tables hold no personal data |

The risk evidence and intervention migrations index immutable tenant and subject
expressions. Chronological repository reads cast the recorded JSON timestamp at
query time; PostgreSQL does not permit that timezone-dependent cast in an index
expression. A successful migration is schema evidence, while intervention
execution and independent outcome verification remain separate authorities.

**Agent deployment identity bindings:** The additive
`20261011_agent_deployment_identity_bindings` migration creates the durable
binding store and its tenant/namespace/source-reference uniqueness guard. Each
binding records the canonical Agent ID and explicit `tenant_admin_explicit`
authority. The identity-binding service revalidates tenant ownership and the
current deployment source reference before returning a match; missing,
ambiguous, stale, or cross-tenant rows are unresolved. A follow-on migration adds the nullable
`delegated_to_namespace` column to `silver_agent_execution_facts`, so target
source references retain their own declared namespace and cannot inherit the
actor's namespace. These migration files are authored in the branch; this page
does not claim that either has been applied.

**Tenant isolation enforcement:** The following repository methods require an explicit `tenant_id` argument (no default) — callers must always pass the tenant from request context:
- `AgentExecutionRepository.list_for_agent(agent_id, tenant_id)`
- `PaymentIntentRepository.list_for_agent(agent_id, tenant_id)`
- `SettlementEventRepository.list_for_agent(agent_id, tenant_id)`
- `SettlementEventRepository.list_for_intent(intent_id, tenant_id)`
- `DelegationRepository.active_for(grantee_entity_id, tenant_id)`
- `DelegationRepository.history_for(grantee_entity_id, tenant_id)` (every grant, including expired and revoked, for judging historical actions)

These list methods return newest first by the instant in `occurred_at`
(`instant_sort_key`), so timestamps written with different UTC offsets order
correctly.

`EntityRepository.find_many_for_tenant_entity_ids(tenant_id, entity_ids)` is a
bounded exact lookup used to resolve Agent360 delegation parties. It filters
by the requested tenant and exact canonical entity IDs; duplicate or
truncated results are not selected as canonical. `AgentExecutionRepository`
holds execution rows written before ADR-012 retired Aether-side admission; no
route writes new rows. Those rows retain the initiating principal ID supplied by
the authenticated server-side execution path so it remains distinct from the agent and source
actor claims. It persists `workflow_run_id` and `workflow_run_invocation_ids`
when canonical tenant-scoped invocation facts with the same agent and an exact
`action_id` equal to the stable execution ID resolve to one unambiguous run.
The run-linked lifecycle and invocation-link writers update a row only through
`AgentExecutionRepository.record_if_unchanged`, a conditional replace on the
row's `revision` (or `updated_at` for a row written before revisions); a writer
that loses re-reads and recomputes, so a stale write cannot overwrite a newer
status, end time or failure evidence.
Workflow360 revalidates the tenant, run, agent, action, and invocation IDs
before exposing an execution as a workflow step; absent or ambiguous links stay
unknown. An optional `workflow_definition_link` records a caller-reported
definition ID, revision, digest, and evidence only after the authenticated
execution path confirms one exact run link, complete bounded definition history
at the validation time, and an active revision that names the Agent in a step.
Workflow360 rechecks the persisted link against the same tenant/run execution
and definition authorities before showing a degraded association summary. The
reference does not prove that a declared trigger or step executed. It also
resolves a stored `triggered_by_event_id` only when the exact
tenant-scoped analytics event exists. This exposes the recorded reference with
event and execution evidence; it does not establish event-to-run causality or
complete trigger coverage. If the event reader reports unavailable or not-read,
rows supplied alongside that state are ignored and the slot stays degraded or
unknown. These fields use the existing JSONB record and require no migration.
Workflow360 additionally follows only `outcome_id`
references on the exact tenant/run invocation facts to
`OutcomeTruthStore.get(tenant_id, outcome_id)`. It validates the canonical
outcome scope and evidence, carries the invocation IDs as association lineage,
and does not infer run causality; the outcome store's feature flag gates the
read. The section cites that store as the registered `outcome_facts`
authority and is available only when every referenced outcome resolves.
Policy and freshness remain unknown.

Workflow360's observed-actions projection reads bounded tenant graph edges
joined to the admitted execution IDs. Tenant, execution, source-event, and
Tool identifiers must be canonical and unpadded, and a resolved Tool vertex
must match its exact persisted identity evidence. Invalid edges are omitted
and mark coverage incomplete. If a bounded or scope-incomplete read still has
valid edges, the projection reports degraded partial coverage; with no
admissible edges it reports unknown. This read records tool-call edges only;
it does not establish action authority, tool completion, or external effect.
The approved-resource subread separately reports availability, completeness,
and truncation; reads over its row limit expose no resource rows. An explicit
`executionReceipt` remains unknown because no server-owned receipt is written
at the actual tool or resource invocation boundary.

### Analytics event store

`AnalyticsRepository` reads the `events` and `sessions` tables; the
`analytics_event_recorder` projector (`services/api/ingestion/ingestion/workers.py`, on the
`stream-ingestion-projection` consumer) is their only production writer.

- **Row identity:** `analytics_event_record_id(tenant_id, event_id)` and
  `analytics_session_record_id(tenant_id, session_id)` are tenant-scoped
  SHA-256 digests. `record_processed_event` inserts the event with
  `ON CONFLICT DO NOTHING` and, in the same transaction and only for a new
  row, upserts the session rollup (`first_seen_at`, `last_seen_at`,
  `event_count`, `page_views` = `page` / `screen` events,
  `automated_event_count` = events whose actor block is `automated`,
  `unknown_actor_event_count` = events claiming an agent the registry did not
  validate, and `person_first_seen_at` / `person_last_seen_at` /
  `person_device_timezone` from the events that are neither), so
  at-least-once redelivery changes nothing.
- **Event row:** `tenant_id`, `event_id`, `event_type`, `event_family`,
  `session_id`, `anonymous_id`, `user_id`, `occurred_at` / `received_at`
  (fixed-width UTC `YYYY-MM-DDTHH:MM:SS.ffffffZ`), `schema_version`, `source`
  a scalar, PII-filtered `properties` subset, the server-derived `automation`
  class (top level, so a read filters on it in the query) and `actor`
  block (`shared.activity.actor`: performer, principal, execution identity,
  automation class). SDK `context` is never stored; a client's agent claim
  appears only under `actor.sourceReported`, as allowlisted identity fields
  filtered like event properties (no emails, IPs or URL query strings).
- **Queries:** `query_events(tenant_id, params, limit)` always binds the
  request tenant (a `tenant_id` in `params` is ignored; an empty tenant returns
  nothing), matches `event_type` / `user_id` / `session_id` / ... by equality,
  and accepts `canonical_entity_id` to resolve event IDs through identity
  observations and reverse merge lineage. This exposes anonymous history on
  the current canonical profile without rewriting the event row. It bounds
  `occurred_at` with `start_date` / `end_date` (inclusive; a
  date-only bound covers the whole day). `limit` is never a row predicate.
  Non-empty results are cached for up to 5 minutes under the tenant's query
  generation (`CacheKey.analytics_query_generation`), a token folded into every
  cached key. Each newly recorded event (and `record_event`) replaces the
  token after its write commits; the identity worker also retires the token
  after assigning event ownership. The next read misses and sees the event or
  updated identity mapping; old entries age out under their TTL. The replacement is
  best-effort (a cache outage never fails a committed write; staleness is then
  TTL-bounded), and a missing token reads as `"0"`, never as a token a write
  issued. Concurrent identical misses in one process share a single store read.
  Empty results are never cached.
- **Session rollups:** `query_sessions(tenant_id, params, limit)` reads the
  tenant's analytics `sessions` rollups (never fraud rows), most recently
  active first, filtered by `session_id` / `user_id` / `anonymous_id`, and adds
  the derived `duration` in seconds. It backs the `sessions` root of
  `POST /v1/analytics/graphql` and is not cached.
- **Dashboard summary:** `dashboard_summary(tenant_id)` runs two aggregate
  statements over the tenant's `events` rows processed in the last 24 hours
  (`created_at` window, bounded by the `tenant_id` index) for `total_events`,
  `unique_users` (distinct `user_id`, else `anonymous_id`) and the ten most
  frequent `top_event_types`, plus one count of analytics sessions updated in
  the window for `total_sessions`. `tenant_id=None` summarises all tenants
  (Kyber cross-tenant scope).
- **DSR erasure:** `erase_subject(tenant_id, user_id, anonymous_id=None)`
  backs the `analytics_events` DSR propagation component, run by the
  `consent.erasure` job for `POST /v1/consent/dsr` erasure requests (the
  request's optional `anonymous_id` is passed through). In one transaction and
  always within the requesting tenant it hard-deletes (the tenant-erasure
  semantics for these tables) every `events` row whose `user_id` or
  `anonymous_id` is the subject's, or whose properties name the subject (as signer,
  payer or approver, for example), and every analytics session rollup
  attributed to either identity. A rollup attributed to another identity that
  counted the subject's events is recomputed (`event_count`, `page_views`,
  first/last seen) from its remaining events, or deleted when none remain. Other users' sessions and other tenants' rows (even
  with the same `user_id`) are never touched; a re-run erases nothing. The step
  receipt is `records_impacted` = events + session rollups deleted and
  `artifacts_impacted` = rollups recomputed, with the job id as the audit
  pointer. The tenant's cached query results are then dropped and its query
  generation replaced; if that fails, the step is marked `failed` and the job
  retries.
- **DSR delete primitive:** `BaseRepository.delete_for_tenant_where(tenant_id,
  field, values)` hard-deletes the tenant's rows whose `field` equals any of
  `values` in one statement. `tenant_id = $1` is always part of the
  predicate, and an empty tenant or an invalid field name raises. JSONB tables
  match `data->>'field'`; explicit-column tables use the column, including
  `_column_renames`, or the `_payload_column` key. A retry deletes nothing. The
  `consent.erasure` completeness planes use it for the identity, Profile 360,
  Gold feature, connector, replay and per-subject app-state stores
  (`noesis_conversations`, `rewards`, `viewer_temporal_preferences`;
  `docs/reference/privacy/dsr-erasure-coverage.md`). Two legal-retention audit
  stores are never deleted by an erasure: `consent_audit_log` and
  `identity_decision_evidence` keep their rows, and the subject's references
  in their person fields are replaced in place (`BaseRepository.update`) with a
  keyed, tenant-scoped pseudonym (`audit_subject_pseudonyms`).
- **Deleting a whole tenant** visits every base table with a tenant column and
  applies its storage policy (`tenancy/account_lifecycle/tenant_rows.py`;
  `docs/reference/source-of-truth/ACCOUNT_LIFECYCLE.md`). A new table needs a
  policy and nothing else.
- **Times in typed repositories:** `TypedTableRepository` binds ISO text to a
  timestamp column as a datetime when the column ends in `_at` or is listed in
  the repository's `instant_columns`. A text column that ends in `_at` goes in
  `text_instant_columns`. `tests/unit/test_typed_repo_instants.py` compares
  every typed repository with a migrated Postgres.

- **Conditional writes (JSONB-mode tables):** `BaseRepository.insert_if_absent`
  creates a tenant-owned row only when the id is free (`ON CONFLICT DO NOTHING`),
  and `replace_if_matches` replaces one only while its stored JSON still
  contains the caller's `expected` subset (for example `{"revision": 3}`), as a
  single `data @> expected` predicate inside the `UPDATE`. Both return `False`
  instead of writing when they lose, so a caller re-reads rather than
  overwriting a concurrent writer. `replace_if_matches` never rewrites the
  stored `created_at`. Explicit-column tables raise `NotImplementedError`.

- **Newest-first keyset pages (JSONB-mode tables):**
  `BaseRepository.find_page_desc(filters, *, before, limit, condition)` returns rows
  ordered by `(data->>'created_at', id)` descending, strictly after the
  `before` key, so a caller pages without offsets and never repeats a row.
  The in-memory store applies the same order. An optional `condition` narrows the
  page in SQL and in memory alike. `BronzeRepository.find_feed_page` uses it to
  read only the financial reports that name a subject. Explicit-column tables raise
  `NotImplementedError`.

- **Row ownership on write:** `BaseRepository.insert` and `update` read the
  record's tenant from `tenant_id` or `tenantId` and only replace a row whose
  `COALESCE(tenant_id, '')` column equals it (the predicate is part of the
  `ON CONFLICT ... DO UPDATE` / `UPDATE` statement, and the in-memory store
  applies the same rule). A write that would replace another tenant's row, or
  a row with no tenant when the record names one, changes nothing and raises
  `ConflictError` with the generic `Conflict` text, which neither names the
  owner nor says the id exists elsewhere, so a client-chosen id (such as a
  flows `wallet_id`) belongs to the first tenant that writes it. Repositories whose rows are not tenant-owned
  set `_tenant_guard = False`: `users` (an SSO re-invite moves a user to
  another tenant), `tenants`, `first_admin_bootstrap` and the Dune feed tables.
  Records whose natural id is unique only within a tenant use
  `tenant_record_id(tenant_id, natural_id)` (`{tenant}:{id}`) as the row id:
  `behavior_profiles` and `journey_chains` (`find_for_entity(tenant_id,
  entity_id)`), `profiles` (`IdentityRepository`, keyed by the SDK user id,
  which also stays in `user_id`), `behavioral_signals` written by
  `SignalRepository` (the signal id stays in `signal_id`; `get_signal(tenant_id,
  signal_id)` reads one), `event_envelopes` (the envelope id stays in
  `envelope_id`) and the x402 commerce collections. Migration
  `20261015_tenant_owned_row_keys` runs the idempotent steps in
  `repositories/tenant_row_keys.py`: it backfills empty tenant columns from the
  row JSON, re-keys existing rows of those tables, deletes `behavior_profiles` /
  `journey_chains` rows whose JSON tenant differs from the column (the profile
  workers recompute them), marks seeded Web3 registry rows with no tenant
  as `system`, and marks `chain:`, card catalog and derivatives venue/market
  graph vertices `platform` owned. `make tenant-row-keys` (or `python -m repositories.tenant_row_keys`
  in the API image) runs the same steps again after a rollout. Other rows with
  no tenant are left in place and stay unreadable to tenant-scoped reads.

- **Tenant-owned repositories:** `TenantOwnedRepository` (a `BaseRepository`
  subclass) is for registries whose ids come from the caller, such as the Web3
  and cross-domain registries, and for rows that routes read back by an id the
  caller supplies: expectation and behavioral signals and the RWA asset,
  policy, cashflow, exposure and holder stores. `upsert(record_id, data, tenant_id)` stamps the
  row with the tenant, merges into that tenant's own row (keeping `created_at`),
  and raises `ConflictError` rather than overwrite a row another tenant owns
  or adopt a row that has no tenant.
  Reads only work on a view bound with `for_tenant(tenant_id)`; an unbound
  instance raises. A repository may list `_shared_tenants` (the platform `system`
  tenant for seeded reference data such as chains and protocols), whose rows
  every tenant can read but none can overwrite.

## Data Lake Repositories

`repositories/lake.py` implements the Bronze / Silver / Gold medallion tiers using the same
`BaseRepository` pattern (in-memory locally, asyncpg in production).

**Domain instances** (Bronze + Silver + Gold for each):

| Domain | Gold instance | Purpose |
|--------|--------------|---------|
| `market` | `gold_market` | Market price + volume data |
| `onchain` | `gold_onchain` | On-chain events + wallet data |
| `social` | `gold_social` | Cross-platform social data |
| `identity` | `gold_identity` | Identity enrichment |
| `governance` | `gold_governance` | DAO governance records |
| `tradfi` | `gold_tradfi` | TradFi raw data |
| `sdk_events` | — | Bronze + Silver tiers for `POST /v1/batch` SDK event ingestion (no Gold; consumed by intelligence workers) |
| `connector_events` | — | Bronze-only tier for `ConnectorService.sync()` pulled events (`bronze_connectors` in `repositories/lake.py`); no Silver/Gold — same consumer path as `sdk_events` |
| `dune` | `DuneGoldRepository` | Bronze→Silver→Gold Dune API data with per-row SHA-256 provenance, quality scoring, and idempotent Gold materialization (`DuneBronzeRepository`, `DuneSilverRepository`, `DuneGoldRepository` in `repositories/repos.py`) |

**Intelligence surface repos** (Gold only, consumed by `IntelligenceAggregator`):

| Gold instance | Source (ETL) | Profile 360 endpoint |
|--------------|-------------|----------------------|
| `gold_entity_tiers` | Internal scorer | `/tier` |
| `gold_asset_composition` | Moralis | `/asset-composition` |
| `gold_entity_pnl` | CoinGecko + silver_web3_events | `/pnl` |
| `gold_trading_profile` | silver_web3_events | `/trading-profile` |
| `gold_location_history` | Analytics events | `/location-history` |
| `gold_temporal_heatmap` | Analytics events | `/temporal-heatmap` |
| `gold_social_intelligence` | Twitter, Farcaster, Lens, Discord, GitHub | `/social-intelligence` |
| `gold_journey_economics` | gold_ad_spend + journey chains | `/journey-economics`, `/funnel`, `/device-performance`, `/time-to-convert`, `/retarget-recommendations` |
| `gold_ad_spend` | Campaign tracking | (input to journey economics) |
| `gold_credit_signals` | Plaid | `/web2` (credit consent required) |
| `gold_tradfi_portfolio` | Plaid | `/web2` (credit consent required) |
| `gold_web3_daily_metrics` | DeFiLlama | `/protocol-metrics` |

`BronzeRepository.ingest()` returns `(record, is_new: bool)` — callers use the boolean to distinguish new inserts from duplicates without a separate read. Bronze records carry a provenance envelope: `provenance_status`, `license_status`, `terms_status`, `commercial_use_status`, `model_training_status`, `quarantine_status`, and `raw_payload_hash` (SHA-256 of raw payload). Records with `license_status="missing"` or `provenance_status` not equal to `VALID` are automatically set to `quarantine_status="quarantined"`. Cleared license statuses (`valid`, `public_api`, `open_license`, `enterprise_contract`) combined with cleared terms statuses (`approved`, `public_api`, `open_license`, `enterprise_contract`, `valid`) yield `provenance_status=VALID` and bypass quarantine.

The `provider_records` domain has an additional raw-retention boundary:
`RawProviderRecordStore` resolves a current tenant-lake rights decision before
the Bronze insert. An admitted row uses `provenance_status="valid"`,
`license_status="tenant_rights_granted"`, and `terms_status="active_grant"`;
these two status values record Aether's tenant grant decision and do not claim
that the provider's API or payload carries an external license. Missing or
revoked rights prevent the full payload from being written. In staging and
production the current in-memory grant authority also fails closed until a
durable grant store is available.

`BronzeRepository.update()` keeps `provider_records` immutable after insert.
The sole supported update appends nonempty, unique values to
`payload.metadata.confirmed_signal_ids` for commerce confirmation replay
detection. It cannot alter the provider payload, identity, rights evidence, or
provenance/quarantine markers. Other Bronze domains retain their existing
repository update behavior.

`SilverRepository.upsert_record()` includes `tenant_id` in the `record_id` hash (`SHA256(tenant_id:entity_type:entity_id:source)[:24]`) to prevent cross-tenant data collisions. `SilverRepository.check_promotion_eligibility(bronze_record)` enforces the promotion gate: quarantined Bronze records cannot be promoted to Silver (returns `(False, reason)` with the blocking reason).

CSV import commits preserve their Rights Authority lineage separately from the
raw payload. Commit-scoped Bronze rows retain `rights_decision_refs`, and the
`silver_import_facts` projection stores those decision references plus the
actual `bronze_record_id` for each projected fact. The additive
`20261011_import_rights_decision_refs` migration adds the JSONB column to the
Silver import-facts table; legacy non-import Bronze records omit the field.

Source-tag audit and rollback require a non-empty tenant ID and filter records
by both `tenant_id` and `source_tag`. The lake API supplies the authenticated
tenant. Bronze and Silver rollback refuse more than 10,000 matching rows before
deletion instead of silently truncating the selection. Rollback remains a hard
delete; it does not create a durable correction or erasure receipt.

Gold records use `GoldRepository.materialize(metric_name, entity_id, value, dimensions)` with optional `lineage_id`, `source_manifest_ids`, and `model_training_eligible` parameters that attach enrichment lineage to Gold artifacts. Counter rows that many writers update at once (Location360 activity bins) use `GoldRepository.increment_counted_event()` instead: one Postgres upsert adds 1 to the counter and appends the event id to `dimensions.source_event_ids` unless that event is already remembered, so concurrent writers never overwrite each other and a redelivered event is not counted twice. It keys the row with the same `compute_record_id()` formula and never writes into another tenant's row.
The `IntelligenceAggregator` queries via `get_metrics(entity_id)` and applies
`?window=30d|60d|90d|lifetime` filtering on the `materialized_at` timestamp.

## Environment Variables

| Variable | Required | Default | Purpose |
|----------|----------|---------|---------|
| `DATABASE_URL` | Yes (staging/prod) | — | PostgreSQL connection string |

## Connection Pool

`asyncpg.create_pool()` with:
- `min_size=2`, `max_size=20`
- `command_timeout=30`
- `statement_cache_size=100`

Pool is created once at startup via `get_pool()` and closed at shutdown via `close_pool()`.

## Health Check

Database health is probed via `SELECT 1` in `ResourceRegistry.health_check()`. Exposed as `database` in `GET /v1/health`.

## Failure Modes

- `DATABASE_URL` not set in production → `RuntimeError` at startup
- `asyncpg` not installed in production → `RuntimeError` at startup
- PostgreSQL unreachable in local → falls back to in-memory dicts

## Agent lineage, handoff and fleet tables

- `20261022_agent_spawn_lineage` adds `parent_agent_ref`, `child_agent_ref`,
  `root_agent_ref`, `parent_run_id` and the MCP endpoint / object / trade columns
  the projector already emitted (`server_url`, `server_name`, `object_type`,
  `object_id`, `symbol`, `side`, `quantity`, `total_value`, `external_order_id`,
  `account_kind`) to `silver_agent_execution_facts`. The generic Silver writer
  drops row keys without a column, so those fields were not persisted before.
  Silver stores the event type in `source_event_type`; there is no `event_name`
  column.
- `20261030_agent_exec_lineage_hardening` separates source from canonical run and principal
  identity on `silver_agent_execution_facts`; canonical columns stay NULL at projection.
- `20261105_principal_agent_lineage` creates the derived, rebuildable lineage read model:
  `principal_agent_lineage`, its summary and cluster tables, `agent_lineage_nodes`,
  `agent_lineage_restatements`, plus tenant-declared `agent_lineage_principal_bindings`.
- `20261124_agent_lineage_fold_checkpoints` indexes the latest persisted lineage fold per
  tenant (`agent_lineage_fold_checkpoints`); the fold itself is a zstd object written
  through the storage manager. `20261125_agent_lineage_runs` adds the action-trail run
  read model `agent_lineage_runs` (one row per observed run, keyed `(tenant_id, run_id)`,
  indexed by agent and by parent run). Both are derived, rebuildable and erased by the
  `agent_lineage_projection` DSR component.
- `20261126_delegations_jsonb_table` resolves a table-name collision: the initial schema
  created an actor-trust `delegations` table, so on any database built by
  `alembic upgrade head` every `DelegationRepository` call failed (`column "data" does not
  exist`). The upgrade inspects the existing columns: an actor-trust table is renamed to
  `actor_delegations` with its rows, indexes and constraints; a JSONB table that the
  repository created first is kept with its grants and only gains the lookup indexes.
  Downgrade reverses the rename only while `delegations` holds no grants.
- `20261127_agent_exec_dropped_columns` adds the agent execution fields the projector
  emitted but `silver_agent_execution_facts` had no column for, so the generic Silver
  writer dropped them: `risk_level` and `provider` (read by the lineage engine for
  high-risk action and provider counts), `reason_codes` (JSONB), `resource_uri`,
  `surface` and `sequence_key`. A guard test runs the table's migrations and fails when
  the projector emits a key with no column.
- `20261128_ingestion_chain_tail_indexes` adds partial indexes
  `ix_bronze_sdk_events_chain_tail` and `ix_event_outbox_chain_tail` (tenant, then the
  chain append order, where `integrity_hash` is set), built `CONCURRENTLY`. Each ingest
  batch reads every tenant's last chained hash; the old `DISTINCT ON` read the tenant's
  whole history, so batches slowed as Bronze grew. The lookup is now a `LIMIT 1` probe per
  tenant on these indexes.
- `20261129_semantic_facts` creates `semantic_facts`, the persisted canonical semantic
  facts (`(tenant_id, fact_id)` primary key, so a replay keeps one copy). It is indexed
  by actor + action + time, by on-behalf-of principal, and by object. The stream projector
  writes the event's fact on a best-effort basis (`ingestion_semantic_fact_write_failed_total` on
  failure; projection never fails for it). `scripts/backfill_semantic_facts.py` replays
  Bronze and counts externalized rows it cannot read. Population qualification counts
  facts from this table. It is erased by the `semantic_facts` DSR component (actor,
  principal or object ref), and its storage policy lives in `config/storage_policies.yaml`
  (`semantic_facts`, as does the action-trail `agent_lineage_runs`).
- `20261130_agent_lineage_corrections` adds progress columns to
  `agent_lineage_tenant_state` (`correction_id`, `correction_applied`,
  `correction_total`, `correction_started_at`, `correction_finished_at`). A
  lineage result with more than 20,000 row changes is applied as a resumable
  correction in chunks, each in its own transaction that records progress. The
  `agent_lineage_calibration_labels` table holds seeded and
  automated calibration labels (never human verdicts).
- `20261201_spend_exchange_rate_nullable` drops the `1.0` default and the NOT NULL
  constraint on `spend_records.exchange_rate`, so a foreign-currency spend row
  without a known rate stores NULL (unconverted) instead of a fabricated parity,
  matching `canonical_conversions`.
- `20261210_spend_coverage_attestations` adds the `BaseRepository` table
  `spend_coverage_attestations`: campaign-wide windows an importer attests
  through `POST /v1/spend/imports` (`coverage`), the spend ledger's coverage
  watermark. Campaign360 treats spend as complete only inside them.
- `20261210_source_reliability` adds two `BaseRepository` tables:
  `source_ingestion_outcomes` (one row per tenant, source, event and outcome
  the provider-runtime bridge observed) and `source_reliability_evaluations`
  (the latest evaluation per tenant and source, read by Risk360
  `source_trust`). Both are standard-tier, hard-delete.
- `20261211_journey_stage_definitions` adds the `BaseRepository` table
  `journey_stage_definitions`: immutable versions of a tenant's declared
  journey stage taxonomy plus one current pointer per tenant, read by
  Journey360 `stages`. Standard-tier, hard-delete.
- `20261212_silver_identity_evidence_surface` adds the nullable `surface`
  column to `silver_identity_evidence_facts`, so the envelope surface the
  projector stamps is persisted. Shared-device inference needs two distinct
  surfaces; rows written before it carry no surface and are not evidence.
- `20261213_journey_conversion_channel_sequence` adds the nullable JSONB
  `conversion_channel_sequence` column to `journey_versions`: the channel
  sequence up to the first conversion, which Markov training uses for
  converting paths. Versions compiled before it carry none and are left out of
  converting training paths.
- Graph history (C2) adds two `BaseRepository` tables:
  `graph_gateway_promotions` (one row per tenant auto-promoted to gateway
  `enforce` by a passing parity run, with `last_parity_failed`) and
  `graph_history_checkpoints` (up to eight checkpoints per tenant: ledger
  offset, `recorded_through`, row count, digest and the storage descriptor).
  The checkpoint states themselves are externalized through the storage
  manager under the `graph_history_checkpoints` policy (zstd) and are deleted
  by every tenant erasure.
- `20261202_runtime_history_lineage_tables` declares the runtime-created
  `graph_history_checkpoints`, `graph_gateway_promotions` and
  `agent_lineage_calibration_labels` tables in the exact `BaseRepository`
  shape, so the storage-policy inventory sees them and runtime bootstrap
  changes nothing.
- The storage-policy inventory (`scripts/release/check_storage_policies.py`)
  finds runtime-created stores three ways: `super().__init__("<table>")`,
  `BaseRepository(<table>)` constructed directly (positional or `table=` /
  `table_name=`, on one line or several), and `super().__init__(<CONSTANT>)` in a
  repository class, where `<table>` is a literal or a module-level string
  constant. A table name computed at run time is not seen and must be declared
  by its store or a migration.
- `20261203_rights_projection_read_shadow` creates `rights_projection_read_shadow`
  (WO-01): one row per tenant, surface and source counting the resolver's shadow
  evaluations of governed 360 reads (evaluations, would-restrict count, last
  decision ref, reason codes). It holds no subject references.
- `20261204_graph_history_parity_status` creates `graph_history_parity_status`
  in the `BaseRepository` shape: the latest `graph.history_parity` result per
  tenant (digests, counts, pass / fail, run and failure counts) for the Kyber
  Graph History page. It holds no subject references or graph payloads
  (`standard`, hard delete).
- `20261205_agent_lineage_fleet_investigations` creates
  `agent_lineage_fleet_status` (latest lineage reconcile per tenant, counts and
  errors only) and `agent_lineage_investigations` (Kyber cases on a tenant
  principal with reviewer conclusions; names a principal and sample agent ids,
  so it is erased with them by the `agent_lineage_projection` plane), both in
  the `BaseRepository` shape (`standard`, hard delete).
- `20261214_agent_suspicious_activity_findings` creates
  `agent_suspicious_activity_findings` (WO-13 findings on a tenant principal:
  observations labelled unusual or unexplained with their evidence, open
  competing hypotheses and reviewer conclusions; names a principal and agent
  ids, so the `agent_lineage_projection` plane erases it with them), in the
  `BaseRepository` shape (`standard`, hard delete).
- `20261222_agent_session_records` creates `agent_session_records` (one row per
  imported agent session: its content-free record, a summary and when each part
  arrived). Rows belong to the person who imported them, are erased with that
  person by the `agent_session_records` plane, and are deleted by the daily
  retention worker 90 days after the session's last event. `BaseRepository`
  shape (`short_lived`, hard delete).
- `20261224_agent_session_erasures` creates `agent_session_erasures` (one hashed
  ID per agent session erased on request, and no other detail). It only stops the
  same file from being imported again.
- `20261225_cis_hold_by_kyber` adds `held_by_kyber` to `cis_quarantine_records`,
  so a change Kyber put on hold is released only by Kyber.
- `20261225_agent_economics` creates `work_evidence_economic_records` and
  `work_evidence_economic_snapshots`, with a tenant index on each. Both start empty.
- `20261225_silver_replay_keys` adds a unique `(tenant_id, idempotency_key)` index to five
  Silver tables that had none (account activity, agent execution, friction, identity
  evidence, server operation), so a replayed event is stored once. Copies already stored
  are removed first; the one received first stays.
- `20261225_silver_event_ids_text` changes `source_event_id` from UUID to TEXT in 14 Silver
  tables, so an event keeps the ID its sender gave it. See the
  [Migration Runbook](../operations/MIGRATION-RUNBOOK.md) before deploying it.
- `20261226_agent_correlation_indexes` creates the four agent correlation tables where the first
  request has not made them yet, and indexes them by agent, cited grant, key and linked record, so a
  person's timeline reads many tasks at once. The indexes are built without blocking writes.
- `20261227_agent_work_lookup_indexes` indexes `silver_agent_execution_facts` by run, task, action, event,
  object, person, cited grant and model, so agent work is found from any of them without reading the
  tenant's facts. The indexes are built without blocking writes. One more index leads from a run to the runs
  it started.
- `20261228_evidence_lookup_indexes` indexes purchases by source event, transfers by the event they paid
  for, trace paths by transfer, and posts and interactions by post, so a dispute leads to its transfer and a
  view to its post. It creates `transfers` and `flow_trace_paths` where their first use has not. The indexes
  are built without blocking writes.
- `20270101_connector_sync_lease` adds `measurement_connectors.sync_lease_until`, which lets one worker at a
  time sync an ad account.
- `20270102_web3_policies_financial_connections` creates `web3_campaign_policies`, the on-chain actions a
  tenant approved, and `financial_connections`, the accounts Aether reads for a tenant. Keys are never in either.
- `20270103_provider_raw_account_key` indexes `bronze_provider_records` by the account-scoped key, so a
  concurrent insert of one record fails before a second row exists, and by the record id an event carries.
  Rows stored before it keep their key.
- `20270104_source_operations` creates `source_inventory_snapshots`, gives equivalence keys a start and an
  end, and indexes the graph mutation ledger by source event.
- `20270105_collector_health` creates `collector_health`, what a collector at the tenant says about itself.
- `20270107_newest_first_indexes` indexes the agent evidence tables that are read newest first.
- `20270106_kyber_agent_grants` creates `kyber_agent_grants`, the types of change the owner lets the platform
  agent make without asking: who gave each, on what record, and when and why it ended (`legal`, preserve).
- `20261223_kyber_platform_agent` creates `kyber_agent_keys` (key hash only,
  never the key) and `kyber_agent_actions` (each change the platform agent asked
  for, who decided it and what came of it). Platform records, not tenant rows;
  `BaseRepository` shape (`legal`, preserve).
- `20261022_journey_handoffs` creates `journey_handoffs` (token hash only,
  tenant/app/journey bound, single-use state), owned by
  `repositories/journey_handoff_repo.py` with DDL parity tested.
- `fleet_hypotheses` is a runtime-created `BaseRepository` table keyed
  `{tenant}:fleet_hyp:{hash}`. Each record carries a `revision`; every write
  after the first is a compare-and-set on it (the first is insert-if-absent), so
  concurrent reviews and rebuilds cannot overwrite one another.

The invocation claim and completion-receipt tables are historical: nothing has
written them since ADR-012 retired Aether-side tool invocation, and
`invocation_receipts.py` only reads them. They use PostgreSQL as their
authoritative and metadata store, with legal retention and `preserve` deletion
behavior; adaptive materialization and object externalization are disabled.
Model-governance evaluation reads decode both JSONB `metrics` and `sample_refs`
when returned in encoded form. Value-model approval inserts conflict on the
migration's `decision_id` primary key. The invocation and governance migration
heads are joined by `20261030_merge_authority_heads`; it adds no schema of its
own.

`20261104_value_model_approval_policy_evidence` follows that merge and adds the
authenticated administrator's action, permission, decision, actor and
authorization timestamp to Value approval records. Legacy rows without this
evidence remain unavailable to the approval reader.
`20261104_value_confidence_evaluations` follows it and stores append-only,
tenant/run/config-bound temporal credit eligibility evaluations with sample
references, manifest hash, bounded counts, evaluation window and authorization
provenance. Legal-retention storage policy preserves these rows. The evaluation
is not attribution correctness or confidence calibration.

`20261104_merge_value_behavior_heads` joins this Value evidence lineage with
`20261031_merge_agent_behavior_snapshots_heads` after integration with the
agent behavior snapshot migrations. It adds no schema and restores a single
Alembic head without rewriting either published lineage.

These migrations are authored in the branch; this page does not claim they
have been applied.

## Fraud Intelligence Repositories

Six repositories were added to `repositories/repos.py` for the fraud intelligence subsystem. All follow `BaseRepository` and use the same in-memory / DynamoDB / Postgres dispatch:

| Repository | Store Key | Primary Use |
|-----------|-----------|------------|
| `FraudNetworkRepository` | `fraud_networks` | Fraud network records indexed by `id` + `tenant_id` |
| `FraudNetworkMemberRepository` | `fraud_network_members` | Per-network member records with `entity_id`, `role`, `risk_score` |
| `FraudNetworkEdgeRepository` | `fraud_network_edges` | Transfer edges projected into fraud network graph |
| `FlowTraceRepository` | `flow_traces` | Flow trace execution records |
| `FlowTracePathRepository` | `flow_trace_paths` | Individual BFS paths discovered per trace |
| `RiskOverlaySnapshotRepository` | `risk_overlay_snapshots` | Cytoscape-ready overlay snapshots for graph rendering |

All stores are tenant-scoped: every `list_by_tenant` / `list_by_network` / `list_by_trace` query includes `tenant_id` in the filter. Cross-tenant queries at the repository level are not possible — `find_many(filters={"tenant_id": ...})` enforces isolation before any result is returned.
- Query timeout → `asyncpg.exceptions.QueryCanceledError` after 30s
