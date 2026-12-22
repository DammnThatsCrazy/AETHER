---
title: Contextual Truth Convergence — Post-#734 Program
slug: plans/contextual-truth-convergence
section: architecture
visibility: I
audience: [architect, dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Contextual Truth Convergence — Post-#734 Program

Four design threads were written against older branches: spatial-temporal
intelligence, temporal graph time travel, agent identity/lineage/Record, and
population definition/qualification. None was implemented as written, but most
of the substrate each one assumed missing now exists on `development`. This
program **converges and productizes what exists**. It adds no parallel stack.

**One rule:** every thread is a vertical concern through the existing #734 spine
(intake → evidence → normalization → identity → governed graph mutation →
computation → projections → explanation → action → outcome). L3, meaning
`GraphMutationGateway`, the mutation ledger and `GraphHistoryReplay`, owns
historical truth. L5 (Projection Engine, Exploration Fabric, the 360
projections) owns interpretation. No 360 owns time, geography, lineage or
membership. Aether surfaces it to tenants. Kyber consumes the same substrate for
operators.

This program supersedes the stale status lines in
[CONTEXTUAL_360_PHASES.md](CONTEXTUAL_360_PHASES.md): `temporal360`,
`geographic360` and `population360` are now `implemented` on the registry.

## 1. Verified state on `development` (2026-11-23)

Every row below was checked against code on `development`, not against the
design documents. The design threads still use the older `services/backend/...`
paths; the current paths are listed here.

| Claim in the design threads | Verified | Evidence |
|---|---|---|
| Direct graph writers remain (1 or 3) | **Resolved: 0** | `scripts/validate_graph_write_paths.py` reports 0 direct writers |
| Mutation gateway is the historical authority | **Code yes; deployed no** | `AETHER_MUTATION_GATEWAY_MODE` defaults to `off` (`config/settings.py`), and nothing in `infra/` or the staging flags sets it, so staging and production have no ledger guarantee |
| `GraphHistoryReplay` (KNOWN_THEN/KNOWN_NOW) exists | Yes | `graph/temporal360/history_replay.py`; KNOWN_NOW capped at 100,000 rows |
| Temporal 360 implemented | Yes | registry `implemented`; modes window/as_of/compare/relative |
| Exploration drops the time coordinate | **Yes (defect)** | `journeys/exploration/service.py::_compose_projection` and `adapters/projection.py` build `ProjectionRequest` without `timeRange`; Temporal 360 needs `timeRange.from` and degrades as_of to known-now |
| Ledger and replay use strict timestamps | **Fixed in C1** | both use `parse_instant_strict`; naive instants are rejected |
| KNOWN_THEN reads the whole prefix | **No (defect), fixed in C2** | `known_as_of` used the ledger's default 1,000-row page and dropped the rest silently |
| History hides erased payloads | **No, fixed in C2** | KNOWN_THEN before an erasure returned the full pre-erasure payload; identity erasure never tombstoned the subject vertex |
| Replay scales linearly | **No, fixed in C2** | each revocation scanned every edge (O(n²)); 100k mutations took 6.9s, now 1.9s; 1M take 23.7s |
| Geographic 360 implemented | Yes, no as_of | registry modes window/compare/relative |
| Legacy `/v1/geo` contradicts it | **Yes** | `graph/geo/routes.py`: "pipeline not yet provisioned" |
| `LocationFact` store is versioned | **No** | `graph/geo/location_facts.py::record` deletes then inserts |
| Location facts reach the governed graph | **No** | no `MutationIntent` in `geo/location_facts.py` or `geographic360` |
| Profile timezone has a UTC fallback | **Yes** | `identity/profile/intelligence.py:329` uses `d.get("timezone", "UTC")` |
| Cluster geography reads raw properties | **Yes** | `graph/cluster/routes.py` counts `country`/`geo_country` |
| Population definition is an opaque dict | **Yes** | `identity/population/models.py` has `definition: dict`; no compiler or evaluator |
| Semantic Core can be the predicate input language | Yes (U4) | `packages/shared/contracts/semantic-core-registry.json`, `shared/semantic/` |
| Agent lineage at scale | **Yes, substantial** | `actions/agent_lineage/` (principal summary/agents/clusters/tree/risk/restatements/export, agent ancestors/descendants, Kyber investigation); synthetic tiers to ~96k agents, all four error counts 0 (`docs/product/productization/agent-lineage-scale-proof-ledger.md`) |
| Lineage proven end to end at scale | **No** | the proof excluded the API, Bronze ingestion and the graph store; one Postgres process |
| Profile 360 / Agent 360 show lineage | Yes | `PrincipalAgentLineagePanel` (user-profile page), `AgentLineagePanel` (agent360 page) |
| Per-action trail (run → tool call → spawned child → action) | **No** | lineage gives counts, samples and trees, not an exact action trail |
| Relationship Record / Entity Record | **No** | no `/record` routes exist |
| Operator overview complete at scale | **No** | `governance/admin/routes.py` reads at most 10,000 agents/delegations/tenants |
| Exploration snapshots | Yes | `/v1/explore/snapshots` |

## 2. End state

From one person in Profile 360, an investigator or tenant can follow
**who → what → when → where → why → how** across every surface, at any point in
time, with evidence strength shown on each link:

- **Who:** the person, their persistent and ephemeral agents (up to a million
  attributable), each agent's ancestors and descendants, and who each run acted
  for. The actual actor is never collapsed into the principal.
- **What:** semantic facts (U4) composed into runs, tool calls, actions,
  journeys, conversions and value.
- **When:** one temporal context (Live / As of / Known then / Reconstructed now /
  Compare / Playback) that flows from Exploration into every projection. A
  section that cannot reconstruct history says so; it never shows current data
  as if it were history.
- **Where:** location facts as governed graph facts, carrying an explicit
  spatial semantic (observed presence, network exit, billing, shipping, venue).
  Revenue by place always names which semantic it uses.
- **Why / How:** the chain of evidence → fact → mutation → projection →
  attribution → outcome, inspectable in Kyber.
- **Sets:** saved populations defined by typed criteria (semantic-fact, graph,
  metric, attribution and population predicates), evaluated reproducibly. Each
  member carries an inclusion explanation.

## 3. Program (ordered; each step lands on `development`, is validated, then goes to staging)

### C1 — Temporal wiring (first; small; unblocks every "as of" view)
- Map `ExplorationContextV1.temporal` (`as_of`, `range`, `compare_to`) to
  `ProjectionRequest.timeRange` in both Exploration composition paths.
- Make the ledger and replay parse exact instants with `parse_instant_strict`;
  legacy parsing stays isolated to the documented compatibility paths.
- Add a contract test covering `/v1/explore/query` → Projection Engine →
  Temporal 360 → `GraphHistoryReplay` that returns KNOWN_THEN without degrading.
- Remove the Profile 360 UTC timezone fallback; return explicit unknown.

### C2 — Make history authoritative where deployed

Landed on `development`: gateway `shadow` on staging; structure-only erasure in
`GraphHistoryReplay`, with identity erasure tombstoning the subject vertex; full
KNOWN_THEN prefix plus a `truncated` flag; linear replay; the parity job
`graph.history_parity`; `historical_reconstruction_ready` in
`production_status`; and the L3 semantics in
[GRAPH-HISTORY.md](../GRAPH-HISTORY.md). Since then: valid-time selection
(`valid_as_of`, `validAt` on projection and frame requests), checkpoint
materialization (`graph.history_checkpoint`, digest-identical resume, purged on
erasure) and automatic per-tenant enforce on a passing parity run. Still open:
recording staging parity evidence (credential step), then production `shadow`
with auto-enforce.

- Turn on gateway `shadow` on staging, then `enforce` once ledger/projection
  parity and the replay digest are verified. Add a readiness check
  `historical_reconstruction_ready` (writers migrated, enforce active, parity
  verified, digest verified) to `production_status`.
- Unify the two axes (`valid_at` + `known_at`) behind KNOWN_THEN / KNOWN_NOW.
  Define correction, supersession, retraction, backfill and late-arrival
  semantics in L3.
- Benchmark replay at 1k / 10k / 100k / 1M mutations before adding checkpoint
  materialization.
- Governance: KNOWN_THEN may show structural/audit facts. Personal payloads
  follow current erasure and authorization. Settle this before broad
  customer-facing time travel.

### C3 — Spatial facts into the graph

Landed on `development`: the location policy, the authority and the producers
([LOCATION-FACTS.md](../LOCATION-FACTS.md)); the store versioned in place;
`/v1/geo` served from facts with suppression; Geographic 360 `as_of` on graph
history; cluster geography from member facts; the CSV import `location`
primitive; Shopify addresses behind the Protected Customer Data flag; and the
confidence, semantics, resolver, policy, rights, conflict and freshness fields
on `LocationFact`.

- Extend `LocationFact` (confidence, recorded/superseded time, resolver and
  policy versions, rights reference, timezone context, observation semantics,
  conflict and freshness state).
- Add `LocationFact → MutationIntent → GraphMutationGateway`; the location store
  becomes a read model, and versions supersede instead of delete-then-insert.
- Geographic 360 reads the historical state Temporal 360 selects (composition,
  not its own knowledge-time engine).
- Retire `/v1/geo`'s "not provisioned" path in favour of Geographic 360.
- Replace raw-property cluster geography with member location facts plus
  privacy aggregation.

### C4 — Agent lineage at a million

Landed on `development` ([HIGH-CARDINALITY-AGENT-LINEAGE.md](../HIGH-CARDINALITY-AGENT-LINEAGE.md)):
the fold checkpointed per tenant to the object store with a per-branch index;
database aggregates and paged lists for the operator overview; the action trail
(`agent_lineage_runs`, `/agents/{id}/trail`, `/principals/{id}/trail`, Agent360
recent runs) with verified / inferred / unresolved hops; deployment-scoped
sub-agent ids; and the end-to-end proof through `/v1/batch`, Bronze, the outbox
relay, Silver, reconcile, checkpoint restore and concurrent readers. The proof
found and fixed four production gaps: the `delegations` table collision, Silver
dropping `risk_level` and `provider`, `/v1/batch` rejecting the lineage context
blocks, and sub-agents collapsing into their deployment's agent. The supported
fleet is capped at 250k agents per tenant for this release (decision
2026-11-26); 250k with the real broker runs on staging, and 500k / 1M follow
after staging. Root revocations as resumable bulk
corrections are not built yet.
- Persist the lineage fold with per-tenant, per-branch checkpoints; update
  rollups and clusters incrementally; run root revocations as resumable bulk
  corrections with visible progress and freshness.
- Replace the 10,000-row operator overview reads with indexed aggregates and
  paged lists.
- Add the **action trail**: agent → run → tool call/action → spawned child →
  child's actions, with evidence strength (verified / inferred / unresolved) on
  each link. Expose it under Agent 360 and the principal tree.
- Prove end to end through the API, Bronze, graph and concurrent readers at
  250k agents for one principal (500k / 1M after staging), with one legitimate fleet and one
  abusive fleet. Risk comes from behaviour (denied actions, out-of-scope
  actions, activity after revocation), never from fleet size. Attributable
  agents and simultaneously executing agents are separate capacity targets.

### C5 — Records
- Entity Record (`/v1/profile/{id}/record`) and Relationship Record
  (`/v1/relationships/{a}/{b}/record`) as read projections over the graph,
  activity, Communication 360, journeys, delegation, lineage, value, risk and
  outcomes. Activity is split into direct / delegated / downstream, preserving
  the actual actor.

### C6 — Population qualification
- Add a typed `PopulationDefinition` and `PopulationExpression` (ALL/ANY/NOT),
  with predicates (`semantic_fact` first, then graph, metric, attribution and
  population reference).
- Add the compiler, `QualificationPlan`, an evaluator that writes through the
  existing `PopulationMembershipGovernor`, and inclusion/exclusion explanations.
- Raw-dict definitions keep a legacy adapter.

### C7 — Product surfaces (after C1–C6 provide one truth path)
- Graph (`/explore`) time rail; spatial lens; Profile / Agent 360 sections on
  the shared 360 components; journey, campaign and value geography; Snapshot
  last. Kyber exposes the trace (source → observation → fact → mutation →
  projection) and historical health.

## 4. Decisions (2026-11-23)

| Question | Decision |
|---|---|
| Packaging | One development → staging PR carries U6b, the ci-check fixes and C1, after a fresh verification disposition |
| Staging graph history | Gateway in **shadow** on staging (`runtime.flags.task_settings` in the staging manifest, read by the ECS module); production stays `off`; enforce after parity and replay digest are verified |
| Erasure under KNOWN_THEN | **Structure only**: history shows that a fact, relationship or mutation existed (IDs, times, actor, reason); since-erased personal payloads stay hidden under current erasure and authorization |
| Order after C1 | All of C2–C6, in plan order, landing on development and validated before each staging PR |
| Erasure mark (C2) | Erasure writes a ledger tombstone for the subject vertex; history hides payloads of tombstoned aggregates |
| Digests (C2) | Integrity digest covers the raw ledger state; the served view carries its own digest |
| Location sources (C3) | Network egress, commerce addresses, context capsule, declared address; none writes unless the tenant enabled it and the subject consented to `location` |
| Location in the graph (C3) | Platform-owned `Region` vertices, tenant `LOCATED_AT` edges; supersede, never delete |
| Location precision (C3) | The graph holds country / region / city only; finer detail stays in the location store, only with tenant opt-in + rights, shown only to `location:fine_read` |
| Lineage fold (C4) | Checkpoint each tenant's fold state + Silver cursor to object storage (checksummed, structured, never pickle), with a per-root-branch index; erasure or alias change invalidates it |
| Action trail (C4) | Verified = explicit parent run / child ref from a verified deployment; inferred = shared trace / causation id; unresolved = bare claim; the weakest hop decides a chain |
| Scale proofs (C4) | 250k end to end locally now; 500k and 1M (one legitimate, one abusive fleet) on staging |
| Small groups (C3) | Suppress below k: role floor (egress 5, commerce 10, residence/declared 20), rising ~0.1% of tenant subjects, cap 25; tenants may raise, never lower |

## 5. Do not build

A new temporal contract or `/v1/graph/temporal/query`; another reconstruction
service or snapshot abstraction; new temporal mode names; another `Place` /
`LocationFact` / location registry / Geographic 360; an agent execution ledger
table; another delegation authority, communications actor model, relationship
engine or identity resolver; a `SubjectKey` or generic dimension registry; a
population membership store; provider-specific 360s; a Snapshot that queries
subsystems directly; or Agent Access promoted to Agent 360.

## 6. Acceptance scenarios (end-to-end, on staging)

1. One person → persistent coding agent → 100 historical ephemeral agents;
   terminated agents are preserved.
2. Deep delegation A → B → C → action: actual actor is C, root principal is
   the person, never "the person did it".
3. A2H contact appears in every party's Record and in the Relationship Record,
   without claiming the owner contacted the recipient.
4. A shared agent with a different acting-for principal per run.
5. Mobile → web handoff → orchestrator → two sub-agents → tool results →
   Profile 360 / Agent 360.
6. A risk-flagged person with 10–20 sub-agents and wallet events produces an
   evidence-qualified Fraud 360 hypothesis; similarity alone is not common
   control.
7. Temporal: an Exploration "as of" query returns KNOWN_THEN; a late
   correction appears under "reconstructed now".
