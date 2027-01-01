---
title: Changelog
slug: changelog
section: changelog
visibility: P
audience: [dev-junior, dev-senior, ops]
status: stable
since_version: 0.1.0
source_files:
  - CHANGELOG.md
canonical_owner: release@aether
estimated_read_minutes: 10
toc_depth: 3
source_hashes:
  "CHANGELOG.md": "sha256:d8b6c3c082c682111e4c91366280adeede8cb193b9007bc6d7ffad66af276a13"
---
# Changelog

## [Unreleased]

### Added
- Connect an exchange, wallet or payment account under Settings → Integrations, and Aether reads it for you with a read-only key. A key that can trade or move money is refused. Coverage and limits are in the [guide](product/public/developers/mcp-feeds.md#let-aether-read-an-account-for-you).
- Web3 campaigns count swaps, mints, stakes and transfers on EVM networks and Solana. You choose which contracts count, and can follow what the wallets did afterwards where people agreed to it.
- Pull more sources into the graph: drafts from an OpenAPI or GraphQL schema, SQL databases, public trade streams, position and balance snapshots, Stripe payment phases and account history from 14 venues. Explore and `POST /v1/observability/mcp/intelligence` gain ten analyses, including portfolio, liquidation distance, profitability, replay and source completeness. Corrected records stay readable and leave the totals. Investigations also check whether an agent's reported action fits its recorded grant, match transfers across networks and model a provider failing. Readers can renew OAuth tokens. Account, snapshot and payment readers are experimental and tested with simulated accounts only ([guide](product/public/developers/mcp-feeds.md)).
- Shared orders on the Agent economics page: two companies can look at both sides of the orders they both named, and either ends it at once.
- A payment that was not final when it was reported is checked again on its own.
- You are told when the other company answers, confirms or ends shared orders, and a week before they end.
- USDC payments are checked on Solana and 26 EVM mainnets, not only Base and Solana ([list](architecture/STABLECOIN-RAILS.md)). Payments on Solana to a seller's wallet are now recognized.
- Agent economics (`/v1/work-evidence/economics/*` and the `/agent-economics` page; off in production, and in staging only for tenants on `WORK_EVIDENCE_ECONOMICS_TENANTS`): shows whether an agent team earns what it spends, from records the tenant reports. Only final money from a payer recorded as independent counts as earned, and a missing record gives `unknown` with what would settle it. Records come from the API, a CSV file or what Aether already holds, and four kinds of reader can use them. Includes spending rules and what broke them, who chose an action, an explanation behind each amount, a stress lab, a comparison with what was known on a past day, and signed totals. It also warns when an agent's spending rules get looser, marks results that rest on a source that went quiet, turns a warning into a review with a recorded outcome, sends each new warning to the notification center once, compares its answer with simpler checks, shows the least data the answers need, and shows a seller when one account pays for several customers. Aether pays, signs and blocks nothing.
- Codex review fixes on the WO-08 round (continued): Markov attribution trains converting paths only on the channels before each journey's first conversion (`conversion_channel_sequence`, added by `20261213_journey_conversion_channel_sequence`; older converted versions are left out and counted); Campaign360 spend coverage pages through every attestation newest first instead of reading only the oldest 200; an existing FOLLOWS edge is measured for fidelity only at its own stored observation time; the journey action-intent route accepts PostgreSQL UUID journey IDs; agent timeline joins require an exact platform and reference match; Economic360 reconciliation compares orders at their effective revision and never matches a ledger conflict.
- Codex review fixes on the WO-08 round: shared-device sightings persist their surface (`20261212_silver_identity_evidence_surface`) and accept native PostgreSQL UUID/timestamp values, so the detector fires on PostgreSQL. Source reliability applies its window and observation-time order before the read cap. Journey stage versions are immutable, with a compare-and-set current pointer. Campaign360 spend rows outside the attested window keep spend partial. Same-second Stripe subscription events converge on lifecycle order. Replayed offer revisions backfill the commercial terms they never carried.
- The Profile360 prediction writer now finds input events sent before the person resolved, through the SDK-user crosswalk. It is used only when the canonical lookup misses, an unavailable or truncated crosswalk never widens the lookup, and events stamped to another entity never count. A predicted `stage:<stage_id>` state must name a stage in the tenant's current journey stage definition, and that version is cited as evidence. `likely_next_states` still needs a promoted model artifact to produce rows.
- Spend imports can attest campaign-wide coverage (`POST /v1/spend/imports` `coverage`, stored in the new `spend_coverage_attestations` table only when every record landed): the spend ledger's coverage watermark. Campaign360 `performance` reads spend as complete only inside merged attestations, each capped at its attestation time (an open window is the campaign lifetime), reports spend totals and derives ROAS when attributed gross revenue shares the one currency. The slot keeps its build gap: its primary Economic360 campaign binding still degrades.
- Campaign360 `performance` drops the last build gap: it binds Campaign360's own `performance` section (attributed outcome, attested spend, ROAS) instead of Economic360 aggregates. Two fixes make it read its data: the spend window now reads the registry's `start_at`/`end_at`, and local campaign credit summaries carry each run's completion, model type and version as the SQL join does.
- Journey360 `stages` and Value360 `reconciliation` drop their build gaps. Stages read the tenant's declared taxonomy (new `PUT /v1/journeys/stage-definitions` and `GET /v1/journeys/stage-definitions/current`, versioned in the new `journey_stage_definitions` table): a step enters the stage listing its activity type, else its typed source role. Reconciliation matches each purchase conversion to the commerce ledger by exact order and payment IDs, amount, refund and currency; an order with a second completed payment is never reconciled and amounts are never converted.
- Risk360 `agent_amplification` and `source_trust` drop their build gaps. Amplification reads delegated transfer fan-out: five or more distinct recipients of an agent's transfers under one delegation's grant window become a cited, unscored agentic RiskSignal. Source trust reads a recorded reliability evaluation from provider-bridge ingestion outcomes (new tables `source_ingestion_outcomes` and `source_reliability_evaluations`, migration `20261210_source_reliability`). The seeded agentic and provider journeys read both slots available.
- Staging turns on `IG_COMMERCE_LAYER`, mounting `/v1/commerce` (now classified in the route registry; production stays off). Commerce360 `intent` drops its build gap and reads available once a signed-in tenant user declares intent for the exact product or offer; SKU/checkout intent, agent writers and freshness are disclosed limits. The seeded provider journey declares purchase intent for its synced provider product.
- Commerce360 `availability_price` is available when every live offer carries the provider snapshot's terms: provider product syncs now record each variant's price, currency, `available` flag and stock on its offer revision (TikTok Shop SKU stock included), and Commerce360 reports them per offer with an `offer_terms` claim each. A replayed revision that adds terms to one stored without them is accepted.
- Account360 communications tests follow the member fan-out contract: the slot has no direct Communication360 binding, so the stale binding assertions were updated.
- Signals360 `freshness` compares each stored behavioral-engine signal with the person's newest recorded analytics event: `current` when none was recorded after the signal was computed, `behind` otherwise, with its age against the surface's 900-second threshold and one claim per evaluated signal. Available only for a complete read of engine signals with known event recency; translator signals keep it degraded. Proven in the seeded profile journey.
- Account360 `value` fans out to the account's current human members: each member's own Value360 `value_summary` is read under their policy, and only an Economic360 summary bound to that member with a USD total and its value evidence is carried. Available, with the members' USD sum, only for a complete roster where every member's rollup is complete. Proven in the seeded commerce journey.
- Signals360 `evidence_trace` traces stored behavioral-engine signals to their source events: the eight engines that read analytics events record those event ids on each observation, and Signals360 finds each one among the exact tenant's recorded events for the same canonical entity (bounded to the 1,000 most recent), emitting typed `event` evidence refs and one claim per traced signal. Available only for a complete signal read where every signal is traced; signals that declare no source events or cite an event that is not found stay degraded with the reason. Proven in the seeded profile journey.
- Account360 `communications` fans out to the account's current human members: each member joined through exact observed `MEMBER_OF` evidence has their own Profile360 `communications` read under their own policy, and every message must cite exactly one canonical comms fact. Available only for a complete member roster with every member read; partial reads stay degraded. Proven in the seeded comms journey.
- Social360 `risk_edges` reads shared-device risk context: two canonical people seen signing in on one device from at least two independent surfaces (for example web and iOS) are promoted as an undirected `SHARES_RISK_CONTEXT_WITH` edge after the Silver writer stores identity sightings, and each gets an `identity` RiskSignal citing the edge's own sighting events; correlated context only. Also adds storage policies for `attribution_markov_models` and `account_subscription_contracts`.
- Social360 `influence_paths` reads measured FOLLOWS hops: each promoted (or existing) FOLLOWS edge is measured by the relationship-fidelity coordinator on the edge's own follow evidence (30-day window), persisted when `AETHER_RELATIONSHIP_FIDELITY_MODE` is enabled (staging now `shadow`, production `off`), and a complete influence read whose every hop carries a bound measurement is available, with completeness and freshness disclosed.
- Value360 `confidence` reads Markov training coverage: `POST /v1/attribution/markov/train` trains and persists the tenant's Markov chain from its own current journeys (`attribution_markov_models`; trained only on at least 1,000 converting journeys and a complete read), `markov` attribution runs record that exact training version and stamp each run and credit with the share of credited touchpoints the chain covers, and an untrained tenant or an uncovered conversion is refused instead of silently falling back.
- Account360 `contracts` reads billing-provider subscriptions: a signed Stripe `customer.subscription.*` webhook becomes the account's contract record when the tenant tagged the subscription with the exact account id (`metadata.aether_account_id`, an existing account or organization entity); terms are typed and money-free, subscription events never become funding sessions, and a complete read is available with the freshness SLA disclosed. Proven in the seeded commerce journey.
- Location360 `value` joins a canonical purchase whose own SDK event is the place's source observation (read under the entity and the SDK user ids that currently resolve to it), beside economic facts citing that event; a partial alias read or failed purchase read keeps it degraded or unknown. Proven available in the seeded profile journey, where the person later buys from a second city.
- Account360 `risk` reads available from any member's evidenced Risk360 assessment, even without a direct account assessment; a member Risk360 holds no assessment for is a disclosed `account_member_risk_not_assessed` gap instead of a failed read. The seeded commerce journey proves it from the organization owner's assessment.
- Support360 `participants` is proven available in the seeded provider journey: the ticket message carries the provider's signed, complete roster for the ticket thread on the connection's selected account, with the requester bound to the buyer as its participant.
- Support360 `conversation_history` is proven available in the seeded provider journey: the ticket's provider reports the buyer's message on the exact case connection and source case id, from a requester identity the tenant bound to the buyer under their analytics consent.
- Memory360 embedding metadata reads available on a complete exact read (every reported row joined to its cards and write-time consent decision, nothing truncated); vector existence, provider inventory and freshness stay disclosed. The seeded agentic journey reports an embedding for the agent's context card.
- Journey360 recommended actions: `POST /v1/journeys/{journey_id}/action-intents` records a governed, non-executable action intent on the current version with server-derived version, step and actor evidence. The Journey provider now accepts intent step evidence from the canonical journey step store (it previously checked a source the writer never produced, so no intent could be read). The seeded comms journey proves the slot.
- Communication360 Agent authorship reads available when every observed agent author binding has an exact event-time delegation decision (allowed or denied) and no read was capped; roster completeness, current authority and freshness stay disclosed. The seeded comms journey proves it with a delegated sending agent on the thread.
- Staging turns on Cluster Targeting Intelligence (`AETHER_CLUSTER_TARGETING_INTELLIGENCE_ENABLED`) and classifies `/v1/targeting-intelligence` in the route registry (the API refused to boot with the flag on otherwise); the seeded campaign journey derives an exclusion-leakage finding and Campaign360 `anomalies` is proven available.
- Campaign360 `anomalies` reads available when the exact targeting-leakage and campaign Risk360 reads both complete and record an output; `cohorts_syndicates` reads available when every explicit audience link, membership and relationship read resolves (seeded campaign journey links a consented buyer cluster).
- Account360 `journeys` stays degraded when any member's own Profile360 journey read was capped or partial.
- A geographic network-egress RiskSignal's id now includes the SDK event it cites, so two places on the same network class keep separate signals and Location360 `risk` joins each by its own event.
- Account360 `profiles` and `journeys` are available when the member roster is complete through the graph mutation ledger and every member was read under its own policy; the seeded commerce journey makes the buyer the organization's owner and proves both.
- Account360 `risk` stays degraded when any member's risk read failed (reader error, invalid frame, missing evidence, unusable membership); policy-withheld members remain a disclosed limit.
- Social360 `propagation` stays degraded when the graph path reader skipped an edge, endpoint or scope; a repeated place timezone from the same source is not re-recorded, so continued activity never fills the bounded timezone assertion read.
- Review fixes on the 360 slot wave: identity resolution projects a person vertex only for human subjects (agents and organizations keep their registered type); Location360 activity bins count each observation in one atomic Gold upsert; a failed Risk360 part read keeps the Location360 `risk` join degraded under its own reason; flow-trace cycles reached after a feeder prefix are cut to the closed cycle before assessment; the place timezone now comes from the IP lookup's own zone (`server_context.time_zone`), never the device zone.
- Staging enables `FEATURE_FLOW_TRACE` (its `on` list and `task_environment`), so `/v1/flow-trace` mounts in staging and traced round trips reach Risk360 `financial_contagion`; production keeps it off.
- Risk360 `financial_contagion` seeded proof: a traced closed transfer cycle records derived `transaction` risk on each entity and on the cycle path, citing the exact transfers (return-ratio score); unbounded-window contagion-path frames read the current state; `/v1/flow-trace` is classified in the route registry so `FEATURE_FLOW_TRACE` no longer fails startup. The social journey's Alice→Bob→Carol→Alice round trip proves the slot available.
- Risk360 `poisoning_evidence` seeded proof: an SDK event claiming a canonical campaign id the tenant does not own records `campaign_spoofing` detector evidence on the person, citing the event; the campaign journey's forged link proves the slot available.
- Location360 `activity_density` seeded proof: a recorded network-egress place materializes a Gold `temporal_heatmap` row per person, canonical location fact, UTC weekday and hour, naming the exact `location_id` and the counted events (redelivery is not double-counted); a complete exact read reads available, proven by the campaign journey.
- Location360 `normalization` seeded proof: network-egress location facts record their normalizer version, the authority's validation version and the raw SDK event reference; the normalization section no longer maps complete lineage to unknown, and the registry limitation text reflects the recorded lineage.
- Location360 `timezone` seeded proof: the SDK event that records a network-egress place now asserts its device-reported IANA zone for that exact location fact (the timezone authority previously had no producer); the campaign buyer's landing proves the slot.
- Location360 `risk` seeded proof: a recorded network-egress place on a datacenter network now becomes the person's inferred geographic RiskSignal and assessment citing the exact SDK event (`signal_from_geo_lookup` previously had no producer); the campaign buyer's hosted-VPN landing proves the slot.
- Location360 `journeys` seeded proof: the journey compiler records each version's source event ids (`event_ids`, previously never written), and Location360 reads journeys through the entity's resolved SDK user ids, so the campaign buyer's journey joins the landing event's place.
- Location360 `campaigns` seeded proof: the campaign journey's known customer lands from the newsletter, the landing's network place is recorded keyed by the landing event and joins its canonical campaign touchpoint; organic touchpoints (no canonical campaign yet) are skipped instead of reading invalid.
- Social360 `syndicates` seeded proof: the profile journey reads Social360 for the person after the governed cohort membership; verified, uncapped membership is available with roster completeness, history and freshness disclosed (a capped scan or membership-read reason stays degraded).
- Profile360 `syndicates` seeded proof: the profile journey's tenant opts a cohort into Syndicates and adds the person through the governed, consent-checked membership route; the live `MEMBER_OF` ledger edge makes the slot available, with roster completeness and freshness disclosed (a capped scan or unrecognized membership state stays degraded).
- Profile360 `communications` seeded proof: when every message the exact read returns joins as a consent-bound recipient message (verified provider identity, recorded consent receipt) and nothing is truncated, the slot is available with the recipient-only spine disclosed; the comms journey's campaign recipient proves it.
- Profile360 `session_history` seeded proof: an exact, complete session read (every resolved session link joins its canonical `analytics_sessions` rollup and identity-owned events, nothing capped or mismatched) is available with roster and timeline completeness kept as disclosed limits; the profile journey's resolved SDK session proves it.
- Risk360 `policy_flags` seeded proof: in the agentic slots journey the tenant reports agent risk over `POST /v1/observability/agent/risk-signals`; the record becomes an observed, unscored agentic RiskSignal and Agent assessment, and an exact current read (`asOf` or an unbounded window) is available as a reported observation with its limits disclosed (policy evaluation unattested, no policy version, history and coverage unknown).
- Risk360 `anomaly_events` seeded proof: in the comms journey the tenant's alerting records a Gold `anomaly_alert` on the recipient citing the persisted hard-bounce RiskSignal; the lake route verifies its single event reference and Risk360 reads the alert as an available, evidence-backed anomaly event (detector coverage, cause and severity stay unverified).
- Social360 `propagation` seeded proof: an exact, complete, certified and chronologically ordered FOLLOWS path read is available (component measurements stay a disclosed limitation; conflicted, untimed, truncated or invalid reads stay degraded), proven from the friend-of-friend in the provider journey.
- Social360 and Risk360 `social_contagion` seeded proof: the provider journey records the buyer's reported chargeback as source-asserted contagion evidence over an observed FOLLOWS path (friend-of-friend, friend, buyer), and both lenses render it as correlated, never causal. Three producer gaps closed on the way: chargeback RiskSignals take `observed_at` from the reported adjustment time, provider-runtime envelopes stamp `provenance.source_trust` with their credential class, and promoted FOLLOWS edges carry the latest source observation time.
- Seeded journeys prove Social360 `trust_edges` (an authenticated operator trust assertion) and Risk360 `propagation_paths` (a person's reported X follows read beside their persisted assessment); the slot ledger is at 152/196.
- Fixed: chargeback risk binds to the matched purchase's own buyer and reuses the persisted adjustment on replay; observed approval decision ids are reserved with a conditional write; `silver_journey_step_facts` has a storage policy.
- Value360 `financial_risk`: a reported chargeback on an exact canonical purchase is assessed as observed payment risk on the buyer, scored as the disputed share.

- Value360 `revenue_events`: a reported `order_refunded` or `chargeback_observed` event naming an order records a negative revenue adjustment on that exact canonical purchase (same deduplication key as the conversion projector; same currency only) (WO-08).
- Episode360 `agent_handoffs`: an agent episode links the run-linked AgentExecution whose verified trigger event is one of its semantic observations' source events, with the delegation grant re-checked at the execution start; Episode360 `risk_flags` is proven on the same agent episode (WO-08).
- Journey lifecycle events (`journey_started` .. `journey_checkpoint`) now project to `silver_journey_step_facts` and canonical activities; an explicit `journey_abandoned` step on a compiled version is recorded as its Journey360 dropoff fact (WO-08).
- Workflow360 approvals from observed decisions (observation only): a tenant-reported `approval_resolved` event that names its exact execution (`runId`, `approvalId`, `decisionId`, `decision`, `decidedBy`, `decidedAt`) is recorded as an observed decision and linked to that execution; `approvals` is `available` when every referenced decision is observed and every decider resolves to one canonical person. Execution outcomes are never read as approvals.
- Execution360 `approval_chain` from observed decisions: a run that names an observed `approval_resolved` decision claims it as a source-reported observation (no x402 request, never an authorization); a decision that disagrees with the run's reference is `degraded` and not claimed.
- Identity360 `wallets` is `available` on a complete exact read of the entity's canonical wallet links; current control and complete ownership stay unknown.
- Memory records writer: `POST /v1/semantic/memory/records` stores an explicit memory from exact observations after AETHER decides the subject's current consent for the named purpose (persisted `generate_feature` decision). Cards and embedding metadata can name a `purpose` instead of a decision. Memory360 `memories` and `cards` are proven available.
- Memory360 `policy_state` evaluates the subject's current consent per written purpose on a complete, fully policy-joined memory read and is then `available`; withdrawn purposes are listed, not hidden.
- Risk360: a run whose requested action AETHER's delegation engine denies now gets an observed `agentic` RiskSignal and a persisted assessment on subject `execution:<id>` (`signal_from_delegation_denial`, `assess_execution_delegation_denial`), so Workflow360 `risk` has an execution-subject producer. Allowed or undecided checks produce nothing.
- Agent360: the denied request is also assessed on the canonical Agent (`risk_summary`), and `policy_boundary` is `available` when the stored scopes and recorded decisions are read completely and every decision's delegation reference resolves; a deny made against the run's reported grant now resolves to that stored grant (`asserted_record_does_not_cover_request`) instead of reading unresolved.
- `markets_trading` ("Markets & Trading") customer experience group for tenant-connectable derivatives and prediction-market venue accounts. The integrations catalog and the tenant readiness view now list only tenant-connectable capabilities (`catalog.tenant_connectable`); Olympus reference sources such as venue market data no longer appear there.
- x402 settlement observer: `POST /v1/x402/capture` now verifies a reported payment on-chain when the report carries a proof, and returns `settlement.state` (`settled` / `failed` / `pending` / `not_observable` / `conflicting`). The observer is the only authoritative x402 producer; a pending verdict records nothing terminal and re-reporting re-checks the chain.
- Cross-device journey continuation: a redeemed journey handoff now makes one journey span both devices (bounded, tenant-scoped walk over redeemed handoffs; the root device owns it). Redemption queues the durable `journey.handoff_continuation` rebuild. No identity is merged.
- `JOURNEY_ACTIVITY_REBUILD_ENABLED`: newly emitted canonical activity recompiles its journey (debounced per identity), so late events reach the journey. On in staging, off in production.
- Apple Ads attribution: `POST /v1/attribution/apple-ads/resolve` (flag `AETHER_APPLE_ADS_ATTRIBUTION_ENABLED`) verifies the AdServices token with Apple and records `ios_apple_ads_attribution` / `platform_verified` evidence server-side. The iOS SDK adds `resolveAppleAdsAttribution`, also exposed through the React Native bridge.
- The `agent_behavior` read authorization (`agent:manage`) is issued by the Experience 360 frame runtime: for Agent 360's new optional `agent_behavior` slot, and for Profile 360's `agent_delegations` slot, which now lists the agents acting for a person.
- XD-1 cross-device certification: an end-to-end test, a read-only evidence script (`scripts/cross_device_certification.py`) and a runbook.

- Agent economy observation: tenant-scoped run/action evidence, bounded trigger/policy/delegation/outcome explanations, outbox recovery, and a default-off public xAI catalog observer with source-attributed Agent 360 and graph views. X posts/news ingestion and canonical external-agent identity joins remain gated follow-on work.
- Exact-reference commerce reconciliation: Shopify order revisions and signed Stripe `payment_intent.succeeded` observations can join on explicit `aether_order_ref` metadata with exact decimal amount/currency checks; payment completion remains distinct from payout settlement.
- SDK distribution layer: `@olympuslabs/aether-web` build artifacts are emitted and guarded on the publish surface, and a CDN release pipeline (`.github/workflows/publish-sdk.yml`) ships verified manifests with a derived version.
- Publishable (`pk_`) API keys — a site-scoped, ingestion-only key class alongside the existing secret (`ak_`) class, so a key in page HTML cannot reach the rest of the API.
- One-tag SDK install: quickstart collapses to a single auto-init script tag that is a real install path, with the canonical envelope stamped on the signals it emits.
- Install observability: the `sdk_*` event family (loaded / initialized / failed) is registered in the contract registry, and an install verifier reports whether a pasted install came up — distinguishing an install that failed from one that never ran.
- Site registry (`sdk_sites`) and site-scoped install records, so an install signal is confined to the site the request authenticated as.
- Root gateway documents `ARCHITECTURE.md`, `RELEASES.md` and `DEVELOPMENT.md`, linked from the README and mapped in the impact graph.
- Root-layout gate (`scripts/validate_root_layout.py`) and deprecated-language gate (`scripts/check_deprecated_language.py`), both run by `make repo-doctor` and `make docs-check`.
- Legacy-tag and blueprint-adaptation notes in `docs/operations/releases/tag-policy.md` and `docs/reference/source-of-truth/repo-truth.md`.
- Reconciled Control Plane seam: a site install is observed as a managed integration and admitted through the §16 lifecycle, so an install the loader could not bring up reconciles as drift instead of as nothing to reconcile.
- Scale-readiness verification: concurrency proofs on the real SDK ingestion handler (`services/api/tests/scale`) show tenant isolation, exactly-once acceptance of duplicate and overlapping batches, claim release so retries are accepted after a bus failure, and the declared claim-store-outage degradation. `scale-readiness` moves to `VERIFIED` (activation stays `INFRASTRUCTURE_WAITING`: staging is not provisioned and no staging load baseline is recorded).

### Changed

- Identity resolution makes each resolved canonical person a graph vertex (marked `identity_resolved`), so tenants never have to register a person before graph reads such as social paths; a tenant registration through `POST /v1/entities` is marked separately (`tenant_registered`, `registration_source: tenant_api`).
- Experience360 slots no longer cap exact, complete joins at degraded: Location360 related slots (with per-slot `geographic.related.<slot>` claims), Support360 `participants` and `conversation_history`, Commerce360 product `risk` and directly evidenced Account360 `risk` read available and keep their limit as a disclosed limitation; truncated, incomplete or invalid reads stay degraded.
- Graph writer inventory reflects the removal of the unused lake graph mutation module and the on-chain action recorder cutover to `GraphMutationGateway`; the legacy identity-resolution repository remains the only allowlisted direct writer, with its cluster, merge-approval, and batch routes disabled pending tenant-safe replacement.
- Loader URL and API origin are canonicalized (`https://cdn.aether.network/v1.js`, `https://api.aether.io`) and enforced by a domain gate. The two origins remain deliberately separate.
- A failed site install observes as `degraded`, never `missing`: the record exists and says the install is broken, which is evidence.
- `loader_version` is the version the control plane reconciles against, the same field the distribution layer derives `drift_status` from.
- The first external SDK release target is `0.1.0-alpha.0` (publish workflow hint, staging and production release flags, SDK readiness docs), matching the single pre-1.0 platform version.
- The `economic360` projection now displays as `Value 360` in the projection registry, generated artifacts and both web apps; its id is unchanged.
- Reconciled Control Plane Program A+B: an explicit authority map (external/observed/no-interface/owned/forbidden areas, fail-closed integrity assertion) and a durable readiness-gated activation authority (`shadow→detect→plan→r0→r1→r2→fully_managed` + `emergency_frozen`, CAS + atomic evidence) land behind read-only `/authority`, `/activation` and `/activation/transitions` operator reads. All control-plane flags remain default OFF and no production activation is claimed.
- Reconciled Control Plane Program C (first slices): the scheduler now derives runtime capabilities from the effective activation decision (`shadow` observes, `detect` reconciles, `plan` may persist a ChangeSet, `r0+` may execute, `disabled`/`emergency_frozen` stop the loop), inherits the global state for tenant scopes without a row, and never lets a tenant exceed global. While the plane is enabled, direct SDK manifest publishing is refused and admins instead request the change through `POST /v1/config/sdk/manifest/requests`, which records a planned ChangeSet plus a stage-zero rollout; a tenant-scoped GET reads the request. The request does not publish a manifest yet. SDK request execution/rollout projection and Provider Runtime convergence remain open Program C work.
- The `reconciled_control_plane` spine moves `pending` → `in_flight` (authority/non-ownership verified; remaining checks open), and `connection360`'s stale pending-authority declaration is removed.

### Removed

- Aether is observation-only everywhere (ADR-012). Removed every path where Aether acted for a tenant or agent: `POST /v1/agents/{agent_id}/execute` and its `.../status` callback, server-side MCP tool invocation and resource reads, the backend agent lifecycle consumer and mapper, the x402 commerce control plane (402 challenge middleware, protected resources, pricing, budget policies, `/v1/approvals`, `/v1/entitlements`, signer authority, settlement tracker and reconciliation worker, commerce metering and sweepers, `COMMERCE_CONTROL_PLANE_ENABLED`), the Kyber commerce approval queue, and `AETHER_COMMS_SUPPRESSION_WRITE_BACK`. `/v1/agents` keeps declaration and history routes; historical receipts, executions and commerce records stay readable and erasable. Delivery (Aether's own notifications to its customers) is unchanged.

### Fixed

- A replayed provider hard bounce no longer adds a duplicate Risk360 signal citing a nonexistent comms fact: the recipient risk hook reads the canonical stored `silver_comms_facts` row, and a failed Silver write is never assessed.
- Conversions: a privacy-tombstoned conversion can no longer be revived by replaying a winning source record (status, eligibility and erased identity fields stay as erasure left them, in PostgreSQL and the local store).
- Commerce conversions: when an order's campaign scope widens or changes, the campaign-scoped purchase outcome written earlier is superseded rather than left active with stale revenue.
- Commerce purchase conversions: when the order ledger stops confirming a purchase it confirmed earlier (for example an order revision puts it in `amount_conflict`), the producer now marks its own conversion `unconfirmed` (`ConversionRepository.mark_unconfirmed`, attribution-ineligible), deactivates its active attribution runs so campaign credit stops counting it, and marks its buyer, campaign and session-episode outcome-truth rows `superseded`, instead of leaving the old confirmed purchase in place; a later confirming pass restores it (the PostgreSQL merge now moves `attribution_eligible` with the winning source, never for a privacy-tombstoned row), and client or webhook reports are never withdrawn.
- DSR erasure: the activity session-episode plane now honors a legal hold on any store it deletes from (`episode_session_index`, `episode_source_event_index`, `episode_conversion_outcome_index`), not only the session index, so a held conversion index row is no longer deleted.
- Commerce purchase conversions: a ledger `amount_conflict` (a completed payment whose amount or currency differs from the order) no longer confirms a purchase in the conversion producer or the computed commerce totals; refunds are deduplicated by `(provider, adjustmentId)`, so two providers reusing one adjustment ID both count; and concurrent conversion passes for one person claim a recompute ticket (`commerce_conversion_recompute_tickets`), so a pass that read pre-refund evidence and wrote last is followed by a fresh pass instead of restoring the pre-refund value.
- Commerce value: concurrent recomputations for one subject no longer let a pass that read older evidence supersede newer totals. Each pass claims the subject's next recompute ticket (an atomic counter in the shared `commerce_value_recompute_tickets` store, keyed by a digest of tenant, subject kind and id) before reading, and recomputes after writing if a later pass started meanwhile, so the last write always reflects the newest evidence.
- Run-linked AgentExecutions: lifecycle and invocation-link updates are now conditional writes (`AgentExecutionRepository.record_if_unchanged`, guarded by a per-row `revision`). Before, a start event that had read the run before a failure landed could overwrite `failed` with `running` and drop the end time and failure evidence; now the losing writer re-reads and recomputes.
- Execution360 source provenance: an SDK event joined without an observation envelope now yields provenance on PostgreSQL. Its `TIMESTAMPTZ` event time is returned as a `datetime`, which `EvidenceRef.observedAt` rejected; it is now serialized as ISO-8601.
- Episodes: concurrent writes to one episode no longer lose evidence. Appends, journey and touchpoint links, close and reopen now go through `EpisodeStore.update`, an atomic read-modify-write that retries on conflict, instead of writing back a snapshot read earlier. Each person's session activity is merged into its session episode in one atomic update (create, reopen or extend), so two workers handling events for the same session keep both events.
- Sign-in rate limits and emailed codes now use the platform's shared cache (`CacheClient`, Redis or DynamoDB) instead of reading a `_redis` attribute the client never had, which left them in per-process memory. Every API process now counts against the same budget; each throttle window gets its own counter key, so concurrent hits never reset each other; and an emailed code is compared in constant time and accepted only once, even for overlapping requests. A non-ASCII code (for example fullwidth digits) is now a wrong code instead of a server error, for emailed codes and authenticator codes alike. Shared throttle windows, emailed codes and two-step challenges are read with strongly consistent reads (`CacheClient.get(..., consistent=True)`; DynamoDB `ConsistentRead`), and each emailed code has its own issuance id, so a resend during verification is never removed. A login refused by the address-wide limit gives its attempt back to the throttle window that counted it, never to a newer one, so a delayed refund cannot leave a window below its real count.
- Feed ingestion: revoking or expiring a source's data-rights grant now stops `/v1/ingest/feed` (and Dune ingestion) for that source. The tenant-only legacy fallback applies only to sources that have never had a grant and only counts feed rows written before grants were required; a lake-denying grant or an unreadable rights authority denies.
- Selecting a provider account creates its `organization_system` grant under a per-source claim in the shared cache, so overlapping selections no longer create two grants that leave the source ambiguous and refuse its syncs.
- Two-step verification: sign-in now refuses (`503`) instead of skipping the second factor when the user record cannot be read; challenges and pending enrolments use the shared cache instead of process memory, so any API process can finish them; and overlapping verifies are serialized per user, so a challenge, recovery code or authenticator time step can be used only once.
- View-only members can manage their own two-step verification. The four `/v1/me/mfa` POSTs (enroll, confirm, disable, replace recovery codes) change only the caller's own record, so from a signed-in user session they now need `read` instead of `write`; other credentials still need `write`.
- `/v1/me/sessions` now covers only the signed-in person's own sessions. Before, it listed every member's sessions, any member with `write` could revoke a teammate's, and "sign out everywhere else" signed out the whole team. Viewers can now revoke their own sessions (including `aether auth logout`), and owners and admins see which members have two-step on in Settings → People. Settings → Security points to where each person manages two-step and sessions instead of listing two-step as unavailable.
- A delayed agent-execution start no longer overwrites a reported failure reason. Every episode an event produces (for example a session episode and a semantic stream) now receives that event's touchpoint and journey links. A data-subject erasure deletes the person's computed results, active and superseded, with their restatement rows (component `subject_computed_results`).
- Session episode ids are now derived from an unambiguous encoding of the person and session ids, so ids containing `:` can no longer collide. A journey version's stored touchpoint list is decoded before its episode-link scan, and an unreadable list records no scan instead of a complete one.
- Admin sign-out of a member (and signing out other sessions) now revokes every active session, not just those within the newest 1,000 records. Run-linked agent execution updates keep the approval, policy and reasoning evidence already on the row. When a subject's commerce evidence can no longer support a total, its earlier computed totals are superseded by unavailable results instead of staying current.
- Economic360 now keeps computed commerce gross, refunds and net as separate measures; only net counts toward a subject's value total, and none reads as campaign spend. Person-session episodes are indexed by an unambiguous encoding of the person and session ids, and an indexed episode is reused only for the same person and session. Social record ingest drops a nested `records` array, so every projected record goes through the binding checks and provenance stamps.
- Communication webhook messages now keep the recipient identity binding and consent receipt the webhook resolved; before, the Silver envelope dropped the connector marker and every webhook message lost them, so Communications 360 `policy_state` and the recipient's Profile 360 communications read unknown. Communications 360 now claims each current consent decision for `policy_state`. An SDK event whose context names a `sourceConnectorId` can no longer vouch for a recipient binding or consent receipt.
- A data-subject erasure of person-session episodes now also deletes the conversion index rows that link a paid conversion to one of those episodes (component `activity_session_episodes`).
- Commerce value and social follows: computed commerce value counts each order once, at its latest revision, and now includes refunds, each once by its ledger refund ID; it publishes nothing when the ledger flags a conflict, an order's current revision is ambiguous, one refund ID carries divergent amounts, or an adjustment is not a refund. Imported follows between bare account ids now promote, because their refs are normalized to `<platform>:<id>` before the identity bindings are looked up.
- Person-session episodes: a data-subject erasure now deletes the subject's session episodes, their `(person, session)` index rows and the source-event index rows pointing at them (component `activity_session_episodes`). Late activity for an earlier session no longer leaves two sessions open and lets a later session join the wrong episode, and two sessions that start at the same instant get separate episodes. Run-linked agent executions re-check their workflow definition link when a delayed start moves the start time earlier, and a long run's later steps keep their own invocation links.
- Owners and admins can reset a member's two-step verification (for a lost authenticator and recovery codes) and sign a member out of every session, from Settings → People or `POST /v1/account/organization/members/{member_id}/two-step/reset` and `.../sessions/revoke`. Neither works on the organization owner or on your own membership, and each is recorded in the audit log.
- `aether auth login` (Access Kit CLI) finishes sign-ins that need a code: it asks for the 6-digit code emailed on a first-time sign-up and for a two-step verification code (authenticator or recovery code) when the account has one, retries a refused code up to three times, and stores nothing until a session is issued.
- The pilot Terraform plan policy allows the Google and Apple Auth0 social connections and their Aether client associations, which are created when their credentials are provisioned. In the pilot the Google association holds only the Aether clients (`social_kyber_enabled=false`), and the policy refuses an association change that enables Kyber or drops an enabled client; deleting or replacing them is still rejected.
- x402 settlement observer: a report whose terms differ from an already verified receipt for the same transaction is now `conflicting` and records nothing; settled events carry the verified receipt's terms, never the report's.
- Propagation no longer uses stored venue fills whose data-rights grant has since been revoked (or replaced by re-linking); they are excluded with `revoked_grant_fills_excluded`, and an unreadable grant authority excludes them with `fill_grant_authority_unavailable`.
- An unchanged propagation recompute leaves the saved run intact instead of overwriting it with a self-superseding record.
- dYdX default-subaccount fills attribute to their linked address in propagation.
- Bybit HTTP-200 application errors (`retCode`) are failed reads (`auth_error`, `rate_limited`, `client_error`) instead of healthy empty pages, so a rejected key is never marked verified.
- Dated futures with different expiries are separate registry instruments (`dated_future:<venue>:<market>`).
- The generated TypeScript catalog mirror (`packages/shared/connector-taxonomy.ts`) now includes the derivatives venue group (`DERIVATIVES_VENUE_FAMILIES`) and the `markets_trading` experience bucket; it had skipped the 16 venue capabilities.
- An unchanged propagation recompute now refreshes the saved run's provenance (`grant_refs`, `population_digest`) in place when it moved, so `linked_population_changed` clears without a self-superseding record.
- Kyber Google step-up requests the `auth_time` claim explicitly (`claims` parameter, `max_age=0`) and no longer sends the undocumented `prompt=login`.
- The propagation page's default window is formatted in the browser's local time, so the submitted window is no longer shifted by the UTC offset.
- The propagation page keeps the server's `stale` / `stale_reasons` after a recompute instead of always showing the run as current.
- Kalshi and Coinbase Financial Markets key links take the PEM private key in a multiline field, so pasted keys keep their line breaks.
- SDK manifest signatures now work end to end. The backend signs each delivered manifest with ES256 (ECDSA P-256) over a canonical JSON form, derived from `SDK_CONFIG_SECRET` so clients only need a public key; web, iOS and Android verify it with `manifestPublicKey` (print it with `scripts/sdk_manifest_public_key.py`). Previously the backend signed one payload with a server secret while the web and native clients verified two different, incompatible payloads with a client-held HMAC key, so no client could verify a real manifest. Specification and shared test vectors: `docs/reference/sdks/manifest-signing.md`, `tests/fixtures/sdk/manifest-signing-vectors.json`.
- The iOS and Android SDKs read the remote manifest from the top level of the response instead of the `data` envelope the backend returns, so they never applied one. They now unwrap the envelope.
- The web SDK no longer skips manifest verification when WebCrypto is unavailable; with a public key configured it now fails closed.
- React Native advertised `manifestSignatureVerification: true` with no verification path. It now forwards `manifestPublicKey` to the native SDKs and verifies the JS manifest path through a new native `verifyManifest` method (Hermes has no WebCrypto), failing closed; `sdk-parity.json` gains an explicit `unsupported` status for recorded gaps.
- `bump_version.py` now writes and checks the root `VERSION` file and rejects numeric prerelease identifiers with leading zeroes.
- The React Native podspec pins `AetherSDK` to the current minor for 0.x versions instead of the major.
- `Web3TransactionProjector` handles `wallet` and `transaction`, and the projector ownership registry now declares them, so `validate_projector_ownership.py` passes.
- The ingestion worker `*_total` counters are in the canonical meter list, so `validate_meter_names.py` passes.
- `bump_version.py` validated SDK/native version constants it never rewrote, so a platform bump failed the check and named a command that could not fix it. The remediation now names the SDK release script for those surfaces, and `bump-sdk-version.sh` plus the release workflow carry the loader and backend constants.

Note: the earlier `pending` note for the Reconciled Control Plane is superseded by the Program A+B entry above: the spine is now `in_flight` with the authority/non-ownership check verified, and every control-plane capability remains flag-gated off (`AETHER_RECONCILED_CONTROL_*`).

## [0.1.0-alpha.0] - 2026-09-09

### Added
- Fixed: chargeback risk binds to the matched purchase's own buyer and reuses the persisted adjustment on replay; observed approval decision ids are reserved with a conditional write; `silver_journey_step_facts` has a storage policy.

- Canonical repository structure.
- Version policy.
- Release policy.
- Documentation source-of-truth model.
- SDK parity documentation.
- Connector lifecycle documentation.
- Contract coverage documentation.
- Root architecture gateway.
- Product language source of truth.
- PR alignment template.
- Architecture decision records (ADR-0001 through ADR-0009).
- Developer quickstart guide.
- Operations documentation.
- Security documentation structure.

### Changed

- Reset public product versioning to pre-production SemVer.
- Reorganized legacy root architecture folders under `docs/archive/`.
- Updated architecture docs to reflect contract-governed ingestion and graph projection.
- Normalized SDK language around thin clients and `/v1/batch`.
- Normalized provider/connector language.

### Removed

- Deprecated root-level architecture folders.
- Stale SDK endpoint references.
- Misleading production-release language.

---

## Internal Development History

The entries below record internal development milestones under the legacy
numbering scheme (v8.x, v7.x, etc.). These versions were never published
externally. The first public pre-release is `0.1.0-alpha.0` above.

---

## Unreleased — Hosted Agent Control Plane

### Tenant-scoped control plane for the Agent Layer
- **Durable runtime repository** (`services/backend/services/agent/runtime_repository.py`)
  persists objectives, plans, steps, checkpoints, events, review batches,
  staged mutations, controller heartbeats, worker runs, catalyst triggers,
  and kill-switch state via the shared `get_store` abstraction.
- **Operator API** under `/v1/agent/*` (`services/backend/services/agent/routes.py`):
  controller health, objective submit/list/detail, pause/resume/cancel,
  dispatch, review-batch approve/reject, timeline/events, heartbeat/status,
  and tenant-scoped kill-switch — with a consistent envelope, RBAC/tenant
  checks, idempotency keys, and secret redaction.
- **Hardened queue/worker** (`services/agents/task_queue/*`) — explicit routing for
  discovery/enrichment/verification/commit/recovery, idempotency headers,
  and safer Celery defaults.
- **Kyber wiring** — env-driven REST base URL and control-plane hooks in
  live modes; local mocked/demo mode preserved.
- **Migration + runbook** — `20260604_agent_control_plane.py`;
  `docs/AGENT-LAYER-PRODUCTION.md` covers envs, migration, and operator
  workflows. Unattended canonical graph mutation remains blocked.

---

## Unreleased — Cross-Device Journey Lifecycle

### Canonical journey events, SDK APIs, backend stitching
- **Shared contracts** (`packages/shared/events.ts`) — journey event family,
  consent mapping, and `JourneyPayload`/`JourneyContext` types. New canonical
  types: `journey_started/paused/resumed/continued/completed/abandoned/
  checkpoint`.
- **SDK APIs** — Web (`startJourney`…`checkpointJourney`,
  `getCurrentJourney`, `onJourneyResumed`, SPA checkpointing, visibility
  pause/continue) plus matching additive methods on Android, iOS, and the RN
  bridge. Journey events are consent-gated (analytics).
- **Ingestion** — validator accepts and normalizes journey types (including
  legacy encodings); new metrics `journey_events_{received,invalid,
  normalized}_total`.
- **Backend stitching** (`services/backend/services/journeys/`) — `JourneyStitchingService`
  (confidence scoring, handoff detection) with tenant APIs under
  `/v1/journeys/*` and admin health under `/v1/admin/journey-health/*`.
  Identity-resolve responses now carry `confidence`/`confidence_signals` so
  the Web SDK emits a canonical `journey_resumed` event.
- **Backward compatible** — all journey APIs additive; no migration required.

---

## Unreleased — Self-Serve Plans P1-P4, Pooled Quota & Per-Service Overage

### Plans, rate limiting, billing
- **P1-P4 self-serve plans** replace FREE/PRO/ENTERPRISE. Limits: P1
  100 RPM / 25K mo, P2 500 / 100K, P3 1,200 / 250K, P4 3,000 / 500K.
  Catalog in `shared/plans/catalog.py`.
- **34-service registry** with pattern-matched endpoint resolution and
  per-plan access matrix in `shared/plans/service_catalog.py`.
- **Tenant-scoped burst RPM** (`BurstRateLimiter`) — atomic Redis Lua
  INCR+EXPIRE per tenant per minute; multiple keys under one tenant
  share the pool.
- **Monthly pooled quota engine** (`QuotaEngine`) — per-service overage
  tracking via Redis hash; never blocks, only meters. Background
  `QuotaFlusher` snapshots Redis to durable `tenant_usage` PostgreSQL
  table every 60s.
- **Plan-based feature gate** — out-of-plan service calls return HTTP
  403 with structured `required_plan` upgrade message.
- **Per-service overage calculator** — dollar-accurate `OverageInvoice`
  records under three pricing options (A=Market Entry, B=Ideal/Fair,
  C=Premium) selected by `PRICING_OPTION` env var.
- **Threshold notifications** with per-period dedup: `quota.threshold.80`,
  `quota.threshold.90`, `quota.exhausted`, `quota.overage.daily_summary`,
  `burst.repeated_limit`.
- **Real billing endpoints** — `GET /v1/admin/tenants/{id}/billing`
  returns the new shape with plan/usage/overage/projected total;
  `GET /v1/admin/tenants/{id}/billing/usage` returns per-service
  breakdown.
- **Response headers** — `X-RateLimit-*`, `X-Quota-*`,
  `X-Quota-Overage`, `X-Access-Tier` on every successful response.
- **Prometheus metrics**, alert rules group `aether_rate_limiting`,
  and Grafana dashboard `rate-limiting.json` (9 panels).
- **Idempotent migrations** for `tenant_usage` and `overage_invoices`
  applied at startup.
- **New env vars**: `PRICING_OPTION` (A/B/C, default B),
  `QUOTA_REDIS_TTL_DAYS` (35), `QUOTA_FLUSH_INTERVAL_S` (60).

### Migration notes
- Existing API keys keep working; their legacy tier is mapped to a
  PlanTier at auth (FREE→P1, PRO→P2, ENTERPRISE→P4). Store explicit
  `plan_tier` on the key record to assign P3 or override.
- Billing endpoint response shape changed from stub to real schema —
  see `docs/BACKEND-API.md`.
- Set `PRICING_OPTION` explicitly in production. The startup validator
  fails fast on invalid values.

---

## v8.12.0 — Stablecoin, Derivatives & Interoperability Intelligence (2026-07-10)

Observation-only economic intelligence release: Stablecoin Intelligence
(canonical registry, peg/depeg valuation, finality/reorg handling, flow
aggregates), the Derivatives Intelligence runtime (read-only adapters +
simulator + conformance, order/position FSMs, stream gap handling,
Decimal-only P&L, reconciliation), and Interoperability Intelligence
(22-state message lifecycle FSM with TS↔Python parity, GUID correlation,
security-policy snapshots, LayerZero V2 reference adapter, six scaffolded
providers). Wired through the event/consent registries (110 events, 2
purposes), permissions, default-off feature flags, metering, silver/gold
projections, Profile360, Noesis/OODA, alerts, both frontends, and the
Kyber admin routers. `execution_by_aether = false` everywhere — Aether
never executes, relays, or recovers.

## v8.12.0 — First-Release Intelligence, Telemetry, Payments, AI Economics, and Kyber Operations (2026-07-09)

- **External Agent Telemetry Plane V1** — durable tenant-scoped agent deployment
  registry, deployment-aware telemetry context, `/v1/batch` deployment validation,
  server-side Agent Telemetry SDK, graph/Profile360 projections, Kyber diagnostics.
- **Payment Rail Observability V1** — named adapters for Privy, Stripe crypto
  onramp, Coinbase onramp/offramp, MoonPay buy/sell, and Bridge virtual accounts;
  canonical `FundingSession` with reconciliation; no generic webhook fallback.
- **AI Outcome Efficiency / AI Economics** — `ai_invocation_observed` event,
  `ai_execution_facts` read model, effective-dated price cards, cost selection
  hierarchy, workflow economics, Noesis instrumentation, `ai_outcome_efficiency`
  recommendation family. No raw prompt/completion content persisted.
- **Cluster Targeting Intelligence** — targeting intents, eligibility snapshots,
  exclusion-leakage detection, holdouts, journey deltas, export packages, and
  OODA suggestion integration. Aether observes; it does not execute campaigns.
- **Aether/Kyber One-Person Operations** — worker execution bridge, durable
  runtime stores, approval-to-commit staged graph mutation pipeline, durable
  briefings, alert compression, release readiness gates.

All new surfaces are feature-flagged and default OFF.

---

## v8.11.0 — Noesis 5/5 Production Release (2026-06-26)

### Added
- Fixed: chargeback risk binds to the matched purchase's own buyer and reuses the persisted adjustment on replay; observed approval decision ids are reserved with a conditional write; `silver_journey_step_facts` has a storage policy.

- **Evidence envelope** — All Noesis responses include `EvidenceEnvelope` with typed `EvidenceSource` provenance, `EvidenceClaim` classification (fact/computation/inference/recommendation), and `insufficient` flag.
- **Atomic rate limiting and token budget** — Lua-based atomic Redis scripts replace non-atomic TOCTOU patterns; `release()` method rolls back reserved tokens on LLM failure.
- **Tamper-evident audit log** — `NoesisService` calls `AuditLedger.record()` for all 15 query outcomes; SHA-256 chained entries in the security audit trail.
- **Startup configuration validator** — `NoesisStartupValidator` validates API keys, QPM/quota values, and provider names at app startup; raises `RuntimeError` with a clear error list on failure.
- **Capability registry** — `GET /v1/noesis/capabilities` returns surface-filtered intent descriptions with example prompts; LLM system prompt is auto-generated from this registry.
- **Health probe** — `GET /v1/noesis/health` returns dependency check status (200/503).
- **Circuit breakers** — `NoesisCircuitBreaker` wraps graph and LLM provider calls; CLOSED → OPEN → HALF_OPEN state machine prevents cascading failures.
- **Test infrastructure** — Schema contract tests, tenant isolation tests (6 intents, ForbiddenError on cross-tenant LLM injection), classifier evaluation suite (67 examples, ≥ 85% accuracy).
- **anthropic SDK** — `anthropic>=0.25` added to `[noesis]` optional dep group; installed in production Dockerfile.

### Fixed

- `NOESIS_DEBUG_ENABLED` now defaults to `false` in production (was `true`, leaking full QueryPlan).
- `query_stream` uses `model_dump(mode="json")` to prevent `datetime` serialization errors in SSE events.
- Classifier priority bug: high-confidence domain matches no longer fall through to low-confidence `entity_search`.

---

## v8.10.0 — Capture-to-Intelligence Foundation Phase 2 (2026-06-22)

### Added
- Fixed: chargeback risk binds to the matched purchase's own buyer and reuses the persisted adjustment on replay; observed approval decision ids are reserved with a conditional write; `silver_journey_step_facts` has a storage policy.

- **Canonical JSON registries** — `event-registry.json` and `consent-registry.json` as machine-readable source of truth; `generate_contracts.py` generates TS/Python artifacts with `--check` CI gate.
- **Eight-purpose consent model** — `personalization`, `credit` (explicit opt-in), `location` (explicit opt-in) added to five existing purposes across all SDKs and backend.
- **100+ new event types** across 11 new families: exposure, outcome, b2b, ecommerce, friction, server, identity_lc, web3_lc, comms, credit, location.
- **Silver fact tables** — 12 Alembic-managed fact tables with 10 projectors covering exposure, revenue, friction, agent execution, web3, and more.
- **Evidence-backed graph projections** — `SilverGraphProjector` emits graph edges only from Silver projector output; `source_event_id` required for all Silver-sourced mutations.
- **Gold intelligence endpoints** — 6 tenant-scoped aggregation endpoints under `/v1/intelligence/` (account-health, revenue, experience, exposure, agent, integration).
- **Profile360 Silver types** — `SilverFactsEnvelope` wire format and 7 dimension type aliases in `profile360-contract.ts`.
- **Aether + Kyber UI features** — account-health, revenue-intelligence, experience-friction, data-quality (Aether); data-pipeline, consent-governance (Kyber).
- **Governance extensions** — `ConsentRecord` with snapshot/mode/jurisdiction/GPC fields; retention-manifest endpoint; Silver DSR scoping.
- **CI enforcement** — consent-registry-parity gate, `test:contracts`/`test:privacy`/`test:ingestion-roundtrip` Makefile targets.

---

## v8.9.0 — Entity-Agnostic Profile360: Social, Financial, Business, Graph, Agentic Intelligence (2026-05-28)

### Added
- Fixed: chargeback risk binds to the matched purchase's own buyer and reuses the persisted adjustment on replay; observed approval decision ids are reserved with a conditional write; `silver_journey_step_facts` has a storage policy.

- **Profile360 intelligence expansion** — 13 new TypeScript type packages, 12 new ClickHouse gold schemas, 4 new backend services (pnl, signals, social, recommendations), 15+ new profile API routes. Covers any entity type: human, organization, AI agent, onchain protocol.
- **Social intelligence — 20+ platforms**: Reddit, YouTube, Snapchat, Pinterest, Telegram, Threads, Facebook, Twitch, Spotify, SoundCloud, Bluesky, Mastodon. Cross-platform follower deduplication and influence scoring via `gold_social_intelligence`.
- **Financial provider expansion**: `CONSUMER_FINTECH`, `PAYMENT_RAILS`, `MERCHANT_PAYMENTS` categories. `PlaidProvider`, tri-bureau `CreditBureauProvider`, `BrokerageProvider`. **51 providers across 17 categories** (up from 24 across 11).
- **Business entity intelligence**: `packages/shared/business-intelligence.ts` — `EcommerceProfile`, `SaaSProfile`, `BusinessCustomerIntelligence`, `CustomerRelationship`. Gold schemas: `gold_ecommerce_profile`, `gold_saas_profile`, `gold_customer_relationships`, `gold_payment_intelligence`.
- **Multi-hop graph traversal**: `GraphTraversalEngine` — BFS up to N hops, domain filter, PageRank-style scoring, 500-node cap. Endpoint: `GET /v1/entities/{id}/graph/traverse`.
- **Temporal + economic flow + agentic intelligence**: `gold_temporal_heatmap` (entity-agnostic), `packages/shared/economic-flow.ts`, `packages/shared/agentic-intelligence.ts`, `gold_economic_flow`, `gold_agentic_activity`.
- **PII masking**: 3 analyst role tiers (`analyst_readonly`, `analyst_standard`, `analyst_compliance`).
- **Consent**: extended to 8 purposes (added `credit`, `location`, `commerce`).
- **Graph extensions**: 13 new `VertexType`, 23 new `EdgeType`, 6 new `RelationType`.
- **Ad platform connectors**: Twitter Ads, Google Ads, LinkedIn Ads, Meta Ads, TikTok Ads. `gold_ad_spend` schema.
- **New entity kinds**: `ecommerce_company`, `saas_company`, `marketplace`, `content_creator`, `payment_network_entity`.

### Changed

- Entity-agnostic framing across all routes, SDK types, and docs. Replaced "DeFi/Web3 company" language throughout.
- CI: uv installs (20+ min → 1–2 min cold), parallel jobs, ML path filter.

### Fixed

- `extract_entities.py` catastrophic backtracking regex — replaced with line-by-line parser; `lint-docs` CI no longer hangs.
- Entity plane name test assertions updated for Phase 3 domain-agnostic renames.

---

## v8.8.0 — SDK Alignment, Agent Layer Multi-Controller, Commerce Control Plane, Audit Remediation (2026-04-05)

### Production audit remediation (monorepo-wide)
- **`@olympuslabs/aether-shared` workspace**: `packages/shared/` promoted to first-class npm workspace with `exports` map; React Native imports migrated from fragile relative paths to `@olympuslabs/aether-shared/*`.
- **Backend Docker buildable**: repaired broken `COPY` paths in `services/backend/Dockerfile`; added `.dockerignore` to strip unrelated subsystems from every backend build context.
- **ml-serving stage pinned**: `target: serving` added to both root and staging docker-compose so Docker no longer builds the default-last `monitoring` stage that lacked the `serving/` module.
- **Staging compose context fix**: staging ml-serving now points at `../../services/ml` (where the ML Dockerfile's relative COPY instructions resolve).
- **Kyber service added to docker-compose** with host port 8081→8080 (no ml-serving collision) and wget `/health` check.
- **Python version floor** raised to `>=3.10` across root + ML subsystems; ruff `target-version = py310`.
- **React Native test suite**: real vitest suite with hoisted NativeModule mocks (replaced placeholder `echo` script); 8 tests passing.
- **Kyber E2E workflow**: new path-scoped `.github/workflows/kyber-e2e.yml` running component + integration + Playwright on every apps/kyber or packages/shared change; strict-mode locator collision fixed (`text=Command` → `getByRole('heading', {level: 1})`).
- **Circular-dependency CI gate** via `npx madge --circular`.
- **CI path parameterization**: `BACKEND_DIR`, `ML_DIR`, `AGENT_DIR` hoisted to env/vars in `repo-health.yml` and `Makefile`.
- **License parity**: every package.json aligned to `UNLICENSED`.
- **Stale removals**: `RootPackageSDK.json` (duplicate manifest) and `docs/archive/legacy-architecture/backend/main.py` (stale 10-service entrypoint) deleted.
- **Release tooling**: `bump_version.py` + `validate_docs.py` now cover `packages/shared`, `apps/kyber`, and the rollback/migration/smoke-test runbook headers.

---

## vNext+1 — Agentic Commerce Control Plane (L3b+)

### New
- **Full x402 v2 commerce control plane** extending the existing x402 capture subsystem (L3b).
  Orchestrates: preflight → challenge → policy → approval → authorize → verify → settle → entitle → grant → fulfill.
- **Mandatory approval for ALL spend classes** (Day-1 GA default via `COMMERCE_APPROVAL_REQUIRED_ALL=true`).
- **Protected Resource Registry** covering all 5 Aether-native resource classes: `api`, `agent_tool`, `priced_endpoint`, `service_plan`, `internal_capability`. Seeded with 7 Aether-native resources at tenant provisioning.
- **Stablecoin rails:** USDC on Base (`eip155:8453`) + USDC on Solana (`solana:mainnet`) with local + Circle v2 facilitators.
- **18 new graph vertex types + 22 new edge types** in the Intelligence Graph modeling the full commerce lifecycle.
- **28 new commerce event topics** under `aether.commerce.*` namespace.
- **Explainability endpoint** `GET /v1/x402/explain/{challenge_id}` returning full lifecycle trace including graph writes + events emitted.
- **Payment-Identifier idempotency** with 24h TTL, preventing duplicate settlements.
- **Entitlement service** with TTL expiry, SIWX binding hook, reuse tracking, and revocation.
- **Approval workflow FSM** with priority-based SLA (5m/15m/1h/4h), auto-expiry, escalation chain, evidence bundles, deterministic replay.

### Kyber integration
- New **Commerce Approvals** tab on Review page with real approve/reject/escalate/revoke actions wired through PermissionGate.
- New adapter `lib/api/commerce.ts`, schemas `lib/schemas/commerce.ts`, fixtures `fixtures/commerce.ts`.
- New feature hooks `features/approvals`, `features/commerce`, `features/entitlements` with mocked/live mode parity.
- New components `ApprovalQueue`, `LifecycleTraceView` under `components/commerce/`.

### Auth / Audit
- 13 new permission scopes and 18 new audit actions for the commerce subsystem.

### Tests
- Backend: 21 passing commerce tests (11 lifecycle integration + 10 unit).
- Kyber: 27 new commerce tests (16 schema + 11 component) — 79/79 total Kyber tests passing.

### Feature flags
- `COMMERCE_CONTROL_PLANE_ENABLED=true`, `COMMERCE_APPROVAL_REQUIRED_ALL=true`, `COMMERCE_V2_PROTOCOL=true`.

### Docs
- `docs/COMMERCE-CONTROL-PLANE.md`, `docs/APPROVAL-MODEL.md`, `docs/STABLECOIN-RAILS.md`, `docs/COMMERCE-OPERATOR-RUNBOOK.md`, `docs/AGENTIC_COMMERCE_BUILD_SPEC.md`, `docs/X402_AUDIT_REPORT.md`.

### Preserved
- Legacy x402 capture endpoints + models unchanged. Neptune/GraphClient, Kafka, lake tiers, Kyber adapter pattern untouched.

---

## vNext — Agent Layer: Multi-Controller Internal Autonomy Architecture (Unreleased)

### Architecture
- Reworked agent layer from flat single-controller to multi-controller hierarchy: Governance > Nous > Domain Controllers > Teams > Workers
- 10 controllers: Governance, Nous, Intake, Discovery, Enrichment, Verification, Commit, Recovery, Kinesis, Catalyst
- Cycle: aggressive shared continuation runtime (not a controller) with policy/budget/stopping enforcement
- Atoms: optional identity + mascot layer for controllers, teams, and workers
- Durable objective runtime with Plan/PlanStep lifecycle
- Staged mutation review system with 5-class classification — all mutations require human approval
- Kinesis: objective continuity, checkpointing, briefing, handoff, run history
- Catalyst: unified scheduling/wake engine with 7 trigger types, missed-fire handling, orphan cleanup
- CLI dashboard: Feed/Timeline, Kanban/Objective Board, Controller Health Console
- Internal event bus for agent-layer events
- Graph staging interface for approved mutation commits
- Controller Hub as single assembly/wiring point

### Preserved
- Queue backends (heapq + Celery/Redis), worker guardrails, specialist workers, feedback learning loop

### Production Hardening
- Data Ingestion Layer: production sink implementations (Kafka via REST Proxy, ClickHouse via HTTP API, S3 via HTTP PUT, Redis via RESP protocol) using only Node.js built-in modules
- Redis cache client: real RESP protocol client with connection management, pipelining, AUTH/SELECT, reconnect with exponential backoff
- GeoIP resolver: local database file with binary search lookup and LRU cache (no per-event network calls)
- Backend Dockerfile: multi-stage build, non-root user, healthcheck directive, production-only dependencies
- Version alignment: all Data Ingestion sub-packages synced to v8.7.0, wildcard dependencies pinned
- License unification: all sub-packages aligned to Proprietary license
- Duplicate package name resolution: Data Lake renamed to `aether-datalake-backend`
- Build infrastructure: missing `tsconfig.build.json` created, 644 lint issues auto-fixed
- Test coverage expanded: auth middleware, tenant isolation, API contracts, cache layer tests added
- Root SDK reference files: all broken imports fixed across 13 TypeScript files

---

## v8.7.1 — Production Hardening (2026-04-03)

### Infrastructure
- Data Ingestion Layer: production sink implementations (Kafka via REST Proxy, ClickHouse via HTTP API, S3 via HTTP PUT, Redis via RESP protocol) using only Node.js built-in modules
- Redis cache client: RESP protocol client with AUTH/SELECT, reconnect backoff, pipelining
- GeoIP resolver: local database file with binary search and 50k-entry LRU cache
- Backend Dockerfile: multi-stage build, non-root user, healthcheck, production-only deps

### Testing
- 124 new tests: auth middleware, tenant isolation, API contracts, cache layer
- Total: 315 core + 152 ML = 467 tests, 0 failures

### Fixes
- Version alignment: all sub-packages synced, wildcard deps pinned, internal dep refs updated
- License unification: all sub-packages aligned to Proprietary
- Root SDK reference files: all broken imports fixed across 13 TypeScript files
- `sync_docs.py` made deterministic via `git ls-files`
- 644 lint issues auto-fixed, 9 junk files removed

---

## v8.7.0 — Cross-Domain Intelligence, Web3 Coverage, Privacy Control Plane (2026-03-25)

### Web3 Coverage Service (NEW)
- **NEW**: Registry-first Web3 intelligence system — 31 chains, 40+ protocols, 24 apps, 16 tokens
- 18 new graph vertex types (Chain, Token, App, FrontendDomain, GovernanceSpace, etc.)
- 27 new graph edge types (USES_PROTOCOL, TOUCHES_DOMAIN, HOLDS_TOKEN, MIGRATED_TO, etc.)
- Classification engine: 40+ EVM method selectors → canonical actions, contract/domain attribution
- Protocol migration detection and tracking
- 29 endpoints: chain/protocol/contract/token/app/domain CRUD, classification, observations, coverage

### Cross-Domain TradFi/Web2 Intelligence Service (NEW)
- **NEW**: Unified business, TradFi, and Web intelligence graph
- 10 entity types, 13 ownership roles, 16 institution types
- Full trade lifecycle: 16 account types, 16 instrument types, orders, executions, positions, balances
- 30+ business event types (quote lookup, watchlist, order ticket, KYC step, etc.)
- 15 compliance action types with cross-domain identity fusion
- 16 new graph vertex types (Institution, FinancialAccount, Instrument, Order, etc.)
- 30+ new graph edge types (OWNS_ACCOUNT, HOLDS_POSITION, TOKENIZED_AS, OVERLAPS_WITH, etc.)
- 34 endpoints: institutions, accounts, instruments, trades, compliance, events, links, fusion

### Privacy, Policy, and Hardening Control Plane (NEW)
- **NEW**: 7-tier data classification (PUBLIC → HIGHLY_SENSITIVE) with 40+ field mappings
- RBAC (7 roles) + ABAC + purpose-based access control (7 purposes)
- Field-level masking (6 access levels: FULL, MASKED, METADATA_ONLY, DENIED, etc.)
- Graph traversal policy: inferred edges restricted by confidence + role
- ML training eligibility: 5 states (eligible, excluded, consent_required, anonymized_only, aggregate_only)
- DSAR workflow: 6 GDPR rights with SLA tracking and cascading deletion
- 8 deletion behaviors (hard_delete, pseudonymize, tombstone, edge_sever, key_destroy, immutable)
- Log redaction: PII stripping for all log payloads
- PolicyMetadata attachable to any graph object, edge, feature, or export

### Platform Summary
- **31 services**, **246 endpoints**, **24 provider connectors**
- **52 graph vertex types**, **90+ graph edge types**
- Tests: 106 passed, 0 regressions

---

## v8.6.0 — Intelligence Platform Completion (2026-03-25)

### Profile 360
- **NEW**: Holistic user/entity omniview composing all Aether subsystems
- 8 endpoints: full profile, timeline, graph, intelligence, identifiers, provenance, resolver, lake data

### Population Omniview Intelligence
- **NEW**: Macro-to-micro group intelligence (segments, cohorts, clusters, communities)
- 12 endpoints: summary, groups, trends, members, intelligence, compare, entity memberships, explain

### Expectation Engine (Negative-Space Intelligence)
- **NEW**: Detects what SHOULD have happened but did NOT
- 11 endpoints: summary, contradictions, silence, group gaps, entity scan, explain, signals
- 12 signal types including identity contradiction, broken sequence, source silence

### Behavioral Continuity & Friction Layer
- **NEW**: 10 derived signal families from existing data
- Engines: intent residue, wallet friction, identity delta, pre/post continuity, sequence scars, source shadow, reward near-miss, social-chain lag, CEX-DEX transition, behavioral twins
- 5 endpoints: entity scan, signals, trigger, summary, registry

### RWA Intelligence Graph
- **NEW**: Tokenized real-world asset observation, analysis, and scoring
- 14 asset classes, 8 chain environments, 7 policy types, 13 cashflow types, 6 exposure types
- Engines: exposure graph, policy simulation, reserve credibility, redemption pressure
- 14 endpoints: assets CRUD, policies, simulate-transfer, cashflows, exposure, scoring, holders

### Non-Blocking Productization
- Grafana dashboard JSON (10 panels)
- Prometheus alert rules (10 rules across 3 groups)
- WebSocket chain listener with reconnect/backoff/health
- Population snapshot scheduling
- ML drift monitoring automation

### Release Hardening
- Fixed all stale comments/docstrings
- Added 31 endpoints to BACKEND-API.md
- Fixed version drift root cause in bump_version.py
- Reconciled iOS/Android/DataIngestion/DataLake version numbers
- Webhook delivery, export generation, Node.js ingestion explicitly dispositioned

### Totals
- **29 services**, **184 endpoints**, **24 provider connectors**
- **106 tests passing**, CI green

---

## v8.5.0 — Data Lake, Intelligence API, Provider Expansion (2026-03-24)

### Data Lake (Phase 2)
- **NEW**: Bronze/Silver/Gold medallion repositories (`repositories/lake.py`)
- **NEW**: `POST /v1/lake/ingest` — batch ingest with source_tag and idempotency
- **NEW**: `POST /v1/lake/rollback` — rollback by source_tag across tiers
- **NEW**: `GET /v1/lake/audit/{domain}/{tag}` — audit trail per source_tag
- **NEW**: `POST /v1/lake/materialize` — write Gold metrics/features
- **NEW**: `GET /v1/lake/quality/{domain}` — data quality checks
- **NEW**: `GET /v1/lake/status` — record counts per domain per tier
- **NEW**: 6 domain-specific lake instances: market, onchain, social, identity, governance, tradfi

### Feature Materialization (Phase 3)
- **NEW**: `materialize_wallet_features()` — wallet features from Silver → Gold → Redis
- **NEW**: `materialize_protocol_features()` — protocol features with same pipeline

### Graph Mutations (Phase 4)
- **NEW**: Lake-to-graph edge builders: wallet↔protocol, wallet↔social, governance
- **NEW**: `run_full_graph_build()` — orchestrates all edge builders per entity

### ML Model Registry (Phase 5)
- **NEW**: `register_model()` — store metadata with artifact path and metrics
- **NEW**: `promote_model()` — candidate → active (retires previous)
- **NEW**: `rollback_model()` — reactivate most recent retired version
- **NEW**: Model versioning lifecycle: candidate → active → retired

### Intelligence API (Phase 6)
- **NEW**: `GET /v1/intelligence/wallet/{address}/risk` — composite trust score
- **NEW**: `GET /v1/intelligence/protocol/{id}/analytics` — Gold-tier protocol data
- **NEW**: `GET /v1/intelligence/entity/{id}/cluster` — graph identity cluster
- **NEW**: `GET /v1/intelligence/alerts` — anomaly alerts from Gold
- **NEW**: `GET /v1/intelligence/wallet/{address}/profile` — full wallet profile

### Provider Expansion (Phase 1 continued)
- **NEW**: 8 additional provider connectors (total: 24 across 11 categories)
  - DeFiLlama, CoinGecko, Binance, Coinbase (market data)
  - Polymarket, Kalshi (prediction markets)
  - Farcaster, Lens Protocol (Web3 social)
  - ENS, GitHub (identity enrichment)
  - Snapshot (governance)
  - Chainalysis, Nansen (on-chain intelligence, contract-gated)
  - Massive, Databento (TradFi, contract-gated)
- **NEW**: 7 new `ProviderCategory` enum values

### Deployment
- **NEW**: `deploy/staging/bootstrap.sh` — one-command staging deployment
- **NEW**: `deploy/staging/docker-compose.staging.yml` — full staging stack
- **NEW**: `scripts/generate_secrets.py` — production secret generation
- **NEW**: `scripts/validate_infra.py` — infrastructure validation
- **NEW**: Environment gating: ML serving refuses stub models in staging/prod
- **NEW**: Rewards scoring logs DEGRADED warning in non-local heuristic fallback

### Documentation
- **NEW**: `REPO_AUDIT.md`, `IMPLEMENTATION_PLAN.md`, `PROVIDER_MATRIX.md`, `EXECUTION_TRACKER.md`
- **UPDATED**: Root README.md — reflects lake/intelligence/provider architecture
- **UPDATED**: docs/CHANGELOG.md — Phases 2–7 documented
- **UPDATED**: docs/PRODUCTION-READINESS.md — truthful infrastructure status

---

## v8.4.0 — Production Infrastructure + A2H Layer (2026-03-23)

- **NEW**: A2H relationship layer with 4 edge types and event topics
- **NEW**: All infrastructure backends replaced: Redis, PostgreSQL, Neptune, Kafka, Prometheus, eth_account, PyJWT, graphql-core, asyncpg, aiokafka
- **NEW**: Oracle signing/verification with real secp256k1 ECDSA and keccak256
- **NEW**: Admin API key provisioning with Redis auth cache
- **NEW**: Middleware async auth and distributed rate limiting
- **NEW**: PostgreSQL service in docker-compose with health checks
- **NEW**: /v1/metrics Prometheus endpoint, aggregate /v1/health with DB probe
- **NEW**: Subsystem docs (Cache, Events, Database, ML Training)
- **NEW**: SECRET-ROTATION.md runbook, CONTRIBUTING.md
- **MODIFIED**: Edge type count 13 → 19
- **FIXED**: Oracle verifier simulated crypto → real keccak256 + ecrecover
- **FIXED**: Rewards fraud scoring → ML-backed with heuristic fallback
- **FIXED**: All sync/async mismatches in middleware

---

## v8.3.1 — Model Extraction Defense Layer (2026-03-18)

- **FIXED**: Web SDK production hardening — corrected `ConsentState` fallback defaults, fixed isolated-module loader exports, and added regression coverage for offline cached-loader recovery plus concurrent-load deduplication
- **FIXED**: Test harness resilience — backend async integration tests now auto-run under AnyIO when `pytest-asyncio` is not installed

- **NEW**: `security/model_extraction_defense/` — modular defense layer against model extraction and knowledge distillation attacks
- **NEW**: Query rate limiter with dual-axis sliding window (per-API-key + per-IP), three time windows each
- **NEW**: Query pattern detector — detects systematic feature sweeps, input similarity clustering, uniform random probing, bot-like timing
- **NEW**: Output perturbation layer — logit noise, top-k clipping, entropy smoothing, precision rounding; scales with risk score
- **NEW**: Model watermarking — HMAC-based probabilistic bias embedding, verifiable across many queries for forensic identification
- **NEW**: Canary input detector — secret-seed trap inputs with lazy auto-init from observed feature dimensionality
- **NEW**: Extraction risk scorer — EMA-smoothed aggregate score driving response degradation across 4 tiers
- **NEW**: Defense metrics — thread-safe counters with Prometheus exposition format export
- **NEW**: Background cleanup task — daemon thread, asyncio coroutine, and Celery beat modes
- **NEW**: Admin CLI — watermark verification, canary generation, metrics inspection
- **NEW**: `ModelExtractionDefenseConfig` in backend settings with 16 env vars and production validation
- **MODIFIED**: ML serving API — all 8 prediction endpoints + batch endpoint wrapped with defense middleware
- **MODIFIED**: Backend middleware — extraction defense checks on `/v1/ml/predict` routes
- **13 new files**, **4 modified files** — gated behind `ENABLE_EXTRACTION_DEFENSE=false` (default off)

---

## v8.3.0 — Provider Gateway: BYOK, Failover & Usage Metering (2026-03-09)

- **NEW**: `shared/providers/` module — unified abstraction layer for all third-party provider calls (blockchain RPC, block explorers, social APIs, analytics data)
- **NEW**: BYOK (Bring Your Own Key) — tenants store encrypted API keys via `POST /v1/providers/keys`, routed automatically at request time
- **NEW**: Automatic failover with circuit breaker integration — tenant BYOK → system default → fallback providers → `ServiceUnavailableError`
- **NEW**: Per-tenant, per-provider usage metering — request counts, latency, success rates, method-level breakdown
- **NEW**: 8 admin API endpoints under `/v1/providers/` — key CRUD, usage stats, health monitoring, provider testing
- **NEW**: 9 concrete provider adapters — QuickNode, Alchemy, Infura, GenericRPC, Etherscan, Moralis, Twitter, Reddit, Dune Analytics
- **NEW**: `AdaptiveRouter` composes with existing `ErrorRegistry` circuit breakers — provider failures auto-appear in `/v1/diagnostics/circuit-breakers`
- **NEW**: `ProviderGatewayConfig` with feature flag (`PROVIDER_GATEWAY_ENABLED=false` default) — zero impact until activated
- **MODIFIED**: `RPCGateway` delegates through Provider Gateway when enabled, falls back to direct QuickNode on failure
- **10 new files**, **4 modified files** — fully backwards compatible
- Backend service count: 20 → 21 (18 core + 3 IG)

---

## v8.2.0 — Automatic Traffic Source Detection (2026-03-07)

- **NEW**: Server-side `SourceClassifier` (`services/backend/services/traffic/classifier.py`) with O(1) domain lookup tables — 40+ social platforms, 17+ search engines, 14 email providers, 12 ad platform click IDs
- **NEW**: Priority classification chain: Click IDs (confidence 1.0) → UTM params (0.95) → Referrer domain (0.9) → Direct (0.5)
- **Web SDK**: Added `referrerDomain` extraction and `sessionStorage` persistence for SPA navigation
- **iOS SDK**: Expanded click ID capture from 2 → 12, expanded `CampaignInfo` with content/term/clickIds/referrerDomain, wired into `buildContext()`
- **Android SDK**: Expanded click ID capture from 3 → 12, added `campaignContext` JSONObject wired into `buildContext()`
- **Backend**: `POST /v1/track/traffic-source` now auto-classifies raw signals before storage — `traffic_type` no longer arrives as `"unknown"`
- **9 files changed**, ~277 lines added, zero classification logic in any SDK

---

## v8.1.0 — Security Hardening & Diagnostics (2026-03-07)

- **51 issues remediated** — 5 critical, 18 high, 18 medium, 10 low
- **NEW**: Diagnostics service (`/v1/diagnostics/`) — centralized error tracking with 6 admin endpoints
- **NEW**: `ErrorRegistry` — SHA-256 error fingerprinting, 13 categories, 5 severity levels, auto-classification
- **NEW**: `CircuitBreaker` — per-operation failure tracking (5 failures → open, 30s recovery)
- **FIXED**: Race condition in x402 economic graph, hardcoded JWT secret, API key stubs, unprotected IG endpoints, unlinked audit engine
- **FIXED**: RPC method injection, x402 header parsing, unauthenticated fraud routes, cross-tenant data leakage, sendBeacon API key leak
- **26 files changed** — 22 modified, 4 new

---

## v8.0.0 — Unified On-Chain Intelligence Graph (2026-03-06)

- **NEW**: 8-layer architecture (L0 On-Chain Actions through L7 Compliance) for human-to-human, human-to-agent, and agent-to-agent interactions
- **NEW**: 3 feature-flagged services — Commerce (L3a), On-Chain (L0), x402 Interceptor (L3b)
- **NEW**: 6 new graph node types, 13 new edge types layered onto existing Identity Graph
- **NEW**: Trust Score composite (weighted blend of existing ML models), Bytecode Risk scorer (rule-based)
- **NEW**: 2 new consent purposes (`agent`, `commerce`), DSR cascade extended to new vertex types
- **NEW**: Agent lifecycle tracking with decision records, ground truth feedback, confidence delta
- All layers disabled by default — progressive activation via `IntelligenceGraphConfig` feature flags

---

## v7.0.0 — Thin-Client Architecture + Identity Resolution (2026-03-05)

### Architecture

- **BREAKING**: Migrated all SDKs to "Sense and Ship" thin-client architecture
- All processing, ML inference, and classification offloaded to Aether backend
- SDK now collects raw data and ships via batched HTTP — zero client-side computation
- Server config fetched at init via `GET /v1/config` (replaces OTA update system)

### Identity Resolution

- **NEW**: Cross-device identity resolution — deterministic + probabilistic matching
- **NEW**: Device fingerprinting across all platforms (Web, iOS, Android, React Native)
- **NEW**: Identity graph with 7 new vertex types (DeviceFingerprint, IPAddress, Location, Email, Phone, Wallet, IdentityCluster)
- **NEW**: 5 deterministic signals (userId, email, phone, wallet, OAuth) — auto-merge at confidence 1.0
- **NEW**: 5 probabilistic signals (fingerprint similarity, graph proximity, IP clustering, behavioral similarity, location proximity) — weighted composite scoring
- **NEW**: Resolution rules engine with configurable thresholds (auto-merge >= 0.95, review >= 0.70, reject < 0.70)
- **NEW**: Admin review workflow for flagged merges (`/v1/resolution/pending`)
- **NEW**: Full audit trail for every resolution decision
- **NEW**: Safety mechanisms — max cluster size (50), 24-hour cooldown, fraud gate, undo capability
- **NEW**: IP enrichment via MaxMind GeoLite2 (geolocation, ASN, VPN/proxy detection)
- **NEW**: 7 event topics for resolution lifecycle (evaluated, auto_merged, flagged, approved, rejected, fingerprint.observed, ip.observed)

### Web SDK

**Removed modules:**
- `edge-ml.ts` — ML inference (intent prediction, bot detection, session scoring)
- `experiments.ts` — A/B testing (use feature flags instead)
- `performance.ts` — Web Vitals (use Sentry/DataDog)
- `feedback.ts` — Survey rendering (backend-rendered iframe)
- `update-manager.ts` — OTA data module system (backend serves config)

**Removed Web3 sub-modules:**
- `protocol-registry.ts` — Backend resolves protocols
- `dex-tracker.ts` — Backend classifies swaps
- `generic-defi-tracker.ts` — Backend handles DeFi categorization
- `wallet-classifier.ts` — Backend labels wallets
- `wallet-labels.ts` — Backend provides labels
- `portfolio-tracker.ts` — Backend aggregates portfolios
- `chain-registry.ts`, `evm-chains.ts`, `chain-utils.ts` — Backend resolves chains

**New modules:**
- `fingerprint.ts` — Device fingerprint collector (17 browser signals → SHA-256)

**Slimmed modules:**
- `ecommerce.ts` (290 → ~60 LOC) — 5-method thin stub
- `heatmaps.ts` (392 → ~80 LOC) — Raw coordinate emitter
- `funnels.ts` (357 → ~50 LOC) — Event tagger from server config
- `form-analytics.ts` (404 → ~80 LOC) — Field event emitter
- `feature-flags.ts` (394 → ~80 LOC) — Cache-only layer
- `auto-discovery.ts` (347 → ~60 LOC) — Minimal click tracker
- `traffic-source-tracker.ts` (431 → ~60 LOC) — Raw UTM/referrer shipper
- `semantic-context.ts` (406 → ~60 LOC) — Tier 1 only
- `reward-client.ts` (1532 → ~80 LOC) — Thin API client
- `web3/index.ts` (470 → ~150 LOC) — Simplified orchestrator
- All 7 VM trackers slimmed to ~40-60 LOC each

**Updated types.ts:**
- Removed: `IntentVector`, `BotScore`, `BehaviorSignature`, `SessionScore`
- Removed: `ExperimentConfig`, `ExperimentAssignment`, `ExperimentInterface`
- Removed: `PerformanceEvent` and ML/processing callback types
- Added: `FingerprintComponents` interface
- Added: `fingerprint` field in `EventContext`
- Added: `email`, `phone`, `oauthProvider`, `oauthSubject` in `IdentityData`

**Net result: ~12,700 LOC → ~5,200 LOC (59% reduction)**

### iOS SDK

- Slimmed `buildContext()` — sends only `{os, osVersion, locale, timezone}`, backend derives rest from headers
- Added device fingerprinting via CryptoKit SHA-256
- Added wallet tracking: `walletConnected()`, `walletDisconnected()`, `walletTransaction()`
- Added consent management: `grantConsent()`, `revokeConsent()`, `getConsentState()`
- Added ecommerce stubs: `trackProductView()`, `trackAddToCart()`, `trackPurchase()`
- Added feature flags: `isFeatureEnabled()`, `getFeatureValue()`
- Added `fetchConfig()` — loads server config on init
- Version bumped to 7.0.0

### Android SDK

- Slimmed `buildContext()` — sends only `{os, osVersion, locale, timezone}`, backend derives rest from headers
- Added device fingerprinting via MessageDigest SHA-256
- Added wallet tracking: `walletConnected()`, `walletDisconnected()`, `walletTransaction()`
- Added consent management: `grantConsent()`, `revokeConsent()`, `getConsentState()`
- Added ecommerce stubs: `trackProductView()`, `trackAddToCart()`, `trackPurchase()`
- Added feature flags: `isFeatureEnabled()`, `getFeatureValue()`
- Added `fetchConfig()` — loads server config on init
- Version bumped to 7.0.0

### React Native SDK

- **Deleted**: `OTAUpdateManager.ts` (361 LOC) — replaced by `GET /v1/config`
- **Slimmed**: `SemanticContext.ts` (238 → 69 LOC) — Tier 1 only, no sentiment/journey
- **Slimmed**: `Feedback.ts` (89 → 52 LOC) — removed survey factory methods
- Updated `AetherProvider` to fetch server config on init
- Added `getFingerprint()` — native bridge to device fingerprint
- **Net result: 1,064 LOC → 497 LOC (53% reduction)**

### Backend

- Added identity resolution service with 9 new files (engine, signals, rules, repository, routes, consumer, tasks, models)
- Added 8 new API endpoints under `/v1/resolution/*`
- Added IP enrichment to ingestion pipeline (MaxMind GeoLite2)
- Added 7 new graph vertex types and 9 new edge types
- Added 7 new event topics for resolution lifecycle

---

## v6.1.0 — Web2 Analytics & Multi-Chain Rewards (2025)

- Added Web2 analytics modules (ecommerce, feature flags, feedback, heatmaps, funnels, form analytics)
- Added multi-chain reward automation with oracle proofs
- Added architecture diagrams and documentation

## v6.0.0 — SDK Auto-Update & OTA Data Modules (2025)

- Added OTA update system with data module sync
- Added SHA-256 verification for downloaded modules
- Added CDN loader with intelligent caching

## v5.0.0 — Web3 Multi-VM Expansion (2025)

- Added 7 VM family support: EVM, SVM, Bitcoin, Move, NEAR, TRON, Cosmos
- Added DeFi protocol tracking across 15 categories
- Added portfolio aggregation and wallet classification

## v4.0.0 — GDPR & SOC2 Compliance (2025)

- Added consent management framework
- Added privacy-first data collection with consent gates
- Added semantic context with tiered data collection

## v3.0.0 — Agent Layer & Backend Services (2024)

- Added backend architecture with FastAPI services
- Added oracle signer for multi-chain proof generation
- Added fraud detection and attribution services

## v2.0.0 — Data Infrastructure (2024)

- Added data ingestion pipeline
- Added data lake with ETL processing
- Added ML model training infrastructure

## v1.0.0 — Initial Release (2024)

- Core analytics SDK for Web, iOS, Android
- Event tracking, identity management, session tracking
- Basic ecommerce and conversion tracking
