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
| WO-01 | Effective Rights Resolver enforcement on graph, intelligence (projection reads), export, learning and retention | Rights Authority | P0 | partial — sources, imports, provider runtime, population governance and Signals 360 call the resolver; governed 360 reads, financial evidence, lake and raw-record reads, generated exports and every route that hands data out record resolver decisions per source in shadow (`RIGHTS_PROJECTION_READ_ROLLOUT`, `RIGHTS_EXPORT_ROLLOUT`; staging `shadow`; review at `GET /v1/rights/projection-shadow`); learning is gated by the resolver-backed training manifest (no backend training consumer today); the enforce path for reads and exports is built and tested (fail closed, per frame; restricted exports write nothing; a grant allows export only when created with `tenant_export_allowed`, which new grants for tenant-owned systems and file imports set, and grants for a person's own account cannot) and is off everywhere, to be switched on per gate after shadow review; retention decided by the retention authority (blueprint §9 precedence over legal holds, the source grant and its retention / termination authority, the event retention class, and the storage policy, decided per source for stored events; levels with no stored authority are reported, never invented), recorded on every rights decision and beside the storage retention sweep under `RIGHTS_RETENTION_ROLLOUT` (staging `shadow`, enforce built and tested) |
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
| WO-13 | Cross-context agent attribution, centred on the human | Agent correlation / lineage / 360 | P0 | closed 2026-12-11 without the live staging chains, which run in the staging pass after WO-15. Built: the shared timeline in Profile 360 and Agent 360 (decisions 1, 2, 3, 5 and 8); Hyperliquid and Polymarket fill mappers and the verified wallet scope; the seeded certified chains and the timeline's own 360 section; the behaviour-fact crosswalk; the suspicious-activity finding; the narrowed bring-your-own-model query. Fixed: the anonymous-ID wallet proof gap; Agent 360 `risk_summary` no longer capped by an unknown capability profile |
| WO-14 | Repository presentation: README as the front door, root files trimmed to entry points and tool configuration | Release authority | P2 | open — after WO-08, before credentials. The root layout already matches the target on `main` (38 entries, enforced by the root layout validator); remaining work is presentation: a short README (product, honest status, repository map, one quick start, links), moving long-form root guides (`ARCHITECTURE.md`, `DEVELOPMENT.md`, `RELEASES.md`) under `docs/` with root links if their consumers allow, and checking the repo-truth map against the tree. Both lockfiles stay until the npm/pnpm workflows are unified (a build migration, not a cosmetic change) |
| WO-15 | Tenant surfaces and agent communication: surface context and identity across surfaces; agent ↔ agent messages, opaque payloads, translation and structural analysis | Ingestion / identity / Agent, Execution and Communication 360 / graph | P0 | done in CI — merged to `development` through PR 918 on 2026-12-12 (steps 1–4: contracts, the tenant surface foundation, the communication workstreams 3.1–3.8, and the seeded acceptance journey with Access Kit reads). Round 14 (graph motifs exclude communication edges and shared-resource vertices; monotonic claim stamps) lands with WO-16 on PR 919. The design-partner run happens in the staging pass, together with the WO-13 live chains |
| WO-16 | AI visibility (answer engine optimisation): how answer engines describe and recommend a tenant, why, and the fixes that would change it; Aether is tenant zero | Intelligence / Visibility 360 / AX harness | P1 | built in CI on draft PR 919 (`development-next` → `development`). Measurement probes are a governed class under [ADR-013](../decisions/ADR-013-measurement-probes.md). Built: contracts, question sets with consented mining, probes (entitled, capped, metered, dry-run estimate), scoring and share of voice, citations and wrong-claim tracing, site and crawler checks, read-only sources (Search Console, Bing, GA4, PostHog, Ahrefs, Semrush, DataForSEO, SerpAPI), AI referrals, drafted fixes with verification, the coding-agent harness, the scheduler, the DSR plane and the Visibility 360 page. Flags on in staging, off in production. See [the WO-16 plan](AI_VISIBILITY_PHASES.md) |
| WO-17 | Work evidence for the agent labor market: who authorized a piece of agent work, which agent did it, what it cost, how it was checked and accepted, and what followed; first workflow is commerce payment exceptions (Shopify / Stripe) | Intelligence / Case Evidence / Agent and Execution 360 | P1 | in progress on `development-next`, stacked after PR 919. Roles pinned by [ADR-014](../decisions/ADR-014-work-evidence.md) under ADR-012 (the tenant's systems execute, approve and pay; Aether observes, verifies and assesses). Built: contracts and vocabulary, evidence packets graded against the exact-reference order and payment ledger, evaluator and after-the-fact scope checks, case-tool handling time, the pilot scorecard, JSON + digest, signed-summary and CSV exports, entitlement and once-per-revision metering, the DSR plane and the Case Evidence page. Also built: the seeded journey for all three exception classes, Agent 360 and Execution 360 work-evidence views with their panels, the AgenC read connector with Solana corroboration through the tenant's or operator's RPC, and map-only OTel GenAI / x402 V2 / A2A / ERC-8004 adapters. Next: the review and bug-fix round, then the disposition; Value 360 follows its native provider. Plan: [WORK_EVIDENCE_PHASES](WORK_EVIDENCE_PHASES.md) |

### What's next, in order (2026-12-17)

Work runs in this order. Each item names its gate, and an item starts when the
one before it reaches its gate. Credentials and staging access are set up
once, at item 5.

1. **WO-15 steps 1–4.** Done: merged to `development` through PR 918.
2. **WO-16 and WO-15 round 14 on PR 919.** Done in code: the AI visibility
   slices and the round-14 fixes, with focused tests passing locally.
3. **Docs and the verification disposition for PR 919.** Gate:
   `make verification-disposition BASE=origin/development EXECUTE=1` passes.
4. **Merge PR 919.** Gate: the PR is marked ready, the single `ci / verdict`
   is green and review comments are resolved.
4a. **WO-17 on a new draft PR** (`development-next` → `development`), stacked
   on the merged PR 919: the remaining slices, a review and bug-fix round, then
   the disposition. Gate: the same as item 4. WO-17 flags are on in staging and
   off in production; promotion is planned with the staging pass and needs the
   user's approval.
5. **Credentials and staging access.** Gate: the user approves each staging
   step. Staging flag changes also need user approval.
6. **The staging pass**, as one promotion:
   - the WO-13 live chains (Claude → Phantom/MetaMask → Hyperliquid/Polymarket,
     the delegated shopping task, the suspicious fleet);
   - WO-15 on a design partner;
   - WO-16 tenant zero (Aether) with live engines, after approval to start
     staging runs;
   - the WO-17 payment-exception pilot on a design partner (Stripe test mode)
     and the AgenC read connector against a devnet RPC;
   - WO-02 parity evidence;
   - the WO-05 real-device run;
   - the WO-12 representative scenarios;
   - the 250k lineage tier on staging.

   Gate: the acceptance scenarios below pass on durable infrastructure.
7. **Release decisions:**
   - WO-11: hosted Access Kit enablement and the npm release;
   - WO-01 enforce per gate, after shadow review;
   - the production flags from decision 6.
8. **WO-08:** close the remaining partial slots as each slot's runtime
   capability lands.
9. **WO-14:** repository presentation.
10. **After staging:** the 500k and 1M lineage tiers.

The staging → `main` merge and every production deploy need the user's
explicit approval.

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
6. **Closed 2026-12-11.** The three live staging chains move to the staging
   pass that follows WO-15. Nothing else is open in WO-13.

## WO-15 — Tenant surfaces and agent communication (added 2026-12-11)

WO-15 carries two designs that started as WO-13 extensions. It ships as one
release: two flags (`FEATURE_TENANT_SURFACES`, `FEATURE_AGENT_COMMUNICATIONS`),
one tenant activation and one release gate. Staging and promotion run after
WO-15 is built, together with the WO-13 live chains.

### WO-15 decisions (2026-12-11)

| # | Question | Decision |
| --- | --- | --- |
| 1 | Name | **Tenant surface**, field `tenant_surface_id`; never a bare `surface_id` |
| 2 | Surface kinds | Web and storefront, mobile app, API and MCP server, offline or import |
| 3 | Registration | Aether auto-proposes surfaces from identifiers it already observes (page hosts, provider shops, app IDs, SDK keys); the tenant confirms, renames or merges them in one click. Unconfirmed traffic is assigned `proposed`, never dropped |
| 4 | Backfill | On confirmation, earlier observations within retention are re-assigned as a correction under transaction time, by a resumable per-tenant job. "As reported" stays answerable |
| 5 | Linking identities across surfaces | Off until the tenant allows a specific surface pair |
| 6 | Policy-checked operations | `identity_link`, `journey`, `aggregate_metric`, `export`, `model_use`, each checked separately per pair |
| 7 | Payload bodies | Digest plus a protected pointer by default. Raw bodies are kept only where the tenant opts in, per channel per surface |
| 8 | Retention | The tenant's retention authority by default, with 30-day, 90-day and custom presets. Translations and caches expire and are erased with their source |
| 9 | Translator | The existing model runtime with the tenant's configured model; no new vendor |
| 10 | Translation reuse | Tiered: pre-translate into the tenant's configured languages where bodies are kept and the tenant opts in; otherwise translate on demand. Results are cached once per (payload digest, target language) for every authorized viewer, and finding-linked messages are translated first |
| 11 | Decoders (exact parses) | MCP / JSON-RPC and A2A task messages, OTel GenAI spans, and encodings (base64, hex, URL, gzip/deflate, JWT header and claims, never trusted). Plain-language explanations of math and code are not in WO-15 |
| 12 | Capture paths | OpenTelemetry GenAI traces, Aether MCP and Access Kit reports, an A2A protocol tap at a tenant gateway, and shared-resource audit logs (read/write with revision) |
| 13 | Opaque payloads | Structural fingerprint (shape, length, entropy, recurrence hash) and clusters of identical payloads across runs are observations. A behavioural meaning proposed from correlated next actions ("preceded a refund in 38 of 40 swarms") is a labelled interpretation with its evidence count |
| 14 | Swarms | Declared from the run and delegation tree (observed). Agents linked by shared infrastructure, timing and payload clusters without a recorded tree form an inferred swarm, a labelled interpretation a reviewer can confirm |
| 15 | Dark channels | When an agent uses a value or reference it had no observed way to receive, record "information arrived through an unobserved channel" as a coverage gap and a finding observation, never as proof of covert contact |
| 16 | Model identity | Signed or trusted runtime metadata is the fact. Behavioural fingerprinting may add a labelled "resembles model family X" interpretation with confidence |
| 17 | Covert text patterns | Text that is structurally unusual for its language and context (acrostics, odd repetition, entropy) is flagged as an "unusual" observation, never as a hidden meaning |
| 18 | Language and encoding mix | A per-surface section on which languages and payload kinds agents use, with an ops alert when a new one appears |
| 19 | Off-roster contact | A finding observation plus an ops alert. Aether never blocks (observation-only) |
| 20 | Deployment revisions | A runtime's self-report is `reported_unverified` until a signed pipeline or registry record confirms it (as WO-13 decision 3) |
| 21 | Payload access | A new `agent_payload` permission granted by an admin opens bodies, translations and interpretations. Metadata stays under `agent_behavior`. Every open is audited |
| 22 | Review loop | Reviewer verdicts on interpretations (correct, wrong, partly) are stored and used to measure and calibrate confidence per method; they never rewrite the source |
| 23 | Scale | Tiers by plan, per run: 100 agents / 10k messages, 1k / 100k, 10k / 1M. The top tier uses partitioned storage and paged reads. Past the cap a read is `truncated` with counts |
| 24 | Model-call cost | A monthly per-tenant budget, metered like propagation runs. Near the cap only finding-linked and on-demand work runs, and the lens says why work is paused |
| 25 | UI | Backend and product UI ship together: lens views, message detail with an original/translation toggle, and a swarm graph in the Aether web app |
| 26 | Acceptance before staging | One seeded journey plus Access Kit reads in CI (see the release plan below) |
| 27 | Build order | Contracts first. Tenant surfaces are then built first as the foundation, while the communication workstreams run in parallel against the locked contracts and pick up surface assignment once it lands |

### Tenant surface context and identity across surfaces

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

#### Scope in WO-15

Decisions 1–6 set the scope. WO-15 ships:

* the auto-proposing registry;
* assignment at ingestion for every surface kind, with the backfill;
* the policy check for all five operations;
* the surface fields on `identity_decision`;
* the surface label across Profile 360, Episode 360, Relationship 360, the
  timeline and the finding;
* the three Population 360 scopes;
* readiness checks.

Still out of scope:

* probabilistic linking across surfaces;
* automatic splits;
* a general policy language;
* a separate ledger or control plane.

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

Status: decisions recorded (above); not started.

### Agent communication, opaque payloads and translation

**Thesis.** WO-13 maps a human's relationships with their agents. The next
question is what those agents said, to whom, and in what form. That covers a
root agent and its 10–15 sub-agents, agents that look up and contact other
agents without being asked, external agents that reach a tenant's surface in
Mandarin or Japanese, and payloads people cannot read: shorthand, math, code,
riddles, vectors, encrypted blobs. Research on emergent agent shorthand
(2017 onwards) studied agents trained to coordinate on controlled tasks. It
does not show that a deployed agent's opaque message is a secret language,
or that a model can be identified from its messages. Aether stays
observation-only (ADR-012). It records what a runtime, provider or tenant
integration exposes. It never claims to see reasoning the runtime did not
emit, and never presents a translation or interpretation as an observed
fact.

#### What Aether already has (inventory 2026-12-11)

| Need | Exists | Where | Gap |
| --- | --- | --- | --- |
| Agent ↔ human messages | Communication 360 is implemented: `message_inventory`, `participants`, `agent_authorship` (available in the seeded comms journey) and `risk_flags`. Agent 360 has a `communications` slot fed by `communication_facts` | `packages/shared/contracts/intelligence-projection-registry.json`, `tests/unit/experience360/test_seeded_comms_journey.py` | Messages are human-addressed (email, chat). There is no agent ↔ agent message |
| Agent mailboxes | Inbox, message, attachment and extraction observations | `actions/agent_comm_observability/` | Addresses only. No payload type, encoding, language or decode state, and not linked to runs |
| Tool calls | Agent events, tools and MCP observations; correlation tool calls through the MCP endpoint; Execution 360 `tool_calls` and `inputs_outputs` slots | `actions/agentic_observability/schemas.py`, `actions/agent_correlation/` | Arguments are kept as observed. No "explain this structured payload" rendering |
| Delegation and sub-agents | Lineage with deployment-scoped sub-agent IDs and action trails; delegation engine and authority boundary; Agent 360 `delegation_chain`, `spawned_agents`, `authority_envelope` | `actions/agent_lineage/`, `actions/delegation/`, `identity/records/service.py` | Delegation is recorded; peer contact outside delegation is not |
| Agent-to-agent graph layer | The A2A relationship layer and vertices (agent, execution run, task, protocol, outcome) | `shared/graph/relationship_layers.py` | No evidenced "messaged" or "accessed shared resource" relationship |
| Runtime and model identity | Agent verification (declared agent vs. published IP ranges, Web Bot Auth); declared runtime metadata; deployment `template_version` | `ingestion/ingestion/batch.py`, `actions/agent/deployments.py` | No observed deployment revision history (prompt, model or config change) |
| Unknown patterns | Governed Pattern Discovery (off by default), erased with the DSR planes | `intelligence/pattern_discovery/`, `AETHER_PATTERN_DISCOVERY_ENABLED` | No communication-sequence pattern kinds |
| Findings | The WO-13 suspicious-activity finding: "unusual"/"unexplained" observations with competing hypotheses and a `verdict` that is always null | `actions/agent_attribution/finding.py` | No observations about opaque exchanges or peer contact |
| Language | None | — | No language detection or translation anywhere |

Conclusion: no new subsystem is needed. Agent ↔ agent communication becomes
one more kind of communication fact. It flows into the slots that already
exist (Agent 360 `communications`, `spawned_agents`, `delegation_chain`;
Execution 360 `tool_calls`, `inputs_outputs`; Communication 360
`message_inventory`, `participants`), the A2A graph layer, Pattern Discovery
and the WO-13 finding. Translation is one renderer on the evidence view.

#### Design

1. **One communication observation, extended.** Add agent ↔ agent fields to
   the existing communication fact. It is not a new store.
   * `sender` and `recipients`: agent refs, with group and broadcast;
   * the exact `run_id`, `parent_run_id`, `delegation_id` and `task_id`;
   * `channel`: `direct_message`, `tool_call`, `shared_resource`, `queue`,
     `inbound_surface` or `discovery`;
   * `transport` (MCP, A2A protocol, HTTP, provider);
   * `payload_kind`: `natural_language`, `structured`, `code`, `math`,
     `token_sequence`, `vector`, `binary` or `encrypted`;
   * `payload_ref` and digest (a protected pointer by default);
   * declared runtime and model, with its source;
   * `decode_state`: `decoded`, `partially_decoded`, `opaque` or
     `not_captured`, plus `opaque_reason`;
   * `language` (detected, with confidence) when the payload is visible
     text;
   * `tenant_surface_id` (see the tenant surface extension).

   Shared files, queues and memory stores count as channels. A write and a
   later read of the same resource revision are two observations joined by
   that revision. Without them, coordination that never travels as a direct
   message would be missed.
2. **Three layers, never merged.**
   * **Source evidence:** the original payload or its protected reference.
   * **Decoded content:** an exact parse from a known, versioned protocol.
   * **Interpretation:** a derived, readable summary with its method,
     confidence and evidence links.

   The UI labels each layer. Literal translation is decoded content. The
   proposed meaning of a riddle, a poem or shorthand is an interpretation.
3. **"Opaque" is a reason, not a dead end.** `opaque_reason` is one of
   `payload_not_supplied`, `transport_not_instrumented`, `encrypted`,
   `unknown_encoding`, `vector_without_decoder`, `decoder_failed`,
   `conflicting_decodes` or `outside_capture_coverage`. The lens shows the
   transfer, endpoints, timing and what happened next, even when the content
   stays unreadable.
4. **Translation and explanation.** This is one renderer on the governed
   evidence view, reused wherever the same evidence ID opens: Communication
   360, Agent 360 and Execution 360.
   * It detects the language of visible text and translates into the
     viewer's language. Translation is on demand, or automatic as a viewer
     preference. It runs asynchronously and can fail without losing the
     observation.
   * The original is kept. A translation stores the source reference,
     target language, method and model version, and inherits the source's
     access, retention and erasure.
   * Math, code and tool arguments keep their exact values, with an
     explanation when the schema is known.
   * Short or mixed-language passages are flagged as uncertain.
   * Message language, visitor location and model identity are three
     independent facts. Japanese text does not establish Tokyo.
5. **Activity, authority and coverage stay independent.** Every contact
   shows three things:
   * activity: contact observed;
   * authority: delegation `confirmed`, `denied` or `unknown`, from a
     separate grant or assignment record;
   * coverage: for example, recipient runtime outside coverage.

   A missing grant or missing prompt trace never becomes "acted without
   permission" or "unprompted". **Agent-initiated contact outside the
   roster** is claimed only when both the initiating lookup or outbound
   contact and the roster or policy in force at that time are evidenced.
6. **Model attribution.** Signed or trusted runtime metadata is the primary
   evidence. Behavioural or stylistic fingerprinting may suggest a model
   family, but only as an uncertain interpretation. Never "this person used
   model X".
7. **Deployment revisions.** Model, prompt, code and configuration changes
   reported by the deployment pipeline or runtime are observations with a
   before/after, a source and an actor. "The agent changed itself" needs
   evidence that ties the agent's own action to that revision.
8. **Projections.**
   * Agent 360 `communications` lists peer contacts, channels and decode
     states.
   * `spawned_agents` and `delegation_chain` show the swarm tree with the
     work as assigned, so it can be compared with contact as observed.
   * Execution 360 shows the per-run sequence of messages and tool calls.
   * Communication 360 shows the message detail: original, translation,
     decoded form and interpretation.
   * Relationship 360 and the A2A graph get evidenced, time-bounded
     `delegated_to`, `messaged`, `wrote_resource` / `read_resource` and
     `called_tool` relationships.
   * Profile 360 shows a person's agents only through an evidenced link
     (existing WO-13 rule).
   * Filters: run, agent, recipient, channel, time, declared runtime, decode
     state and language.
9. **Patterns and findings.** Add Pattern Discovery kinds for recurring
   sequences: the same opaque payload before similar tool calls, a new peer
   contact, fan-out bursts, and shared-resource write→read chains. The WO-13
   finding gains "unexplained opaque exchange" and "contact outside recorded
   roster" observations with competing hypotheses. Nothing becomes canonical
   graph truth or a verdict automatically.

#### What this does not cover, and must say so

* Reasoning the runtime never emits (hidden activations, private chain of
  thought) is out of reach. The lens says "not emitted by runtime".
* An external agent's upstream conversation (what the Guangzhou visitor told
  DeepSeek or Qwen) is outside a merchant's integration. The lens shows the
  request the surface received and names the coverage gap.
* A vector can be decoded only with an authorized decoder and its grounding
  data. Aether never generates prose "translations" of arbitrary vectors.

#### Shipping it as one release

It ships as one capability for agent activity and communications: one tenant
activation, one release gate and one staging acceptance scenario. Separate
PRs for review are integrated on the development branch.

1. **Contract first.**
   * Define the communication observation fields, the `decode_state` and
     `opaque_reason` vocabularies, the channel kinds and the three-layer
     rendering contract.
   * Set the slot evidence rules: what makes Agent 360 `communications`
     `available`, `degraded` or `unknown`.
   * Lock the joins across lenses, by evidence ID, under the WO-08 slot
     acceptance approach.
2. **Workstreams against that contract.**
   * **Ingestion adapters:** OTel GenAI traces, the MCP endpoint and Access
     Kit, an A2A protocol tap, the tenant server for inbound surface
     requests, shared-resource audit (write/read with revision), and the
     deployment pipeline. All are
     idempotent, accept late and out-of-order arrivals, and join by exact
     reference.
   * **Resolution:** the existing deployment crosswalk; unresolved external
     actors stay unresolved.
   * **Projections and graph** on the existing slots and the A2A layer.
   * **Renderer:** language detection, translation, protocol decoders and
     interpretation, on the existing model runtime.
   * **Pattern Discovery kinds and finding observations.**
   * **Governance:** access, retention and erasure for originals,
     translations, caches and derived findings; payloads behind evidence
     access; and coverage, lag and decoder-failure telemetry in readiness.
3. **One seeded acceptance journey, then staging.**
   * A merchant with a root agent and 12 sub-agents covering a delegated
     task, a Japanese peer message, a shared-file write→read, an off-roster
     contact, a Mandarin external submission, a vector exchange followed by
     a tool call, and a deployment revision.
   * It must also cover duplicate and late reports, a missing grant, an
     unresolved recipient, an unknown encoding, a translation failure,
     tenant isolation, and erasure of the source and its derivatives.
   * The same evidence must open consistently from Agent 360, Execution 360,
     Communication 360 and the graph.
4. **Promotion.**
   * Schema and readers ship before producers are enabled.
   * There is one activation behind the readiness chain, a design partner
     first, and each source's coverage is visible.
   * Rollback pauses capture and enrichment without making accepted
     evidence unreadable.

Acceptance means an operator, from any supported lens, can answer who
acted, whom they contacted, under what recorded authority, what was
readable, and where visibility ended. Partial telemetry never renders as a
complete account.

Status: decisions recorded (WO-15 decisions 7–25); not started.

### WO-15 build status (2026-12-11)

Branch `development-next`, draft PR 918 into `development`. Everything sits
behind `FEATURE_TENANT_SURFACES`. `FEATURE_AGENT_COMMUNICATIONS` is added in
step 3, together with its first reader. Both are on in staging (the staging
flag file's `on` list and `task_environment`) and off in production until the
WO-15 staging pass.

| Step | Scope | State | Commits / evidence |
|---|---|---|---|
| 1 | Contracts: `tenant-surface-registry.json` and `agent-communication-vocabulary.json`, their Python bindings, and binding-equality tests | done | c6605333; 25 contract tests |
| 2a | Registry per tenant (tenant configuration, compare-and-set on `revision`); cross-tenant identifier claims; propose, confirm, rename, identifiers, merge and retire; pair policy and check; assignment dry run; `/v1/tenant-surfaces/*` | done | 69aa4795; registry tests |
| 2b | Assignment at SDK ingestion: `/v1/batch` and `/v2/batch` stamp `context.tenant_surface` (`id`, `status`, `rule`, `mapping_version`) from the bound site key and the page host; 60-second per-tenant cache cleared on save; an unreadable registry stamps nothing | done | df7d8cb1; every batch ingestion test (425) passes |
| 2c | Auto-proposal: a bound site key no surface has held becomes `proposed` (kind from the key's SDK platform). Page hosts never create surfaces, and retired keys are not proposed again | done | 82693d35 |
| 2d | Backfill: durable `tenant_surfaces.backfill` job with keyset pages over Bronze and a checkpoint per page; restarts on a new `mapping_version`; changed assignments become correction rows with dated history (Bronze immutable); admin enqueue and status routes | done | 8a0c0f60 |
| 2e | Identity policy input: before a merge or alias link, the resolver checks `identity_link` for the event's surface against the surfaces of the entities it would join. A blocked pair keeps the identities apart (outcome `restricted`, never a silent merge). Decisions record the ledger fields `tenant_surface_ids`, `policy_result`, `policy_version`, `supersedes_decision_id` and `restricted_reason`. Entities record the surfaces they span (`identity_entity_surfaces`, erased by the DSR identity plane). Built as a candidate gate: dropped candidates leave the match with reason `cross_surface_restricted`; the strong-alias veto still decides allowed pairs. Per-alias surface stamps were not needed | done | 10604b59 |
| 2f | Projections and readiness: projections read effective assignments (correction, else stamp). Done: analytics rows keep the stamp; Profile 360 `tenant_surface_activity` dimension and per-observation surface (2d8614f8); Population `tenant_surface` predicate for "active on S" and "active on both", with `all` gated on `aggregate_metric` per pair (4cc739ee); readiness `tenant_surfaces` block with next actions (e323616b); Episode 360 surfaces crossed with the `journey` pair check per transition (b89bc90b); Relationship 360 timeline events cite their source observation's surface (7fee754e); Population "events on S" route over effective assignments, with the backfill updating analytics rows (45ee53a4); WO-13 timeline and finding rows carry the surface their correlation record was stored with, and Risk 360 event evidence cites the effective surface (after 2g) | done | 2d8614f8, 4cc739ee, e323616b, b89bc90b, 7fee754e, 45ee53a4, d9a7acf6 |
| 2g | Other intake paths on the same contract. Done: provider pull and webhook records are assigned in the bridge by `provider_source_account` (the account record's shop domain, else the provider account id); agent correlation observations by the account bound for their provider family, with its realm as the environment. Mobile apps were already covered: their publishable key is site-bound. Not stamped, because they carry no contract identifier: agent observability reports, x402 payment rail observations and offline imports. `app_id` has no server-side source yet. An import column mapped to an identifier is a follow-up decision | done | ee1895ad |
| 3.1 | Capture: OTel GenAI ingest, MCP and Access Kit reports, the A2A gateway tap, and shared-resource audit (read/write with revision). Done: `actions/agent_communication` with the canonical report, OTel GenAI span (`invoke_agent`, `execute_tool`) and A2A `message/send` adapters; decode state from the payload's shape, `not_captured` / `payload_not_supplied` when no body; fingerprint on every stored observation; metadata and bodies in separate tables; routes at `/v1/agent-communications` behind `FEATURE_AGENT_COMMUNICATIONS` | done | 7675e0e5 |
| 3.2 | Resolution through the deployment crosswalk (sender and recipients); unresolved recipients stay unresolved. Done: `resolved` only through an exact two-way binding, else `unresolved`; `tool:` refs are `not_agent`; a crosswalk read failure is `lookup_failed` | done | 7675e0e5 |
| 3.3 | A2A graph relationships through `GraphMutationGateway`. Done: `MESSAGED`, `DELEGATED_TO`, `AGENT_USED_TOOL_OBS` (same tool vertex as Silver), `WROTE_RESOURCE` / `READ_RESOURCE` to a `SharedResource` vertex; one durable edge per pair, never per message; resolved canonical Agents only; registered in `graph.py`, `relationship_layers.py` and `graph-contract.ts` | done | 7aaef475 |
| 3.4 | Renderer: language detection, translation by the existing model runtime (cache per digest and language), decoders, labelled interpretation layer. Done: deterministic decoder chain (base64, hex, url, gzip, deflate, unverified JWT; MCP / A2A / OTel envelopes); script plus weighted stopword language detection with no default; `render` returns the three layers apart; `translate` goes through the model runtime with entitlement, budget reserve, metering and settle, cached per digest and language. Interpretations are filled by 3.5 | done | 7aaef475 |
| 3.5 | Structural analysis: fingerprints, clusters, inferred swarms, dark channels, covert-text heuristics, language-mix alerts. Done: `actions/agent_communication/analysis.py` reads stored rows only. It finds payload clusters (byte-identical fingerprints across senders or runs, opaque included), dark channels (every message undecodable), declared swarms from the run tree and inferred swarms (payload cluster, lockstep timing, shared resource; always a `swarm_inference` interpretation naming its signals, cap 0.6), covert-text heuristics from signals taken at ingest (cap 0.6), language-mix runs, and contact assessments (the roster in force is the run's declared tree; off-roster contacts cite the roster and the initiating message). Interpretations are stored in `agent_communication_interpretations` and shown by `render`; the latest snapshot is in `agent_communication_analyses` | done | 3c34c470 |
| 3.6 | Pattern Discovery kinds, finding observations and ops alerts (off-roster contact; never blocking). Done: four kinds read stored observations (`agent_opaque_exchange`, `agent_new_peer_contact`, `agent_message_fanout`, `agent_shared_resource_chain`), registered in contracts, scoring, lenses, the Agent 360 section and the TypeScript mirrors; unmeasured when the read fails. The WO-13 finding adds `unexplained_opaque_exchange` and `contact_outside_recorded_roster` observations with competing hypotheses, from the latest analysis. Alert `AgentCommunicationOffRosterContact` (info) | done | 3c34c470 |
| 3.7 | Governance: `agent_payload` permission with audited opens, retention presets, erasure planes for bodies, translations and caches, per-tenant model budget meter, review-verdict loop. Done (3.7a): metadata reads need `agent_behavior`; body opens need `agent_payload` and every attempt (allowed, blocked, failed) is written to the security audit ledger first; DSR component `agent_communication_records` erases observations and their bodies. Done also: translation erasure (a cached translation goes with any observation that used it) and the model budget meter on translation (tenant entitlement, reserve, `model_runtime_token_usage` metering, settle). Done (3.7b): retention presets (`metadata_only`, `bodies_7d`, `bodies_30d`, `bodies_90d`) with an admin sweep that deletes expired bodies and translations, and the review-verdict loop (`correct`, `wrong`, `partly` on each interpretation; the next analysis scales that method's confidence; reviews survive re-analysis) | done | 7675e0e5, 7aaef475, 3c34c470 |
| 3.8 | Projections and UI: lens views, message detail with an original/translation toggle, swarm graph. Done (3.8a, projections): Agent 360 and Communication 360 (agent subject) carry `interactions.agentToAgent` with peer contacts, channels, decode states, languages, tool calls, contact assessments and swarms, joined only through the canonical Agent id. Execution 360 carries the run's ordered messages and tool calls. Communication 360 (message subject) carries the message detail without its body. The five A2A edges are registered relationship predicates, so Relationship 360 labels them. Done (3.8b, UI, in aether-web, where Agent 360 lives): the Agent 360 "Agent communication" panel (peers, contact assessments, swarm graph), message detail with an explicit, audited original / translation toggle, and the run's agent messages in the run evidence panel, backed by three `agent_behavior` read routes (`/agents/{id}/contacts`, `/runs/{id}`, `/observations/{id}/detail`) | done | ec39f827, 8f99d5d0 |
| 4 | Seeded acceptance journey and Access Kit reads in CI (release plan step 4). Done (4a, journey): `tests/unit/experience360/test_seeded_agent_communication_journey.py` (suite `experience360-journeys`, PR lane) boots the API in memory with both flags on. It confirms three surfaces (the storefront ↔ app identity link stays `blocked`), then drives a root agent delegating to twelve sub-agents through every intake (canonical report, A2A, OTel). It covers Japanese and Mandarin text, a shared-file write and read, an off-roster contact, a missing grant, an unresolved recipient, an inbound surface message, a byte-identical vector repeated into a tool call, an opaque queue swarm between two outside agents, a model revision, duplicates, late arrivals and an undecodable payload. It asserts the same evidence ids across the routes, the Agent 360 `communications` slot, the Execution 360 `inputs_outputs` / `tool_calls` claims, Communication 360 `message_inventory` / `evidence_trace` and the graph edges, plus tenant isolation and erasure. It found and fixed three defects: views dropped when the target section was empty or absent, required slots with no exact claim, and run trees labelled by the smallest run id instead of the parentless root. The budget cap is covered by the 3.7b unit tests, not the journey. Done (4b, Access Kit): seven metadata reads (`communications.observations`, `.observation`, `.message`, `.contacts`, `.run`, `.analysis`, `.interpretations`) as named query capabilities, with MCP tools, the `aether communications` CLI, the Node client and typings; the agent catalog and llms.txt are regenerated. The journey reads them as CLI and MCP through the real app and gets the same evidence ids as the app's reads. Body routes (payload, render, translate), ingest, analysis runs and retention return `403 ACCESS_KIT_CAPABILITY_UNAVAILABLE`, and nothing is stored | done | 30d3d719, 5614cd97 |
| 5 | Staging with the WO-13 live chains, then promotion | after merge | none yet |

Known gaps until the steps above land:

- `backend_reachability` now passes: step 3.1 imports
  `shared/agent_communication/*` from a mounted route. No allow-list entry was added.
- Until 2e, a surface is a label only: the identity resolver does not yet
  consult the pair policy.
- Correction rows are classed as non-subject data. They hold an event id and
  a surface assignment; erasure tombstones the Bronze events they point to.
- Auto-proposed surfaces are `live`, because keys carry no test/live marker
  today.

### WO-15 release plan

1. **Contracts.**
   * The tenant surface registry and assignment envelope.
   * The communication observation and its vocabularies (`channel`,
     `payload_kind`, `decode_state`, `opaque_reason`).
   * The three-layer rendering contract and the structural fingerprint
     schema.
   * The cross-surface policy operations.
   * Slot evidence rules for the affected Agent 360, Execution 360,
     Communication 360, Profile 360, Episode 360 and Population 360 slots.
   * Regenerated registry and SDK contracts.
2. **Tenant surfaces (foundation).** The registry and proposals, assignment
   at ingestion, the backfill job, the policy check, the decision-ledger
   fields, projections and readiness.
3. **Communication workstreams, in parallel.**
   * Capture: OTel GenAI ingest, MCP and Access Kit reports, the A2A tap
     and shared-resource audit.
   * Resolution through the deployment crosswalk.
   * A2A graph relationships.
   * The renderer: detection, translation, decoders and interpretation.
   * Structural analysis: fingerprints, clusters, swarm inference, dark
     channels and covert-text heuristics.
   * Pattern Discovery kinds; finding observations and ops alerts.
   * The `agent_payload` permission, retention and erasure planes, the
     budget meter and the review loop.
   * UI.
4. **Acceptance in CI.** One seeded merchant:
   * three surfaces (web storefront, app, MCP server);
   * a root agent with 12 sub-agents, plus an inferred swarm without a
     tree;
   * every channel;
   * Japanese and Mandarin messages, a vector exchange followed by a tool
     call, and a recurring opaque cluster;
   * a dark-channel case, an off-roster contact and a reported-unverified
     revision;
   * a blocked surface pair, a missing grant, an unresolved recipient, an
     unknown encoding and a translation failure;
   * the budget cap, tenant isolation, and erasure of the source and every
     derivative.

   All of it is checked through the 360 frames, the graph and Access Kit
   reads.
5. **Staging, then promotion.**
   * The staging pass, together with the WO-13 live chains.
   * Schema and readers ship before producers are enabled.
   * One activation behind the readiness chain, a design partner first.
   * Rollback pauses capture and enrichment without making accepted
     evidence unreadable.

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
| V — Attribution and communication | WO-13, WO-15 | Seeded journeys pass in CI; the live WO-13 chains and WO-15 run in the staging pass |
| VI — Answer engine visibility | WO-16 | Tenant-zero journey passes in CI; live probe runs for Aether pass in staging within caps |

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
