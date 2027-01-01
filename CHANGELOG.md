# Changelog

Aether is currently pre-production.

Versions before `1.0.0` are private alpha, beta, or release-candidate milestones.

## [Unreleased]

### Added
- Connected financial accounts (`/v1/observability/financial-accounts` and Settings → Integrations): Aether reads 26 kinds of exchange, wallet and payment account itself with a read-only key, on demand or hourly (`AETHER_FINANCIAL_ACCOUNT_SYNC_ENABLED`, off by default). A key that can trade or move money is refused, keys stay in the credential store, gaps stay listed, and disconnecting or erasing the person deletes the key. The Node server SDK has the same five calls.
- Web3 campaigns count swaps, mints, stakes and transfers on EVM networks and Solana beside deBridge routes. An admin stores the approved actions (`/v1/campaigns/web3-policy`), and `web3_campaign_refresh` rechecks them on a schedule (`AETHER_WEB3_CAMPAIGN_REFRESH_ENABLED`, off by default).
- Campaign wallets link to later financial reports (`/v1/campaigns/{id}/web3/finance`) for people who agreed to `financial_activity`. Both campaign reads are in the CLI and MCP access kit.
- Python SDK readers for Lighter, GMX, Privy, Bridge, Circle and Fireblocks, signed Coinbase keys, and `--check-key`, which reports whether a key can only read.
- Connected ad accounts can now sync by themselves. The `campaign_source_sync` worker pulls spend from Google, Meta and TikTok every 6 hours and from LinkedIn, X, Reddit and Microsoft every 12, runs "Sync now" requests within about a minute, and records each source's health. Until now requests were stored and never run. On in staging; off elsewhere until `AETHER_CAMPAIGN_SOURCE_SYNC_ENABLED=true`. The backend image now includes the Google Ads SDK, without which Google syncs always failed.
- Financial investigations: `delegation` compares reported actions with the period, amounts, daily limits and assets of recorded grants; `capital` matches bridge legs across networks; `control` shows wallets, funders and payees that connect several agents; `propagation` accepts `outage` to model one provider failing. Reads scan the subject's own reports first, so a busy tenant no longer hides them. Feed readers accept OAuth client credentials or a refresh token, a Bybit liquidation stream (not read live) and nine more mapping profiles. `connector-compatibility.yml` reads public sources weekly.
- Erasure now reaches people named only as a subject or participant of a financial feed report.
- Financial feeds: connector plans drafted from OpenAPI and GraphQL schemas, SQL sources (SQLite, PostgreSQL, DuckDB), public trade streams, position and balance snapshots, Stripe payment phases and six more account history readers (14 in total). Checkpointed reads detect a changed source schema and can submit corrections as linked reports (`supersedes_record_id`). `POST /v1/observability/mcp/intelligence` and Explore gain ten analyses: portfolio, liquidation distance, payment lifecycle, profitability, capital movement, control, replay, unusual activity, risk propagation and source completeness. Account, snapshot and payment readers are experimental and tested with simulated accounts only.
- Shared orders (`/v1/work-evidence/economics/shares*` and a tab on `/agent-economics`): two tenants can look at both sides of orders they both named. It takes a one-time code, an answer and a confirmation, shows dates, acceptance, units and amounts only, copies nothing, and ends as soon as either side ends it.
- `x402_recheck` worker: a pending x402 payment is read from the chain again, with a doubling wait, for three days. No second report is needed. The capture route also accepts short network names.
- Shared order alerts in the notification center: answered, opened, ended by the other side, and one week left.
- USDC payments are checked on Solana and every EVM network in `usdc_chains.py` (27 mainnets, 7 test networks), not only Base and Solana. An x402 payment on Solana now matches the seller's wallet through the token account it owns; before, it could be refused as `no_matching_transfer`. A Solana transfer counts only when the chain shows which token moved, and a payment report that names no network is `unknown` instead of Ethereum. The web client keeps the code of a refused request.
- Agent economics (WO-17, `/v1/work-evidence/economics/*` and the `/agent-economics` page; `FEATURE_WORK_EVIDENCE_ECONOMICS` plus the `WORK_EVIDENCE_ECONOMICS_TENANTS` list, on in the staging profile and off in production): shows whether an agent team earns what it spends, from append-only records the tenant reports. Only final money from a payer recorded as independent counts as earned; support, transfers and money the agents pay each other do not, and a missing record gives `unknown` with what would settle it. The same records can be read by a team that runs agents, a seller, a buyer or a wallet platform. Records come from the API, a CSV file or what Aether already holds (grants, attempts, costs, AI calls, order payments, x402 receipts and the linked accounts of agents that have a permission on record, joined on exact ids and refreshed daily once a person starts it). Shows spending rules and what broke them, who chose an action, stated agent moves, the earned cost ratio with a stricter checklist, permissions that ended but are still open on an account, and one payment split over several orders. Also adds an explanation behind each amount, a stress lab, a comparison with what was known on a past day, signed totals, a record of account roles, and counts for Kyber operators. It also warns when an agent's spending rules get looser, marks results that rest on a source that went quiet, turns a warning into a review with a recorded outcome, sends each new warning to the notification center once, compares its answer with simpler checks, shows the least data the answers need, and shows a seller when one account pays for several customers. Migration `20261225_agent_economics`. Aether pays, signs and blocks nothing.
- Trading observability follow-ups (WO-18b): a review with `checklist: seven_gate` must report all seven gates (authority, sell simulation, liquidity, concentration, creator history, final quote, freshness); a missing creator history lets an approval stand only with explicit `sizing: reduced`; a gate passing beyond its own threshold fails; orders report their protection (broker-held stop with its order ID, intended only, none) and one requiring protection without a broker-held stop is inconsistent. `GET /v1/profile/{id}/trading-reconciliation` reconciles reported orders with their fills, fees and protective stops over an optional window and portfolio, naming issues (overfilled, fills short of a filled status, fills complete but open, fills in another mode, protection missing, orphan fills) and never summing modes; it is the Access Kit read `trading.reconciliation` (CLI and MCP) and a Profile reconciliation card. Review fixes: intake refuses a report an erasure covers (by observed time); a tenant Dune refresh pulls nothing unless its grant holds and revoking stops the hourly schedule; the label scheduler needs `FEATURE_TRADING_OBSERVABILITY` too; schedule toggles keep a query change saved meanwhile; the registry cap counts only new labels; the Trading platforms page gets a per-query rollback. Production flags stay off.
- DSR erasure covers the five stores the storage inventory flagged, split by type: `subject_app_state` hard-deletes Noesis conversations the subject started (new conversations record `principal_id`) or that name them, reward rows naming them, and their display preferences; `audit_subject_pseudonyms` keeps the legal-retention `consent_audit_log` and `identity_decision_evidence` rows and replaces the subject's references with a keyed, tenant-scoped pseudonym (a legal hold keeps them as recorded).
- Agent session import (development only; `AGENT_SESSION_IMPORT_ENABLED`, off by default and in staging and production): hooks in `.claude/settings.json` record what a new Claude Code session in this repository did, without prompts, code, arguments or file paths, on the machine that ran it (`AETHER_SESSION_RECORDING=off` stops it); `scripts/agent_sessions/recorder.py export` writes one file; `/v1/agent-sessions` and the Agent sessions page inspect it, import it after confirmation, and list or delete it for that person only. Records are deleted 90 days after the session's last event and are covered by subject erasure.
- Trading observability (WO-18, ADR-015): reported trading observations (15 kinds, from control and strategy through intent, order, fill, rejection, position and performance) across web3, brokerage and prediction markets, with `backtest`/`practice`/`paper`/`live` modes kept apart and `execution_by_aether` always false; single and batch intake at `/v1/observability/external-accounts/trading-observations` with consent checks and digest-keyed duplicate and conflict detection; a curated trading platform registry with route classification (`POST /v1/web3/classify/trading-platform`) and search; tenant and Olympus Labs Dune private-label feeds with separate grants, an hourly refresh in the Dune polling worker, rollback and revocation; 7/30/90-day classification and attribution coverage; Profile 360 trading `activity`, an Agent 360 `trading` section and an optional Value 360 `reported_trading` slot (counts by kind and mode, reported fills, positions and results; modes never summed, no computed return); five `EXCLUDED` relationship-keyed graph edges (`ACTED_ON_PORTFOLIO`, `OWNS_REPORTED_PORTFOLIO`, `PORTFOLIO_ROUTED_VIA`, `PORTFOLIO_REFERENCES_INSTRUMENT`, `PORTFOLIO_USES_WALLET`); read-only Access Kit operations and MCP tools (`trading_activity`, `trading_agent`, `trading_coverage`, `trading_platforms`, `trading_classify`; no trading writes); the Profile "Trading & DeFi" tab, the Agent 360 trading card and the Trading platforms settings page with the coverage dashboard; and synthetic Solana route, Alpaca paper and Hyperliquid testnet journey fixtures. Subject erasure deletes trading observations naming the subject and revokes the tenant's graph edges at reported-party vertices (`entity:human:<ref>`, `agent:<ref>`, which also covers derivatives account edges). Flags `FEATURE_TRADING_OBSERVABILITY` and `FEATURE_TRADING_PLATFORM_LABELS`: on in staging, off in production.
- Tests that had drifted on development: the staging identity flag test checks that the identity block leads `task_environment` (the list now holds every staging-only default-off flag); the certification counts include the Bybit, Coinbase Futures and Kalshi derivatives adapters (32 providers, all `credential_waiting`); the backend campaign isolation test reads the campaign registry and checks that another tenant cannot read the campaign; the frontend route-state totals count the Trading platforms route.
- Work evidence (WO-17, `/v1/work-evidence/*`, ADR-014): payment-exception cases (`amount_mismatch`, `missing_reference`, `duplicate_charge`) with revisions; grants observed in the tenant's identity system (recorded, never issued); agent attempts and their actions; evidence packets graded against the exact-reference order and payment ledger with a reproducible digest; evaluator checks (references, class, reasons, arithmetic, currency, provenance) and after-the-fact scope and cross-tenant checks; verdicts from the case tool or as an admin's attributed annotation; handling time from case-tool timestamps only; graded costs; a pilot scorecard (operator minutes, evidence coverage, out-of-scope and cross-tenant actions, cost per accepted case, with denominators); JSON + digest, CSV and tenant-authorized signed-summary exports; entitlement (`work_evidence.enabled`) and a once-per-revision `work_evidence_case` meter with a monthly allowance; the `work_evidence_records` DSR plane; and the Case Evidence page (`/work-evidence`). Also: a seeded journey for all three classes through the public routes; Agent 360 and Execution 360 `workEvidence` views (exact `agent_ref` / run joins, `analytics`-gated) with an Agent 360 panel and a run section; a read-only AgenC connector (recorded fixtures, live reads for demo tenants only, the tenant's own tasks only) with Solana receipts corroborated through `VerificationEngine.check_transfer` when chain checks are on; and map-only interface adapters (`POST /v1/work-evidence/interfaces/{interface}/map`) for OpenTelemetry GenAI spans, x402 V2 headers, A2A Agent Cards and tasks, and ERC-8004 registrations. Flags `FEATURE_WORK_EVIDENCE`, `_MARKETPLACE`, `_CHAIN_CHECKS`: on in staging, off in production.
- Work evidence PR review fixes: a material case change drops the stored evaluation, so reports never show one revision's result against another; a usage event that failed to reach billing is resent on retry (idempotent on the case revision); artifact `refs`, `reason_codes`, `exception_class`, `currency` and `difference` are shape-checked at intake; concurrent attempt replays are compare-and-swap (`attempt_contended` 409 under sustained contention); the evaluator checks a claimed currency against the payment when the order is the missing reference; a settlement naming a `source_ref` replaces only that incurred item; an OTel GenAI batch spanning traces or agents is refused as `unreadable_record`; each attempt's provenance comes from its own task's correlation chain; a revision's usage event is delivered under a compare-and-swap claim, so overlapping evaluations bill it once; a revision is metered once across months; acceptance counts only current-revision attempts; verdicts are ordered by instant, not text; a stale first grant report cannot undo a recorded revocation; a signed summary never signs a superseded revision's acceptance; case histories are read in full, not cut at 500 rows; opted-in OTel GenAI content decodes structured array and key-value attributes; a legal hold on any work-evidence table the erasure plane rewrites keeps the subject's references. Subject erasure is compare-and-swap, so a stale writer cannot restore an erased reference; the scope gate counts violations on every eligible case, so revising a case cannot clear one; the Agent 360 work panel matches an agent by runtime id or `agent:<id>`. An open handling interval is left out of the operator-minutes comparison; the scorecard window and CSV export read every case rather than the newest 5,000. A refund links a charge only within its own provider; an older AgenC snapshot no longer replaces newer task evidence (compare-and-swap, counted as `stale`). Only case-tool events are timed; AgenC tasks are keyed per cluster; the case packet follows the current revision's latest attempt. Scorecard and CSV scope totals are recomputed from the attempts and grants as recorded now, so actions replayed after evaluation count; ERC-8004 feedback names the agent by its identity registration, with the reputation registry as its source. Reports also follow an attempt recorded after evaluation (its review counts; the earlier evaluator verdict is cleared until re-evaluation) and recompute handling time from current case events; subject erasure matches the `user:<id>` form of the user id; a cost's mint address keeps its case (only currency symbols are upper-cased). Costs on a revised case stay in scorecard spend; packet fact order breaks ties by provider; the AgenC dedup key covers the whole settlement, so a corrected transfer account is re-checked; mapped OTel attempts keep their `trace_id`. A replay that would store an unreadable attempt (e.g. a later start with the earlier finish) is refused as `attempt_conflict`; a reopened case paused before its next resolution stays `open`; an unevaluated current attempt counts its evidence as required but not present and holds the coverage gate, including work recorded before a revision's first evaluation.
- Work evidence review fixes (WO-17 phase 7): AgenC chain checks match the reported transfer authority and destination token account (a settlement reporting neither stays `claimed`, and a malformed amount is one invalid task); Agent 360 joins attempts on the subject's source agent id and its bound canonical id; the scorecard and CSV read reviewer verdicts live, case-tool verdicts outrank annotations, and annotations take the server's time (CSV adds `review_source`); attempt replays cannot change grant, agent, revision, deployment, task or trace, or drop actions; replays keep erased people erased; actions with no grant count against the out-of-scope gate; the 360 attempt view keeps the newest 200; case `provider_refs` kinds are `order`, `payment` or `refund`.
- AI visibility (WO-16, `/v1/ai-visibility/*`, ADR-013 measurement probes): question sets with consented, redacted mining and generated best-X / vs / alternatives / pricing questions; probe runs against OpenAI, Anthropic, Gemini, Perplexity and Google AI Overviews (licensed SERP data), entitled (`ai_visibility.enabled`), priced by a dry-run estimate, refused above per-run and monthly answer and spend caps, and metered; scoring that keeps mentions, recommendations and citations apart, with share of voice, rank, untracked competitors, questions nobody wins and changes since the last run; cited-source landscape, listicle and community targets, third-party freshness and wrong claims traced to their pages; site and AI-crawler checks; read-only sources (Search Console, Bing Webmaster, GA4, PostHog, Ahrefs, Semrush, DataForSEO, SerpAPI) through the credential broker; AI referrals from first-party touchpoints; gaps priced by impact with drafted fixes (never published) verified by the next run; the coding-agent install harness; a scheduler; the `ai_visibility_records` DSR plane; and the Visibility 360 page (`/ai-visibility`). Aether is tenant zero (`POST /v1/ai-visibility/question-sets/tenant-zero`). Flags on in staging, off in production.
- Graph motifs exclude communication edges and shared-resource vertices, and claim stamps are monotonic (WO-15 round 14).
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
- Location360 network-egress proof: the seeded profile journey's visit arrives from a fixture-geolocated public address, so the person's coarse network place is recorded at ingestion and Location360's related slots receive the exact source observation.
- Support360 `sla` and `journey_links` seeded proof: the provider journey adopts the ticket's first-response policy and reports that timer met, and links the ticket to the buyer's compiled journey; both slots read available.
- Communications360 `risk_flags`: a provider hard email bounce on a verified-binding recipient is observed, unscored `communication` Risk360 risk on that entity; the seeded comms journey proves the slot available.
- Commerce360 product risk: a reported chargeback is also observed, unscored `payment` Risk360 risk on each persisted catalog product the disputed purchase named; the seeded provider journey's chargeback makes the product's risk read evidence-backed (degraded by the provider's freshness rule).
- Support360 `risk`: a provider-reported `support_case_escalated` or `support_case_reopened` event assesses an observed, unscored `operational` Risk360 signal on the exact support case; the seeded provider journey proves the slot available.

- `markets_trading` ("Markets & Trading") customer experience group for tenant-connectable derivatives and prediction-market venue accounts. The integrations catalog and the tenant readiness view now list only tenant-connectable capabilities (`catalog.tenant_connectable`); Olympus reference sources such as venue market data no longer appear there.
- x402 settlement observer: `POST /v1/x402/capture` now verifies a reported payment on-chain when the report carries a proof, and returns `settlement.state` (`settled` / `failed` / `pending` / `not_observable` / `conflicting`). The observer is the only authoritative x402 producer; a pending verdict records nothing terminal and re-reporting re-checks the chain.
- Native publishable keys: iOS, Android and React Native now get a site-bound publishable (`pk_`) key instead of a secret key embedded in the app binary. A site can be registered for `ios`, `android` or `react_native` with `app_ids` (bundle ID / package name) in place of origins; the native SDKs take a `siteId` and send it as `X-Aether-Site`. A publishable key also reaches the native SDK heartbeat and the deferred and Apple Ads attribution resolves (POST, for its own site only); consent receipts and identity lookups stay secret-key surfaces.
- Activation records `first_sdk_event`, the first event an installed SDK sent, kept apart from dashboard test events (which prove the pipeline, not an install). Onboarding shows a native or server SDK as live only on that.
- `make production-status` places each SDK platform on an L0–L7 readiness ladder; all six are at L3 (release pipeline) until they are published.

- Cross-device journey continuation: a redeemed journey handoff now makes one journey span both devices (bounded, tenant-scoped walk over redeemed handoffs; the root device owns it). Redemption queues the durable `journey.handoff_continuation` rebuild. No identity is merged.
- `JOURNEY_ACTIVITY_REBUILD_ENABLED`: newly emitted canonical activity recompiles its journey (debounced per identity), so late events reach the journey. On in staging, off in production.
- Apple Ads attribution: `POST /v1/attribution/apple-ads/resolve` (flag `AETHER_APPLE_ADS_ATTRIBUTION_ENABLED`) verifies the AdServices token with Apple and records `ios_apple_ads_attribution` / `platform_verified` evidence server-side. The iOS SDK adds `resolveAppleAdsAttribution`, also exposed through the React Native bridge.
- The `agent_behavior` read authorization (`agent:manage`) is issued by the Experience 360 frame runtime: for Agent 360's new optional `agent_behavior` slot, and for Profile 360's `agent_delegations` slot, which now lists the agents acting for a person.
- XD-1 cross-device certification: an end-to-end test, a read-only evidence script (`scripts/cross_device_certification.py`) and a runbook.
- SDK distribution, ready for the first `0.1.0-alpha.0` publish: the npm packages move to the `@olympuslabs` scope (`@olympuslabs/aether-web`, `-server`, `-react-native`, `-shared`; previously `@aether/*`, never published) and ship under Apache-2.0 (the rest of the repository stays proprietary; see the root `LICENSE`). `publish-sdk.yml` now publishes `@olympuslabs/aether-server`, releases iOS through the `DammnThatsCrazy/aether-ios` mirror (Swift Package Manager) with CocoaPods sourced from it, and publishes Android to Maven Central as `com.olympuslabsml:aether-android` (signed; previously GitHub Packages, which required a token to install).

- Exact-reference commerce reconciliation: Shopify order revisions and signed Stripe `payment_intent.succeeded` observations can join on explicit `aether_order_ref` metadata with exact decimal amount/currency checks; payment completion remains distinct from payout settlement.
- SDK distribution layer: `@aether/web` build artifacts are emitted and guarded on the publish surface, and a CDN release pipeline (`.github/workflows/publish-sdk.yml`) ships verified manifests with a derived version.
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
- Tests and CI: tests that could not fail, repeated the types or a twin file, or tested the framework are gone, and several that always passed now check something. CI runs each test once: `frontend-kyber-component` is retired (its tests are in `frontend-kyber`), and suites that install the same thing share a worker (`scripts/ci_select.py`), so a full run starts 13 test jobs instead of 24. The settings and storage scans are about twice as fast with the same results. Builds start with the longest chain, a test file that hangs fails with its stack, and nine TypeScript files that always skipped are gone.
- A passed date in `config/debt_retirement_ledger.yaml` no longer fails validation. Four dates that ran out on 2026-12-31 had turned every branch red.

- Real (non-dry-run) SDK publishes must be dispatched from `development`, and the release job pushes the version bump to `development` with the tag in one atomic push (previously directly to `main`). `repo-health.yml` gains an on-demand `integration-durable` job for `workflow_dispatch` on any branch.
- iOS and Android consent purposes match the shared registry, including `fraud_prevention` (explicit opt-in, never granted by `grantAll()`); `validate_sdk_parity` now fails if a native list drifts from `packages/shared/consent.ts`.
- The `SDKs` production-status area drops from 4 to 3: nothing is published to a public registry yet.

- Loader URL and API origin are canonicalized (`https://cdn.aether.network/v1.js`, `https://api.aether.io`) and enforced by a domain gate. The two origins remain deliberately separate.
- A failed site install observes as `degraded`, never `missing`: the record exists and says the install is broken, which is evidence.
- `loader_version` is the version the control plane reconciles against, the same field the distribution layer derives `drift_status` from.
- The first external SDK release target is `0.1.0-alpha.0` (publish workflow hint, staging and production release flags, SDK readiness docs), matching the single pre-1.0 platform version.
- The `economic360` projection now displays as `Value 360` in the projection registry, generated artifacts and both web apps; its id is unchanged.
- Reconciled Control Plane Program A+B: an explicit authority map (external/observed/no-interface/owned/forbidden areas, fail-closed integrity assertion) and a durable readiness-gated activation authority (`shadow→detect→plan→r0→r1→r2→fully_managed` + `emergency_frozen`, CAS + atomic evidence) land behind read-only `/authority`, `/activation` and `/activation/transitions` operator reads. All control-plane flags remain default OFF and no production activation is claimed.
- Reconciled Control Plane Program C (first slices): the scheduler now derives runtime capabilities from the effective activation decision (`shadow` observes, `detect` reconciles, `plan` may persist a ChangeSet, `r0+` may execute, `disabled`/`emergency_frozen` stop the loop), inherits the global state for tenant scopes without a row, and never lets a tenant exceed global. While the plane is enabled, direct SDK manifest publishing is refused and admins instead request the change through `POST /v1/config/sdk/manifest/requests`, which records a planned ChangeSet plus a stage-zero rollout; a tenant-scoped GET reads the request. The request does not publish a manifest yet. SDK request execution/rollout projection and Provider Runtime convergence remain open Program C work.
- The `reconciled_control_plane` spine moves `pending` → `in_flight` (authority/non-ownership verified; remaining checks open), and `connection360`'s stale pending-authority declaration is removed.

### Removed

- Screens that no route reached: in Kyber the fraud decisions, campaign registry health and customer success pages, the agent profile, the path inspector and the graph health hook; in the Aether app the conflict detail, merge and split audit and SDK health panels. The API endpoints stay.
- 60 backend modules (14,810 lines) that no route, worker or script reached, with their tests. Among them: integration rollout and simulation engines, tenant connector routes, the identity split service and source precedence, geocoding, motif detection, quota reconciliation, and the unmounted `/v1/responsiveness` router. Tables and migrations stay. The published list is ledger row `product-backend-unmounted-code-pending`.
- The `CampaignSourceStale`, `CampaignSpendMappingRateLow` and `CampaignTouchpointMappingRateLow` alerts. Nothing ever set the metrics they watched, so they could not fire; the campaign runbooks now point at `last_sync_at`.
- Aether is observation-only everywhere (ADR-012). Removed every path where Aether acted for a tenant or agent: `POST /v1/agents/{agent_id}/execute` and its `.../status` callback, server-side MCP tool invocation and resource reads, the backend agent lifecycle consumer and mapper, the x402 commerce control plane (402 challenge middleware, protected resources, pricing, budget policies, `/v1/approvals`, `/v1/entitlements`, signer authority, settlement tracker and reconciliation worker, commerce metering and sweepers, `COMMERCE_CONTROL_PLANE_ENABLED`), the Kyber commerce approval queue, and `AETHER_COMMS_SUPPRESSION_WRITE_BACK`. `/v1/agents` keeps declaration and history routes; historical receipts, executions and commerce records stay readable and erasable. Delivery (Aether's own notifications to its customers) is unchanged.

### Fixed
- `CampaignSourceSyncFailed` watched a status no code reported. Every ad sync now counts once as `success` or `error`, including login and provider failures.
- Agent session recording keeps a nested run that reuses the session's ID out of its record, and reads pytest, Vitest and Jest results from their summary line when the output was shortened.
- An agent can no longer approve its own graph change: approving, re-approving, rolling back and closing a repair (`/v1/agent/review-batches/*`, `/mutations/*/rollback`, `/repairs/*/resolve`) now need a signed-in person as well as `agent:approve`. API keys (admin keys too), service credentials, service tokens and connected agents get 403. Releasing the agent kill switch (`/v1/agent/kill-switch`) now needs a signed-in admin too, so a stopped agent cannot start itself again; any admin credential can still engage it. Kyber's fleet-wide stop now stops the agent for every tenant, and releasing the `global` / `agent_runtime` containment switch starts it again; before, it was saved but the agent never read it. One agent worker can serve every tenant: each job carries a signed pass that can only ask about a stop and report on that run, and those calls no longer count towards the tenant's limits or usage. A worker key holding only `agent:run_update` is confined the same way, to its tenant's runs. The agent worker starts and runs jobs: its `queue` package, which hid a Python module Celery needs, is now `task_queue`; its jobs are registered; and they can import the agent's code. A stop now also halts running steps: the worker asks `GET /v1/agent/runs/{run_id}/stop-check` before each step and each outside call, halts if it gets no clear answer, and a stopped run ends as `failed` with its result refused. A graph commit checks before every write. A Kyber stop aimed at one tenant is no longer recorded as fleet-wide. Kyber's health strip now reads the stop and the run counts the server sends. Rejecting and quarantining are unchanged. Session import uses the same rule, so it now also refuses service tokens.
- Trading observability review fixes (WO-18): the web reads a reported instrument as the backend's object (`asset_class` plus identifiers), so activity with an instrument no longer shows as unavailable; a graph write reported as `failed` or `partial` stays pending for the retry instead of being recorded as done; intake counters are compare-and-swap, so concurrent intake loses no counts; a Dune query removed from the feed stops labelling and no longer counts toward the row cap; the Dune setup reads `schedule_active`, so an active hourly feed shows as running and can be stopped; profile activity and coverage read the newest reports by `observed_at` before the limit (PostgreSQL `find_many` cannot sort by it). Reads recheck the consent purposes the intake checked (stored as `consent_purposes`), so revoking web3 consent hides a brokerage or prediction-market report whose route or instrument named a chain. A second Codex pass on PR 926 fixed ten more: platform, instrument and wallet graph vertices are tenant-scoped so a second tenant's projection lands; a retry rechecks consent before finishing a pending projection; edges already in the graph are not written again; `observed_at` must be a real date and time and reads order by instant; providers match without case in coverage; a repeated Dune pull with the same labels keeps rollback history; coverage shows the shared Olympus feed's refresh diagnostics to eligible workspaces; and Value 360 `reported_trading` honours a requested window and carries observation evidence so the frame binds it. A third pass fixed four more: the frame policy denies the `reported_trading` slot to delegated MCP OAuth sessions, matching the direct trading routes; stored route labels from a Dune source whose grant was revoked are withheld on read; an outcome contract's graph identity includes its outcome; and the label scheduler pages through every active feed before its per-tick cap. A fourth pass fixed two: label grant expiry is compared as an instant (an offset expiry no longer outlives itself), and a refresh records only its run so a schedule stop made during the pull is kept. A fifth pass fixed three: a refresh is fenced against a rollback made during its pull, configured label snapshots are read by id instead of a capped scan, and agent-authored trading reports carry `agentId` into the Silver projection.
- The storage-policy inventory now finds stores built with `BaseRepository(...)` directly (one line or several, positional or `table=`/`table_name=`) and stores named by a module constant (`BaseRepository(CONSTANT)`, `super().__init__(CONSTANT)` in a repository class). Ten stores it had missed gained policies: `consent_audit_log`, `dsr_erasure_markers`, `dune_scheduled_queries`, `identity_decision_evidence`, `noesis_conversations`, `rewards`, `slack_channel_configs`, `stablecoin_price_observations`, `tenant_temporal_defaults`, `viewer_temporal_preferences`. Five of them can name a subject but have no erasure path yet; they are flagged in the policy file and the DSR coverage doc.
- Network-egress location facts: the repeat cache no longer hides a place when the person's first event arrived before identity resolution; the place is marked seen only after it is stored.

- PR verification now runs backend unit tests and the seeded 360 journeys: `services/api/tests/unit` and `tests/unit/experience360` were owned only by the regression-lane `backend` aggregate, so the verification disposition never ran them and a broken paid-order episode link passed every PR check. New PR-lane suites `backend-unit` and `experience360-journeys` are selected for backend changes, and the fast/pr check `test_file_ownership` (`scripts/validate_test_file_ownership.py`) fails when a test file is run by no fast/pr/integration CI suite. The remaining unowned files are baselined in `config/unowned_test_files.txt`, which may only shrink.
- A run-linked agent execution whose start names its requested `action` and `resource` now records AETHER's own delegation-engine decision in `policy_log.delegation_check` (previously nothing wrote it, so four readers never saw a decision). Execution360 `authority_check` reads `available` for the seeded agent identity run.
- Review fixes: a payment event with a `commerceOrderRef` keeps its payment identity (only purchases key on the order, so two payments for one order no longer merge); the conversion merge moves `profile_id` to the winning source when it names one; outcome-truth subject reads index pre-index records once from a tenant scan instead of reading them as absent; and a Risk360 intervention replay compares the trimmed label it stored.
- Workflow360 `failures` reads `available` when the run's AI invocation facts and canonical AgentExecutions are both read completely by exact run id: it lists every failed invocation and every failed or timed-out execution (possibly none) and emits one `workflow_run_observed_failures` claim; failures in external workflow engines stay disclosed as unknown. The registry slot now cites `agent_executions` alongside `ai_execution_facts` (131/196).
- Workflow360 `evidence_trace` reads `available` when the run's AI invocation facts and canonical AgentExecutions are both read completely by exact run id (proved by the seeded agent identity journey); one incomplete or partly rejected lineage keeps it degraded.
- Running those suites in PR exposed two stale tests, now fixed: `test_identity_routes.py` stubbed `cryptography` with a mock that shadowed the installed package (identity hashing imports `cryptography.exceptions`), and the seeded onboarding journey opened two lifespan clients, so background workers ran on two event loops and shared locks, and the app's job worker could commit the journey's import before the script did. The journey now uses one client (SDK calls drop the operator session cookie) and reads back an import the worker already committed.
- Workflow360 `outcomes`: the section cited the outcome store as `outcome_truth`, an authority the workflow360 registry entry never declares (it declares `outcome_facts`, as Profile360 cites the same store), so the frame runtime rejected the authority refs and no joined outcome ever read better than degraded. It now cites `outcome_facts`, and a complete exact read (every outcome the run's invocations reference resolves, no invalid rows) is available, with causation and wider coverage disclosed. The seeded commerce journey proves it: the merchant's agent runtime reads the paid purchase's canonical conversion over the public Value360 frame, then reports the model call its workflow run made, naming that outcome.
- Paid orders reach their session episode again: after `development` renamed `EpisodeSourceEventIndex.episode_for` to `episodes_for` (every episode of an event), the conversion linker still called the old name, and its catch-all swallowed the `AttributeError`, so no paid order linked to an episode and Episode360 `conversion_events` and `attribution_links` fell back to degraded. The linker now links every episode the order's events produced. `EpisodeEngine.link_outcome` also merges through `EpisodeStore.update` instead of writing back a snapshot, so a concurrent session write keeps both the outcome link and its own evidence.
- Communications webhook signing: `POST /v1/comms/webhook` checked a `webhook_secret` attribute the authenticated tenant context never had, so no tenant could configure a signing secret, every delivery was accepted unsigned, and typed participant rosters (which require a verified signature) could never be written. The secret now lives in the credential authority (provider `comms_webhook`, slot `webhook_signing_secret`); a tenant admin mints or rotates it with `POST /v1/comms/webhook-secret`, which returns it once. The webhook verifies against the active secret and the previous one during the rotation overlap, and refuses with `503` when the authority cannot be read instead of accepting the delivery unsigned. Inbound replies (`POST /v1/comms/replies`) now keep the provider's opaque `provider_profile_id` / `provider_recipient_id`, so the identity bridge can resolve the reply's sender exactly. The seeded comms journey proves Communications 360 `participants`, `journey_links` and `response_events` and Journey 360 and Episode 360 `communications` over public routes (the roster's context names the recipient's journey and the session episode their web visit formed).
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
- Commerce value and social follows: computed commerce value counts each order once, at its latest revision, and now includes refunds; it publishes nothing when the ledger flags a conflict or an order's current revision is ambiguous. Imported follows between bare account ids now promote, because their refs are normalized to `<platform>:<id>` before the identity bindings are looked up.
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
- Every SDK now defaults to the `https://api.aether.network` ingestion API (Web, React Native, iOS and Android pointed at `api.aether.io`; the Server SDK and the Python server client at `ingest.aether.so`).
- The React Native podspec now compiles its native module when autolinked (its source glob used a monorepo path), and the React Native Android module now declares its dependency on the native Android SDK.
- The `AetherSDK` pod ships its privacy manifest (`PrivacyInfo.xcprivacy`).
- `@olympuslabs/aether-server` depends on `@olympuslabs/aether-shared` directly (a `*` peer range never matches a prerelease, so installs failed to resolve).
- Onboarding install snippets carry the full issued key instead of a truncated one, pin the SDK version, and use the published Android and iOS coordinates.
- Web SDK queue: `maxQueueSize` is now a hard cap (oldest events evicted first, `consent` and `identify` kept, each eviction counted as `queue_full`); previously the counter rose without dropping anything and the queue grew without bound while offline.
- Web SDK: a `401`/`403` no longer deletes the batch. Events are held and sending pauses on a 1–15 minute backoff until the key is accepted; `onError` fires once per incident and `getDiagnostics().authPaused` reports the state.
- React `AetherProvider` restarts the SDK when `apiKey`, `siteId`, `endpoint` or `environment` change, initializes once under Strict Mode, and no longer initializes after unmounting mid-load.
- Web SDK: `destroy()` clears the per-install email-resolution and route-checkpoint caches, so after a restart for a new key or site the same email is resolved again for the new install instead of being skipped as a duplicate.
- Server SDK: `durable: true` requires an explicit `spoolPath` (it no longer falls back to the OS temp directory, which containers and serverless discard), and durable mode on AWS Lambda warns that the local spool is not durable there.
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
versioning scheme. These versions were never public releases.

---

## [Unreleased — legacy]

### Card-Linked Payment Rail Observability V1

#### Added — card-linked economic observability (flag-gated, default off)

- PaymentScan catalog + benchmark ingestion (`services/card_linked_payments/paymentscan.py`): 23 card programs, 6 issuers, alias resolution; every benchmark lands `source=paymentscan`, `reconciliation_state=benchmark_only` — never user-level card spend.
- Card-linked ingestion service (`ingestion.py`): provider webhooks (spend/settlement/refund/reversal only), on-chain observations (topup/funding/settlement only), SDK events (spend claims downgraded to `unknown` + audited), tenant imports; deterministic idempotency keys; blocked-PII rejection (PAN/CVV/KYC/bank/secrets) with audit; region-policy (EU/UK/APAC restricted) and consent suppression of user-level fields.
- Durable stores + Alembic migration `20260713_card_linked_payments` (flows with UNIQUE `(tenant_id, idempotency_key)`, benchmarks, provider health, reconciliation, privacy audits) and silver projector `card_linked_projector.py` (registered last; never the canonical-activity owner).
- Gold rollups (`gold.py`): entity economic activity with top-up and spend never conflated, Campaign360 outcomes with explicit `attribution_basis` (`direct`/`temporal`/`probabilistic`/`benchmark_only`/`insufficient_evidence`), program/issuer benchmarks, cluster features.
- Graph projection (`graph_projector.py`): CardProgram/CardIssuer/PaymentNetwork/CardLinkedFlow/CardBenchmark vertices; all card-linked edges in `RelationshipLayer.EXCLUDED` (never identity-merge evidence); benchmark rows never projected.
- Profile360 card-linked activity + drilldown routes; tenant API under `/v1/integrations/providers/payment-rails/card-linked`; Aether UI Card-linked Activity section and Campaign360 Card-linked Outcomes tab.
- Cluster cohorts (`clusters.py`) — review-only (`enforcement: "never"`), including refund-loop-suspect staged for human investigation, never auto-deny.
- Kyber diagnostics + release gate (`diagnostics.py`, `governance.py`, `kyber_routes.py`): catalog freshness, coverage/basis-support by source, reconciliation conflicts, region/consent suppression + blocked-PII counts, basis-mislabeling warnings, and 11 fail-closed release-gate checks; Kyber UI diagnostics section (`enableCardLinkedPaymentRails`).

### SDK Productization Alignment

#### Added — SDK productization pass

- iOS health agent (`AetherHealthAgent.swift`): fleet heartbeat with signed payload including `queue_depth`, `endpoint_latency_ms`, `schema_hash`, and `ingestion_success_rate`.
- Android health agent (`AetherHealthAgent.kt`): same fleet heartbeat capabilities as iOS.
- iOS/Android durable offline queue: file-based event persistence survives app crash (max 1000 events per platform).
- Granular agent lifecycle emitters (19 methods) on iOS, Android, and React Native bridge: `registered`, `updated`, `authorized`, `deauthorized`, `capabilityGranted`, `capabilityRevoked`, `taskCreated`, `taskDecomposed`, `taskStarted`, `taskCompleted`, `taskFailed`, `toolCalled`, `resourceRequested`, `delegatedTask`, `subagentSpawned`, `policyEvaluated`, `handoff`, `escalatedToHuman`, `outcomeRecorded`.
- Granular x402 lifecycle emitters (14 methods) on iOS, Android, and React Native bridge: `resourceRequested`, `paymentRequired`, `quoteReceived`, `authorizationRequested`, `authorizationResolved`, `paymentIntentCreated`, `paymentSubmitted`, `paymentSettled`, `paymentFailed`, `paymentTimeout`, `receiptVerified`, `accessGranted`, `accessDenied`, `refundOrReversal`.
- Native rewards client: 4 thin observation emitters (`rewardActionQueued`, `rewardProofGenerated`, `rewardDelivered`, `rewardClaimSubmitted`) on iOS, Android, and React Native bridge.
- Full ecommerce workflow additions: `trackRemoveFromCart`, `trackApplyCoupon`, `trackBeginCheckout` on iOS, Android, and React Native bridge.
- React browser wrapper (`packages/web/src/react.tsx`): `AetherProvider`, `useAether`, `useIdentity`, `useConsentState`, `useScreenOrPageTracking`, `useJourneyResumed`, SSR-safe.
- Public `error()` API on Web SDK: accepts `(message, error?, properties?)`, auto-captures `name`/`stack` from `Error` instances, emits canonical `error` event type (analytics consent gate).
- Comprehensive test suites: `packages/shared/events-registry.test.ts`, `packages/shared/consent-model.test.ts`, `packages/shared/ingestion-envelope.test.ts`, `packages/web/test/error-emitter.test.ts`, `packages/web/test/consent-gating.test.ts`, `packages/web/test/journey-lifecycle.test.ts`.
- `docs/reports/SDK_PRODUCTION_READINESS_AUDIT.md`: full 4-platform audit with Tier A/B/C verification evidence.

#### Fixed — Release blockers for SDK 8.9.0

- Synchronized SDK package versions, runtime constants, native metadata, generated docs, and release tooling around the 8.9.0 release line.
- Canonicalized SDK ingestion on `POST /v1/batch`; legacy `/v1/ingest/events[/batch]` paths are documented as compatibility aliases for server-side ingestion/connectors, not SDK targets.
- Added native iOS/Android pre-enqueue consent enforcement using the canonical event-to-purpose map; consent events remain unblocked and non-canonical raw event types are dropped with diagnostics.
- Replaced Android raw `session_start` emission with canonical `track` + `properties.event = "session_start"`.
- Expanded React Native, iOS, and Android SDK surfaces for commerce/access, wallet contract actions, agent events, x402 payments, capability flags, and release validation coverage.
- Added release drift validation, SDK release validation CI, npm/CocoaPods/Maven dry-run artifact checks, and an SDK release readiness report.
- iOS/Android MetricKit payloads now emit canonical `performance` event type instead of `track`.
- iOS/Android identity resolve POST body now includes `fingerprint_signals` breakdown (`canvas_hash`, `webgl_renderer`, `timezone`, `language`).
- Platform parity matrix updated: health heartbeat, durable queue, agent/x402 emitters now ✔ on iOS/Android.

#### Changed — Platform parity

- Health heartbeat status updated from `Partial` to `✔` on iOS and Android after fleet heartbeat agent implementation.
- Durable offline queue status updated from `Partial` to `✔` on iOS and Android after file-based persistence implementation.
- Agent lifecycle emitters and x402 lifecycle emitters promoted from best-effort to full coverage on iOS, Android, and React Native.


### Hosted Agent Control Plane

#### Added — Tenant-scoped, production-safe control plane for the Agent Layer

- **Durable runtime repository** (`services/agent/runtime_repository.py`) —
  persists objectives, plans, plan steps, checkpoints, events, review
  batches, staged mutations, controller heartbeats, worker runs, catalyst
  triggers, and kill-switch state through the shared `get_store`
  abstraction, replacing in-memory-only operator surfaces.
- **Operator API routes** under `/v1/agent/*` (`services/agent/routes.py`)
  — controller health, objective submit/list/detail,
  pause/resume/cancel, dispatch, review-batch list and approve/reject,
  timeline/events, controller heartbeat/status, and tenant-scoped
  kill-switch. Responses use a consistent envelope with request
  correlation, RBAC/tenant checks, idempotency keys, and secret
  redaction.
- **Hardened queue/worker behavior** (`Agent Layer/queue/celery_app.py`,
  `Agent Layer/queue/tasks.py`) — explicit queue routing for `discovery`,
  `enrichment`, `verification`, `commit`, and `recovery`; idempotency
  headers; and safer Celery defaults (time limits, retry policies,
  visibility timeout, worker events).
- **Kyber control-plane wiring** — environment-driven REST base URL in
  live modes plus control-plane client endpoints and hooks
  (`frontend/kyber/src/lib/api`,
  `frontend/kyber/src/features/agent/use-agent-control-plane.ts`) for
  health, objectives, review, dispatch, events, controllers, and
  kill-switch, while preserving local mocked/demo behavior.
- **Migration + runbook** — `alembic/versions/20260604_agent_control_plane.py`
  adds the control-plane tables and indexes; `docs/AGENT-LAYER-PRODUCTION.md`
  documents required envs, the migration, and operator workflows.
- **Tests** (`tests/test_agent_control_plane.py`) — objective submission,
  staged-mutation review and approval, secret redaction, tenant
  isolation, controller heartbeat aggregation, and kill-switch behavior.
- **Compatibility**: preserves the existing controller architecture and
  human-approval workflow; unattended canonical graph mutation remains
  blocked and local mocked/demo mode is intact.

---

### Cross-Device Journey Lifecycle

#### Added — Canonical journey events, SDK APIs, and backend stitching

- **Shared contracts** (`packages/shared/events.ts`) — added the journey
  event family and consent mapping plus `JourneyPayload`,
  `JourneyContext`, `JourneyLifecycleEventType`, and `JourneyStatus`
  types. Canonical `EventType` now supports `journey_started`,
  `journey_paused`, `journey_resumed`, `journey_continued`,
  `journey_completed`, `journey_abandoned`, and `journey_checkpoint`.
- **Web SDK journey APIs** (`packages/web`) — `startJourney`,
  `pauseJourney`, `resumeJourney`, `continueJourney`, `completeJourney`,
  `abandonJourney`, `checkpointJourney`, `getCurrentJourney`, and the
  `onJourneyResumed` listener, with SPA route checkpointing and
  page-visibility pause/continue. Identity-resolve responses now map into
  `resumeJourney` flows. Journey events are consent-gated (analytics) via
  `event-queue.ts`.
- **Native SDK + RN parity** — matching public journey methods on Android
  (`packages/android`), iOS (`packages/ios`), and the React Native bridge
  (`packages/react-native`), additive so existing host apps keep working.
- **Ingestion validation + normalization** (`Data Ingestion Layer`) —
  validator accepts and schema-checks the new journey types and
  normalizes legacy/ad-hoc encodings server-side; new Prometheus metrics
  `journey_events_received_total`, `journey_events_invalid_total`, and
  `journey_events_normalized_total`.
- **Backend stitching service + APIs**
  (`Backend Architecture/aether-backend/services/journeys/`) — in-process
  `JourneyStitchingService` (stitching, confidence scoring, handoff
  detection). Tenant APIs: `GET /v1/journeys/users/{user_id}`,
  `GET /v1/journeys/{journey_id}`, `.../timeline`, `.../handoffs`, and
  `GET /v1/journeys/summary`. Admin/Kyber APIs under
  `/v1/admin/journey-health/*` for cross-tenant health, SDK parity,
  dropped events, and stitching diagnostics. Identity-resolve responses
  now populate `confidence` / `confidence_signals` so the Web SDK emits a
  canonical `journey_resumed` event instead of an ad-hoc top-level event.
- **Docs**: journey lifecycle payload documented in
  `docs/EVENT-SCHEMA-REFERENCE.md`.
- **Compatibility**: **backward compatible — no migration required**. All
  journey APIs are additive, legacy `track`-based encodings are normalized
  server-side, and existing SDK event types and consent behavior are
  unchanged.

---

### Economic Observability Primitives

#### Added — Agentic transaction awareness on the existing graph

- **Added economic observability primitives** in `packages/shared/economic.ts`,
  re-exported from `@aether/shared`. Surface includes:
  - `EconomicPayload` — embeddable `{ amount, currency, direction,
    counterparty_type, counterparty_id, rail }` block on any Action.
  - `Authorization` — embedded `{ source, scope, limit }` for human / org /
    policy authorization on Actions or Agents.
  - `RelationshipExtensions` — optional `flow_ref`, `interaction_mode`
    (`H2H | H2A | A2A | A2H`), `economic_involved`, and causal
    `outcome` fields on edges.
  - `EconomicState` — derived `{ spend_rate, total_spend, total_revenue,
    unit_cost }` aggregate over Actions. Computed lazily; never persisted.
  - `aggregateEconomicState(actions, options)` — O(n) reducer with optional
    `windowMs` (for spend_rate) and `units` (for unit_cost).
- **Introduced `Handshake` node** — the only new node added by this layer.
  Models x402-style payment request → resolve handshakes with a strict
  `pending → paid | failed` lifecycle and is indexed by `request_id`.
  Edges: `Action → initiates → Handshake` and
  `Handshake → resolves_to → Action`.
- **Introduced unified `ResourceNode`** — single generic resource node
  (`campaign | ad_account | bank_account | api | model`) with an extensible
  `metadata` map, replacing the need for multiple specialised node types.
- **Extended Action and Relationship models** with optional `economic` and
  `authorization` fields (Action) and `flow_ref`, `interaction_mode`,
  `economic_involved`, `outcome` (Relationship). All fields optional;
  existing data remains valid.
- **Validation + structured errors**: `validateEconomicPayload`,
  `validateHandshake`, `validateResourceNode`,
  `validateRelationshipExtensions`, `validateAuthorization`,
  `assertHandshakeTransition`, `transitionHandshake`,
  `assertHandshakeReference`, `assertActionReference`. New error classes
  `EconomicValidationError`, `HandshakeStateError`,
  `RelationshipIntegrityError` carry stable `code` + `details` fields for
  log enrichment.
- **Tests**: `packages/shared/economic.test.ts` adds 51 unit + integration
  tests covering payload validation, handshake transitions, resource
  typing, relationship extensions, state aggregation, referential
  integrity, full A2A payment flow, H2A → A2A authorized spend, spend →
  revenue outcome linkage, zero-value transactions, failed payments,
  missing counterparties, and partial flows.
- **Docs**: new `docs/ECONOMIC-OBSERVABILITY.md` spec, runnable examples in
  `docs/examples/economic/` (agent paying API, campaign spend → revenue,
  A2A transfer), and an "Economic Observability" section in the README.
- **Compatibility**: **backward compatible — no migration required**. Every
  new field is optional; no existing schema, API, or graph query changes.

---

### Self-Serve Plans P1-P4, Pooled Quota & Per-Service Overage

#### Added — Self-serve plans, monthly quotas, overage billing

- **Four-plan model (P1-P4)** replacing the legacy FREE/PRO/ENTERPRISE
  three-tier system. Plans are defined in
  `Backend Architecture/aether-backend/shared/plans/catalog.py`:

  | Plan | Burst RPM | Monthly Quota | Members | Services |
  |------|-----------|---------------|---------|----------|
  | P1 Hobbyist | 100 | 25,000 | 1 | 10 |
  | P2 Professional | 500 | 100,000 | 3 | 19 |
  | P3 Growth Intelligence | 1,200 | 250,000 | 5 | 29 |
  | P4 Protocol Master | 3,000 | 500,000 | 10 | 34 |

- **34-service registry** (`shared/plans/service_catalog.py`) with
  pattern-based endpoint resolution and a per-plan access matrix that
  drives feature gating across every Aether endpoint.
- **Tenant-scoped burst RPM** (`shared/rate_limit/limiter.py`,
  `BurstRateLimiter`) — atomic Redis Lua INCR+EXPIRE per tenant per
  minute. Multiple API keys under one tenant share one RPM pool.
- **Monthly quota engine** (`shared/rate_limit/quota.py`,
  `QuotaEngine`) — pooled per-tenant counter with per-service overage
  hash. Overage requests are NEVER blocked; they are flagged and
  metered for billing. Background `QuotaFlusher` snapshots Redis to a
  durable `tenant_usage` PostgreSQL table every 60s.
- **Plan-based feature gate** (`shared/rate_limit/feature_gate.py`) —
  rejects out-of-plan service calls with HTTP 403 and a structured
  `required_plan` upgrade message.
- **Per-service overage calculator** (`shared/billing/overage.py`,
  `OverageCalculator`) — produces dollar-accurate `OverageInvoice`
  records with line items, total overage, and projected period total
  under the active `PRICING_OPTION` (A=Market Entry, B=Ideal/Fair,
  C=Premium).
- **Threshold notifications** (`shared/billing/notifications.py`,
  `QuotaNotifier`) — fires `quota.threshold.80`, `quota.threshold.90`,
  `quota.exhausted` exactly once per billing period (per-period
  Redis-backed dedup). Daily overage summary helper for tenants in
  overage. `burst.repeated_limit` event for sustained 429 spikes.
- **`/v1/admin/tenants/{id}/billing`** — replaced the stub with real
  data sourced from `OverageCalculator`. New
  `/v1/admin/tenants/{id}/billing/usage` endpoint returns per-service
  usage breakdown.
- **Response headers** — every successful response now carries
  `X-RateLimit-{Limit,Remaining,Reset}`, `X-Quota-{Limit,Used,Remaining,
  Reset}`, optional `X-Quota-Overage: true`, and `X-Access-Tier`.
- **Prometheus metrics** (`shared/rate_limit/metrics.py`) —
  `aether_burst_rpm_*`, `aether_feature_gate_*`,
  `aether_quota_{used,remaining,utilization}_*`,
  `aether_overage_requests_total`, `aether_overage_cost_dollars`,
  `aether_middleware_latency_seconds`, `aether_redis_fallback_total`.
  Idempotent registration so re-imports during tests don't collide.
- **Alert rules** — new `aether_rate_limiting` group in
  `deploy/observability/prometheus/alert_rules.yml` covering quota 80%,
  exhaustion, overage spikes, burst limit hits, feature-gate blocks,
  Redis fallback, and middleware latency.
- **Grafana dashboard** — `deploy/observability/grafana/rate-limiting.json`
  with 9 panels (utilization, monthly trend, overage-by-service,
  projected revenue, burst rejections, top blocked services, latency
  heatmap, Redis health, plan distribution).
- **Migrations** (`shared/billing/migrations.py`) — idempotent
  `tenant_usage` and `overage_invoices` schema applied at startup.
- **New env vars** — `PRICING_OPTION` (default `B`, validated A/B/C at
  startup), `QUOTA_REDIS_TTL_DAYS` (default 35), `QUOTA_FLUSH_INTERVAL_S`
  (default 60).

#### Changed

- **Middleware ordering** (`middleware/middleware.py`) — refactored to
  Auth → Burst RPM → Feature Gate → Monthly Quota → Extraction Defense
  → handler. 429 from burst RPM and 403 from feature gate short-circuit
  before quota is incremented, so blocked requests don't consume the
  monthly counter.
- **`TenantContext.plan_tier`** added (`shared/auth/auth.py`).
  `APIKeyTier` is retained for backward compat and is mapped at auth
  time (FREE→P1, PRO→P2, ENTERPRISE→P4).
- **CORS `expose-headers`** in `main.py` extended to include the new
  `X-Quota-*` and `X-Access-Tier` headers so browser clients can read
  them.
- **`TokenBucketLimiter` → `BurstRateLimiter`** — old class name kept
  as an alias for one release of soft deprecation.

#### Deprecated

- **Legacy `RateLimitConfig.{free,pro,enterprise}_rpm`** — retained on
  the settings dataclass for compatibility but no longer consulted by
  the limiter. Will be removed once all callers migrate to PlanTier.
- **`APIKeyTier`** — to be removed in a future release once tenant
  records carry `plan_tier` directly.

#### Migration Notes

- Existing API keys continue to work; their legacy tier is mapped to a
  PlanTier on auth. To assign a tenant to a specific plan, store
  `plan_tier` (e.g. `"P3"`) alongside the existing `tier` field in the
  API key cache record.
- The `/v1/admin/tenants/{id}/billing` response shape changed from a
  stub to the real schema documented in `docs/BACKEND-API.md`. Clients
  that previously mocked the stub keys (`current_period_usage`,
  `limits`) need to migrate to the new keys (`plan`, `usage`,
  `overage`, `projected_period_total`).
- After deploying, set `PRICING_OPTION` explicitly in production to
  avoid relying on the default (`B`). The validator fails fast on
  invalid values at startup.

---

## [8.12.0] — 2026-07-10

### Added — Stablecoin, Derivatives & Interoperability Intelligence (observation-only)

- **Stablecoin Intelligence** (`services/stablecoin/`): canonical asset/deployment registry seeded from verified x402 contracts, deterministic observation intake (sha256 chain/tx/log/kind identity), peg valuation snapshots with depeg classification (25/100 bps thresholds), support assertions, per-chain finality checkpoints with reorg demotion (finalized rows never touched), windowed flow aggregates, reconciliation records. Tables via Alembic `20260708_stablecoin_intelligence`.
- **Derivatives Intelligence runtime** (`services/derivatives/`): runtime for the PR1 (#395) contract foundation — venue/instrument/market/account registries, read-only adapter framework with deterministic simulator (`MOCKED_LOCAL`) and conformance suite, order/position state machines with out-of-order tolerance and corrections-as-new-rows, bounded market-stream sequence tracking with gap detection/recovery, snapshot-vs-projection reconciliation, Decimal-only P&L/exposure. Alembic adoption of the PR1 raw-SQL DDL (`20260708_derivatives_foundation_adoption`) + runtime tables (`20260708_derivatives_runtime`).
- **Interoperability Intelligence** (`services/interop/`): protocol-neutral cross-chain message lifecycle (22-state FSM mirrored TS↔Python with parity test), GUID-keyed correlation joining source/verify/deliver evidence in any order, content-hashed security-policy snapshots, provider adapter framework with **LayerZero V2 reference adapter** (pure-Python ABI decode of PacketSent/PacketVerified/PacketDelivered, GUID recompute, confirmation-horizon scanning, parent-hash reorg rollback; `CREDENTIAL_GATED`) and six honestly-`SCAFFOLDED` providers (Wormhole, Axelar, CCIP, Hyperlane, IBC, deBridge). Alembic `20260708_interop_intelligence`.
- **Platform wiring**: 110 registry events across `stablecoin`/`derivatives`/`interop` families; `economic_observability` + `cross_chain_observability` consent purposes (explicit opt-in, 7y retention, no model training); 18 permissions; 3 feature-flag blocks (all default OFF); 8 canonical meters; DSR scopes; plan catalog rows; graph contract extensions (8 vertex types, 82 edges, TS↔Python A2H parity); 3 silver projectors + 3 gold ClickHouse schemas; Profile360 sub-resources (`/stablecoin`, `/derivatives`, `/interoperability`); 5 Noesis intents with read-only adapters; 3 OODA suggestion adapters; 5 alert topics with severity-routed policies.
- **Frontends**: Aether tenant surfaces (stablecoins/derivatives/interoperability overview + detail pages, honest "not enabled" empty states); Kyber operator ops pages (adapter fleets with honest `ImplementationStatus`, checkpoints, stream gaps, variances, policy drift, audited conformance/scan triggers) behind `kyber*Ops` flags.

### Fixed

- `shared/privacy/consent_enforcement.py` now derives its purpose set from the canonical consent registry instead of a hardcoded stale copy that was missing `financial_activity`.
- Derivatives stream gap recovery no longer fires on the first in-order message after a gap opens; recovery requires progression past the revealing sequence.

### Security / Invariants

- Every new table carries `CHECK (execution_by_aether = FALSE)` where applicable, `UNIQUE(tenant_id, idempotency_key)`, and NUMERIC(38,18) amounts; canonical models pin `execution_by_aether: Literal[False]`. No custody, execution, trading, bridge relay, or automated recovery exists behind any flag.

### Added — First-Release Intelligence, Telemetry, Payments, AI Economics, and Kyber Operations

- **External Agent Telemetry Plane V1** — durable tenant-scoped `AgentDeployment` registry with lifecycle state machine (`active|paused|revoked|error|archived`), deployment-aware telemetry context in shared contracts (`AgentDeploymentContext`, `ExternalPlatform`), `/v1/batch` deployment-context validation, server-side Agent Telemetry SDK (`packages/server`), graph/Profile360 deployment projections, and Kyber telemetry diagnostics. Feature-flagged, default OFF.
- **Payment Rail Observability V1** — first-class named adapters for Privy, Stripe crypto onramp, Coinbase onramp/offramp, MoonPay buy/sell, and Bridge virtual accounts (no generic webhook fallback); canonical `FundingSession` model with reconciliation states (`sdk_only|provider_only|matched|stale|conflict|ignored_duplicate`), final-state non-regression, tenant-scoped BYOK provider secrets, and Aether/Kyber payment-rail surfaces. Feature-flagged, default OFF.
- **AI Outcome Efficiency / AI Economics** — canonical `ai_invocation_observed` event, `ai_execution_facts` read model, effective-dated AI price cards, cost selection hierarchy (`billed → provider_reported → calculated → estimated → unknown`), workflow economics, Noesis instrumentation as first complete workload, and the `ai_outcome_efficiency` recommendation family (retry waste, model overqualification, deterministic replacement, cache opportunity, failed-workflow concentration). No raw prompt/completion content persisted. Feature-flagged, default OFF.
- **Cluster Targeting Intelligence** — observation-first targeting intents, eligibility snapshots with strictest-safe conflict precedence, targeting observations, exclusion-leakage detection, holdouts, journey deltas, frequency pressure, negative outcome attribution, evidence-backed export packages, and OODA suggestion integration across Campaign360/Cluster360/Kyber. Aether does not execute campaigns. Feature-flagged, default OFF.
- **Aether/Kyber One-Person Operations** — backend-to-worker Celery dispatch bridge with idempotent enqueue, service-credentialed worker run callbacks, stuck-run detection, approval-to-commit staged graph mutation pipeline with rollback/quarantine, durable operator briefings, alert compression, and one-person-ops release readiness gates. Feature-flagged, default OFF.

---

## [8.11.0] — 2026-06-26

### Added — Noesis 5/5 Production Release

- **Noesis evidence envelope** — Every intelligence query response now includes a typed `EvidenceEnvelope` with `EvidenceSource` provenance records (service, resource_type, fetched_at, confidence), `EvidenceClaim` classification (fact/computation/inference/recommendation), and an `insufficient: bool` signal when data is unavailable.
- **Atomic rate limiting** — Replaced non-atomic QPM/daily Redis read-then-write with Lua `INCR_IF_UNDER` scripts; concurrent requests can no longer race past QPM limits.
- **Atomic token budget** — Replaced silent broken `incr(key, amount=N)` call (ignored kwarg) with `incr_by_if_under` Lua atomics + `release()` on failure; token spend is now correctly tracked with rollback on error.
- **SecurityAuditLedger integration** — `NoesisService._audit_log` now calls `AuditLedger.record()` producing SHA-256 chained tamper-evident audit entries for all 15 outcomes; falls back to logger if ledger unavailable.
- **Startup configuration validator** — `NoesisStartupValidator` checks: LLM provider API key present when enabled, QPM/quota are positive integers, unknown providers rejected; wired into app lifespan.
- **Capability registry** — `capability_registry.py` defines all 15 supported intents with labels, descriptions, example prompts, data sources, and surface filters; LLM system prompt is now auto-generated from registry; `GET /v1/noesis/capabilities` endpoint returns surface-filtered list.
- **Health endpoint** — `GET /v1/noesis/health` returns `200 ok` or `503 degraded` with per-dependency check flags (noesis_enabled, llm_provider_configured, conversation_redis, rate_limiter_redis).
- **Circuit breakers** — `NoesisCircuitBreaker` (CLOSED → OPEN → HALF_OPEN) wraps `graph.get_vertex`, `graph.get_neighbors`, `graph.get_edges`, and `provider.plan` calls; graph/provider failures return graceful fallbacks instead of 500s.
- **Schema contract tests** — `tests/contracts/test_noesis_schema_contract.py` snapshots `NoesisResponse.model_json_schema()` and fails CI on field renames or type changes.
- **Tenant isolation tests** — `tests/security/test_noesis_tenant_isolation.py` verifies zero cross-tenant data leakage for 6 intent categories; asserts LLM-injected cross-tenant `tenant_id` is rejected with `ForbiddenError`.
- **Classifier evaluation suite** — `tests/evaluation/test_noesis_classifier_eval.py` runs 67 annotated `(message, expected_intent)` examples across all 15 intents; asserts ≥ 85% overall accuracy and ≥ 75% per-intent recall.
- **Classifier improvements** — Added keywords: `connections` (graph_lookup), `failure`/`failures` (health_lookup), `anomalous` (risk_cluster_lookup), `summarize` (suggestion_summary), `need review` (suggestion_review_queue), `happened` (suggestion_outcome_lookup); fixed priority bug where high-confidence strong matches were overridden by low-confidence `entity_search`.
- **anthropic SDK dependency** — Added `anthropic>=0.25` and `httpx>=0.27` to `[noesis]` optional group; Dockerfile and CI now install `.[all,noesis]`.
- **Debug flag security fix** — `NOESIS_DEBUG_ENABLED` now defaults to `false` in production; auto-enables only when `AETHER_ENV=local`.
- **Streaming datetime fix** — `query_stream` now uses `model_dump(mode="json")` to serialize `EvidenceEnvelope.generated_at` correctly; prevents silent stream errors.

### Fixed

- Token budget `release()` reduces reserved tokens on LLM provider failure, preventing false budget exhaustion.
- `query_stream` safety and unsupported response paths now use `mode="json"` in `model_dump()` to prevent `datetime` serialization errors.

---

## [8.10.0] — 2026-06-22

### Added — Capture-to-Intelligence Foundation Phase 2

- **Canonical JSON registries** — `packages/shared/contracts/event-registry.json` and `consent-registry.json` as machine-readable source of truth; `scripts/generate_contracts.py` generates TS/Python artifacts deterministically with `--check` CI gate.
- **Eight-purpose consent model** — added `personalization`, `credit` (explicit opt-in only), and `location` (explicit opt-in only) to the five existing purposes; all SDKs, backend validator, and consent registry updated atomically.
- **Ingestion contract repair** — `EventContext` expanded with ~30 missing fields (campaign, fingerprint, journey, tenantId, actorId, provenance, impressions, etc.); `BatchRequest.consents` made optional.
- **100+ new event types** across 11 new families: `exposure`, `outcome`, `b2b`, `ecommerce`, `friction`, `server`, `identity_lc`, `web3_lc`, `comms`, `credit`, `location`.
- **Server SDK packages** — `packages/server/` (Node/TypeScript) and `Backend Architecture/aether-backend/shared/server_sdk/` (Python) server observation clients with durable queue, retry, and consent gating.
- **Silver fact tables and projectors** — 12 Silver fact tables (exposure, outcome, account_activity, revenue, friction, server_operation, identity_evidence, agent_execution, web3_transaction, x402_flow, data_quality) with Alembic migrations and 10 projectors.
- **Evidence-backed graph projections** — `SilverGraphProjector` emits `PURCHASED`, `ACHIEVED_OUTCOME`, `CONTACTED`, `EXPOSED_TO`, `SUBSCRIBED_TO` edges only from Silver projector output; `source_event_id` required for all Silver-sourced edges; `SILVER_SOURCED_REQUIRED` enforced in `GraphWriteValidator`.
- **Gold intelligence endpoints** — 6 new tenant-scoped endpoints: `GET /v1/intelligence/account-health`, `revenue-intelligence`, `experience-intelligence`, `exposure-intelligence`, `agent-intelligence`, `integration-intelligence`; each aggregates the relevant Silver fact table with graceful degradation.
- **Profile360 Silver types** — `SilverFactsEnvelope` wire format and 7 typed dimension aliases in `packages/shared/profile360-contract.ts`; 7 new optional fields on `Profile360SubResources`.
- **Aether UI features** — `account-health`, `revenue-intelligence`, `experience-friction`, `data-quality` feature hooks using `useQuery` with 2-minute stale time.
- **Kyber UI features** — `data-pipeline` (30s polling for Silver lag), `consent-governance` (`useConsentGovernance`, `useConsentRetentionManifest`) feature hooks.
- **Governance extensions** — `ConsentRecord` expanded with `snapshot_id`, `mode`, `jurisdiction`, `gpc_observed`, `dnt_observed`; `gdprMode` backward-compat mapping; `GET /v1/consent/retention-manifest` endpoint; Silver DSR scoping in `DeletionPlan` via `dsrDeleteScope` from consent registry.
- **CI enforcement** — `validate_consent_schema_parity.py` gates TS/Python/registry parity; `test:contracts`, `test:privacy`, `test:ingestion-roundtrip` Makefile targets; consent-registry-parity step added to `repo-consistency.yml`.

---

## [8.9.0] — 2026-05-28

### Added — Entity-Agnostic Profile360: Social, Financial, Business, Graph, Intelligence

- **Profile360 intelligence expansion** — additive multi-dimensional intelligence surface for any entity type (human, organization, AI agent, onchain protocol). 13 new TypeScript type packages in `packages/shared/`, 12 new ClickHouse gold schemas, 4 new backend services (pnl, signals, social, recommendations), 15+ new profile API routes under `/v1/profile/{entity_id}/`.
- **Social intelligence — 20+ platforms**: new providers for Reddit, YouTube, Snapchat, Pinterest, Telegram, Threads, Facebook, Twitch, Spotify, SoundCloud, Bluesky, Mastodon. All feed `gold_social_intelligence` with cross-platform follower deduplication and PageRank-style influence scoring.
- **Financial provider expansion**: 3 new `ProviderCategory` values — `CONSUMER_FINTECH` (Robinhood, SoFi, CashApp, Chime), `PAYMENT_RAILS` (PayPal, Venmo, Square, Zelle, Wise), `MERCHANT_PAYMENTS` (Stripe Connect, Square, Shopify Payments, Braintree). Total: **51 providers across 17 categories** (up from 24 across 11).
- **Open banking + credit + brokerage**: `PlaidProvider`, `CreditBureauProvider` (Experian/Equifax/TransUnion), `BrokerageProvider` (Alpaca/IBKR/Schwab/Fidelity). New gold schemas: `gold_plaid_accounts`, `gold_plaid_transactions`, `gold_credit_signals`, `gold_tradfi_portfolio`.
- **Business entity intelligence**: `EcommerceProfile`, `SaaSProfile`, `BusinessCustomerIntelligence`, `CustomerRelationship` in `packages/shared/business-intelligence.ts`. Gold schemas: `gold_ecommerce_profile`, `gold_saas_profile`, `gold_customer_relationships`, `gold_payment_intelligence`.
- **Multi-hop graph traversal**: `GraphTraversalEngine` (`services/graph/traversal.py`) — BFS up to N hops with domain filter (web2/web3/agent), PageRank-style influence scoring on the traversal subgraph, 500-node cap. New endpoint: `GET /v1/entities/{id}/graph/traverse?depth=1..5&domains=web2,web3,agent`.
- **Temporal intelligence**: entity-agnostic `gold_temporal_heatmap`, `behavioral_velocity_score` (7d vs 30d acceleration), dormancy detection (`last_active_at`, `dormancy_days`, `is_dormant`).
- **Economic flow layer**: `packages/shared/economic-flow.ts` — `MoneyMovement`, `EconomicFlow`, `EconomicEdge` across rails (web2_ach, web2_card, web2_p2p, web3_onchain, web3_l2). New `gold_economic_flow` schema. New `EdgeType` values: `PAID_TO`, `RECEIVED_FROM`, `TRANSFERRED_TO`. New endpoint: `GET /v1/profile/{id}/economic-flow`.
- **Agentic intelligence layer**: `packages/shared/agentic-intelligence.ts` — `AgentCapabilityProfile`, `ToolUsageRecord`, `DelegationChain`, `AgentEconomics`. `gold_agentic_activity` schema. New endpoint: `GET /v1/profile/{id}/agent-activity`.
- **PII masking**: 3 analyst role tiers (`analyst_readonly`, `analyst_standard`, `analyst_compliance`) in `shared/privacy/pii_masking.py`. All unmask/export/approve actions written to `consent_audit_log`.
- **Consent**: extended from 5 to 8 purposes — added `credit` (gates credit bureau + income data), `location` (gates GPS-precision location), `commerce` (gates merchant/payment data).
- **Graph extensions**: 13 new `VertexType`, 23 new `EdgeType`, 6 new `RelationType` in `shared/graph/graph.py` and `packages/shared/graph-relationships.ts`. New relationship types: `subscribes_to`, `shops_at`, `sells_on`, `creates_content_for`, `has_customer`, `processes_payments_for`.
- **Ad platform connectors**: `TwitterAdsProvider`, `GoogleAdsProvider`, `LinkedInAdsProvider`, `MetaAdsProvider`, `TikTokAdsProvider`. New `gold_ad_spend` schema and `ad_spend` lake domain.
- **New entity kinds**: `ecommerce_company`, `saas_company`, `marketplace`, `content_creator`, `payment_network_entity` in `packages/shared/entities.ts`.
- **`Profile360SubResources`** (`packages/shared/profile360-contract.ts`) extended with: `ecommerce_profile`, `saas_profile`, `customer_intelligence`, `customer_relationships`, `content_creator_profile`, `payment_intelligence`, `merchant_profile`, `economic_flow`, `agent_activity`, `graph_traversal`.

### Changed — Entity-Agnostic Framing

- Replaced all "DeFi/Web3 company" framing with "any entity type — human, organization, AI agent, or onchain protocol" across `services/profile/routes.py`, `packages/shared/entity-extensions.ts`, `packages/shared/profile360-contract.ts`, `Data Ingestion Layer/services/ingestion/src/event-enricher.ts`.

### Changed — CI & Developer Experience

- **uv installs**: replaced `pip install -e ".[extras]"` with `pip install uv && uv pip install --system` in all three Python CI jobs. Cold install reduced from 20+ min to 1–2 min.
- **Parallel CI jobs**: `lint-docs`, `python-tests`, `typescript` now run concurrently with `cancel-in-progress: true`.
- **ML path filter**: `ml-tests` job only triggers when `ML Models/**` changes (via `dorny/paths-filter`).

### Fixed

- **`extract_entities.py` catastrophic backtracking**: replaced `UNION_RE` regex (which hung indefinitely on `EntityKind` values with inline trailing comments) with a line-by-line parser. Unblocked `lint-docs` CI job from hanging in `run_all.py`.
- **Entity plane name test assertions**: updated `test_entities_planes_match_source_groups` for Phase 3 domain-agnostic renames (`Web3 plane (optional)` → `Blockchain-specific (additive)`, `Agent plane (optional)` → `Agent plane`).

---

## [v8.8.0] — 2026-04-05

### Added — Production audit remediation (monorepo-wide)

- **`@aether/shared` workspace** — `packages/shared/` promoted to first-class
  npm workspace with its own `package.json`, `exports` map, and
  `"@aether/shared": "*"` dependency in `packages/react-native`. Replaces
  fragile `../../../shared/` relative imports.
- **Kyber E2E workflow** — dedicated `.github/workflows/kyber-e2e.yml`
  gate with path-scoped triggers (`apps/kyber/**`, `packages/shared/**`),
  runs component + integration + Playwright E2E against a live dev server,
  uploads `playwright-report/` artifact on failure.
- **Circular-dependency CI gate** — `npx madge --circular` across
  `packages/web/src`, `packages/react-native/src`, `apps/kyber/src` on
  every push.
- **React Native test suite** — real vitest suite mocking NativeModules via
  `vi.hoisted()` (8 tests covering FeatureFlags + Ecommerce bridges);
  replaces the placeholder `echo "No tests configured yet"` script.
- **`.dockerignore`** at repo root — strips `.git/`, `node_modules/`,
  unrelated subsystems, docs, and archives from every backend build
  context.
- **Kyber service in `docker-compose.yml`** — host port `8081:8080`
  (container nginx on 8080) with wget-based `/health` check, removing
  the prior latent port collision with `ml-serving`.
- **`target: serving`** pinned for `ml-serving` in root + staging compose,
  preventing the Docker default-to-last-stage bug that would have shipped
  a `monitoring`-stage image and crashed at `uvicorn serving.src.api:app`.

### Fixed — Production blockers

- **Backend Dockerfile COPY paths** (`Backend Architecture/aether-backend/
  Dockerfile`) — rewrote instructions that referenced `shared/` and
  `main.py` at a non-existent repo-root layout; now explicitly copies
  `Backend Architecture/aether-backend/{config,dependencies,middleware,
  repositories,services,shared}/`, `main.py`, and top-level `security/`.
  Image is now buildable end-to-end.
- **Staging ml-serving compose context** — `deploy/staging/
  docker-compose.staging.yml` was pointing at repo-root context with
  repo-root-prefixed dockerfile path, which made the ML Dockerfile's
  relative `COPY common/ common/` fail. Context now pinned to
  `../../ML Models/aether-ml` with `target: serving`.
- **`vi.mock` hoisting ReferenceError** in RN test suite (vitest strict
  hoisting TDZ bug) — migrated shared mock state to `vi.hoisted()`.
- **Kyber E2E `text=Command` locator collision** — strict-mode violation
  with the top-bar role badge containing "engineering command"; scoped
  to `getByRole('heading', { name: 'Command', level: 1 })`.
- **Backend orphan `main.py`** at `Backend Architecture/main.py`
  (stale 10-service entrypoint) removed; canonical is the 37-service
  `Backend Architecture/aether-backend/main.py`.

### Changed — Release / workspace hygiene

- **Version floor** raised across the monorepo: Python `requires-python`
  to `>=3.10` (matches `ML Models/aether-ml`), `ruff target-version` to
  `py310`.
- **License field** added to every package (`apps/kyber`,
  `Data Ingestion Layer`, `Data Lake Architecture/aether-Datalake-backend`,
  `playground`) — all now aligned to SPDX `UNLICENSED`.
- **`RootPackageSDK.json`** removed (stale duplicate of the root
  `package.json` diverging from the authoritative workspace list).
- **`apps/kyber` version** aligned to platform version (was `0.1.0`).
- **`bump_version.py` + `validate_docs.py`** now cover
  `packages/shared/package.json`, `apps/kyber/package.json`, plus the
  rollback, migration, and smoke-test runbook headers.
- **CI path parameterization** — `BACKEND_DIR`, `ML_DIR`, `AGENT_DIR`
  hoisted to an `env:` block in `repo-health.yml` and variables in the
  `Makefile`, so future directory renames need a single-point edit.
- **Root `lint`** normalized to `npm run lint --workspaces --if-present`;
  per-workspace `lint` scripts added to `@aether/web` and
  `@aether/react-native`.
- **Root `typecheck`** extended to include `packages/react-native`.
- **`deps:circular` / `deps:unused`** scripts added at the root
  (`madge` / `depcheck` via `npx --yes`, no new devDependencies).

### Changed — SDK alignment & repo cleanup (unified-hybrid-v1 contract)

- **Canonical contracts** promoted to `packages/shared/*.ts`:
  `events.ts`, `consent.ts`, `wallet.ts`, `identity.ts`, `entities.ts`,
  `commerce.ts`, `agent.ts`, `provenance.ts`, `capabilities.ts`,
  `schema-version.ts`, `index.ts`. Web, iOS, Android, and React Native SDKs
  now mirror these. `CONTRACT_SCHEMA_VERSION = 1.0.0`.
- **Unified commerce/access model** replaces ad-hoc payment events. New
  canonical types: `payment_initiated`, `payment_completed`, `payment_failed`,
  `approval_requested`, `approval_resolved`, `entitlement_granted`,
  `entitlement_revoked`, `access_granted`, `access_denied`. Each carries a
  `rail` (`fiat | stripe | invoice | onchain | x402 | internal_credit`)
  so one code path covers Web2, Web3, and hybrid flows.
- **Web SDK** exposes thin canonical emitters on the public interface:
  `aether.commerce.*`, `aether.agent.*`, `aether.x402.*`. These replace
  "type-only" event definitions that were previously unreachable.
- **Event type union** pruned: 16 never-emitted Web3 sub-type events
  (`defi_interaction`, `whale_alert`, `portfolio_update`, etc.) removed from
  the SDK. Backend still computes those downstream from `wallet`/`transaction`.
- **`ModuleConfig`** pruned to only the 13 flags the runtime actually reads.
- **Consent** normalized: 5 canonical purposes (`analytics`, `marketing`,
  `web3`, `agent`, `commerce`) across all four SDKs. `ConsentState` gains
  `agent` + `commerce` on native / RN. SDK event-queue `CONSENT_MAP`
  aligned with `EVENT_CONSENT_PURPOSE` in shared.
- **Ingestion contract** clarified: SDKs target `POST /v1/batch` exclusively
  (served by the Data Lake ingestion service). The FastAPI
  `/v1/ingest/events[/batch]` path is server-to-server connector-only.
- **Platform parity** tiers A/B/C are now declared explicitly in
  `docs/source-of-truth/PLATFORM_PARITY.md` — forced parity is not pursued.

### Added — source-of-truth docs

- `docs/source-of-truth/{SDK_SCOPE,ENTITY_MODEL,EVENT_REGISTRY,CONSENT_MODEL,INGESTION_CONTRACT,PLATFORM_PARITY,CAPABILITY_MANIFEST,GRAPH_ALIGNMENT}.md`.

### Removed / archived

- 13 root-level orphan `.ts` spec files (`MainAetherSDKClass.ts`,
  `CoreEventQueue.ts`, `CoreIdentityManager.ts`, `CoreSessionManager.ts`,
  `ConsentModule.ts`, `Web3Module.ts`, `AutoDiscoveryModule.ts`,
  `EdgeMLModule.ts`, `ExperimentModule.ts`, `PerformanceModule.ts`,
  `SDKUtilityFunctions.ts`, `WebSDKTypes(CoreTypeDefinitions).ts`,
  `event-validator.ts`) moved to `docs/archive/legacy-spec/`. They were
  never imported by any `packages/*` build.
- 24 stale root-level audit / design / policy markdowns moved to
  `docs/archive/audits/` (web3 coverage, profile 360, population omniview,
  extraction defense, release hardening, repo audits, etc.).

### Added — Agent Layer: Multi-Controller Internal Autonomy Architecture
- **Governance Controller** — top-level policy authority with budget ceilings, kill switch, audit invariants, conflict arbitration, and autonomy boundaries
- **Nous Controller** — top orchestration controller coordinating across all domain controllers with plan supervision, synthesis, and replan/escalation
- **Intake Controller** — objective intake with dedupe, normalization, admission control, and severity classification
- **Discovery Controller** — source-facing evidence collection orchestration with team routing and fallback
- **Enrichment Controller** — candidate fact generation, entity resolution/reconciliation orchestration
- **Verification Controller** — evidence sufficiency, provenance, schema, consistency, and quality scoring checks
- **Commit Controller** — mutation staging, review batch building, internal approval queue, and graph write through explicit interfaces
- **Recovery Controller** — retry/fallback, compensation, rollback orchestration, stale objective repair, checkpoint restoration
- **Kinesis Controller** — objective continuity across sessions, checkpoint records, brief records, operator summaries, handoff state, run history, session restore, internal feed/timeline
- **Catalyst Controller** — unified scheduling/wake engine with cron, graph-state, webhook, queue-condition, stale-entity, failed-retry, and manual wakeups; missed-fire handling; orphan cleanup
- **Cycle runtime** — aggressive shared continuation behavior across Nous and domain controllers with policy/budget/stopping enforcement
- **Atoms identity layer** — fully functional but optional identity + mascot system for controllers, teams, and workers
- **Durable objective runtime** — Objective, Plan, PlanStep lifecycle management replacing flat task-only model
- **Evidence & verification pipeline** — EvidenceRecord, CandidateFact, VerificationResult data models
- **Staged mutation review system** — StagedMutation, ReviewBatch with 5-class mutation classification; all classes require human approval
- **Checkpointing & briefing** — CheckpointRecord, BriefRecord for continuity and operator communication
- **CLI dashboard** — ASCII dashboard with Feed/Timeline, Kanban/Objective Board, and Controller Health Console views
- **Internal Ops Service** — operator-facing service for objective submission, review management, and health monitoring
- **Review Queue Service** — review workflow surface for human approval and commit coordination
- **Graph staging interface** — explicit agent-layer interface for staging and committing approved mutations
- **Internal event bus** — synchronous event channel for agent-layer events (objective, plan, step, mutation, trigger events)
- **Policy guardrails** — controller-aware policy enforcement extending existing guardrails
- **Controller Hub** — single assembly point wiring the full Governance > Nous > Domain Controller hierarchy
- **Worker teams** — bounded execution groups (discovery, enrichment, verification, recovery, commit) under domain controllers
- **Queue routing** — controller-to-queue mapping for the multi-controller architecture

### Changed
- Agent Layer architecture: flat single-controller → multi-controller internal autonomy hierarchy
- Task execution: task-only → objective + plan runtime with durable state
- Routing: confidence-only → verification + staging + review batches
- Scheduling: simple hooks → Catalyst unified wake engine
- Continuity: ad-hoc → Kinesis checkpoint and briefing system
- Worker pool: flat pool → controller + team-aware execution fabric
- Internal UI: none → real CLI dashboard and ops console

### Added — Production Hardening
- **Data Ingestion Layer**: production sink implementations (Kafka via REST Proxy, ClickHouse via HTTP, S3 via HTTP PUT, Redis via RESP protocol) — all using `node:http`/`node:net` with zero external dependencies
- **Redis cache client**: production RESP protocol client with connection management, pipelining, AUTH, reconnect backoff
- **GeoIP resolver**: local database binary-search lookup with LRU cache — zero network calls per event
- **Backend Dockerfile**: multi-stage build, non-root user, healthcheck, `.[backend]` only (no dev deps)
- **ML serving healthcheck**: added to staging docker-compose
- **Root SDK files**: fixed all broken imports across 13 legacy .ts files
- **Version alignment**: all Data Ingestion sub-packages synced to v8.7.0, wildcard deps pinned
- **License unification**: ML Models and Data Lake LICENSE files aligned to Proprietary (matching root)
- **Duplicate resolution**: Data Lake package renamed from `aether-backend` to `aether-datalake-backend`
- **Build fix**: created missing `tsconfig.build.json` for Data Ingestion Layer
- **Lint cleanup**: 644 Python lint issues auto-fixed via ruff
- **Version bump tooling**: `bump_version.py` and `validate_docs.py` now cover all sub-packages
- **Test coverage**: added auth middleware, tenant isolation, API contract, and cache layer tests

### Preserved
- Queue backends (in-memory heapq for dev, Celery + Redis for production)
- Worker lifecycle guardrails (kill switch, rate limiter, cost monitor, PII detector, confidence gate, audit logger)
- Specialist workers (10 workers: 5 discovery + 5 enrichment) as the execution fabric
- Feedback learning loop (EMA threshold tuner, priority booster)
- Safety-first posture

---

## [v8.7.1] — 2026-04-03

### Added — Production Hardening
- **Data Ingestion Layer**: production sink implementations (Kafka via REST Proxy, ClickHouse via HTTP, S3 via HTTP PUT, Redis via RESP protocol) — zero external dependencies
- **Redis cache client**: RESP protocol client with connection management, pipelining, AUTH, reconnect backoff
- **GeoIP resolver**: local database binary-search lookup with LRU cache — zero per-event network calls
- **Test coverage expanded**: 124 new tests (auth middleware, tenant isolation, API contracts, cache layer) — 315 core + 152 ML = 467 total

### Fixed
- Backend Dockerfile: multi-stage build, non-root user, healthcheck, production-only deps
- Version drift: all Data Ingestion sub-packages synced to v8.7.1, wildcard deps pinned
- License conflicts: ML Models and Data Lake LICENSE files aligned to Proprietary
- Duplicate package name: Data Lake renamed `aether-backend` → `aether-datalake-backend`
- Missing `tsconfig.build.json` for Data Ingestion Layer
- Root SDK files: fixed all broken imports across 13 legacy .ts files
- `__SDK_VERSION__` placeholder replaced with actual version in CoreEventQueue.ts
- `sync_docs.py`: uses `git ls-files` for deterministic output across environments
- 644 Python lint violations auto-fixed via ruff
- ML serving healthcheck added to staging docker-compose
- `bump_version.py` and `validate_docs.py` now cover all sub-packages

### Removed
- 9 junk/duplicate files from Data Ingestion Layer root (index copy.ts, index copy 2.ts, etc.)

---

## [v8.7.0] — 2026-03-25

### Added
- **Web3 Coverage Service**: Registry-first intelligence with 31 chains, 40+ protocols, 24 apps, classification engine, migration tracking (29 endpoints)
- **Cross-Domain TradFi/Web2 Service**: Unified business/financial graph with accounts, instruments, trades, compliance, identity fusion (34 endpoints)
- **Privacy Control Plane**: 7-tier data classification, RBAC+ABAC+purpose access control, field-level masking, DSAR workflows, ML training eligibility, log redaction
- 18+16 new graph vertex types (52 total), 27+30 new edge types (90+ total)

### Changed
- Platform: 31 services, 246 endpoints (up from 29/184 in v8.6.0)

---

## [v8.6.0] — 2026-03-25

### Added

- Profile 360 service — 8 endpoints for holistic entity omniview
- Population Omniview — 12 endpoints for macro-to-micro group intelligence
- Expectation Engine — 11 endpoints for negative-space intelligence
- Behavioral Continuity & Friction — 5 endpoints, 10 signal families
- RWA Intelligence Graph — 14 endpoints for tokenized asset intelligence
- Grafana dashboards, Prometheus alert rules, WebSocket hardening
- Population snapshot scheduling, ML drift monitoring

### Changed

- Service count: 24 → 29
- Endpoint count: 165 → 184
- All docs, READMEs, version headers updated to v8.6.0

---

## [v8.5.0] — 2026-03-24

### Added

- Data Lake medallion architecture (Bronze/Silver/Gold) with 6 domain repositories
- 7 new lake API endpoints: ingest, rollback, audit, materialize, quality, status
- Intelligence API: wallet risk, protocol analytics, identity clusters, anomaly alerts, wallet profiles
- Feature materialization from Silver → Gold → Redis online serving
- Lake-to-graph edge builders: wallet↔protocol, wallet↔social, governance
- Model artifact registry with versioning (candidate → active → retired) and rollback
- 8 new provider connectors (total: 24 across 11 categories)
- Staging deployment package with one-command bootstrap
- Environment gating for ML serving and rewards heuristic fallback

---

## [v8.4.0] — 2026-03-23

### Added

- **A2H (Agent-to-Human) relationship layer** — fourth relationship category in the Intelligence Graph
- 4 new edge types: `NOTIFIES`, `RECOMMENDS`, `DELIVERS_TO`, `ESCALATES_TO`
- 4 new event topics for A2H interactions
- `POST /v1/agent/{id}/a2h` endpoint
- **Production infrastructure backends** for all 15+ subsystems:
  - CacheClient → Redis via redis.asyncio
  - GraphClient → Neptune via gremlinpython
  - EventProducer/Consumer → Kafka via aiokafka
  - Repositories → PostgreSQL via asyncpg
  - APIKeyValidator → async Redis lookup with SHA-256 hashed keys
  - BYOKKeyVault → Fernet AES encryption via cryptography
  - TokenBucketLimiter → Redis INCR+EXPIRE distributed limiting
  - MetricsCollector → Prometheus Counter/Histogram
  - 9 Provider Adapters → real httpx HTTP calls
  - GraphQL parser → graphql-core AST
  - Export worker → Celery offload
  - JWT Handler → PyJWT library
- **Oracle signing with real crypto**: secp256k1 ECDSA via eth_account, keccak256 hashing, ecrecover verification
- **Admin API key provisioning**: `POST /v1/admin/tenants/{id}/api-keys` with Redis auth cache registration
- **Middleware async auth**: validate_async() for Redis key lookup, check_async() for distributed rate limiting
- **Health endpoint**: probes database, cache, graph, and event bus
- **Prometheus /v1/metrics endpoint**
- `docker-compose.yml`: PostgreSQL service with health checks and all required env vars
- `docs/SECRET-ROTATION.md`: rotation runbook for all production secrets
- `CONTRIBUTING.md`: development setup and contribution guide
- Subsystem docs: Cache/Redis, Events/Kafka, PostgreSQL/schema, ML training guide

### Fixed

- Oracle verifier: replaced simulated SHA-256/HMAC with real keccak256 + ecrecover
- MultiChain signer: chain-specific hashing (keccak256 for EVM/TVM, SHA3-256 for MoveVM, SHA-256d for Bitcoin)
- Rewards scoring: ML-backed fraud scoring with heuristic fallback (was random-based)
- Middleware: sync-to-async migration for auth and rate limiting
- Tenant isolation: identity graph, analytics events, resolution clusters, x402 endpoints
- Missing CacheKey.custom() method, null guard in analytics
- CI: ML test execution, version header alignment, pytest markers

- Restored ML compatibility interfaces so the `ML Models/aether-ml/tests` suite passes again after prior API refactors removed legacy entry points.
- Fixed timezone mismatches in identity feature aggregation that caused tz-aware vs tz-naive subtraction failures.
- Hardened the serving API test/dev path with deterministic fallback models and corrected response-contract mismatches for `/models`, batch prediction errors, and missing feature validation.
- Expanded repository health automation so CI covers both the root test suite and the ML subproject suite.
- Ignored local Gradle caches so Android developer artifacts no longer show up as untracked repository changes.

### Changed

- Documented branch-protection requirements in the generated automation policy so GitHub's unprotected-`main` warning has a repeatable remediation path and the `Repo Health / validate` check can be enforced.
- Made `.github/workflows/repo-health.yml` a generated artifact of `scripts/sync_docs.py` and documented a merge-conflict recovery flow so concurrent edits to repo-health automation are resolved from one source of truth.

## [8.3.1] — 2026-03-18

### Model Extraction Defense Layer

Modular defense layer protecting ML serving endpoints against model extraction and knowledge distillation attacks. Audited the inference pipeline and found critical vulnerability — 9 models exposed with exact probability outputs, no perturbation, no watermarking, and no query anomaly detection.

### Added

- **Query Rate Limiter** (`security/model_extraction_defense/rate_limiter.py`) — dual-axis sliding window rate limiting (per-API-key + per-IP), three time windows each (minute/hour/day), batch cost accounting
- **Query Pattern Detector** (`security/model_extraction_defense/pattern_detector.py`) — detects systematic feature sweeps, input similarity clustering, uniform random probing, and bot-like timing regularity
- **Output Perturbation Layer** (`security/model_extraction_defense/output_perturbation.py`) — logit noise injection, top-k probability clipping, entropy smoothing, precision rounding; noise scales with extraction risk score
- **Model Watermarking** (`security/model_extraction_defense/watermark.py`) — HMAC-based probabilistic bias embedding in outputs; statistically detectable across many queries for forensic identification of extracted models
- **Canary Input Detector** (`security/model_extraction_defense/canary_detector.py`) — secret-seed-generated trap inputs with lazy initialization from observed feature dimensionality; triggers cooldown on detection
- **Extraction Risk Scorer** (`security/model_extraction_defense/risk_scorer.py`) — EMA-smoothed aggregate score combining velocity, pattern anomaly, similarity, and entropy signals; drives response degradation across four tiers (normal/elevated/high/critical)
- **Defense Metrics** (`security/model_extraction_defense/metrics.py`) — thread-safe metrics collector with Prometheus exposition format export; tracks requests, blocks, canary triggers, risk distribution
- **Background Cleanup** (`security/model_extraction_defense/cleanup.py`) — daemon thread, asyncio coroutine, and Celery beat task modes for periodic expiration of in-memory state
- **Admin CLI** (`security/model_extraction_defense/admin_cli.py`) — watermark verification against suspect models, canary generation, metrics inspection
- **`ModelExtractionDefenseConfig`** in `Backend Architecture/aether-backend/config/settings.py` — 16 environment variables with production validation for secret keys
- **`EXTRACTION_DEFENSE_AUDIT.md`** — comprehensive audit report with threat model covering 4 attack scenarios

### Changed

- **ML Serving API** (`ML Models/aether-ml/serving/src/api.py`) — all 8 prediction endpoints + batch endpoint now wrapped with extraction defense middleware and post-response perturbation
- **Backend Middleware** (`Backend Architecture/aether-backend/middleware/middleware.py`) — extraction defense checks integrated into request lifecycle for `/v1/ml/predict` routes

### Stats

- **13 new files**, **4 modified files** — 4,500+ lines added
- All protections gated behind `ENABLE_EXTRACTION_DEFENSE=false` (default off)
- Zero latency impact when disabled; <2ms overhead when enabled

---

## [8.3.0] — 2026-03-10

### Provider Gateway: BYOK, Failover & Usage Metering

Unified abstraction layer for all third-party provider calls. Tenants can bring their own API keys (encrypted at rest), the system automatically fails over between providers using circuit breakers, and every call is metered per-tenant for billing and monitoring.

### Added

- **Provider Gateway** (`shared/providers/`) — multi-provider abstraction with 4 categories: blockchain RPC (QuickNode, Alchemy, Infura, custom), block explorer (Etherscan, Moralis), social API (Twitter, Reddit), analytics data (Dune Analytics)
- **BYOK (Bring Your Own Key)** — tenants store encrypted API keys via `POST /v1/providers/keys`; keys are automatically used for routing at request time with Fernet encryption at rest
- **Automatic failover** — `AdaptiveRouter` implements priority chain: tenant BYOK → system default → fallback provider(s) → `ServiceUnavailableError`. Composes with existing `ErrorRegistry` circuit breakers
- **Usage metering** — `UsageMeter` tracks per-tenant, per-provider call counts, latency, success rates, and method-level breakdown
- **Admin API** — 8 endpoints under `/v1/providers/`: key CRUD, usage stats, usage summary, health monitoring, category listing, and provider testing
- **9 concrete provider adapters** — QuickNodeProvider, AlchemyProvider, InfuraProvider, GenericRPCProvider, EtherscanProvider, MoralisProvider, TwitterProvider, RedditProvider, DuneAnalyticsProvider
- **`ProviderGatewayConfig`** in `config/settings.py` — 12 environment variables with feature flag (`PROVIDER_GATEWAY_ENABLED=false` default)
- **`ProviderGateway` facade** in `dependencies/providers.py` — owns key vault, registry, meter, and router lifecycle

### Changed

- **`RPCGateway`** — delegates through Provider Gateway when enabled; falls back to direct QuickNode on failure (fully backwards compatible)
- **`main.py`** — mounts providers router (service count 17 → 18 core, 21 total with IG)
- **Backend Architecture README** — updated service count, diagrams, endpoint listing, project structure, and configuration reference

### Stats

- **10 new files**, **4 modified files** — 1,720 lines added
- Backend service count: 20 → 21 (18 core + 3 IG)

---

## [8.2.0] — 2026-03-07

### Automatic Traffic Source Detection

Server-side traffic source classification with full-stack signal capture. SDKs collect raw referrer, UTM params, and click IDs — the backend classifies every session into source/medium/channel automatically. No pre-created links required.

### Added

- **SourceClassifier** (`services/traffic/classifier.py`) — stateless, pure-function classifier with O(1) domain lookup tables covering 40+ social platforms, 17+ search engines, 14 email providers, and 12 ad platform click IDs. Uses a priority chain: Click IDs (confidence 1.0) → UTM params (0.95) → Referrer domain (0.9) → Direct (0.5). Email domains checked before search to prevent `mail.google.com` misclassification
- **Web SDK: `referrerDomain` field** — `TrafficSourceData` now includes a parsed `referrerDomain` (with `www.` stripped) for backend classification
- **Web SDK: SPA session persistence** — `sessionStorage`-based caching ensures traffic source data survives client-side SPA navigations without losing the original referrer
- **iOS SDK: 12 click ID capture** — `handleDeepLink()` expanded from 2 (gclid, fbclid) to 12 ad platform click IDs (gclid, msclkid, fbclid, ttclid, twclid, li_fat_id, rdt_cid, scid, dclid, epik, irclickid, aff_id)
- **iOS SDK: campaign context in events** — `CampaignInfo` expanded with `content`, `term`, `clickIds`, `referrerDomain` fields; now wired into `buildContext()` so every event includes campaign attribution data
- **Android SDK: 12 click ID capture** — `handleDeepLink()` expanded from 3 (gclid, fbclid, msclkid) to 12 ad platform click IDs
- **Android SDK: campaign context in events** — new `campaignContext` JSONObject wired into `buildContext()` with source, medium, campaign, content, term, clickIds, referrerDomain
- **`confidence` field on `SourceInfo`** — classifier confidence score (0.0–1.0) now stored with each classified traffic source

### Changed

- **Traffic source classification** — `traffic_type` field on traffic sources is now automatically populated by the backend classifier instead of always arriving as `"unknown"` from the SDK. Channel breakdowns in `/v1/analytics/channels` now return meaningful categories (Paid Search, Organic Social, Email, Direct, Referral, etc.)
- **`POST /v1/track/traffic-source`** — now runs raw signals through `SourceClassifier` before storage, overriding SDK-provided source/medium/traffic_type with classified values

### Stats

- **5 files changed** — 1 new, 4 modified
- **~277 lines added** — zero classification logic in any SDK

---

## [8.1.0] — 2026-03-07

### Security Hardening, Bug Fixes & Diagnostics System

Comprehensive remediation of 51 issues discovered during deep code review (5 CRITICAL, 18 HIGH, 18 MEDIUM, 10 LOW). Adds a centralized automatic error handling and diagnostics system with circuit breakers, error fingerprinting, and real-time health monitoring.

### Added

- **Diagnostics Service** (`/v1/diagnostics/`) — centralized error tracking and monitoring system with 6 admin-only endpoints: `GET /health`, `GET /errors`, `GET /report`, `POST /errors/{fingerprint}/resolve`, `POST /errors/{fingerprint}/suppress`, `GET /circuit-breakers`
- **ErrorRegistry** (`shared/diagnostics/error_registry.py`) — automatic error classification engine with SHA-256 fingerprinting for deduplication, 13 error categories, 5 severity levels, and 11 built-in classification rules mapping exceptions to remediation advice
- **CircuitBreaker** — per-operation circuit breaker pattern (5 failures → open, 30s recovery) preventing cascading failures across services
- **`@track_error` decorator** — wraps async functions for automatic error registration, circuit breaker enforcement, and success tracking without swallowing exceptions
- **RPC method allowlist** (`services/onchain/rpc_gateway.py`) — restricts executable RPC methods to a curated set of safe EVM and Solana read methods, blocking arbitrary method execution

### Fixed

#### Critical

- **C-1: Race condition in x402 economic graph** — added `asyncio.Lock` and copy-and-swap pattern for concurrent `_payments` list mutation; `snapshot_to_graph()` now acquires lock, copies payments, clears list, releases lock before iterating
- **C-2: Hardcoded JWT secret** — `Settings.__post_init__` now raises `RuntimeError` when non-local environments use the default `"change-me-in-production"` secret
- **C-3: Hardcoded API key stub** — `APIKeyValidator` now only accepts `_STUB_KEYS` in `LOCAL` environment; non-local environments reject stub keys with `UnauthorizedError`
- **C-4: Agent IG endpoints not feature-flagged** — all 6 Intelligence Graph agent endpoints now check `settings.intelligence_graph.enable_agent_layer` before execution; trust endpoint additionally checks `enable_trust_scoring`
- **C-5: Audit engine never wired** — trail name mismatch fixed with `trail_key_map` dictionary mapping config names (`"Application Audit"`) to actual trail keys (`"application"`)

#### High

- **H-SEC1: RPC method injection** — added `ALLOWED_RPC_METHODS` allowlist blocking arbitrary method execution through the RPC gateway
- **H-SEC2: x402 header parsing** — added 8KB size limit, amount validation (non-negative numeric), rejection of malformed non-JSON headers
- **H-SEC3: Fraud routes unauthenticated** — added `request: Request` parameter and permission checks (`fraud:evaluate`, `fraud:read`, `admin`) to all 5 fraud service endpoints
- **H-SEC4/5: Cross-tenant data leakage** — added `tenant_id` parameter to commerce service, x402 economic graph, and agent lifecycle stores; all query methods now filter by tenant
- **H-SEC6: sendBeacon API key leak** — moved API key from URL query parameter (`?key=...`) to JSON request body to prevent key exposure in server logs, referrer headers, and browser history
- **H-SEC7: Audit trail name mismatch** — `retention_report()` now correctly maps config names to trail keys via lookup dictionary
- **H-LB2: Trust score inflated for unknown entities** — reduced default `identity_confidence` and `session_score` from `0.5` to `0.1`; unknown entities now score ~0.15 composite instead of ~0.70
- **H-EH1: x402 capture lost on event failure** — transaction now appended to `_captures` before event publishing; publish failure logged but doesn't block capture
- **H-EH2: On-chain action recorder** — graph operations wrapped in try/except; failures logged but action still recorded locally

#### Medium

- **M-1:** Fixed double "not found" in `NotFoundError` messages for on-chain contract lookups
- **M-2:** Bytecode risk scorer now receives `bytecode_opcodes` from action metadata instead of always scoring empty input
- **M-3:** RPC cache key changed from non-deterministic `hash()` to stable `hashlib.sha256().hexdigest()[:16]`
- **M-4:** Fixed `params: list[Any] = None` type annotation to `Optional[list[Any]]`
- **M-5:** RPC rate limiter now uses `asyncio.Lock` to prevent race conditions under concurrent requests
- **M-6:** Gremlin escape regex expanded from `['\\x00-\x1f]` to include `"`, `` ` ``, and `;` to prevent injection
- **M-7:** `Content-Length` header parsing wrapped in `try/except` to handle malformed values gracefully
- **M-8:** DSR erasure cascade extended to SERVICE (CONSUMES edges), PROTOCOL (INTERACTS_WITH edges), and x402 in-memory store; portability export now includes IG data
- **M-9:** SDK 429 retry now respects `maxRetries` bound instead of recursing indefinitely
- **M-10:** Removed unused `edges` variable in `get_layer_subgraph()`
- **M-11:** `EventConsumer` recursive retry replaced with bounded `while` loop to prevent stack overflow
- **M-12:** Confidence delta changed from binary (0/1) to graduated similarity using `SequenceMatcher`

#### Low

- **L-1:** Fee elimination rounding unified to 4 decimal places across commerce and x402 services
- **L-2:** Trust score constructor type annotations and docstring added
- **L-3:** Dead `SERVICE_PURCHASED` and `FEE_ELIMINATED` topics marked with `# Reserved` comments
- **L-5:** DSR `stores_processed`/`stores_remaining` type annotations changed from `list` to `list[str]`

### Changed

- **SDK types** — added 5 new event interfaces (`AgentTaskEvent`, `AgentDecisionEvent`, `PaymentEvent`, `X402PaymentEvent`, `ContractActionEvent`); `AetherEvent` discriminated union extended from 7 to 12 members
- **SDK EventType** — added `'experiment'` and `'performance'` to the `EventType` string literal union
- **Backend service count** — updated from 15 to 17 core services (added diagnostics service)

### Stats

- **26 files changed** — 22 modified, 4 new
- **51 issues remediated** — 5 critical, 18 high, 18 medium, 10 low

---

## [8.0.0] — 2026-03-06

### Unified On-Chain Intelligence Graph

### Added

- **Intelligence Graph** with 8 layers, 3 relationship layers (H2H, H2A, A2A), 6 new vertex types (AGENT, PAYMENT, CONTRACT, ACTION_RECORD, TRUST_SCORE, BYTECODE_RISK), and 13 new edge types (LAUNCHED_BY, DEPLOYED, PAID, RECEIVED, EXECUTED, DECIDED, HIRED, ACTED_ON, SCORED, RISKED, H2H_LINK, H2A_LINK, A2A_LINK)
- **Commerce service (L3a)** — payment recording, agent hiring, fee elimination with full payment lifecycle tracking
- **On-Chain Action service (L0)** — ActionRecord schema for normalized on-chain events, chain listener for real-time block monitoring, RPC gateway for multi-chain read/write
- **x402 Interceptor service (L3b)** — HTTP 402 payment header capture, economic graph construction from micropayment flows
- **Trust Score composite** — 3-component weighted average (identity confidence, behavioral history, on-chain reputation) derived from existing ML models
- **Bytecode Risk scorer** — rule-based static analysis scoring 10 patterns (reentrancy, selfdestruct, delegatecall, tx.origin, unchecked-send, uninitialized-storage, overflow, flash-loan, proxy-abuse, hidden-mint) on a 0.0-1.0 scale
- **Anomaly Detection extension** — 6 new feature columns (agent_action_rate, payment_velocity, contract_deploy_frequency, x402_amount_zscore, cross_layer_hop_count, trust_score_delta) added to existing anomaly detection model
- **Agent service extensions** — agent registration with capability declaration, lifecycle management (active/paused/terminated), autonomous decision recording with rationale capture, ground truth feedback loop for decision quality scoring
- **2 new consent purposes** (`agent`, `commerce`) with CONSENT_MAP routing: `agent_task`/`agent_decision` -> `'agent'`, `payment`/`x402_payment` -> `'commerce'`, `contract_action` -> `'web3'`
- **DSR cascade extended** to new vertex types — data subject access/erasure/portability requests now cascade through AGENT, PAYMENT, CONTRACT, and ACTION_RECORD vertices in addition to existing User, Wallet, Email, Phone, and DeviceFingerprint vertices
- **10 new audit actions** for Intelligence Graph operations: `graph.vertex.created`, `graph.vertex.updated`, `graph.vertex.deleted`, `graph.edge.created`, `graph.edge.deleted`, `graph.trust_score.computed`, `graph.bytecode_risk.scored`, `graph.agent.registered`, `graph.agent.decision_recorded`, `graph.dsr.cascade_executed`
- **3 new ROPA processing activities** — Agent Data Processing (lawful basis: legitimate interest), Commerce Payment Processing (lawful basis: contract performance), On-Chain Action Indexing (lawful basis: legitimate interest)
- **Feature-flagged via IntelligenceGraphConfig** — 7 flags (`enableCommerceLayer`, `enableAgentLayer`, `enableOnChainActions`, `enableX402Interceptor`, `enableTrustScore`, `enableBytecodeRisk`, `enableAnomalyExtension`), all disabled by default for safe rollout
- **QuickNodeConfig** for L6 infrastructure backbone — RPC endpoint management, chain-specific node configuration, and failover routing for multi-chain block data ingestion

---

## [7.0.0] — 2026-03-05

### Thin-Client Architecture, Identity Resolution, and DRY Consolidation

Major architectural shift to "Sense and Ship" thin-client design. SDKs now collect and ship raw events; all processing (identity resolution, ML inference, DeFi classification, funnel matching, heatmap generation) happens server-side. Cross-device identity resolution with hybrid deterministic + probabilistic matching. Full codebase DRY consolidation eliminating duplication across SDK, backend, and cross-platform modules.

### Added

- **Identity Resolution Engine** (`Backend Architecture/aether-backend/services/identity/`) — deterministic matching (email, phone, wallet, OAuth) + probabilistic matching (device fingerprint similarity, behavioral clustering, temporal overlap) with configurable thresholds
- **Identity Graph** — Neptune-backed graph with User, Session, Device, Email, Phone, Wallet, Company, IdentityCluster vertex types and HAS_SESSION, VIEWED_PAGE, TRIGGERED_EVENT, OWNS_WALLET, MEMBER_OF_CLUSTER, SIMILAR_TO edge types
- **Identity Resolution ML Model** — PyTorch MLP + Graph Attention Network for probabilistic cross-device identity matching
- **SDK hydrateIdentity()** — new method across all 4 SDKs that receives resolved identity from backend and hydrates local session
- **Backend processing pipeline** — server-side IP enrichment, identity resolution, ML inference, DeFi classification, traffic attribution, funnel matching, heatmap generation, whale detection

### Changed

- **Web SDK** — stripped to thin client: removed all server-side logic, SDK now collects raw events and ships via POST /v1/events
- **iOS/Android/React Native SDKs** — aligned to thin-client architecture with identical event-shipping pattern
- **Backend** — expanded from 15 to 16 microservices with dedicated Identity Resolution service
- **Documentation** — complete rewrite of ARCHITECTURE.md, new IDENTITY-RESOLUTION.md, updated BACKEND-API.md with identity endpoints

### Refactored

- **DRY consolidation** — eliminated duplication across SDK packages, backend services, and cross-platform modules
- **Shared type definitions** — unified type system across TypeScript SDK and Python backend
- **Common utilities** — consolidated redundant helper functions into shared modules

### Stats

- **36 files changed** — 8 added, 28 modified

---

## [6.1.0] — 2026-03-04

### Web2 Analytics Modules & Multi-Chain Reward Automation

Two major expansions: a full Web2 analytics module suite (ecommerce, form analytics, feature flags, feedback surveys, heatmaps, conversion funnels) integrated across all 4 SDK platforms, and multi-chain reward automation extending the oracle-signed reward pipeline from EVM-only to 7 VM families with native smart contracts on Solana, SUI, NEAR, and Cosmos.

### Added

#### Web2 Analytics Modules — Web SDK (`packages/web/src/modules/`)

- **Ecommerce Module** (`ecommerce.ts`) — product viewed/added/removed, cart state, checkout funnel, purchase tracking with currency support and localStorage cart persistence
- **Form Analytics Module** (`form-analytics.ts`) — field-level interaction tracking, hesitation detection, abandonment tracking, error capture, and form completion funnels
- **Feature Flag Module** (`feature-flags.ts`) — remote feature flag evaluation with caching, default fallbacks, targeting rules, and flag change listeners
- **Feedback Module** (`feedback.ts`) — in-app survey rendering, NPS/CSAT/CES collection, response submission, and targeting based on user segments
- **Heatmap Module** (`heatmaps.ts`) — click, move, and scroll heatmap data collection with configurable sampling rates and viewport-relative coordinate capture
- **Funnel Module** (`funnels.ts`) — conversion funnel definition, step tracking, drop-off analysis, and time-between-steps measurement

#### Web2 Analytics Modules — iOS (`Aether Mobile SDK/`)

- **AetherEcommerce** (`AetherEcommerce.swift`) — native ecommerce event tracking with product, cart, and purchase lifecycle
- **AetherFeatureFlags** (`AetherFeatureFlags.swift`) — remote flag evaluation with `UserDefaults` caching and TTL-based refresh
- **AetherFeedback** (`AetherFeedback.swift`) — survey fetching, response submission, and display eligibility checks

#### Web2 Analytics Modules — Android (`Aether Mobile SDK/`)

- **AetherEcommerce** (`AetherEcommerce.kt`) — Kotlin ecommerce tracking with `SharedPreferences`-backed cart state
- **AetherFeatureFlags** (`AetherFeatureFlags.kt`) — flag evaluation with coroutine-based background refresh on `Dispatchers.IO`
- **AetherFeedback** (`AetherFeedback.kt`) — survey management with `Gson` serialization and cooldown tracking

#### Web2 Analytics Modules — React Native (`packages/react-native/src/modules/`)

- **RNEcommerce** (`Ecommerce.ts`) — cross-platform ecommerce tracking bridging to native modules
- **RNFeatureFlags** (`FeatureFlags.ts`) — feature flag evaluation with `AsyncStorage` caching
- **RNFeedback** (`Feedback.ts`) — survey lifecycle management for React Native

#### Multi-Chain Oracle Signer (`Backend Architecture/aether-backend/services/oracle/`)

- **MultiChainSigner** (`multichain_signer.py`) — `VMType` enum (EVM, SVM, Bitcoin, MoveVM, NEAR, TVM, Cosmos) with 7 VM-specific message hash builders using domain-separated signing:
  - EVM: `SHA-256(abi.encodePacked(...))`
  - SVM: `SHA-256(Borsh-serialized instruction data)`
  - Bitcoin: `SHA-256d(Bitcoin varint message)`
  - MoveVM: `SHA3-256(BCS-encoded struct)`
  - NEAR: `SHA-256(Borsh-serialized payload)`
  - TVM: `SHA-256(TVM cell-encoded message)`
  - Cosmos: `SHA-256(canonical JSON sign bytes)`
- **MultiChainProofConfig** — per-chain configuration (chain_id, contract_address, proof_expiry) for all 7 VM families
- **MultiChainRewardProof** — extended proof structure with `vm_type`, `program_id`, and chain-specific metadata

#### Multi-Chain Smart Contracts (`Smart Contracts/programs/`)

- **Solana/Anchor** (`solana/aether_rewards.rs`) — ProgramState, Vault PDA, NonceTracker, 6 instructions (initialize, create_campaign, claim_reward, pause, unpause, withdraw_unclaimed), Ed25519 signature verification, 7 events, 11 error codes
- **SUI/Move** (`sui/aether_rewards.move`) — RewardPool shared object, AdminCap capability, ClaimReceipt hot potato pattern, Ed25519 verification, campaign budget tracking
- **NEAR** (`near/aether_rewards.rs`) — `#[near_bindgen]` contract with Ed25519 verification, NEP-297 events, Promise-based cross-contract calls, 8 unit tests
- **Cosmos/CosmWasm** (`cosmos/aether_rewards.rs`) — `cw_storage_plus` state management, Ed25519 verification via `cosmwasm_crypto`, `BankMsg::Send` for native token distribution, 13 unit tests

#### Multi-Chain Deployer (`Smart Contracts/deploy/`)

- **MultiChainDeployer** (`multichain_deployer.py`) — `ChainDeployer` ABC with 6 concrete deployers (Solana, SUI, NEAR, Cosmos, TRON, Bitcoin/Ordinals), CLI with argparse, 10 pre-configured chain targets, deployment manifest generation

### Changed

- **Web SDK** (`packages/web/src/index.ts`) — integrated all 6 Web2 modules into `init()` lifecycle with config passthrough, added 6 public sub-interfaces (`ecommerce`, `featureFlag`, `feedback`, `heatmap`, `funnel`, `forms`), added module cleanup in `destroy()`
- **iOS SDK** (`Aether Mobile SDK/Aether.swift`) — initialized `AetherEcommerce`, `AetherFeatureFlags`, `AetherFeedback` after core SDK init with apiKey/endpoint passthrough
- **Android SDK** (`Aether Mobile SDK/Aether.kt`) — initialized `AetherEcommerce`, `AetherFeatureFlags`, `AetherFeedback` with application context, apiKey, and endpoint
- **React Native SDK** (`packages/react-native/src/index.tsx`) — added `ecommerce`, `featureFlag`, `feedback` sub-interfaces to `Aether` object, integrated module initialization in `AetherProvider` with destroy cleanup on unmount
- **Reward Eligibility** (`services/rewards/eligibility.py`) — added `vm_type` field to `RewardTier` and `Campaign`, added `program_id` to `Campaign` for Solana/SUI program addressing
- **Reward Routes** (`services/rewards/routes.py`) — multi-chain `MultiChainSigner` initialization with environment-driven config for all 7 VM families, `CampaignCreate` model extended with `vm_type`/`program_id`, `evaluate_event` generates multi-chain proofs via oracle signer
- **SDK Reward Client** (`packages/web/src/rewards/reward-client.ts`) — added `VMType` type alias, chain-specific claim methods (`_claimEVM`, `_claimSolana`, `_claimSUI`, `_claimNEAR`, `_claimCosmos`, `_claimBitcoin`), chain-specific payload builders, contract address resolution helpers

### Documentation

- Updated root README with v6.1.0 platform overview, 16 services / 85+ endpoints, Smart Contracts row, Web2 Analytics Modules and Automated Reward Pipeline subsections
- Updated Web SDK README with 7 new feature bullets, module configuration table, API reference for ecommerce/featureFlags/feedback/heatmaps/funnels/forms
- Updated Backend README with 16 services, multi-chain oracle, new endpoint listings
- Updated Mobile SDK README with Web2 module features and iOS/Android code examples
- Updated React Native README with Web2 module API tables and project structure
- Updated CI/CD README with multi-chain smart contract deployment section

### Stats

- **40+ files changed** — 30+ added, 10+ modified

---

## [6.0.0] — 2026-03-04

### Smart Contract Analytics Integration — Automated Reward Pipeline

Major release adding a complete Web2 + Web3 automated analytics and reward architecture: fraud detection, multi-touch attribution, reward eligibility, oracle-signed proofs, on-chain smart contract reward distribution, and an automated analytics pipeline that ties it all together.

### Added

#### Fraud Detection Engine (`Backend Architecture/aether-backend/services/fraud/`)

- **8 composable fraud signals** (`signals.py`) — BotDetection, SybilDetection, Velocity, WalletAge, Geographic, Behavioral, DeviceFingerprint, TransactionPattern. Each implements `FraudSignal` ABC with configurable thresholds and 0-100 scoring.
- **Weighted fraud engine** (`engine.py`) — `FraudEngine` with `FraudConfig` (block at 70, flag at 40), runs all signals concurrently via `asyncio.gather`, produces weighted composite score with full audit trail.
- **5 API endpoints** (`routes.py`) — `POST /evaluate`, `POST /evaluate/batch`, `GET /config`, `PUT /config`, `GET /stats`.

#### Attribution Service (`Backend Architecture/aether-backend/services/attribution/`)

- **6 attribution models** (`models.py`) — FirstTouch, LastTouch, Linear, TimeDecay (configurable half-life), PositionBased (U-shaped), DataDriven (Shapley value approximation). All weights normalize to 1.0.
- **Attribution resolver** (`resolver.py`) — `AttributionResolver` with in-memory `JourneyStore`, touchpoint collection, lookback window filtering, and model selection.
- **5 API endpoints** (`routes.py`) — `POST /resolve`, `POST /touchpoints`, `GET /journey/{user_id}`, `DELETE /journey/{user_id}`, `GET /models`.

#### Reward Automation (`Backend Architecture/aether-backend/services/rewards/`)

- **Eligibility engine** (`eligibility.py`) — Rule-based reward eligibility with campaigns, tiered rewards, cooldown periods, per-user claim caps, fraud score gates, attribution weight gates, budget tracking, and time window enforcement.
- **Async reward queue** (`queue.py`) — `RewardQueue` with FIFO deque, exponential backoff retries, dead-letter handling, status lifecycle (pending → processing → proved → claimed), and oracle integration.
- **8 API endpoints** (`routes.py`) — `POST /evaluate` (full pipeline: fraud → attribution → eligibility → enqueue), `POST /campaigns`, `GET /campaigns`, `GET /campaigns/{id}`, `GET /queue/stats`, `GET /user/{address}`, `POST /process`, `GET /proof/{id}`.

#### Oracle Bridge (`Backend Architecture/aether-backend/services/oracle/`)

- **EVM-compatible proof signer** (`signer.py`) — `OracleSigner` generating `RewardProof` with random nonce, expiry timestamp, `abi.encodePacked`-style message hashing, and cryptographic signing (simulated HMAC-SHA256, production comments for `eth_account`/secp256k1).
- **Off-chain verifier** (`verifier.py`) — `verify_reward_proof()`, `is_proof_expired()`, `compute_message_hash()` for independent proof validation.
- **4 API endpoints** (`routes.py`) — `POST /proof/generate` (internal), `POST /proof/verify`, `GET /signer`, `GET /config`.

#### Smart Contracts (`Smart Contracts/`)

- **`AnalyticsRewards.sol`** — Main reward distribution contract with OpenZeppelin AccessControl + Pausable + ReentrancyGuard, ORACLE_ROLE/CAMPAIGN_MANAGER_ROLE access control, EIP-191 signature recovery with EIP-2 `s` malleability protection, campaign budget management, per-user claim caps, nonce replay protection, emergency withdrawal functions. Full NatSpec documentation.
- **`RewardRegistry.sol`** — On-chain action type and campaign registry with admin functions for registering actions/campaigns, reward tier management, and comprehensive view functions.
- **`IAnalyticsRewards.sol`** — Interface defining the external API with 6 events, core claim function, campaign management, and view functions.
- **Deployment script** (`deploy/deployer.py`) — Multi-chain deployer supporting Ethereum, Polygon, Arbitrum, Base, Optimism with CLI, deployment manifests, and verification.
- **Hardhat config** (`hardhat.config.js`) — Solidity 0.8.20, optimizer, viaIR, multi-chain network configs, Etherscan verification.

#### Automated Analytics Pipeline (`Backend Architecture/aether-backend/services/analytics_automation/`)

- **`AnalyticsPipeline`** (`pipeline.py`) — Real-time event ingestion that classifies platform (Web2/Web3), classifies intent (acquisition/engagement/conversion/retention), aggregates time-windowed metrics, triggers automated reward pipeline for eligible events, and generates automated insights.
- **`EventClassifier`** — Static utility for platform/intent classification and reward eligibility pre-filtering.
- **Anomaly detection** — Event volume spikes (>3x), fraud rate spikes (>2x), conversion drops (>50%), budget depletion warnings (>80%).
- **5 API endpoints** (`routes.py`) — `POST /ingest`, `GET /metrics/{campaign_id}`, `GET /overview`, `GET /insights`, `POST /report/{campaign_id}`.

#### SDK Reward Client (`packages/web/src/rewards/reward-client.ts`)

- **`RewardClient`** class with full lifecycle: `setUserAddress()`, `checkEligibility()`, `getProof()`, `claimOnChain()`, `getRewards()`, `getCampaigns()`, `onReward()` callback subscription.
- **On-chain claiming** — Manual ABI encoding of `claimReward()` function call, optional ethers.js signer integration, localStorage proof caching.
- **Auto-polling** — Configurable interval for automatic eligibility checking.

### Changed

- **Web SDK** (`packages/web/src/index.ts`) — Added `RewardClient` initialization in `init()`, new `rewards` public interface with 7 methods (setUserAddress, checkEligibility, getProof, claimOnChain, getRewards, getCampaigns, onReward), cleanup in `destroy()`.
- **Backend** (`Backend Architecture/aether-backend/main.py`) — Expanded from 11 to 15 service routers: added fraud, attribution, rewards, oracle, analytics_automation. Updated docstring with all new route listings (75+ total endpoints).

### Architecture

```
Frontend SDK → Analytics Backend → Fraud Engine → Attribution → Eligibility → Oracle Signer → Smart Contract → On-chain Reward
     ↓                                    ↓              ↓             ↓                              ↓
  RewardClient                     8 Fraud Signals   6 Models    Rule Engine                   EIP-191 Proofs
     ↓                                    ↓              ↓             ↓                              ↓
  claimOnChain()                   Composite Score   Touchpoints   Campaigns                   AnalyticsRewards.sol
```

### Stats

- **25+ files changed** — 20+ added, 5 modified

---

## [5.2.0] — 2026-03-04

### Semantic Context, Traffic Source Tracking, and ML Optimization

Three cross-cutting platform enhancements: a tiered semantic context layer that enriches every event across all SDKs with consent-driven behavioral signals, zero-config automatic traffic source detection that identifies all inbound sources without pre-created links, and a modular ML optimization stack for production model compression and accuracy tuning.

### Added

- **Tiered Semantic Context — Web** (`packages/web/src/context/semantic-context.ts`) — `SemanticContextCollector` with 3-tier consent-driven enrichment:
  - **Tier 1 (Essential):** Timestamp, event ID, SDK version, basic device info (anonymized). Always collected.
  - **Tier 2 (Functional):** Journey stage inference (awareness → consideration → decision → retention), screen path history, session duration, scroll depth, active/idle time. Requires `analytics` consent.
  - **Tier 3 (Rich):** Inferred intent, sentiment signals (frustration via rage-clicks/errors, engagement via scroll/active-time, urgency via navigation speed, confusion via backtracking), interaction heatmaps (configurable grid bucketing), and precise error logs. Requires `analytics` + `marketing` consent.
  - Passive DOM listeners with proper cleanup, all signals 0-1 normalized.

- **Tiered Semantic Context — iOS** (`Aether Mobile SDK/SemanticContext.swift`) — `SemanticContextCollector` singleton with serial DispatchQueue thread safety, lifecycle observers (`didBecomeActive`, `didEnterBackground`, `willResignActive`), Codable types for JSON serialization.

- **Tiered Semantic Context — Android** (`Aether Mobile SDK/SemanticContext.kt`) — `SemanticContextCollector` Kotlin object with `CopyOnWriteArrayList` and `@Volatile` fields, returns `JSONObject` envelopes, requires `initialize(context)` call.

- **Tiered Semantic Context — React Native** (`packages/react-native/src/context/SemanticContext.ts`) — `RNSemanticContextCollector` with `AppState.addEventListener` for app state tracking, pre-instantiated singleton, session duration and screen path tracking.

- **Automatic Traffic Source Tracker** (`packages/web/src/tracking/traffic-source-tracker.ts`) — zero-config detection pipeline with priority resolution:
  1. UTM parameters (`utm_source`, `utm_medium`, `utm_campaign`, `utm_term`, `utm_content`)
  2. Ad click IDs across 12 platforms (`gclid`, `fbclid`, `msclkid`, `ttclid`, `twclid`, `li_fat_id`, `rdt_cid`, `scid`, `dclid`, `epik`, `irclickid`, `aff_id`)
  3. Referrer classification (27 social platforms, 15 search engines, 8 email providers)
  4. localStorage-persisted attribution with configurable 30-day window
  5. 12 traffic types: direct, organic, paid, social, email, referral, affiliate, push, sms, display, video, unknown

- **Traffic Source Backend Service** (`Backend Architecture/aether-backend/services/traffic/routes.py`) — FastAPI router with 5 endpoints: `POST /v1/traffic/sources` (register/upsert source), `POST /v1/traffic/events` (record traffic event), `GET /v1/traffic/sources` (list sources with filters), `GET /v1/traffic/sources/{id}` (get source by ID), `GET /v1/traffic/channels` (channel breakdown analytics). Pydantic models for request/response validation.

- **ML Quantization** (`ML Models/aether-ml/optimization/quantization.py`) — `ModelQuantizer` with 4 strategies: Dynamic (INT8 runtime), Static (INT8 calibrated), Weight-only (INT8 weights, FP32 activations), FP16. Includes tolerance checking with FP32 fallback and inference speedup benchmarking.

- **ML Distillation** (`ML Models/aether-ml/optimization/distillation.py`) — `ModelDistiller` with 3 modes: Soft-label (temperature-scaled probability transfer), Feature-matching (intermediate representation alignment), Progressive (iterative teacher shrinking). Supports data augmentation and configurable temperature scaling.

- **ML Pruning** (`ML Models/aether-ml/optimization/pruning.py`) — `ModelPruner` with 4 strategies: Magnitude (unstructured L1-norm), Structured (feature/neuron removal), Iterative (gradual pruning with fine-tune cycles), Sensitivity-aware (permutation importance-based). Automatic warm-start fine-tuning when accuracy drops.

- **ML Optimization Pipeline** (`ML Models/aether-ml/optimization/pipeline.py`) — `OptimizationPipeline` orchestrating Prune → Quantize → Distill with 3 pre-built profiles: Edge (INT8 dynamic + 30% magnitude pruning), Server (FP16 + 20% structured pruning), Aggressive (INT8 static + 50% iterative pruning). `OptimizationResult` with `summary()` method for reporting.

### Changed

- **Web SDK** (`packages/web/src/index.ts`) — Integrated `SemanticContextCollector` and `TrafficSourceTracker` into `init()`. Semantic context attached to every event via `enqueueEvent()`. Traffic source auto-detected on init and included in event payload. EdgeML callbacks inject intent and session score into semantic context. Cleanup on `destroy()`.

- **iOS SDK** (`Aether Mobile SDK/Aether.swift`) — `SemanticContextCollector.shared.resetSession()` called on init, `.recordScreen()` called on screen views, semantic context JSON injected into every event via `enqueueEvent()`.

- **Android SDK** (`Aether Mobile SDK/Aether.kt`) — `SemanticContextCollector.initialize()` and `.resetSession()` called on init, `.recordScreen()` called on screen views, semantic context injected into every event.

- **React Native** (`packages/react-native/src/index.tsx`) — Imported `semanticContext` singleton, `.resetSession()` called in `AetherProvider` mount, `.recordScreen()` called in `screenView()`, `.destroy()` called on unmount.

- **Backend** (`Backend Architecture/aether-backend/main.py`) — Added `traffic_router` as 11th service router.

### Documentation

- Updated Web SDK README with semantic context and traffic source tracking module descriptions, project structure additions
- Updated Mobile SDK README with tiered semantic context feature description
- Updated React Native README with semantic context feature and project structure additions
- Updated Backend README with Traffic service in service listing and project structure

### Stats

- **17 files changed** — 12 added, 5 modified

---

## [5.1.0] — 2026-03-04

### SDK Auto-Update System with OTA Data Modules

Zero-touch SDK updates across all platforms — Web users get the latest bundle on every page load via a CDN auto-loader, and mobile/React Native users receive updated chain registries, DeFi protocol definitions, and wallet classification rules over-the-air without app store releases.

### Added

- **Web CDN Auto-Loader** (`packages/web/src/loader/aether-loader.ts`) — lightweight ~3KB script at a stable URL (`cdn.aether.network/sdk/v5/loader.js`) that dynamically loads the latest SDK bundle with localStorage caching, TTL-based refresh, SHA-256 integrity verification, and offline fallback
- **Web UpdateManager** (`packages/web/src/core/update-manager.ts`) — background manifest fetcher and data module syncer that checks CDN for updated chain registries, protocol definitions, and wallet classification rules without blocking SDK initialization
- **Rollup loader build** (`packages/web/rollup.loader.mjs`) — separate build config producing UMD + ESM loader bundles, <3KB minified+gzipped
- **iOS UpdateManager** (`Aether Mobile SDK/UpdateManager.swift`) — `AetherUpdateManager` singleton with UserDefaults-backed caching, background-thread manifest fetching via `DispatchQueue.global(qos: .utility)`, SHA-256 verification via CommonCrypto, and `NSNotification` for critical update alerts
- **Android UpdateManager** (`Aether Mobile SDK/UpdateManager.kt`) — `AetherUpdateManager` object with SharedPreferences-backed caching, Kotlin coroutines on `Dispatchers.IO`, `MessageDigest` SHA-256 verification, and broadcast intents for critical updates
- **React Native OTA Manager** (`packages/react-native/src/ota/OTAUpdateManager.ts`) — AsyncStorage-backed data module sync with `@aether_dm_` prefix, Web Crypto API for SHA-256 hashing, integrated as fire-and-forget in `AetherProvider`
- **Extracted JSON data modules** (`data-modules/`) — machine-readable JSON for chain registry (30 chains across 7 VMs), protocol registry (55 DeFi protocols), wallet labels (26 known addresses), and wallet classification rules
- **CI/CD Manifest Publisher** (`cicd/aether-cicd/stages/sdk/manifest_publisher.py`) — generates per-platform manifest JSON files (`web`, `ios`, `android`, `react-native`) with version info, data module descriptors (version/URL/SHA-256/size), feature flags, and uploads to S3 CDN with CloudFront invalidation
- **CI/CD Data Module Publisher** (`cicd/aether-cicd/stages/sdk/data_module_publisher.py`) — extracts TypeScript registry data to versioned JSON, uploads to `s3://cdn.aether.network/sdk/data/{module}/{version}.json`, and regenerates platform manifests
- **Data Module Release Workflow** (`cicd/aether-cicd/.github/workflows/data-module-release.yml`) — independent 3-job GitHub Actions workflow (extract → publish → verify) triggered by pushes to `packages/web/src/web3/chains/**`, `packages/web/src/web3/defi/protocol-registry.ts`, or `packages/web/src/web3/wallet/**`

### Changed

- **Web SDK init** (`packages/web/src/index.ts`) — `UpdateManager` auto-starts after `init()` when `autoUpdate.enabled !== false` (default: enabled), registers injectors for all 4 data modules, loads cached modules immediately, and schedules background checks
- **Chain Registry** (`packages/web/src/web3/chains/chain-registry.ts`) — added `setRemoteData()` and `getDataVersion()` exports; `getAllChains()` now returns OTA data when available, falling back to bundled defaults
- **Protocol Registry** (`packages/web/src/web3/defi/protocol-registry.ts`) — added `setRemoteData()` export; `identifyProtocol()`, `getProtocolsByCategory()`, and `getProtocolsOnChain()` now use remote data overlay
- **Wallet Labels** (`packages/web/src/web3/wallet/wallet-labels.ts`) — added `setRemoteData()` export; lookup functions use remote data when available
- **Wallet Classifier** (`packages/web/src/web3/wallet/wallet-classifier.ts`) — added `setRemoteData()` with `ClassificationRules` interface for OTA injection of hardware RDNS and smart wallet RDNS sets
- **iOS SDK** (`Aether Mobile SDK/Aether.swift`) — starts `AetherUpdateManager` after initialization; version bumped to `5.0.0`
- **Android SDK** (`Aether Mobile SDK/Aether.kt`) — starts `AetherUpdateManager` after initialization; `VERSION` bumped to `5.0.0`
- **React Native Provider** (`packages/react-native/src/index.tsx`) — `AetherProvider` now calls `OTAUpdateManager.syncDataModules()` on mount (fire-and-forget)
- **SDK Release Pipeline** (`cicd/aether-cicd/stages/sdk/sdk_release.py`) — added 5 new release steps: Build Loader, Upload Loader (UMD), Upload Loader (ESM), Extract Data Modules, Publish Manifests
- **Rollup config** (`packages/web/rollup.config.mjs`) — version corrected from `4.0.0` to `5.0.0`

### CDN Structure

```
s3://cdn.aether.network/sdk/
  v5/loader.js                    # Stable auto-loader (UMD)
  v5/loader.mjs                   # Stable auto-loader (ESM)
  manifests/{platform}/latest.json
  data/chain-registry/{version}.json + latest.json
  data/protocol-registry/{version}.json + latest.json
  data/wallet-labels/{version}.json + latest.json
  data/wallet-classification/{version}.json + latest.json
```

### Stats

- **28 files changed** — 16 added, 12 modified
- **4,287 lines added**, 15 lines removed
- Commit: [`ec04222`](../../commit/ec04222)

---

## [5.0.0] — 2026-03-04

### Multi-VM Web3 Wallet Tracking with Full DeFi Ecosystem

Major expansion from single-chain EVM support to a 7 VM family, 20+ blockchain, 150+ DeFi protocol tracking engine with cross-chain portfolio aggregation, wallet classification, and a comprehensive DeFi interaction tracking system spanning 15 categories.

### Added

- **7 VM family providers** — EVM, Solana/SVM, Bitcoin, MoveVM/SUI, NEAR, TRON/TVM, and Cosmos wallet provider adapters (`packages/web/src/web3/providers/`)
- **7 chain-specific trackers** — dedicated tracking modules for each VM family with native address validation, transaction parsing, and event emission (`packages/web/src/web3/tracking/`)
- **Unified chain registry** (`packages/web/src/web3/chains/chain-registry.ts`) — 30+ chains across 7 VMs with chain metadata, RPC endpoints, block explorer URLs, and native currency info
- **Chain utilities** (`packages/web/src/web3/chains/chain-utils.ts`) — cross-chain address validation, chain ID resolution, VM family detection
- **EVM chain database** (`packages/web/src/web3/chains/evm-chains.ts`) — detailed registry of 12 EVM networks (Ethereum, Polygon, Arbitrum, Optimism, Base, Avalanche, BSC, zkSync, Linea, Scroll, Blast, Mantle)
- **DeFi protocol registry** (`packages/web/src/web3/defi/protocol-registry.ts`) — 150+ protocols across 15 categories with contract addresses, chain mappings, and protocol metadata
- **15 DeFi category trackers** (`packages/web/src/web3/defi/`) — DEX, lending, staking, yield, perpetuals, options, bridges, governance, insurance, NFT marketplaces, launchpads, payments, restaking, CEX, and router/aggregator tracking
- **Cross-chain portfolio tracker** (`packages/web/src/web3/portfolio/portfolio-tracker.ts`) — aggregated multi-chain portfolio with token balances, DeFi positions, total value, and historical snapshots
- **Wallet classifier** (`packages/web/src/web3/wallet/wallet-classifier.ts`) — classifies wallets as hot, cold, smart contract, exchange, protocol treasury, or multisig based on behavioral heuristics and known address patterns
- **Wallet labels database** (`packages/web/src/web3/wallet/wallet-labels.ts`) — known address labels for exchanges, protocols, and notable entities across all supported chains
- **Backend Web3 service** (`Backend Architecture/services/web3/`) — FastAPI endpoints for Web3 event ingestion, wallet queries, and cross-chain analytics with Pydantic models
- **Data lake Web3 schemas** (`Data Lake Architecture/schemas/web3_events.py`) — medallion-tier table definitions for Web3 event storage
- **Agent chain monitor v2** (`Agent Layer/workers/chain_monitor_v2.py`) — multi-chain block monitoring worker with VM-aware event parsing
- **Playground v5.0 update** — multi-VM wallet simulation with connect/disconnect flows for all 7 VM families, DeFi interaction simulator, portfolio view, and Vite build config

### Changed

- **Web SDK core** (`packages/web/src/index.ts`) — added multi-VM wallet connect/disconnect methods (`connectSVM`, `connectBTC`, `connectSUI`, `connectNEAR`, `connectTRON`, `connectCosmos`), DeFi tracking methods, portfolio aggregation, and wallet classification API
- **Identity manager** (`packages/web/src/core/identity.ts`) — extended to support wallet addresses across all 7 VMs as identity keys
- **Event queue** (`packages/web/src/core/event-queue.ts`) — added Web3-specific event types for wallet, DeFi, and portfolio events
- **SDK types** (`packages/web/src/types.ts`) — expanded with multi-VM config options, DeFi tracking interfaces, portfolio types, and wallet classification types
- **Web3 module** (`packages/web/src/web3/index.ts`) — refactored from single-chain to multi-VM orchestrator managing all 7 provider + tracker pairs

### Demo Environment

- **Demo CI/CD pipeline** (`cicd/aether-cicd/.github/workflows/demo-management.yml`) — 4-action workflow (deploy, teardown, reset, status) for demo environment lifecycle
- **Demo CD stages** (`cicd/aether-cicd/stages/cd/cd_stages.py`) — simplified 3-stage deployment pipeline (deploy → smoke → seed) without canary or progressive rollout
- **Demo data seeding** (`cicd/aether-cicd/scripts/seed_demo_data.py`) — pre-populates demo environment with realistic sample data across all 9 microservices
- **Demo Terraform environment** (`AWS Deployment/aether-aws/terraform/environments/demo/main.tf`) — `aether-demo` AWS account infrastructure
- **Demo branch config** — `demo` branch added to GitFlow with dedicated Slack channel (`#aether-demo`)

### Documentation

- Updated Web SDK README with multi-VM Web3 API reference, DeFi tracking guide, and portfolio aggregation docs
- Updated Mobile SDK README with v5.0 multi-chain wallet methods and consent categories
- Updated React Native README with multi-VM wallet connect methods and Web3 module config
- Updated CI/CD README with demo pipeline stages and data module release workflow
- Updated Playground README with v5.0 Web3 simulation features
- Updated AWS Deployment README with demo environment account
- Updated root README with v5.0 platform overview

### Stats

- **65 files changed** — 51 added, 14 modified
- **8,920 lines added**, 537 lines removed
- Commits: [`daa1825`](../../commit/daa1825), [`692e4d5`](../../commit/692e4d5), [`f8784d3`](../../commit/f8784d3), [`f6ec44b`](../../commit/f6ec44b), [`9f667a3`](../../commit/9f667a3)

---

## [4.0.0] — 2026-03-03

### Production Infrastructure — CI/CD, AWS, and Compliance

Complete production readiness layer: modular CI/CD pipeline with 8 CI stages and 6 CD stages, multi-account AWS deployment with Terraform IaC, and GDPR + SOC 2 compliance framework.

### Added

#### CI/CD Pipeline (`cicd/aether-cicd/`)

- **8-stage CI pipeline** (`stages/ci/ci_stages.py`) — Lint, Type Check, Unit Test, Integration Test, Security Scan, Build, E2E Test, Performance Test with parallel execution of Lint + Security Scan
- **6-stage CD pipeline** (`stages/cd/cd_stages.py`) — Staging Deploy, Staging Smoke, Canary Deploy (5% traffic), Canary Validation, Progressive Rollout (5% → 25% → 50% → 100%), Post-Deploy Verify
- **Quality gate engine** (`quality_gates/gate.py`) — configurable pass/fail/warn evaluation per stage with JSON-exportable results
- **SDK release automation** (`stages/sdk/sdk_release.py`) — multi-platform release for npm, CocoaPods, Maven Central, and SPM with semantic versioning, dry-run mode, and automatic changelogs
- **Pipeline configuration** (`config/pipeline_config.py`) — single source of truth for environments, stages, thresholds, SDK targets, branch config, and notification channels
- **Shared utilities** — `runner.py` (subprocess wrapper), `notifier.py` (Slack/PagerDuty dispatch), `parsers.py` (tool output parsers), `change_detect.py` (monorepo-aware selective CI)
- **GitHub Actions workflows** — `ci.yml` (8-stage CI), `cd.yml` (production CD), `infrastructure.yml` (Terraform plan/apply/drift), `sdk-release.yml` (SDK release automation)
- **Composite action** (`setup-node-python/action.yml`) — reusable Node.js + Python environment setup
- **Terraform module** for ECS task definitions and service configs

#### AWS Deployment (`AWS Deployment/aether-aws/`)

- **Multi-account architecture** — 5 AWS accounts (`aether-dev`, `aether-staging`, `aether-production`, `aether-data`, `aether-security`) with environment-specific Terraform configs
- **17 Terraform modules** — VPC, ECS, RDS, ElastiCache, Neptune, S3, CloudFront, SageMaker, IAM, Monitoring, WAF, Secrets Manager, VPC Endpoints, DynamoDB, MSK, OpenSearch, API Gateway
- **Operational scripts** — capacity planning (`capacity_ops.py`), cost optimization (`cost_ops.py`), disaster recovery (`disaster_recovery.py`), monitoring (`monitoring_ops.py`), network management (`network_ops.py`), security auditing (`security_ops.py`)
- **Shared AWS utilities** — `aws_client.py` (boto3 session management), `notifier.py`, `runner.py`
- **Terraform state** — S3 backend (`aether-terraform-state`) with DynamoDB lock table (`aether-terraform-locks`), daily drift detection at 06:00 UTC

#### GDPR & SOC 2 Compliance (`GDPR & SOC2/aether-compliance/`)

- **GDPR framework** — consent management (`consent_manager.py`), data subject rights engine (`dsr_engine.py`), data protection controls (`data_protection.py`), breach notification handler (`breach_handler.py`), Records of Processing Activities (`ropa_engine.py`)
- **SOC 2 framework** — trust criteria engine covering all 5 TSC categories (`trust_criteria_engine.py`), gap analysis (`gap_analyzer.py`), continuous compliance monitoring (`compliance_monitor.py`)
- **Audit system** — audit trail engine (`audit_engine.py`), periodic access reviews (`access_review.py`)
- **Policy generator** (`policy_generator.py`) — auto-generates compliance policies from configuration
- **Compliance tests** (`tests/compliance_tests.py`) — automated compliance verification

### Stats

- **111 files changed** — all added
- **18,332 lines added**
- Commits: [`5d5583b`](../../commit/5d5583b), [`e15c003`](../../commit/e15c003), [`73044f4`](../../commit/73044f4)

---

## [3.0.0] — 2026-03-03

### Intelligence Layer — Agents, Backend, and ML Models

Full intelligence stack: 10 autonomous agent workers for data discovery and enrichment, FastAPI backend with 10 microservices, and 9 ML models spanning edge inference and server-side prediction.

### Added

#### Agent Layer (`Agent Layer/`)

- **Agent controller** (`agent_controller/controller.py`) — centralized orchestration of all autonomous workers with task scheduling, priority queuing, and health monitoring
- **10 autonomous workers** split across two categories:
  - **Discovery workers** (5) — Web Crawler, API Scanner, Chain Monitor, Competitor Tracker, Social Listener
  - **Enrichment workers** (5) — Entity Resolver, Profile Enricher, Quality Scorer, Semantic Tagger, Temporal Filler
- **Worker registry** (`workers/registry.py`) — dynamic worker registration and lifecycle management
- **Guardrails system** (`guardrails/`) — PII detection model, content safety filters, and output validation
- **Feedback learning** (`feedback/learning.py`) — reinforcement loop for improving worker accuracy over time
- **Celery task queue** (`queue/`) — distributed task execution with Redis/RabbitMQ backend

#### Backend Architecture (`Backend Architecture/aether-backend/`)

- **FastAPI application** (`main.py`) — production-grade ASGI server with middleware stack
- **10 microservices** — Ingestion, Identity, Analytics, ML Serving, Agent, Campaign, Consent, Notification, Admin, API Gateway
- **Shared infrastructure** — authentication (`auth.py`), caching (`cache.py`), event bus (`events.py`), graph database client (`graph.py`), rate limiting (`limiter.py`), structured logging (`logger.py`)
- **Repository layer** (`repositories/repos.py`) — database abstraction for all services
- **Dependency injection** (`dependencies/providers.py`) — FastAPI dependency providers
- **Middleware stack** (`middleware/middleware.py`) — CORS, request logging, error handling, authentication

#### ML Models (`ML Models/aether-ml/`)

- **9 ML models** — edge models (session scoring, engagement prediction, churn risk, content affinity) and server models (campaign attribution, journey prediction, lookalike modeling, lifetime value, anomaly detection)
- **Edge runtime** (`edge/runtime.py`) — lightweight inference engine for on-device models (<5MB, <50ms latency)
- **Model export** (`export/exporter.py`) — ONNX, CoreML, TFLite export pipeline
- **Feature pipeline** (`features/`) — feature registry, streaming feature computation, and preprocessing utilities
- **Training pipelines** (`training/`) — SageMaker integration, hyperparameter optimization, model evaluation
- **Model serving** (`serving/`) — FastAPI prediction API with batch inference, response caching, and A/B model routing
- **Monitoring** (`monitoring/`) — model drift detection, prediction quality alerts, and performance dashboards
- **Full test suite** — unit tests for models/features/serving, integration tests for API and end-to-end serving

### Stats

- **166 files changed** — all added
- **28,501 lines added**
- Commits: [`8a6d247`](../../commit/8a6d247), [`6d8aed6`](../../commit/6d8aed6), [`7394d56`](../../commit/7394d56)

---

## [2.0.0] — 2026-03-03

### Data Pipeline — Event Ingestion and Data Lake

End-to-end data pipeline: real-time event ingestion service with validation, enrichment, and routing, feeding a medallion-architecture data lake with ETL, governance, and analytics capabilities.

### Added

#### Event Ingestion (`Data Ingestion Layer/`)

- **Ingestion service** (`services/ingestion/`) — high-throughput event receiver with schema validation, event enrichment, and downstream routing
- **Event enricher** (`event-enricher.ts`) — real-time enrichment pipeline adding geo, device, and session context to incoming events
- **Event validator** (`services/ingestion/src/validator.ts`) — schema-based event validation with type checking and field constraints
- **Shared packages** — `common` (types, config, utils), `auth` (API key validation), `cache` (Redis caching), `events` (event bus), `logger` (structured logging)
- **Docker deployment** — Dockerfile and docker-compose for containerized ingestion service

#### Data Lake (`Data Lake Architecture/aether-Datalake-backend/`)

- **Medallion architecture** — Bronze (raw), Silver (cleaned), Gold (aggregated) tier processing
- **ETL pipelines** (`etl/pipelines.ts`, `etl/scheduler.ts`) — configurable data transformation pipelines with cron-based scheduling
- **Streaming bridge** (`streaming/`) — real-time data ingestion bridge with backfill manager for historical data reprocessing
- **Data governance** — GDPR governance engine (`governance/gdpr-governance.ts`), schema evolution manager (`governance/schema-evolution.ts`), data lifecycle management (`governance/lifecycle-manager.ts`)
- **Data quality** (`quality/checks.ts`) — automated quality checks with completeness, accuracy, and freshness metrics
- **Analytics engine** (`query/analytics.ts`) — pre-built analytical queries for common reporting patterns
- **Data catalog** (`catalog/catalog.ts`) — metadata catalog with schema discovery and lineage tracking
- **Storage layer** (`storage/s3-storage.ts`) — S3-backed storage with Parquet format and partitioning strategy
- **Schema management** (`schema/`) — DDL generation, table definitions, and type system
- **Monitoring** (`monitoring/monitor.ts`) — pipeline health monitoring with alerting
- **Data compaction** (`compaction/compaction.ts`) — automated small file compaction for query performance
- **Ingestion API** — REST endpoints for batch and single event ingestion with auth middleware, rate limiting, CORS, and health checks
- **Test suite** — unit tests for ingestion, integration tests for pipeline, and test fixture library

### Stats

- **98 files changed** — all added
- **23,881 lines added**
- Commits: [`8509fa5`](../../commit/8509fa5), [`a46225e`](../../commit/a46225e)

---

## [1.0.0] — 2026-03-03

### Platform Foundation — SDKs, Playground, and Monorepo

Initial release of the Aether platform with the Web SDK, React Native bridge, native iOS/Android mobile SDKs, and an interactive playground for testing SDK features.

### Added

#### Web SDK (`packages/web/`)

- **Core SDK** (`src/index.ts`) — `Aether` class with `init()`, `track()`, `screenView()`, `conversion()`, `identify()`, `reset()`, `flush()`, and `destroy()` methods
- **Event queue** (`src/core/event-queue.ts`) — batched event queue with configurable flush intervals, retry logic, and offline buffering
- **Identity manager** (`src/core/identity.ts`) — anonymous ID generation, known-user identification, and identity merging
- **Session manager** (`src/core/session.ts`) — automatic session lifecycle with configurable timeout and cross-tab coordination
- **Consent module** (`src/consent/index.ts`) — per-purpose consent management (analytics, marketing, web3) with persistence
- **Web3 module** (`src/web3/index.ts`) — EVM wallet connect/disconnect and on-chain transaction tracking
- **Edge ML** (`src/ml/edge-ml.ts`) — client-side model inference for session scoring and engagement prediction
- **Experiments** (`src/modules/experiments.ts`) — A/B testing framework with deterministic variant assignment
- **Auto-discovery** (`src/modules/auto-discovery.ts`) — automatic page element discovery for click and form tracking
- **Performance monitoring** (`src/modules/performance.ts`) — Core Web Vitals, page load timing, and resource monitoring
- **Utility library** (`src/utils/index.ts`) — cookie management, localStorage helpers, UUID generation, and event deduplication
- **TypeScript types** (`src/types.ts`) — full type definitions for SDK configuration, events, and public API
- **Rollup build** (`rollup.config.mjs`) — CJS, ESM, and UMD (minified) output with sourcemaps

#### React Native SDK (`packages/react-native/`)

- **Native bridge** (`src/index.tsx`) — unified JS API bridging to native iOS/Android modules
- **React hooks** — `useAether()`, `useIdentity()`, `useExperiment()`, `useScreenTracking()`
- **Context provider** — `AetherProvider` for dependency injection across component tree
- **iOS bridge** — Swift native module (`AetherNativeModule.swift`) with Objective-C declarations
- **Android bridge** — Kotlin native module (`AetherNativeModule.kt`) with React Native package registration (`AetherPackage.kt`)
- **CocoaPods spec** (`aether-react-native.podspec`) — iOS dependency on `AetherSDK ~> 5.0`

#### Mobile SDKs (`Aether Mobile SDK/`)

- **iOS SDK** (`Aether.swift`) — native Swift SDK with event tracking, identity management, wallet tracking, session handling, consent, experiments, and deep link attribution
- **Android SDK** (`Aether.kt`) — native Kotlin SDK with equivalent feature parity to iOS

#### Playground (`playground/`)

- **Interactive testing UI** (`index.html`) — single-page application for exercising all SDK features with real-time event visualization, identity management, wallet simulation, and experiment testing

### Stats

- **60 files changed** — all added
- **12,028 lines added**
- Commits: [`f0a3f42`](../../commit/f0a3f42), [`5ff9724`](../../commit/5ff9724), [`a265d9e`](../../commit/a265d9e)

---

## Version History

| Version | Date | Highlights |
|---------|------|------------|
| [8.0.0](#800--2026-03-06) | 2026-03-06 | Unified On-Chain Intelligence Graph (8 layers, H2H/H2A/A2A), commerce service, on-chain actions, x402 interceptor, trust score, bytecode risk, agent extensions, 2 new consent purposes |
| [7.0.0](#700--2026-03-05) | 2026-03-05 | Thin-client "Sense and Ship" architecture, identity resolution (deterministic + probabilistic), DRY consolidation |
| [6.1.0](#610--2026-03-04) | 2026-03-04 | Web2 analytics modules (ecommerce, forms, feature flags, feedback, heatmaps, funnels), multi-chain reward automation (7 VMs), smart contracts (Solana, SUI, NEAR, Cosmos) |
| [6.0.0](#600--2026-03-04) | 2026-03-04 | Smart contract analytics integration, fraud engine, attribution, oracle bridge, automated rewards, on-chain claiming |
| [5.2.0](#520--2026-03-04) | 2026-03-04 | Tiered semantic context, automatic traffic source tracking, ML optimization (quantization, distillation, pruning) |
| [5.1.0](#510--2026-03-04) | 2026-03-04 | SDK auto-update system, CDN auto-loader, OTA data modules |
| [5.0.0](#500--2026-03-04) | 2026-03-04 | Multi-VM Web3 (7 VMs, 150+ DeFi protocols), demo environment |
| [4.0.0](#400--2026-03-03) | 2026-03-03 | CI/CD pipeline, AWS deployment, GDPR & SOC 2 compliance |
| [3.0.0](#300--2026-03-03) | 2026-03-03 | Agent layer, FastAPI backend, ML models |
| [2.0.0](#200--2026-03-03) | 2026-03-03 | Event ingestion pipeline, data lake architecture |
| [1.0.0](#100--2026-03-03) | 2026-03-03 | Web SDK, React Native SDK, mobile SDKs, playground |
