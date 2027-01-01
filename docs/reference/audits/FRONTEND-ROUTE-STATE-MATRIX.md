---
title: Frontend route-state coverage matrix
slug: audits/frontend-route-state-matrix
section: architecture
visibility: I
audience: [dev-senior, architect, ops]
status: experimental
since_version: "0.1.0"
---

# Frontend route-state coverage matrix

This matrix is the release ledger for frontend data truth. `A` means an
automated assertion exists, `I` means the behavior is implemented but not
asserted, `—` is a gap, and `n/a` is not applicable. The columns are loading
(`L`), successful empty (`E`), error/unavailable (`R`), populated (`P`), and
permission/capability gating (`G`). A failed request never counts as empty.

## Aether

| Route | Primary API dependencies | Critical | L | E | R | P | G | Current test evidence |
|---|---|---:|:---:|:---:|:---:|:---:|:---:|---|
| `/users` | entities and profile summaries | yes | A | A | A | A | I | route-state family and `users-page.test.tsx` |
| `/users/:id` | Profile360, identity, graph, trust, risk | yes | I | A | A | A | I | route-state family and `user-profile-page.test.tsx` |
| `/users/:profileId/journey` | profile-scoped journey and campaign evidence | yes | I | A | A | — | I | parameterized route-state family |
| `/campaigns` | campaigns and attribution | yes | A | A | A | A | I | route-state family and `campaigns-page.test.tsx` |
| `/campaigns/:id` | campaign detail and touchpoints | yes | I | A | A | A | I | route-state family and `campaign-360-page.test.tsx` |
| `/campaign-intelligence` | campaigns and attribution | yes | A | A | A | A | I | route-state family and `campaigns-page.test.tsx` |
| `/campaign-intelligence/registry` | campaign registry | no | I | A | A | — | I | parameterized route-state family |
| `/campaign-intelligence/sources` | campaign sources | no | I | A | A | — | I | parameterized route-state family |
| `/campaign-intelligence/mapping-review` | mapping review | no | I | A | A | — | I | parameterized route-state family |
| `/campaign-intelligence/quality` | campaign quality | no | I | A | A | — | I | parameterized route-state family |
| `/campaign-intelligence/campaigns/new` | campaign create and validation | no | I | n/a | — | — | I | gap |
| `/graph` | graph summary, paths, clusters | yes | I | A | A | — | I | parameterized route-state family |
| `/explore` | primary graph workspace, maturity, lenses, and inspector | yes | A | A | A | A | I | `explore-workspace.test.tsx`, `graph-page.test.tsx`, `flight-recorder.test.tsx`, `ghost-market.test.tsx`, `agent-weather.test.tsx`, `parallel-worlds.test.tsx`, `agent-leaderboard.test.tsx` |
| `/compare` | comparison definitions, runs, preflight, findings | no | I | A | I | A | I | `comparison-page.test.tsx` |
| `/choice360/:decisionRef` | one agent decision over time, then and now, from the agent-session timeline | no | I | A | A | A | I | `choice-360.test.tsx` (own page, decision no longer available, read cut short) |
| `/case-files` | the workspace's sealed agent decisions | no | I | A | A | A | I | `case-files.test.tsx` (list, none yet, not readable) |
| `/case-files/:fileRef` | one sealed decision, its seal and its releases | no | I | A | A | A | A | `case-files.test.tsx` (seal broken or not checked, damaged content, no controls without admin) |
| `/shared-case/:releaseRef` | one sealed decision that another workspace shows to a named person | no | I | A | A | A | A | `case-files.test.tsx` (refused, seal broken, opening not recorded) |
| `/agent-city` | one made-up company's agents over two weeks, for its own visitor | no | I | A | A | A | I | `agent-city.test.tsx` (own page, nothing for a normal account) |
| `/noesis` | Noesis conversations and answers | no | I | A | A | A | I | `noesis-page.test.tsx`, `noesis-workspace.test.tsx` |
| `/agents/:agentId` | Agent 360 profile and evidence-linked operations | no | I | — | I | — | — | gap |
| `/executions/:actionId` | `/v1/executions/{id}/explain` (Workstream E) | no | A | A | A | A | — | `execution-explain-page.test.tsx` |
| `/settings` | tenant profile, notifications, keys | yes | A | A | A | A | I | route-state family and `settings-shell.test.tsx` |
| `/settings/notifications` | notification preferences | yes | I | A | A | — | I | parameterized route-state family |
| `/settings/data-exchange` | data-exchange settings, capabilities, artifact history | no | I | A | A | A | A | `data-exchange-section.test.tsx`, `data-exchange.spec.ts` |
| `/settings/integrations` | tenant integration catalog and connections | yes | I | A | A | A | I | `settings-integrations-section.test.tsx` |
| `/settings/integrations/connectors` | connector registry and connections | yes | I | A | A | A | I | `connectors-page.test.tsx` |
| `/settings/integrations/financial-accounts` | connected read-only financial accounts and their progress | no | I | A | A | A | A | `financial-accounts-page.test.tsx` |
| `/settings/integrations/trading-platforms` | trading coverage, platform label search, Dune label feed | no | I | A | A | A | A | `trading-platforms-page.test.tsx` |
| `/settings/sdk-fleet` | SDK fleet health, silent SDKs, remote config | no | I | A | A | A | I | `settings-sections-route-state.test.tsx` |
| `/settings/webhooks` | webhook endpoint management | no | I | A | A | A | I | `settings-sections-route-state.test.tsx` |
| `/settings/notification-preferences` | notification preferences (quiet hours, digest) | no | I | n/a | A | A | I | `settings-sections-route-state.test.tsx` |
| `/onboarding` | compatibility alias → `/activation` (query-preserving redirect; served by the workspace onboarding flow) | yes | I | A | A | A | I | `onboarding-flow.test.tsx` (target page) |
| `/onboarding/implementation` | operator implementation checklist: readiness and blockers | no | I | A | A | — | I | parameterized route-state family |
| `/activation` | workspace onboarding: goals, connect plan + connect pop-over, CSV import, per-SDK keys (publishable site keys for browsers), readiness-driven graph build | yes | A | A | A | A | I | `onboarding-flow.test.tsx` (loading, unavailable status and plan, empty plan, populated steps) |
| `/activation/guided` | detailed guided activation: intent-driven connect plan + classic first-value finish | yes | A | A | A | A | I | `activate-page-route-state.test.tsx`, `activation-landing.test.tsx` (classic fold) |
| `/activate` | compatibility alias → `/activation` (query-preserving redirect; served by the workspace onboarding flow) | yes | I | A | A | A | I | `onboarding-flow.test.tsx` (target page) |
| `/signin` | compatibility alias → `/login` (query-preserving redirect; the public website's Sign in link) | no | n/a | n/a | A | n/a | n/a | `login-page.test.tsx` (target page) |
| `/home` | workspace Home: 24h analytics summary, readiness checks, tenant integrations, campaigns, activation attention items | yes | I | A | A | A | I | `home-page.test.tsx` (new workspace, unavailable reads, populated) |
| `/identity/activation` | tenant-scoped identity activation status, SDK heartbeat, restatement and review counts | yes | A | A | A | A | A | `identity-activation-dashboard.test.tsx` (no historical data/heartbeat, failure, loading, capability gate, populated), `identity-continuity-routes.test.tsx` (mounted route) |
| `/identity/reviews` | tenant-scoped conflict and late-binding review queue | yes | A | A | A | A | A | `identity-review-queue.test.tsx` (successful empty, failure, loading, capability gate, populated/recovery), `identity-continuity-routes.test.tsx` (mounted route) |
| `/billing` | account, subscription, invoices | yes | I | A | A | — | I | parameterized route-state family |
| `/usage-plan` | measured usage and plan | yes | I | A | A | — | I | parameterized route-state family |
| `/me` | tenant profile and measured usage | no | A | A | A | A | I | `me-data-truth.test.tsx` |
| `/geo` | geographic summary | no | A | A | A | A | I | `geo-data-truth.test.tsx` |
| `/geo/:level/:geoId` | geographic drilldown | no | A | A | A | A | I | `geo-data-truth.test.tsx` |
| `/signals` | notification inbox, alert rules, digest preferences | no | A | A | A | A | I | `signals-page.test.tsx` |
| `/risk` | agent capability findings, investigations, data quality | no | A | A | A | A | I | `risk-page.test.tsx` |
| `/patterns` | `/v1/intelligence/patterns*` | no | A | A | A | A | A | `pattern-discovery-surfaces.test.tsx` |
| `/ai-visibility` | `/v1/ai-visibility/*` | no | I | A | A | A | A | `ai-visibility-page.test.tsx` |
| `/work-evidence` | `/v1/work-evidence/*` | no | I | A | A | A | A | `work-evidence-page.test.tsx` |
| `/agent-economics` | `/v1/work-evidence/economics/*` | no | I | A | A | A | A | `agent-economics-page.test.tsx` |
| `/syndicates` | population groups and discovered graph clusters | no | A | A | A | A | I | `syndicates-page.test.tsx` |
| `/syndicates/:syndicateId` | population group, rules and members | no | I | A | A | A | I | `syndicates-page.test.tsx` |
| `/relationships` | graph traverse and path reads | no | A | A | A | A | I | `relationships-page.test.tsx` |
| `/relationships/:entityId` | graph traverse and path reads around an entity | no | I | A | A | A | I | `relationships-page.test.tsx` |
| `/communications` | campaign messages and communications health | no | A | A | A | A | I | `communications-page.test.tsx` |
| `/communications/:campaignId/:messageId` | message detail, governed comms funnel, population, journeys, conversions | no | A | A | A | A | I | `communications-page.test.tsx` |
| `/journeys` | profiles and compiled profile journeys | no | A | A | A | A | I | `journeys-page.test.tsx` |
| `/journeys/:profileId` | compiled profile journey and attribution credits | no | A | A | A | A | I | `journeys-page.test.tsx` |
| `/episodes` | profiles and compiled profile journeys | no | A | A | A | A | I | `episodes-page.test.tsx` |
| `/episodes/:profileId/:episodeId` | compiled profile journey (derived episode) | no | I | A | A | A | I | `episodes-page.test.tsx` |
| `/audit-exports` | audit export history | no | I | A | A | — | I | parameterized route-state family |
| `/value-review` | tenant value review | no | A | A | A | A | I | route-state family and `value-review-page.test.tsx` |
| `/security` | policy, audit, retention, DSR | no | I | A | A | — | I | parameterized route-state family |
| `/system-status` | tenant-safe health and incidents | yes | I | A | A | A | I | route-state family and `system-status-page.test.tsx` |
| `/data-quality` | quality summary and evidence | yes | I | A | A | A | I | route-state family and `data-quality-page.test.tsx` |
| `/integrations` | connector registry and connections | yes | I | A | A | A | I | route-state family and `connectors-page.test.tsx` |
| `/rewards` | reward decisions | no | I | A | A | — | I | parameterized route-state family |
| `/rewards/decisions` | reward decisions | no | I | A | A | — | I | parameterized route-state family |
| `/rewards/approval-queue` | reward approvals | no | I | A | A | — | I | parameterized route-state family |
| `/rewards/rails` | reward rail configuration | no | I | A | A | — | I | parameterized route-state family |
| `/rewards/campaigns/new` | reward campaign create | no | I | n/a | — | — | I | gap |
| `/suggestions` | targeting suggestions | no | I | A | A | A | I | `targeting-intelligence.test.tsx` |
| `/clusters/:clusterId` | cluster detail and impact | no | I | A | A | A | I | `targeting-intelligence.test.tsx` |
| `/delivery` | connector delivery history | no | I | A | A | — | I | parameterized route-state family |
| `/deployments` | external-agent deployments | yes | I | A | A | A | I | `deployments-page.test.tsx` |
| `/deployments/:id` | deployment health and activity | yes | I | A | A | — | I | parameterized route-state family |
| `/imports` | import sessions | yes | I | A | A | A | I | `imports-page.test.tsx` |
| `/agent-work` | the agent runs behind a payment, order, task, person, agent or model | no | I | A | A | A | A | `agent-work-page.test.tsx` (none found, unreadable, role, plan) |
| `/imports/agent-sessions` | saved agent sessions, file check and import | no | I | A | A | A | A | `agent-sessions-page.test.tsx` |
| `/imports/:id` | schema, mapping, validation, commit | yes | I | A | A | — | I | parameterized route-state family |
| `/payment-rails` | providers, sessions, reconciliation | yes | I | A | A | A | A | `payment-rails-page.test.tsx`, `capability-state-surface.test.tsx` |
| `/ai-efficiency` | invocations, cost, findings | yes | I | A | A | A | A | `ai-efficiency-page.test.tsx` |
| `/stablecoins` | assets and observed health | no | I | A | A | — | I | parameterized route-state family |
| `/stablecoins/:assetId` | asset deployment and observations | no | I | A | A | — | I | parameterized route-state family |
| `/derivatives` | accounts, positions, reconciliation | no | I | A | A | — | I | parameterized route-state family |
| `/derivatives/accounts/:accountId` | account orders, fills, positions | no | I | A | A | — | I | parameterized route-state family |
| `/derivatives/propagation` | saved propagation runs, run, recompute | no | I | A | A | — | I | parameterized route-state family |
| `/derivatives/oauth/return` | venue OAuth completion (single-use state) | no | I | n/a | I | I | I | redirect landing; not data-listing |
| `/agent-access` | agent access grants and audit | yes | A | A | A | A | I | `agent-access-page.test.tsx` |
| `/interoperability` | messages, paths, providers | no | I | A | A | — | I | parameterized route-state family |
| `/interoperability/messages/:messageId` | lifecycle and delivery attempts | no | I | A | A | — | I | parameterized route-state family |
| `/notifications` | notification inbox and unread count | yes | I | A | A | — | I | parameterized route-state family |

## Kyber

| Route | Primary API dependencies | Critical | L | E | R | P | G | Current test evidence |
|---|---|---:|:---:|:---:|:---:|:---:|:---:|---|
| `/mission` | platform health, the open tenant's activity and alerts | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` and `kyber-pages-open.test.tsx` |
| `/live` | the open tenant's stored events | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` and `kyber-pages-open.test.tsx` |
| `/noesis` | operator Noesis | no | I | — | — | — | I | gap |
| `/noesis/graph` | graph explorer | no | I | — | — | — | I | gap and `kyber-pages-open.test.tsx` |
| `/noesis/fleet` | fleet graph health | no | I | A | — | — | I | `kyber-noncritical-empty-routes.test.tsx` and `kyber-pages-open.test.tsx` |
| `/entities` | the open tenant's entities | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` and `kyber-pages-open.test.tsx` |
| `/entities/:type/:id` | entity detail | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` and `kyber-pages-open.test.tsx` |
| `/profile360/:type/:id` | Profile360 and evidence | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` and `kyber-pages-open.test.tsx` |
| `/command` | the open tenant's controllers, objectives, runs, alerts | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` and `kyber-pages-open.test.tsx` |
| `/diagnostics` | platform services, breakers, errors, lag | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` and `kyber-pages-open.test.tsx` |
| `/review` | review batches | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` and `kyber-action-gates.test.tsx` |
| `/review/:batchId` | review batch detail | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` and `kyber-action-gates.test.tsx` |
| `/lab` | observed experiments | no | I | — | — | — | I | gap |
| `/tenants` | tenant fleet | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` and `kyber-action-gates.test.tsx` |
| `/tenants/:tenantId` | tenant detail, keys, billing, usage | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` and `kyber-action-gates.test.tsx` |
| `/imports` | import operations | yes | I | A | A | A | I | `imports-ops-page.test.tsx` |
| `/imports/:importId` | import operation detail | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` |
| `/ingestion-ops` | ingestion observability, /v1/health/pipeline, SDK fleet + version tiers, replay (Kyber operator, default-OFF flag) | no | I | A | I | I | A | `ingestion-ops-page.test.tsx` and `kyber-pages-open.test.tsx` |
| `/implementation` | implementation readiness | no | I | A | — | — | I | `kyber-operations-empty-routes.test.tsx` |
| `/implementation/:tenantId` | tenant implementation | no | I | A | — | — | I | `kyber-operations-empty-routes.test.tsx` |
| `/cis` | CIS health, mutation, drift | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` and `kyber-action-gates.test.tsx`, `kyber-pages-open.test.tsx` |
| `/cis/forensics/:nodeId` | CIS node forensics | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` and `kyber-pages-open.test.tsx` |
| `/investigations` | investigations | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` |
| `/investigations/:caseId` | investigation detail | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` |
| `/packages` | solution packages | no | I | A | A | — | I | `kyber-catalog-route-states.test.tsx` |
| `/packages/:packageId` | solution package detail | no | I | A | A | — | I | `kyber-catalog-route-states.test.tsx` |
| `/deployment-readiness` | deployment readiness | no | I | A | A | — | I | `kyber-catalog-route-states.test.tsx` |
| `/provider-connections` | UPR provider manifest, health, overview, certify | no | A | A | A | A | A | `provider-connections-route-states.test.tsx` |
| `/kyber-graph` | operator topology | yes | A | A | A | A | I | `kyber-graph-page.test.tsx` |
| `/tenant-mirror` | tenant mirror | yes | I | A | A | A | A | `tenant-mirror-page.test.tsx` |
| `/kyber-exceptions` | exception queue | yes | A | A | A | A | A | `kyber-exceptions-page.test.tsx` |
| `/platform-agent` | platform agent approvals, history and key | yes | I | A | A | A | A | `platform-agent-page.test.tsx` |
| `/kyber-commands` | governed commands | yes | A | A | A | A | A | `kyber-commands-page.test.tsx` |
| `/reliability` | services, queues, incidents, SLOs | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` |
| `/journey-health` | journey pipeline health | no | I | A | — | — | I | `kyber-operations-empty-routes.test.tsx` |
| `/graph-history` | graph history fleet, tenant parity health | no | I | A | — | — | I | `kyber-operations-empty-routes.test.tsx` |
| `/reliability/incidents/:incidentId` | incident detail | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` |
| `/intelligence-quality` | drift and contamination | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` |
| `/connectors` | connector fleet | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` |
| `/system-sources` | Olympus provider connections and grants, tenant sources by provider, source operations of one scope | no | I | A | A | A | I | `system-sources-page.test.tsx`, `source-operations.test.tsx` |
| `/dune-feeder` | feeder health and jobs | no | I | A | — | — | I | `kyber-noncritical-empty-routes.test.tsx` |
| `/revops` | billing and usage fleet | no | I | A | A | — | I | `kyber-catalog-route-states.test.tsx` |
| `/pricing-architecture` | pricing registry | no | I | A | A | — | I | `kyber-catalog-route-states.test.tsx` |
| `/gtm-materials` | GTM registry | no | I | A | A | — | I | `kyber-catalog-route-states.test.tsx` |
| `/buyer-personas` | persona registry | no | I | A | A | — | I | `kyber-catalog-route-states.test.tsx` |
| `/roi-calculators` | ROI registry | no | I | A | A | — | I | `kyber-catalog-route-states.test.tsx` |
| `/sales-readiness` | sales readiness | no | I | A | A | — | I | `kyber-catalog-route-states.test.tsx` |
| `/security` | security overview | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` |
| `/security/workforce` | workforce users | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` |
| `/security/invitations` | invitations | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` |
| `/security/roles` | roles | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` |
| `/security/devices` | devices | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` |
| `/security/sessions` | sessions | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` |
| `/security/access` | access review | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` |
| `/security/audit` | security audit | yes | I | A | A | — | I | `kyber-route-state-family.test.tsx` |
| `/rewards` | reward health | no | A | A | A | A | I | `rewards-route-states.test.tsx` |
| `/rewards/:tenantId` | reward tenant detail | no | A | A | A | A | I | `rewards-route-states.test.tsx` |
| `/intelligence/suggestions` | suggestion fleet | no | I | A | — | — | I | `kyber-noncritical-empty-routes.test.tsx` and `kyber-pages-open.test.tsx` |
| `/intelligence/suggestions/review` | suggestion review | no | I | A | — | — | I | `kyber-noncritical-empty-routes.test.tsx` and `kyber-pages-open.test.tsx` |
| `/intelligence/semantic-review` | semantic review | yes | A | A | A | A | A | `semantic-review-queue-page.test.tsx` |
| `/intelligence/patterns` | `/v1/kyber/patterns/*` | no | A | A | A | A | A | `pattern-discovery-page.test.tsx` |
| `/ml` | model registry and releases | no | I | — | — | — | I | gap |
| `/fraud-networks` | fraud network fleet | no | I | — | A | A | I | `fraud-pages-api.test.tsx` (real answers, refused, no tenant chosen) |
| `/fraud-networks/flow-trace` | flow trace create | no | I | — | A | A | I | `fraud-pages-api.test.tsx` (real answers, refused, no tenant chosen) |
| `/fraud-networks/flow-trace/:traceId` | flow trace detail | no | I | — | A | A | I | `fraud-pages-api.test.tsx` (real answers, refused, no tenant chosen) |
| `/fraud-networks/:networkId` | fraud network detail | no | I | — | A | A | I | `fraud-pages-api.test.tsx` (real answers, refused, no tenant chosen) |
| `/fraud-networks/risk-360` | Risk 360 subject projection (/v1/risk360) | no | I | A | — | — | I | `kyber-fraud-projection-empty-routes.test.tsx` |
| `/fraud-networks/fraud-360` | Fraud 360 subject projection (/v1/fraud360) | no | I | A | — | — | I | `kyber-fraud-projection-empty-routes.test.tsx` |
| `/measurement` | measurement overview | no | I | A | — | — | I | `kyber-measurement-empty-routes.test.tsx` |
| `/measurement/attribution` | attribution models and runs | no | I | A | — | — | I | `kyber-measurement-empty-routes.test.tsx` |
| `/measurement/journeys` | journey explorer | no | I | A | — | — | I | `kyber-measurement-empty-routes.test.tsx` |
| `/measurement/conversions` | conversion explorer | no | I | A | — | — | I | `kyber-measurement-empty-routes.test.tsx` |
| `/model-runtime/registry` | model-runtime provider registry | no | I | A | A | — | I | `kyber-route-state-family.test.tsx` and `kyber-pages-open.test.tsx` |
| `/model-runtime/health` | model-runtime provider health | no | I | A | A | — | I | `kyber-route-state-family.test.tsx` |
| `/model-runtime/entitlements` | model-runtime tenant entitlements | no | I | A | A | — | I | `kyber-route-state-family.test.tsx` and `kyber-pages-open.test.tsx` |
| `/model-runtime/usage` | model-runtime usage meters | no | I | A | A | — | I | `kyber-route-state-family.test.tsx` |
| `/model-runtime/traces` | model-runtime provider traces | no | I | A | A | — | I | `kyber-route-state-family.test.tsx` |
| `/measurement/campaigns` | campaign fleet | no | I | A | — | — | I | `kyber-measurement-empty-routes.test.tsx` and `kyber-pages-open.test.tsx` |
| `/measurement/campaigns/:campaignId` | campaign detail | no | I | — | — | — | I | gap |
| `/measurement/ops` | measurement operations | no | I | — | — | — | I | gap |
| `/measurement/traffic-intelligence` | traffic intelligence | no | I | A | A | A | I | `traffic-intelligence-ops-page.test.tsx` |
| `/stablecoins/ops` | stablecoin registry and finality | no | I | A | — | — | I | `kyber-operations-empty-routes.test.tsx` |
| `/derivatives/ops` | derivatives adapter fleet | no | I | A | — | — | I | `kyber-operations-empty-routes.test.tsx` |
| `/interoperability/ops` | interoperability providers | no | I | A | — | — | I | `kyber-operations-empty-routes.test.tsx` |
| `/delivery` | delivery operations | no | I | A | — | — | I | `kyber-noncritical-empty-routes.test.tsx` |
| `/agent-lineage` | principal and fleet lineage investigation | no | I | — | A | A | A | `agent-lineage-page.test.tsx` |
| `/agent-telemetry` | agent fleet and telemetry | yes | A | A | A | A | A | `agent-telemetry-page.test.tsx` |
| `/agent-access` | agent access control | yes | A | A | A | A | I | `agent-access-page.test.tsx` |
| `/payment-rails` | payment provider and tenant fleet | yes | A | A | A | A | A | `payment-rails-page.test.tsx` |
| `/ai-efficiency` | AI costs and findings | yes | A | A | A | A | A | `ai-efficiency-page.test.tsx` |
| `/targeting` | targeting and leakage | yes | A | A | A | A | A | `targeting-page.test.tsx` |

| `/intelligence-os` | graph workspace, evidence, investigation memory | no | I | A | n/a | A | I | `kyber-intelligence-os-page.test.tsx` |

## Coverage totals

The denominator is the 186 data-bearing route patterns above: 94 Aether and
92 Kyber routes.

| Metric | Current automated coverage | Requirement |
|---|---:|---:|
| Explicit loading-state assertions | 38 / 186 (20.4%) | tracked for every route |
| Empty-state assertions | 169 / 186 (90.9%) | at least 90% overall |
| Error/unavailable assertions | 154 / 186 (82.8%) | 100% of critical routes |
| Populated-state assertions | 86 / 186 (46.2%) | tracked for every route |
| Critical routes with both empty and error assertions | 72 / 72 (100%) | 72 / 72 (100%) |

These totals count only named automated assertions. Implemented behavior,
generic hook state, or a successful build does not count as coverage.
