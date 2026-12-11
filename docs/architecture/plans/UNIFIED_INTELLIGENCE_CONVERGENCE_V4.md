---
title: Unified Intelligence Convergence & 360 Completion — Work Order v4
slug: plans/unified-intelligence-convergence-v4
section: architecture
visibility: I
audience: [architect, dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Unified Intelligence Convergence & 360 Completion — Work Order v4

This replaces the outdated build tasks. It keeps the current 360 registry,
Semantic Core, Rights Authority, `GraphMutationGateway` and the
observation-only doctrine (ADR-012: Aether observes external agents; it never
dispatches or executes their work).

**Rule.** Every work order extends its existing owner. Do not add identity
resolvers, graph stores, rights ledgers, 360 registries or action-execution
platforms.

## WO-00 — Baseline reconciliation (2026-11-24)

Measured on the repository, not inferred:

| Fact | Value |
|---|---|
| `staging` vs `main` | 293 ahead, 0 behind |
| `development` vs `main` | 327 ahead, 0 behind |
| `development` vs `staging` | 34 ahead, 0 behind |
| C3 staging PR #908 | Closed unmerged as a draft (opened and closed by request); C3 reaches staging with the next promotion |
| Product 360 surfaces | 18 |
| Required domain slots | 196 |
| Explicitly partial required slots | 128 (C3 added one since the 127 count) |
| Required slots not marked partial | 68 — each still needs runtime proof |

Commit counts are repository facts, not deployment evidence.

Per-surface required / partial slots: agent360 11/6, execution360 11/7,
episode360 11/7, profile360 13/9, identity360 10/2, journey360 11/9,
communications360 11/8, risk360 12/8, value360 11/9, social360 10/7,
campaign360 11/6, signals360 10/7, account360 11/6, location360 11/8,
workflow360 11/8, memory360 10/4, commerce360 11/7, support360 10/10.

### Work done on `development` since the plan was drafted

Several items the plan lists as remaining already landed:

| Plan item | State on `development` |
|---|---|
| C5 Records (WO-06) | **Implemented.** `GET /v1/profile/{id}/record?subject_kind=entity\|agent` and `GET /v1/relationships/{a}/{b}/record`, composed from governed 360 frames; activity split direct / delegated / downstream with actor, `through_agent_id` and `acting_for` |
| C6 Population qualification (WO-07) | **Implemented.** Typed predicates (semantic fact, graph, metric, attribution, population ref), compiler with depth and size limits, three-valued evaluator, explanations, governed apply; `POST /v1/population/groups/{id}/qualify` |
| Semantic persistence (WO-03, part) | **Implemented.** `semantic_facts` table (20261129), stream recording in the Silver projector, Bronze backfill, DSR erasure plane |
| One readiness chain | **Implemented.** `GET /v1/activation/readiness`, always mounted; the tenant app reads only it |
| C4 lineage (WO-04, part) | Deployment-scoped sub-agent ids, principal-scoped incremental resolve, streamed checkpoints, chain-tail indexes; 10k and 50k proof tiers pass; 250k tier running locally |
| Access Kit (WO-11, part) | Hosted MCP serves 2025-era clients; generated agent catalog and llms.txt; 10 harnesses conformant in CI; Agent Interface read over the audit ledger |
| Fidelity defects | All eight closed: honest rates, exact money (no reader formats the float), partial aggregates, one name per population, server-derived identity confidence, subject hints only (production manifest on), no 0/1 for absence, spend FX absence |

## Work orders

Status: **done** (landed and tested on `development`), **partial**, **open**,
**blocked** (needs something outside the repository).

| WO | Remaining work | Owner | Priority | Status |
|---|---|---|---|---|
| WO-00 | This reconciliation | Release authority | P0 | done |
| WO-01 | Effective Rights Resolver enforcement on graph, intelligence (projection reads), export, learning and retention | Rights Authority | P0 | partial — sources, imports, provider runtime, population governance and Signals 360 call the resolver; governed 360 reads and generated exports record resolver decisions per source in shadow (`RIGHTS_PROJECTION_READ_ROLLOUT`, `RIGHTS_EXPORT_ROLLOUT`; staging `shadow`; review at `GET /v1/rights/projection-shadow`); learning is gated by the resolver-backed training manifest (no backend training consumer today); the enforce path for reads and exports is built and tested (fail closed, per frame; restricted exports write nothing) and is off everywhere, to be switched on per gate after shadow review; retention decided by the retention authority (blueprint §9 precedence over legal holds, the source grant and its retention / termination authority, and the storage policy; levels with no stored authority are reported, never invented), recorded on every rights decision and beside the storage retention sweep under `RIGHTS_RETENTION_ROLLOUT` (staging `shadow`, enforce built and tested) |
| WO-02 | Staging parity evidence, gateway `enforce`, valid-time selection, checkpoints for large ledgers | Graph L3 | P0 | partial — valid-time selection, replay checkpoints and automatic per-tenant `enforce` on a passing parity run are done (gateway `shadow` on staging); parity evidence **blocked** on staging access |
| WO-03 | Source interpreters for every binding; eligible projections consume canonical semantics | Semantic / ingestion | P0 | done — every source type has an interpreter: SDK (40 curated, 409 derived bindings), provider and webhook (one fact id across webhook and poll), import rows (actions derived with the SDK rules; declarations; rollback removes them) and MCP / CLI interactions; Profile 360 `state` reads canonical activity from `semantic_facts` beside population qualification. Wider projection adoption follows per surface |
| WO-04 | 250k proof, resumable root-revocation corrections, calibration labels, grant identity mapping, false-common-control checks | Agent lineage | P0 | done for this release — 10k / 50k / 250k local tiers, resumable corrections, grant identity mapping and seeded + automated calibration labels are done; the supported fleet size is capped at 250k agents per tenant (decision 2026-11-26). 500k / 1M tiers and the engine memory layout they need move to after staging |
| WO-05 | Mobile → web → orchestrator → sub-agents → tools → Profile/Agent/Execution 360, authentic linkage | Identity / continuation / 360 | P0 | partial — seeded scenario passes in CI through public routes (`tests/unit/experience360/test_seeded_cross_device_journey.py`): explicit iOS → web handoff (site `app_group`), one resolved person, children scoped inside the orchestrator deployment with linked runs, person as root principal and never the actor; staging run with real devices open (WO-12) |
| WO-06 | Entity and Relationship Records | Graph / intelligence L5 | P1 | done — listed in `GET /v1/experience360/catalog` (`records`, with the slots each composes, every slot checked against its surface) and named Access Kit reads (`records.entity.get`, `records.relationship.get`: CLI, MCP including delegated OAuth, Node) |
| WO-07 | Population qualification | Population / semantic | P1 | done |
| WO-08 | Close the 128 partial slots per slot acceptance; prove the 68 unmarked | 360 owners | P1 | partial — spawn decision taken: sub-agents enter as tasks delegated inside the orchestrator's deployment and Agent 360 `spawned_agents` reads them from the lineage fold (proven `available` by the WO-05 scenario). Slot acceptance ledger (`tests/unit/experience360/slot_acceptance.py`) in CI: 17 required slots proven by seeded scenarios, 51 unmarked awaiting proof, 128 still partial; a partial reason is removed only with a proof. Closing the remaining partial slots needs per-slot runtime capability (named in each reason) |
| WO-09 | Source health, connection detail, lineage traversal, coverage gaps, graph changes as governed reads | Intelligence L5 | P1 | done — `/v1/governed-reads/*`: source health, connection detail (no secrets), coverage gaps, lineage traversal and graph changes (structure only), each rights-gated (WO-01), reporting its own state and limitations, and named Access Kit reads (CLI, MCP, Node) |
| WO-10 | Kyber lineage investigations, historical parity, source-to-projection diagnosis, correction progress, fleet observability | Kyber | P1 | done — Graph History page (fleet and tenant parity, gateway mode, checkpoints, queue a run); lineage fleet status per tenant; lineage investigation workflow (frozen read, hypotheses per cluster, reviewer conclusions that never change the projection; confirming needs evidence); correction progress and automated labels; source-to-projection diagnosis through the governed coverage and source reads (WO-09) |
| WO-11 | Hosted staging setup, W3 real-tenant certification, cross-tenant denial, host compatibility, npm distribution | Access Kit | P1 | partial — conformance in CI; hosted enablement and npm release are release decisions |
| WO-12 | Full representative scenarios on durable infrastructure with real sources | Release / QA | P0 gate | open — needs staging; seeded versions of acceptance scenarios 2 (suspicious fleet) and 3 (release tests) run in CI |
| WO-13 | Cross-context agent attribution, centred on the human | Agent correlation / lineage / 360 | P0 | in progress — design decisions recorded 2026-12-10; shared timeline built and served in Profile 360 and Agent 360 (decisions 1, 2, 3, 5 and 8); Hyperliquid and Polymarket fill mappers, the verified wallet scope, the seeded certified chains and the timeline's own 360 section, the behaviour-fact crosswalk, the suspicious-activity finding and the narrowed bring-your-own-model query built; the anonymous-ID wallet proof gap closed, Agent 360 `risk_summary` no longer capped by an unknown capability profile; live staging chains deferred; tenant surface context and identity across surfaces designed (see below) |
| WO-14 | Repository presentation: README as the front door, root files trimmed to entry points and tool configuration | Release authority | P2 | open — after WO-08, before credentials. The root layout already matches the target on `main` (38 entries, enforced by the root layout validator); remaining work is presentation: a short README (product, honest status, repository map, one quick start, links), moving long-form root guides (`ARCHITECTURE.md`, `DEVELOPMENT.md`, `RELEASES.md`) under `docs/` with root links if their consumers allow, and checking the repo-truth map against the tree. Both lockfiles stay until the npm/pnpm workflows are unified (a build migration, not a cosmetic change) |

## WO-13 — Cross-context agent attribution (added 2026-11-26)

Aether does not need to be an agent's harness. It needs to observe what a
person's agents did across contexts and attribute it honestly: User A
delegates a shopping task to a Grok agent; in another context asks Claude to
do something that uses their Phantom or MetaMask wallet on Hyperliquid or
Polymarket; then a DeepSeek-powered fleet does something suspicious. The
central graph is human → delegation → agent instance or fleet → task →
accounts and wallets used → observed actions → outcomes. The model or
vendor (Grok, Claude, DeepSeek) describes how work was performed; the
persistent subject is the human and the authority they granted, and an agent
may act beyond that authority or with unknown authority.

Much of the machinery exists: principal-to-agent lineage and delegation
evidence, the agent correlation service (tasks, tool calls and outcomes joined
to independent Shopify, Stripe and Ramp records; join rules that keep a
time-adjacent run a candidate and need an exact object reference or
correlation token for a stronger link; gaps reported, not filled), venue
account and activity adapters (Hyperliquid, Polymarket and others), wallet
identity evidence, and principal-level risk fan-out. What is not established:

* certified end-to-end coverage per real agent and source: Grok relies on an
  agent-side report (no public telemetry feed); Ramp, Cloudflare AI Gateway and
  OpenAI export kinds are uncertified; no certified Claude → Phantom/MetaMask →
  Hyperliquid/Polymarket task chain;
* "used this wallet" kept distinct from "controlled its keys", and a wallet
  transaction close in time to an agent task never presented as caused by it;
* a human-facing Profile 360 / Agent 360 timeline that shows proven links,
  candidates and gaps together and answers: what did my agents do, what did I
  authorize, what did they spend or change, what happened after, what is
  uncertain;
* a suspicious-activity finding that shows lineage, shared infrastructure,
  actions and evidence, and never says "malicious" from unusualness alone;
* a decision on the bring-your-own-model query feature (users prompting their
  own models against Aether): keep as an optional way to investigate this
  graph, narrow it, or retire it;
* a source-to-canonical agent crosswalk (decided 2026-12-03, moved here from
  WO-08): agent behaviour facts are keyed by the source agent reference an
  agent reported under, not the canonical agent, so Agent 360 `risk_summary`
  and the agent-scoped Risk 360 slots stay degraded until that join exists. A
  zero-signal assessment is never persisted as "no findings".

Process: identify what is needed, how and why, design with questions, then
build. Not started until WO-08 is complete.

### WO-13 design decisions (2026-12-10)

1. **Agent crosswalk: exact bindings only.** A source agent reference joins
   a canonical agent only through a registered deployment key or a recorded
   identity-binding row (the existing source-to-canonical resolver). Reviewer
   continuity decisions stay context and never bind. Unjoined references stay
   visible as gaps.
2. **Wallet control: signed proof only.** Aether says a person controls a
   wallet only with a verified wallet-signature proof bound to that person.
   Otherwise the wallet is "used in this task" and key control is never
   implied.
3. **Self-reports are candidates.** Agent-side or user reports from vendors
   without a telemetry feed (Grok today) show as "reported, unverified". They
   become proven links only when an independent record (order, payment, venue
   fill) matches by exact object reference or correlation token.
4. **Bring-your-own-model query: narrowed.** It stays as an optional,
   read-only way to investigate the human → delegation → agent → action graph
   through the same governed reads, with no writes and no new data access.
5. **Timeline: Profile 360 and Agent 360.** One shared builder. Profile 360
   shows it for the person across all their agents; Agent 360 shows the same
   rows filtered to one agent. Proven links, candidates and gaps appear side
   by side.
6. **Certified chains: all three.** Claude → wallet → Hyperliquid, Claude →
   wallet → Polymarket, and a shopping agent → Shopify/Stripe, each seeded in
   CI first, then live on staging at the credential step. The aim is the
   widest coverage of applications and surfaces.
7. **Findings: evidence, no verdict.** A suspicious-activity finding shows
   lineage, shared infrastructure, actions, evidence and competing hypotheses
   as "unusual" or "unexplained". Only a reviewer can record a conclusion such
   as malicious.
8. **Near-in-time is unlinked.** A wallet transaction close in time to an
   agent task, with no exact reference or token, is listed beside the task as
   "near in time, not linked", with the gap reason, and never as caused by it.

### WO-13 build status (2026-12-11)

Built:

* **Shared timeline** (`actions/agent_attribution`): one read-only builder for
  person → agent (lineage) → task → correlation chain → wallets and effects,
  served by `GET /v1/observability/agent/correlation/timeline`. It enforces
  decision 1 (a task joins an agent only by an exact
  `(agent_platform, agent_ref)` = `(source_namespace, source_agent_ref)`
  binding), decision 2 (`controlled_by_person` only with a wallet-signature
  link), decision 3 (agent-runtime records are `reported_unverified` until an
  independent record links by proof) and decision 8 (`near_in_time_not_linked`
  with the gap reason). Failed reads are gaps, never empty results.
* **Timeline in the 360s** (decision 5): its own `agent_timeline` section in
  Profile 360 (the person across their agents, bound to `agent_delegations`)
  and Agent 360 (filtered to the exact canonical agent, bound to
  `actor_attribution`). Both use the `agent_behavior` authorization, take the
  timeline's state as the section state, are current state only, cite only
  proven rows as evidence and route one observed claim to their slot.

Next, in order:

1. **Venue fill correlation mappers.** Built: `hyperliquid/fill` and
   `polymarket/trade` map fills to `system_of_record` observations named by
   transaction hash (and Hyperliquid order ID) inside the trading wallet, with
   the wallet as a `wallet:` actor; agent-side records name the same hash.
   Both kinds are `uncertified` until venue fixtures are recorded.
   **Verified wallet scope: built.** A venue fill cannot carry a correlation
   token, so an active wallet-signature venue link (evidence re-checked on
   every read) is now a verified correlation account for that venue's live
   realm: an agent tool call and a venue fill naming the same transaction in
   that wallet link as `DETERMINISTIC_BINDING`. A declared wallet still gives
   `TENANT_DECLARED`.
2. **Seeded certified chains in CI** (decision 6): built.
   `tests/unit/experience360/seeded_certified_chains_journey.py` drives all
   three through public routes for one person with two agents: a signed
   wallet challenge, wallet links to Hyperliquid and Polymarket, Claude's tool
   calls through the MCP endpoint, the venue fills, and a shopping agent whose
   Shopify order and Stripe payment carry its token. The CI check asserts each
   join (venue fills `DETERMINISTIC_BINDING` under the wallet proof, order and
   payment by token), that neither agent's records become the other's proven
   links, and the timeline route for the person (wallet
   `controlled_by_person`) and each agent (wallet `used_in_task`). Building it
   found and fixed two timeline defects: rejected verdicts were listed as
   candidates, and a record could appear twice. The live runs follow on
   staging at the credential step.

   **Timeline as its own 360 section: built.** The run showed that the
   copies nested in other sections never reached Experience360 frames: a
   frame shows only a slot's `available` sections, and the nested copies sat
   in sections whose state they never changed. Each projection now has an
   `agent_timeline` section with the timeline's own state, bound to Profile
   360 `agent_delegations` and Agent 360 `actor_attribution`. The seeded
   journey asserts both through the frames: the person's `agent_delegations`
   slot moved from `unknown` to `available` with both agents' proven effects,
   and each agent's `actor_attribution` slot shows only that agent's. The
   anonymous-ID wallet proof gap is closed: a wallet proof binds the subject
   named at challenge time, and the timeline now counts a proof for the person
   when that subject is their entity ID, or an anonymous ID that resolves
   exactly to them (an active, deterministic `anonymous_id` alias an SDK
   identify bound to their user ID, held by no other entity, in the identity
   namespace the proof was issued in). A probabilistic or shared anonymous
   alias is never control, and an unreadable identity read makes wallet
   control unknown. The seeded journey signs one wallet under the
   identify-bound anonymous ID and one under a stranger's, and only the first
   is the resolved person's.
3. **Behaviour-fact crosswalk** (decision 1): built. Agent 360's
   `behavior_*` sections for a canonical agent read the facts of the one
   runtime reference a tenant admin bound to it. An unreadable binding is
   `degraded`, and several bound references are `unknown`, never a pick. Each
   served section now cites its Silver fact IDs, so the `agent_behavior` slot
   shows content instead of `slot_evidence_missing`. On the risk side, the
   behaviour pass copies a runtime reference's signals to its exactly bound
   canonical agent, with the binding cited, and assesses them there, so
   Risk 360 and Agent 360 `risk_summary` read them. A zero-signal agent still
   gets no assessment, never "no findings". The seeded chains journey asserts
   both through the frames: Claude's six failed tool calls reach its canonical
   `risk_summary`, and the shopping agent shows no risk content.
   The capability-profile gap is closed: an agent with no observed capability
   installations has an unknown capability profile, and that sibling read no
   longer caps `risk_summary`. When its own Risk360 read is complete, Agent 360
   claims the slot through `slotStates`, so Claude's `risk_summary` frame slot
   is `available` with its Risk360 evidence while the shopping agent's, with
   no assessment, stays not available.
4. **Suspicious-activity finding** (decision 7): built.
   `actions/agent_attribution/finding.py` composes the lineage investigation
   read, the shared timeline and each timeline agent's Risk360 signals into
   observations labelled only "unusual" (agent risk signals, authority
   crossings, a revoked agent still active, shared-infrastructure clusters,
   fan-out indicators) or "unexplained" (unresolved agents, reported but
   unverified rows, near-in-time rows), each citing its evidence, with at
   least two open competing hypotheses per kind. `verdict` is always null and
   failed reads are named in `source_completeness`. Nothing observed is
   returned, never stored, and is not a clearance. Served at
   `/v1/observability/agent/correlation/findings`; a review needs `admin` and
   a named person, `malicious` and `benign` need evidence, and a review never
   edits the observations. Stored in `agent_suspicious_activity_findings`,
   erased with the lineage DSR plane. The seeded chains journey asserts it:
   Claude's crosswalked low tool success is "unusual", the near-in-time
   records are "unexplained", an unevidenced `malicious` review is refused
   and a recorded review leaves the observations unchanged.
5. **Bring-your-own-model query, narrowed** (decision 4): built. The
   feature is the Access Kit: a customer's own model (any MCP host, the CLI
   or the Node client) calls Aether. The model runtime's BYOK `/complete`
   route reads no tenant data and is not part of it. For this graph the kit
   now offers exactly four reads (`attribution.timeline`,
   `attribution.task_chain`, `attribution.findings`, `attribution.finding`),
   each an existing `GET` on the agent correlation routes with its existing
   `read` check. There is no new data access. They are named in the server's
   Access Kit capability map, so they are capped, audited and valid for
   delegated OAuth. Nothing in the kit writes to the graph: opening or
   reviewing a finding, registering a task, reporting an observation and the
   agents' correlation MCP endpoint are unnamed, so a CLI- or MCP-marked call
   to them is refused (`ACCESS_KIT_CAPABILITY_UNAVAILABLE`). The seeded chains
   journey asserts both through the real app: a CLI-marked timeline read
   returns the person's rows, and CLI-marked finding open and review are
   refused.
6. **Remaining:** the three chains live on staging at the credential step
   (deferred for now). After that, the tenant surface extension below.

### WO-13 extension: tenant surface context and identity across surfaces (added 2026-12-11)

**Thesis.** A tenant often runs several places where activity happens: a US
storefront, an EU storefront, a mobile app, a docs site. Aether has to answer
two questions separately: *where did this observation happen* and *does it
belong to an entity we already know*. Surface context describes where.
Identity resolution decides who. A surface filter changes what you see; it
never creates an identity boundary, and seeing two surfaces together never
gives permission to join them. This belongs in WO-13 because the person's
agents act across these surfaces too. A shopping agent buying on the EU
storefront and Claude using a wallet from the app are cross-surface facts
about the same human, so the timeline and the finding need the surface of
every row.

Example tenant: Northstar Outfitters runs `surface_us` (a web storefront on
Shopify), `surface_eu` (a second Shopify shop) and `surface_app` (iOS and
Android). It installs one SDK package everywhere. A second, separate SDK per
surface would split the person's journey, so registered source configuration
per surface is the answer.

**Naming.** "Surface" is already taken twice in this repo:
`InteractionPayload.surface_id` (`shared/product/models.py`) is a UI surface
inside a product (product → area → feature → surface → control), and
projection frames use `surface_id = "identity360"`. In this design the term is
always **tenant surface**, with the field `tenant_surface_id`. Never use a bare
`surface_id` for it.

#### What Aether already has (inventory 2026-12-11)

| Layer | Exists | Where | Gap |
| --- | --- | --- | --- |
| Raw web context | The web SDK sends sanitized `context.page` on every event: `url`, `path`, `title`, `referrer` and `search`, with fragments dropped | `packages/sdk/web/src/utils/index.ts` `getPageContext()` | The host is never resolved into a tenant surface |
| Server-observed context | `server_context` (network enrichment, agent verification, Web Bot Auth, verified forwarded-request evidence) is kept on the Silver envelope | `ingestion/ingestion/batch.py` `_build_server_context`, `workers.py` | It records the collector side; none of it names the tenant surface |
| Provider context | The Shopify shop domain is validated from the webhook header and body; provider records carry a source account and its `live`/`test` realm | `connectors/providers/shopify/webhook.py`, `shared/integration_contracts/events.py` | The source account is not mapped to a tenant surface |
| Mobile context | Mobile core validates the app's identity fields | `packages/sdk/mobile-core/src/validate.ts` | Not mapped to a tenant surface |
| Touchpoints | `landing_url` and the referrer domain or path hash are projected | `ingestion/silver/projectors/touchpoint_projector.py` | No surface on the touchpoint, and no surface filter |
| SDK keys | Activation mints labelled keys per tenant | `tenancy/activation/service.py` | A key is not tied to a surface, so the label is the only hint |
| Identity decisions | Merge decisions are explicit, versioned and reversible; every merge writes an `identity_decision`, updates `identity_edges`, bumps the graph version and queues projection restatement. Merge policy, pending review, conflicts, decision evidence and explainability already exist | `identity/identity/merge_ledger.py`, `merge_policy.py`, `pending_review.py`, `decision_evidence.py`, `explainability.py` | Decisions don't record the surfaces involved or a per-operation policy result |
| Purpose and consent | Consent records carry purposes; there is a rights authority and an integration consent registry | `/v1/consent/records`, `tenancy/rights_authority/`, `shared/privacy/` | No per-surface-pair setting for "may these surfaces be joined for X" |
| Time | Valid-time and transaction-time axes, corrections and as-of reads (C2) | `shared/spine/spine_envelope.py`, `shared/exploration/models.py` | Not yet applied to surface assignment |
| Readiness | The tenant readiness chain contract (R) | `tenancy/tenant_readiness/` | No surface coverage or assignment-quality stage |
| Cross-surface journeys | Episode handoffs are written | `journeys/measurement/episodes/provider.py` | Handoffs don't say which surfaces they cross |
| Agents on surfaces | Agent verification and the WO-13 timeline and finding | `server_context.agent_verification`, `actions/agent_attribution/` | Timeline rows and finding observations don't carry the surface |

Most of the parts exist: raw context, provider identity, reversible
identity decisions, purpose-scoped consent, time axes and readiness. What is
missing is the piece that ties them together: a tenant surface registry, one
assignment step at ingestion, and that assignment carried through the
projections.

#### Design (seven parts plus two additions)

1. **Tenant surface registry.** Store it in tenant configuration; it is not a
   new store. Each entry has a stable `tenant_surface_id`, a display name, a
   kind (`web`, `app`, `storefront`, `other`), an environment aligned to the
   source realm (`live`/`test`), and identifiers: hosts, app bundle or
   package IDs, provider source accounts such as a Shopify shop domain, and
   SDK key IDs. Each identifier has effective dates. Validation rejects an
   identifier claimed by two surfaces and an identifier claimed by another
   tenant.
2. **Observation context.** Every path (SDK, webhook, import, provider sync,
   MCP) keeps its raw values as it does today. Ingestion adds
   `context.tenant_surface` = `{id, status, rule, mapping_version}`.
   `status` is one of `resolved`, `unresolved`, `conflicting` or `unknown`.
   `rule` names the identifier that matched (`provider_source_account`,
   `app_id`, `sdk_key`, `page_host`). Precedence is: provider source account,
   then app ID, then SDK key, then page host. A request origin is never
   used: it can be a proxy, the collector or a pixel sandbox.
3. **Assignment provenance.** The source's facts are left unchanged. The
   assignment is derived from them and cites the mapping version that
   produced it. A mapping correction is a new assignment under C2
   transaction time. "As reported" and "as corrected" are both answerable,
   and nothing is rewritten.
4. **Identity under policy.** The merge policy gains one input: the pair of
   tenant surfaces. Deterministic evidence (a tenant-issued account ID, a
   verified wallet proof) can link across surfaces only where the tenant
   allows that pair. A shared device or fingerprint alone stays a candidate
   for pending review and is never a person merge. The outcomes are the
   existing linked / candidate (pending review) / deferred, plus
   `restricted` when policy blocks the pair.
5. **Projections.** Profile 360 groups activity by tenant surface. Episode
   360 shows handoffs with the surfaces they cross. Relationship 360 cites
   the surface of each supporting observation. Population 360 offers three
   separate scopes: events on S, entities active on S, and entities active
   on both S1 and S2. The WO-13 timeline rows and finding observations carry
   `tenant_surface_id`. Risk 360 evidence cites it. The API, Access Kit and
   exports use the same scope semantics and checks.
6. **Rebuildable aggregates.** "Surfaces an entity was active on" is derived
   from observations and identity edges, with freshness and lineage. It is
   refreshed for the affected entities and time windows when a mapping
   changes or a merge is restated, using the existing restatement queue. It
   is never a second source of truth.
7. **Readiness.** The readiness chain gains separate checks: surfaces
   registered; events arriving per surface; share of observations
   `resolved`; cross-surface linking allowed and supported by evidence.
   Each blocker names its next action, for example "EU storefront events are
   arriving but its shop domain is not mapped".
8. **Addition: decision ledger with surfaces.** Extend `identity_decision`
   with the surfaces involved, the policy result and policy version, and
   the decision it supersedes. Don't build a separate ledger. For a
   restricted pair, record the reason without collecting the blocked
   evidence.
9. **Addition: cross-surface policy check.** This is one function,
   `cross_surface_allowed(tenant, s1, s2, operation)`. The operations are
   `identity_link`, `journey`, `aggregate_metric`, `export` and
   `model_use`. It reads explicit tenant settings plus the rights
   authority, and runs at the operation (resolution, projection read,
   export), not only at ingestion. The first release needs only `allowed`
   or `blocked`.

#### What the original approach did not consider

* **Indirect joins.** If S1↔S2 and S2↔S3 are allowed, S1↔S3 is not implied
  through a shared entity. Projection reads check the pair actually used.
  Revoking a pair takes effect on reads at once and restates the affected
  projections.
* **Two observations of one outcome.** A web SDK purchase and a Shopify order
  webhook are both valid observations of one order. They count as one
  canonical outcome when they share an order reference. They are not a
  duplicate event, and not two conversions. Check the commerce order join
  before claiming this.
* **Agents across surfaces (WO-13).** An agent acting on a surface for a
  person is a surface fact. Verified agent traffic share per surface and
  "agent bought on S2 under authority granted on S1" are new questions the
  timeline and finding can answer once rows carry surfaces.
* **Test and staging realms.** A `test` realm surface never links to a
  `live` one.
* **Agencies and multi-tenant operators.** One operator can manage several
  tenants. Surfaces never cross tenants, and a registry identifier claimed
  by another tenant is refused, not shared.
* **Erasure and correction.** DSR planes erase surface-scoped aggregates,
  and decision history follows retention rules.
* **Entity kinds.** Account continuity (the same tenant account ID) is not
  person continuity, and device continuity is weaker than both.

#### First release (kept small)

One design partner with two tenant surfaces. It ships:

* the registry in tenant configuration, with validation;
* deterministic assignment at ingestion (provider source account, app ID,
  SDK key, page host) with `status` and `rule`;
* the surface label on Profile 360, Episode 360 and timeline rows;
* the "entities active on S" and "events on S" scopes in Population 360 and
  the API;
* `cross_surface_allowed` for `identity_link` only, with tenant opt-in;
* the surface fields on `identity_decision`;
* readiness checks for mapping coverage and the resolved share.

Not in the first release: probabilistic cross-surface linking, automatic
splits, a policy language, a separate ledger or control plane, and surface
scopes on campaigns, exports and model use. Those wait until a tenant needs
them. The rule: automate the deterministic work, show uncertainty, and
require explicit configuration for policy.

#### Before and after

| Before | After |
| --- | --- |
| A page URL or shop domain is present, but nothing says which tenant surface it is | One `tenant_surface_id` per observation, with the identifier that matched and the mapping version |
| An SDK key label is the only hint of which site an event came from | Keys, hosts, app IDs and source accounts all map to a registered surface |
| A merge says *that* two identities joined | The decision also records which surfaces were involved, what policy allowed it, and what it supersedes |
| Showing two storefronts together could look like permission to join them | Each cross-surface operation is checked for that surface pair |
| The timeline and finding cannot say where an agent acted | Rows and observations carry the surface the agent acted on |
| "Connected" means events arrived | Readiness reports mapping coverage, the resolved share, and whether linking is allowed |
| Correcting a mapping means manual cleanup | It is a new assignment under transaction time, and affected projections are restated |

Status: designed; not started. It follows the live staging chains.

## Decisions (2026-11-24)

1. **Rights on projection reads:** shadow first. The resolver's decision is
   recorded beside every governed read and changes nothing; enforcement follows
   once shadow decisions match expected access.
2. **Credentials:** set up after the work is complete on `development`, before
   promotion to staging. Staging-only proofs (history parity, the 250k tier on staging,
   live harness runs, WO-12) run then.
3. **Promotion:** one `development` → `staging` PR after AX, C4, F, C2 and the
   v4 work orders are done.
4. **Gateway `enforce`:** automatic when the recorded parity and digest checks
   pass.
5. **Calibration labels:** seeded to start, with automated label generation.
6. **Production flags:** turn on subject-hints-only in production, enable the
   hosted MCP endpoint, publish the Access Kit to npm. Repository changes land
   on `development`; deploy-time inputs (image digest, npm token, release
   approval variable) are set in the credential step.

7. **Lineage scale (2026-11-26):** the supported fleet is capped at 250k agents
   per tenant for this release. 500k and 1M follow after staging, with the
   engine memory layout they need.

Order: finish C2, C4, F and AX, then the v4 work orders in phase order.

## Phases

| Phase | Work orders | Gate |
|---|---|---|
| I — Canonical truth | WO-00 – WO-03 | Rights, semantic facts and history have tested, durable, canonical paths |
| II — Identity, relationships, populations | WO-04 – WO-07 | Cross-device and multi-agent scenarios pass; records and qualification are evidence-backed |
| III — Intelligence productization | WO-08 – WO-10 | Required slots and customer/operator reads meet their per-slot contracts |
| IV — Access and release | WO-11, WO-12 | Credentialed staging, hosted access, real hydration, failure recovery, tenant isolation |

## Acceptance scenarios (staging)

1. **Cross-device delegated trace.** Authenticated person → mobile session →
   web continuation → observed orchestrator run → child agents A and B with
   observed tool calls and results → canonical evidence and temporal graph →
   Profile360, Agent360, Execution360 → Episode or Relationship Record → risk
   finding. Actual actor and root principal stay distinct at every level.
2. **Suspicious fleet.** 10–20 agents with possible common control. Competing
   hypotheses, wallets, activity and reviewer conclusions are shown; an
   inferred relationship can never silently become verified control.
3. **Release tests.** Successful flow, ambiguous identity, denied rights,
   missing evidence, conflicting claims, stale projections, source revocation,
   erasure, cross-tenant isolation, reconstruction after failure.

## Definition of done

A tenant connects or submits an authorized source; it is retained as governed
evidence; entities resolve without unsafe merging; the temporal graph
reconstructs; relationships and agent histories are inspectable; 360
intelligence is explainable. Kyber shows the same with source and rights
provenance, repair and replay status, historical correctness and explicit
uncertainty.
