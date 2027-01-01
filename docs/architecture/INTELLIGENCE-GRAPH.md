---
title: Unified Intelligence Graph
slug: concepts/intelligence-graph
section: concepts
visibility: P
audience: [architect, dev-senior]
status: stable
since_version: 0.1.0
source_files:
  - services/api/shared/graph/
  - services/api/ingestion/silver/projectors/agent_execution_projector.py
  - services/api/ingestion/silver/projectors/silver_graph_projector.py
  - services/api/actions/agent_marketplace/lineage.py
  - services/api/actions/agent_marketplace/projection.py
  - services/api/actions/agent_marketplace/catalog.py
  - services/api/actions/agent_marketplace/authority.py
  - services/api/actions/agent_marketplace/identity_binding.py
  - services/api/alembic/versions/20261011_agent_delegated_to_namespace.py
  - services/api/actions/agent_marketplace/graph_state_check.py
  - services/api/alembic/versions/20261011_agent_deployment_identity_bindings.py
  - services/api/actions/agent/deployment_routes.py
  - services/api/ingestion/ingestion/lifecycle_worker.py
  - services/api/workers/profile360_workers/workers.py
  - services/api/repositories/repos.py
  - services/api/value/x402/economic_mutations.py
  - services/api/value/x402/provenance.py
  - services/api/graph/web3/classifier.py
  - services/api/graph/web3/routes.py
  - scripts/allowlists/graph_write_paths.json
  - scripts/validate_graph_write_paths.py
  - docs/reference/source-of-truth/GRAPH_ALIGNMENT.md
canonical_owner: graph@aether
estimated_read_minutes: 15
toc_depth: 3
reviewed_source_commits:
  - commit: "3906b500a"
    reason: "Reviewed the 360 PR repository diff: new AgentExecution workflow/approval metadata and create-only insertion do not alter GraphMutationGateway, graph projection, or traversal behavior described here."
  - {'commit': '0efa07cb', 'reason': 'Reviewed graph traversal hardening: temporal path queries reconstruct only valid source-to-target paths, shortest and K-shortest expansion respects the total hop budget, and equal-cost candidates have a deterministic tie-break.'}
  - {'commit': 'af851e21c', 'reason': 'Reviewed the CSV import shadow-ledger recovery contract: import success requires durable Rights ancestry, and retry repairs a verified same-commit projection without duplicating the edge.'}
  - commit: "482948261"
    reason: "Reviewed 482948261 (Codex findings on fleet hypotheses, bounded lineage reads and journey handoff): repositories/repos.py only gains the additive BaseRepository.insert_if_absent and replace_if_matches conditional-write primitives, deployment_routes.py reads lineage through a shared bounded reader that reports truncation, middleware.py lets site-bound publishable keys reach the two journey-handoff POSTs, and route_registry.yaml classifies the /sdk/journey-handoff prefix; nothing this doc describes changed behavior, so no body change was required."
  - {'commit': '1a34c58c', 'reason': 'Reviewed 5f221db1 and 1a34c58c: Profile360 slot freshness from per-tenant source watermarks (freshnessPolicy.slots in the projection registry, frame runtime evaluation) and watermark-advancing decorators on existing repository writes. Write semantics, return values and endpoints are unchanged; this document needs no other change.'}
  - commit: "2db88c7cc"
    reason: "Reviewed 2db88c7cc (Workstream B origin coverage): repositories/repos.py only gains the additive BaseRepository.find_page_desc newest-first keyset read (JSONB-mode tables; explicit-column tables raise NotImplementedError); no repository this doc describes changed behavior, so no body change was required."
source_hashes:
  "docs/reference/source-of-truth/GRAPH_ALIGNMENT.md": "sha256:7947b82f30ce6c73dec05e1aa9413c0a3cd0fffbc4b85f517a75c43ab2b4a559"
  "scripts/allowlists/graph_write_paths.json": "sha256:37517e5f3dc66819f61f5a7bb8ace1921282415f10551d2defa5c3eb0985b570"
  "scripts/validate_graph_write_paths.py": "sha256:66b00da936ddec8cf07141dd28ef7c8a84f0633f9847ad83c2f3f91d0c00bbc7"
  "services/api/actions/agent/deployment_routes.py": "sha256:664d111a58021273145f2e8b7551d18a03a939c7f9392ab01de4a85d906f9b0a"
  "services/api/actions/agent_marketplace/authority.py": "sha256:b136984919ab302e7140815f5984f4cfad11494c3a591853af33d4c741a88b29"
  "services/api/actions/agent_marketplace/catalog.py": "sha256:b80db998c39a966ff19a25a64487b005b049bba96f6ca51cba18c15554cdce82"
  "services/api/actions/agent_marketplace/graph_state_check.py": "sha256:595617063afe604a7a5b1c421fa73916141a37b374a008606bb6dab460cd0983"
  "services/api/actions/agent_marketplace/identity_binding.py": "sha256:1738b9c6391dc8890a6766e09ecd479c3b2b703933790200ba818d503e34dcca"
  "services/api/actions/agent_marketplace/lineage.py": "sha256:bfe247f42c3360f30b3f4fa92b1f39e95f654be0862303d6f74b9fb2363e6566"
  "services/api/actions/agent_marketplace/projection.py": "sha256:92a5f5e457beebde9d161bf26f40ccb39fc5b76bc8ae4abfccc3e572b3c29de0"
  "services/api/alembic/versions/20261011_agent_delegated_to_namespace.py": "sha256:446edfe924829cc75d627af169fb12c975f11f2ab13cf17b735ff14a8fed1c10"
  "services/api/alembic/versions/20261011_agent_deployment_identity_bindings.py": "sha256:ab8553556c2c9d6e0e46fe55899132946dcfef9c432b8aed72d394da8e5a3269"
  "services/api/graph/web3/classifier.py": "sha256:4ced74981c964a8e2442071071289d7d28dbd6bf4042200ce05934cdbd781a0e"
  "services/api/graph/web3/routes.py": "sha256:6d3077772a8453f0000b066927ef3bed015bf65b165cf2eacd3f31b512efdb01"
  "services/api/ingestion/ingestion/lifecycle_worker.py": "sha256:1379b9641e1102039be7dd4e6b380c01ec6892e16333d9c19d4c531370a489a3"
  "services/api/ingestion/silver/projectors/agent_execution_projector.py": "sha256:b4fe68a9c8ea2faa3e4e2c6ad4b3f2e865d0b15dfe2563efd565bdea86fa06ba"
  "services/api/ingestion/silver/projectors/silver_graph_projector.py": "sha256:1a62d5ff83725287e9f74f3e535961c6803477fc8d1fc2f6813cf2700b97167f"
  "services/api/repositories/repos.py": "sha256:f8487c964200d563bfd258b17742d2f91e1ff779c8db05f8bdcdb558fa7a3ea6"
  "services/api/shared/graph/": "sha256:628d9e6da9ce94bc84df939709615c2cae7791fcb41008e81f8d996be8d79b81"
  "services/api/value/x402/economic_mutations.py": "sha256:bdd180a936e048840636f221fdee3b142c0babab5d8e2bcc59b4a51983198f51"
  "services/api/value/x402/provenance.py": "sha256:fe227df986d4c03f770d97d6236bc4c5c5ee4410db66415dd38b7a697779d556"
  "services/api/workers/profile360_workers/workers.py": "sha256:2e38b6a9e27174adb31de0cc93582d0515fbc8a00c17e0986a9ec0b96de3ade5"
---
# Unified On-Chain Intelligence Graph v0.1.0-alpha.0

## Overview

The Unified On-Chain Intelligence Graph extends the Aether platform with an 8-layer architecture for tracking human, agent, and protocol interactions across Web2, Web3, and autonomous agent workflows.

- **Additive extension** — all 11 ML models/scorers remain unchanged; no retraining required
- **Feature-flagged** — every layer activates independently via environment variables (all default to `false`)
- **Privacy-aware** — consent-aware identity and tenant-scoped graph erasure are implemented; this page does not assert formal compliance or certification
- **Graph-native** — 6 new node types, 19 new edge types layered onto the existing Identity Graph
- **Governed writes** — active on-chain action graph writes use `GraphMutationGateway`; legacy identity resolution graph mutations are retired and the `/v1/resolution/*` routes are removed

> **Infrastructure:** `GraphClient` auto-selects a backend at `connect()`: Neptune (via gremlinpython) when `NEPTUNE_ENDPOINT` is set; in-memory in `AETHER_ENV=local`; otherwise, in a non-local environment with no Neptune endpoint and `GRAPH_BACKEND=postgres` (the staging / production default), the Postgres backend — `_PostgresGraphBackend` over the `graph_vertices` / `graph_edges` tables, whose observable semantics match the in-memory backend. A non-local environment with no usable backend (no Neptune, and no database pool for the declared Postgres backend) still fails closed with `RuntimeError`.

Tenant-scoped erasure is a first-class graph operation. The cleanup path uses
`GraphClient.delete_tenant_data(tenant_id)` and resolves both the canonical
`tenantId` and legacy `tenant_id` spellings. It removes owned vertices plus
tenant-tagged edges (including edges touching a shared endpoint) and fails
closed when the configured graph backend cannot complete the operation; system
vertices and unscoped edges are never selected.

While the global gateway mode is `shadow`, a tenant whose `graph.history_parity`
run passed is written through `enforce` automatically (see
[GRAPH-HISTORY.md](GRAPH-HISTORY.md#parity-and-readiness)).

Vertex writes keep their owner. Every backend (in-memory, Postgres
`ON CONFLICT ... WHERE`, Neptune owner-filtered `upsert_vertex`) and
`GraphMutationGateway.apply` (before any ledger write, in every mode) compare
the stored vertex's tenant with the incoming one: they must be equal, a vertex
with no tenant can only be rewritten by a write naming none, and a vertex whose
`tenantId` and `tenant_id` disagree is rejected. The gateway also refuses a
write made for any scope other than the vertex's owner, so one tenant cannot
rewrite another tenant's vertex even when the owner property is left unchanged.
A refused write raises
`VertexOwnershipError` (a `ConflictError` with the generic `Conflict` text, so
a reused client-chosen id such as an agent id does not reveal that the vertex
exists in another tenant). User vertices written for the legacy profile
endpoint and agent lifecycle events use the tenant-scoped id
`{tenant}:user:{user_id}` (`user_vertex_id`), so the same SDK user id in two
tenants names two vertices. Recommendation evidence vertices derived from names
every tenant shares (`policy:{family}`, `profile360:{entity}`, `graph:{entity}`)
are likewise written as `{tenant}:{id}` (`tenant_vertex_id`); the stored
evidence `source_id` keeps the bare id. Vertices written under the bare ids
before this change are left in place, as are pre-`{tenant}:user:` user
vertices. A recommendation link whose vertex another scope owns is skipped,
logged and counted as `intelligence_graph_vertex_conflict_total`, and the
recommendation's other links are still written. `platform` and `public` vertices
(asset registry `chain:` / `asset:` vertices, card catalog vertices,
derivatives `market_venue:` / `derivative_market:` vertices, interop
topology) can only be created or changed by a write made for that scope; a
tenant writer only adds edges to them. An interop scan writes the topology as
`public` whatever tenant it scans, and a tenant's interop messages only add
that tenant's edges. Interop links a gateway to a `chain:` vertex, or a tenant
message to an interop vertex, only when that vertex exists with its reference
owner (otherwise the edge is skipped and counted as
`interop_chain_link_skipped` / `interop_reference_link_skipped`). Derivatives
account and position projections link to venue and market vertices only once
they exist as `platform` and never to another tenant's account (otherwise the
edge is skipped and counted as `derivatives_graph_link_skipped`). Venue and
market vertices are written only by `make derivatives-registry-graph`
(`value.derivatives.registry_graph`), which projects the venue and market
registry rows as `platform` and rewrites only vertices that are missing or
differ; run it after registry rows are added, since nothing in the application
creates them. On Neptune, `make
graph-platform-owners` (a dry run unless `APPLY=1`) relabels existing `chain:`,
card catalog and derivatives venue/market vertices to the `platform` owner; the Postgres backend is
relabelled by `make tenant-row-keys`. Ledger replay rebuilds state without the
check, since it replays writes that were already accepted.

The same normalization is enforced on graph reads. Traversal entry points
validate the requested anchor before searching, reject an anchor with missing
or foreign ownership, and skip explicitly foreign-tagged edges. Entity and
intelligence routes filter authorized neighbours before applying result limits,
so cross-tenant vertices cannot consume a cap or become a count leak.

## V1 Activation Guide

To enable the Intelligence Graph in staging/production:

```bash
# Enable graph layers (add to .env or deployment config)
IG_AGENT_LAYER=true       # L2: Agent behavioral tracking
IG_COMMERCE_LAYER=true    # L3a: Payment/hire tracking
IG_ONCHAIN_LAYER=true     # L0: On-chain action ingestion
IG_X402_LAYER=true        # L3b: x402 micropayment capture
IG_TRUST_SCORING=true     # Composite trust scoring

# Required infrastructure
NEPTUNE_ENDPOINT=your-neptune-cluster.region.neptune.amazonaws.com
```

## Graph Mutation Path

The active paths enter the canonical mutation gateway before graph projection:

```text
on-chain action route ──> ActionRecorder ─────────┐
Web3 observation route ──> classifier ────────────┼──> MutationIntent
semantic Gold state ────> semantic graph projector ┘         ↓
                                                   GraphMutationGateway
                                                            ↓
                                                        GraphClient
```

The former `services/api/ingestion/lake/graph_mutations.py` job was unused
and has been removed. Its wallet/protocol, social, and governance edges cannot
currently be rebuilt from lake state through that old module. The separate
semantic graph projector remains an active Gold-to-graph path.

Web3 observations provide another graph-building path: `POST
/v1/web3/classify/observation` can request graph construction with
`build_graph: true`,
and the route requires the authenticated tenant's `write` permission before
recording the observation or building graph state. The batch observation and
migration detection write routes enforce the same permission.
The Web3 and cross-domain registries are tenant-owned: a registration or
classification is stored for the calling tenant, reads return that tenant's rows
(plus the platform-seeded chain, protocol, app, token, venue and governance
reference data), and a second tenant cannot overwrite an id the first one owns.
`services/api/graph/web3/classifier.py` sends its vertex and edge
intents through `GraphMutationGateway.apply`. When `tx_hash` is present, its
source event key is chain ID plus transaction hash. `Web3Observation` has no
per-log/event index, so this key identifies a transaction observation, not a
distinct log within that transaction.

Gateway use does not mean all graph writes are currently enforced or ledgered.
In `off` mode the gateway delegates directly to `GraphClient`; `shadow` applies
the projection and attempts a ledger append; `enforce` runs gateway validation
and the ledger-backed write path. Staging runs `shadow` and production `off`.
History semantics, structure-only erasure and parity are described in
[GRAPH-HISTORY.md](GRAPH-HISTORY.md). The graph write-path validator now reports
zero direct writers outside its sanctioned gateway internals. The on-chain
action recorder uses the gateway, and the legacy resolution repository and
engine, with their tenantless mutation methods, have been deleted, and so have
the cluster, merge-approval and batch routes that remained as fail-closed
tombstones. Zero direct writers does not prove
that every gateway caller runs in `enforce` mode or that ledger and projection
writes are atomic.

CSV import is an additional tenant-governed caller of the same gateway. Rights
admission is mandatory before import writes, while graph projection currently
uses shadow mode. An import is not marked committed until each governed graph
mutation has a durable ledger row carrying its `rdec_*` decision reference. If
the shadow projection succeeds but ledger append fails, the import stays failed
and retryable; recovery records a verified same-commit-owned edge without
projecting a duplicate. This recovery contract is specific to the CSV import
caller and does not make other shadow-mode graph writes atomic.

A second, governed mutation path closes the "Gold is computed but never reaches
the graph" gap for semantic intelligence: the **semantic graph projector**
(`services/api/intelligence/semantic_intelligence/graph_projector.py`) reads each tenant's
durable `gold_relationship_semantic_state` projections and writes one directed
`SEMANTIC_RELATES_TO` edge per relationship (`source_ref -> target_ref`) into
the graph **through the canonical `GraphMutationGateway`** — never a direct
graph write. See [Semantic relationship overlay](#semantic-relationship-overlay).

A third, governed path makes **population membership a first-class graph fact**
(population360 P3.1 — `services/api/identity/population/governance.py`): every join/leave is
written as a directed `MEMBER_OF` edge (`entity -> population`) through the same
canonical `GraphMutationGateway`, never a bare table write. The gateway
close-and-appends into the bitemporal ledger, so a membership history is
reconstructable and digest-verifiable like any other canonical fact. The
population-membership table row is only the *materialized current state* the
governed path maintains after a successful edge write.

These membership edges carry the provenance keys now declared on the canonical
optional-edge vocabulary (`shared/graph/edge_properties.py`
`OPTIONAL_EDGE_PROPERTIES`, population360 P3.1):
`membership_state` (`active|left|expired`), `definition_version` (the immutable
population-definition version the membership was computed under),
`membership_basis` (`rule|graph|ml_model|similarity|manual|inferred`),
`population_type` (a `PopulationType` value), and `evidence_refs` (the
`EvidenceRef` ids grounding the fact). A **leave is a state transition — a
governed soft-revoke of the `MEMBER_OF` edge (`edge_expired`) — never a hard
delete**, so the append-only membership and definition ledgers stay intact and
rebuildable. Consent/policy is evaluated at the write boundary itself
(population360 P3.2, server-authoritative `governance.consent.authority`), and a
data-subject erasure runs governed leaves through this same path (see
[DSR Cascade](#dsr-cascade-art-17-erasure)).

Membership joins also carry their **governing rights decision**: the governor
asks the Rights Authority propagation producer
(`services/api/tenancy/rights_authority/propagation.py`) for the
`RightsDecision` authorizing this write into the tenant graph and stamps its
durable `rdec_...` id onto the intent's `rights_decision_ref`, which the
gateway copies onto `MutationRecord.rights_decision_ref` — landing in the
append-only `graph_mutation_ledger.rights_decision_ref` column (additive
alembic migration `20260914_graph_mutation_rights_ref`; the historical
migration is not edited in place). With `RIGHTS_AUTHORITY_ROLLOUT` unset or
`off` (the default) the producer returns before touching the resolver, so
nothing is stamped and the write stays byte-identical to its pre-propagation
behaviour; the ref is `NULL` on every row written outside a rights gate. This
sits *beside*, never above, the consent gate: `assert_membership_allowed`
remains the authority on the member data subject.

A fourth, governed surface carries **canonical location facts as typed graph
edges** (geographic360 G4.2). The location primitive resolves through a single
new authority — `packages/shared/contracts/location-registry.json` +
`shared/geo/models.py` (`LocationFact` with role/precision/coordinates/
provenance; `Place`/`Region`/`Jurisdiction`) — and reaches the graph through
three new evidence-carrying edge kinds classified to the non-canonical
`EXCLUDED` layer (Python-only, like `SEMANTIC_RELATES_TO`; unclassified edges
still error in staging/prod): `LOCATED_AT` (subject -> `REGION`, the resolved
located-at region at declared precision), `OBSERVED_IN` (subject -> `PLACE`, a
single observation at a named venue), and `UNDER_JURISDICTION` (subject ->
`JURISDICTION`, the governing policy scope kept distinct from the observation
that locates a subject). `services/api/graph/geo/location_edges.py` is the one assembly
surface: it fails closed on unknown vocabulary and on a `precise`/`coarse_cell`
claim the fact's evidence cannot support (precision never exceeds evidence),
and emits one edge per resolution target carrying the geographic provenance
keys now declared on the canonical optional-edge vocabulary
(`shared/graph/edge_properties.py` `OPTIONAL_EDGE_PROPERTIES`, geographic360
G4.2): `location_role`, `precision_class` (`country|region|city|coarse_cell|
precise`), `precision_state` (`full|precision_reduced|suppressed` — a downgrade
is always typed, never a silent coarsening), `region_type`, `coarse_cell`, and
the `EvidenceRef`s grounding the fact. Assembly is pure; the governed write
path (consent, vertex materialisation, soft-revoke `edge_expired` leaves) and
the geographic360 projection read land with the ingestion/DSR plane (G4.5).

## Architecture Layers

| Layer | Name | Description | Key Components |
|-------|------|-------------|----------------|
| **L6** | Infrastructure Backbone | Single shared RPC gateway via QuickNode | Multi-chain RPC, x402 payment headers, rate limiting |
| **L0** | On-Chain Action Ingestion | Captures contract deployments, calls, and token transfers | `ActionRecord` schema, chain listener, bytecode indexer |
| **L1** | Human Behavioral | Existing Aether SDK v3.0 event pipeline | `identify()`, `track()`, `page()`, fingerprinting, consent |
| **L2** | Agent Behavioral | Autonomous agent lifecycle tracking | `registerAgent()`, task states, decision logs, ground truth |
| **L3a** | Commerce | Payment tracking, agent hiring, fee analysis | Payment records, hire events, fee elimination reports |
| **L3b** | x402 Interceptor | HTTP 402-based micropayment capture | Payment headers, economic graph edges, per-call cost tracking |
| **L3b+** | x402 Settlement Observation | On-chain verification of reported x402 payments (the former challenge → approval → settlement → entitlement control plane was retired by ADR-012) | `settlement_observer.py`, `VerificationEngine`; historical records in `CommerceStore` |
| **L4** | ML Intelligence | Scoring and anomaly detection | 9 existing models + Trust Score composite + Bytecode Risk scorer |
| **L5** | Unified Graph | Cross-layer relationship store | 18+ vertex types, 48+ edge types, Neptune (gremlinpython), Postgres (`graph_vertices`/`graph_edges`), or in-memory for local dev |

## Relationship Layers

### H2H (Human-to-Human)

This layer existed before the Intelligence Graph and remains unchanged.

- **Vertices:** `User`, `DeviceFingerprint`, `IPAddress`, `Email`, `Phone`, `Wallet`
- **Edges:** `HAS_FINGERPRINT`, `SEEN_FROM_IP`, `HAS_EMAIL`, `HAS_PHONE`, `OWNS_WALLET`
- **ML models used:** Identity Resolution (deterministic + probabilistic), Bot Detection, Intent Prediction

### H2A (Human-to-Agent)

Tracks delegation from humans to autonomous agents and attribution of agent actions back to the launching user.

- **Edges:** `LAUNCHED_BY` (user->agent), `DELEGATES` (user->agent+scope), `INTERACTS_WITH` (user<->agent)
- **Behaviors:** Delegation scope enforcement, reward passthrough to launching user, trust inheritance
- **Attribution:** All agent-generated events carry `originUserId` for analytics rollup

### A2H (Agent-to-Human)

Tracks agent-initiated interactions back to human users — the reverse direction of H2A. While H2A captures human delegation *to* agents, A2H captures agent-initiated contact *back to* humans.

- **Edges:** `NOTIFIES` (agent->user), `RECOMMENDS` (agent->user), `DELIVERS_TO` (agent->user), `ESCALATES_TO` (agent->user)
- **Behaviors:** Notification delivery, proactive recommendations, task result handoff, human-in-the-loop escalation
- **Privacy:** All A2H edges respect the `agent` consent purpose; users can revoke agent notification permissions

### A2A (Agent-to-Agent)

Captures orchestration, hiring, payments, and protocol composition between autonomous agents.

- **Edges:** `HIRED` (agent->agent), `PAYS` (agent->agent+amount), `CONSUMES` (agent->service), `DEPLOYED` (agent->contract), `CALLED` (agent->contract+method)
- **Behaviors:** Multi-hop hiring chains, payment splitting, SLA tracking
- **Protocol composition:** Agents consuming other agents' exposed services via x402 micropayments

> **Social360 relationship-spine additions (M6, flag-gated OFF):** the
> Social360/relationship-fidelity extension registers additional entity↔entity
> social predicate edges on the shared `EdgeType` enum and its relationship-layer
> map (`shared/graph/relationship_layers.py`), classified into the H2H / A2A
> layers above (e.g. `SOCIAL_INTERACTS_WITH`, `SOCIAL_SUBSCRIBES_TO`,
> `MUTUAL_SOCIAL_CONNECTION`, `COLLABORATES_WITH`, `REFERRED_BY` → H2H; the
> aggregate `RECIPROCAL_COMMUNICATION` → A2A). They are distinct from the
> classic edges (`SOCIAL_INTERACTS_WITH` ≠ `INTERACTS_WITH`) and are inert
> taxonomy-level registrations while the Social360 feature flags default OFF.

## Graph Schema

`shared/graph/economic_schema.py` — `EconomicGraphSchema` declares all economic vertex and edge types (PAYMENT_REQUIREMENT, PAYMENT_AUTHORIZATION, SETTLEMENT, ENTITLEMENT, GRANTS_ACCESS_TO, etc.) used by L3b+. `shared/graph/graph_contract.py` — `GraphContract` is the authoritative Python schema registry; it mirrors the TypeScript `graph-contract.ts` and is the single source for vertex/edge type enumerations used by mutation services and tests.

### Node Types (6 new)

| Node Type | Description | Key Properties |
|-----------|-------------|----------------|
| `AGENT` | Autonomous agent instance | `agentId`, `ownerId`, `model`, `version`, `trustScore`, `registeredAt` |
| `SERVICE` | Exposed agent capability | `serviceId`, `agentId`, `endpoint`, `costPerCall`, `protocol` |
| `CONTRACT` | On-chain smart contract | `address`, `chain`, `deployer`, `bytecodeHash`, `riskScore`, `verified` |
| `PROTOCOL` | DeFi/infrastructure protocol | `protocolId`, `name`, `chain`, `tvl`, `category` |
| `PAYMENT` | Payment event (fiat or crypto) | `paymentId`, `from`, `to`, `amount`, `currency`, `method`, `x402` |
| `ACTION_RECORD` | On-chain action log entry | `actionId`, `agentId`, `chain`, `txHash`, `type`, `blockNumber` |

### Edge Types (17 new)

| Category | Edge | From -> To | Properties |
|----------|------|------------|------------|
| **H2A** | `LAUNCHED_BY` | Agent -> User | `timestamp`, `config` |
| **H2A** | `DELEGATES` | User -> Agent | `scope[]`, `expiresAt`, `revoked` |
| **H2A** | `INTERACTS_WITH` | User <-> Agent | `sessionId`, `channel`, `count` |
| **A2H** | `NOTIFIES` | Agent -> User | `content_summary`, `task_id`, `timestamp` |
| **A2H** | `RECOMMENDS` | Agent -> User | `content_summary`, `confidence`, `task_id` |
| **A2H** | `DELIVERS_TO` | Agent -> User | `task_id`, `content_summary`, `confidence` |
| **A2H** | `ESCALATES_TO` | Agent -> User | `task_id`, `content_summary`, `urgency` |
| **Economic** | `HIRED` | Agent -> Agent | `taskId`, `terms`, `sla` |
| **Economic** | `PAYS` | Agent/User -> Agent/User | `paymentId`, `amount`, `currency` |
| **Economic** | `CONSUMES` | Agent -> Service | `callCount`, `totalCost`, `lastCalledAt` |
| **Economic** | `EARNS_FROM` | Agent -> Service | `revenue`, `period` |
| **Protocol** | `DEPLOYED` | Agent -> Contract | `txHash`, `chain`, `blockNumber` |
| **Protocol** | `CALLED` | Agent -> Contract | `method`, `args_hash`, `txHash` |
| **Protocol** | `USES_PROTOCOL` | Agent -> Protocol | `frequency`, `volume` |
| **Action** | `PRODUCED` | Agent -> ActionRecord | `taskId`, `confidence` |
| **Action** | `REFERENCES` | ActionRecord -> Contract | `relationship` |
| **Action** | `TRIGGERED_BY` | ActionRecord -> ActionRecord | `causalChain`, `depth` |

## ML Intelligence (No Model Changes)

### Trust Score Composite

A weighted composite derived entirely from existing model outputs. No new model training required.

| Component | Weight | Source |
|-----------|--------|--------|
| Transaction Score | 40% | Existing Anomaly Detection + Fraud Engine signals |
| Identity Score | 35% | Existing Identity Resolution confidence + Bot Detection inverse |
| Behavioral Score | 25% | Existing Intent Prediction + Session Scoring heuristics |

**Output:** `trustScore` float `0.0 - 1.0`, written to `AGENT` node on every task completion.

### Bytecode Risk Scorer

Rule-based static analysis (not ML). Scores contract bytecode against 10 known risk patterns.

| Pattern | Weight | Description |
|---------|--------|-------------|
| `SELFDESTRUCT` opcode | 0.15 | Contract can destroy itself |
| `DELEGATECALL` to variable | 0.15 | Proxy pattern — upgrade risk |
| Unverified source | 0.10 | No verified source on block explorer |
| High `SSTORE` density | 0.10 | Excessive state manipulation |
| Flash loan callbacks | 0.10 | Reentrancy/manipulation risk |
| Token approval to EOA | 0.10 | Drain risk via unlimited approvals |
| Missing access control | 0.10 | Privileged functions callable by anyone |
| Unusual token minting | 0.08 | Unbounded or hidden mint functions |
| Hardcoded addresses | 0.07 | Centralization or backdoor risk |
| Short deployment age | 0.05 | Contract deployed < 24h ago |

**Output:** `riskScore` float `0.0 - 1.0`, written to `CONTRACT` node on ingestion.

### Anomaly Detection Extension

6 new feature columns appended to the existing `IsolationForest` + `Autoencoder` pipeline input. No model architecture changes — the existing models accept variable-width feature vectors.

New columns: `agent_task_frequency`, `avg_confidence_delta`, `hiring_depth`, `x402_spend_rate`, `contract_deploy_rate`, `cross_agent_payment_volume`

## API Endpoints

### Commerce Service (L3a)

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/v1/commerce/payments` | Record a payment event between any two participants |
| `POST` | `/v1/commerce/hires` | Record an agent hiring another agent for a task |
| `GET` | `/v1/commerce/fees/report` | Aggregate fee analysis across the caller's tenant's payments for a time range |
| `GET` | `/v1/commerce/agent/{id}/spend` | Total spend breakdown for a specific agent, from the caller's tenant's payments |

### On-Chain Service (L0)

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/v1/onchain/actions` | Submit an `ActionRecord` for chain activity |
| `GET` | `/v1/onchain/actions/{agent_id}` | Retrieve all action records for an agent |
| `GET` | `/v1/onchain/contracts/{address}` | Tenant-scoped contract metadata + bytecode risk score; optional `chain_id` resolves cross-chain address ambiguity |
| `POST` | `/v1/onchain/listener/configure` | Configure chain listener filters per project (platform operator) |

### x402 Service (L3b)

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/v1/x402/capture` | Capture an x402 payment header from an HTTP exchange |
| `GET` | `/v1/x402/graph` | Retrieve the economic graph of x402 payment flows |
| `GET` | `/v1/x402/agent/{id}` | x402 payment history and service consumption for an agent |

### Operational Intelligence / Graph Traversal (v8.8.0)

Full graph traversal, path-finding, and overlay services via `GraphTraversalEngine` in `shared/graph/traversal.py`. The in-memory (local), Postgres, and Neptune (staging/production) backends use identical interfaces.

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/v1/graph/traverse` | BFS traversal from a root vertex — depth, edge-type, and tenant-scope filters |
| `POST` | `/v1/graph/path` | Shortest-path (Dijkstra) between two vertices |
| `POST` | `/v1/graph/temporal` | Temporal BFS — traverse edges created within a time window |

The start, `from`/`to` and anchor vertices of `traverse`, `path` and `temporal` are fetched with `get_vertex_for_tenant`: an id outside the request's tenant comes back as a bare placeholder node, never with the other tenant's properties.
| `POST` | `/v1/graph/overlay` | Fetch all vertices matching type/tenant predicates (uses `get_all_vertices()`) |
| `POST` | `/v1/graph/filter` | Filter vertices by risk level, relationship type, or property predicate |
| `GET` | `/v1/graph/contracts` | List smart-contract vertices visible in the tenant's graph |

### Path Intelligence (Phase 20)

Canonical ordered-path types, path scoring, stronger algorithms, and dedicated path API surface. See [`docs/architecture/CANONICAL-PATH-INTELLIGENCE.md`](./CANONICAL-PATH-INTELLIGENCE.md) and [`docs/architecture/MULTI-HOP-TRAVERSAL.md`](./MULTI-HOP-TRAVERSAL.md) for full details.

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/v1/graph/paths` | PathQuery → RelationshipPath[] — supports shortest, strongest, k_shortest, temporal, attribution, decision_outcome, multi_source, evidence modes |
| `POST` | `/v1/graph/paths/expand` | Expand a single node one hop in any direction |
| `POST` | `/v1/graph/paths/explain` | Generate human-readable narrative for a path (why_connected, hop_narrative, causal_language_allowed) |
| `POST` | `/v1/graph/paths/jobs` | Submit deep traversal as async job when max_depth > 6 or node budget > 500 |
| `GET` | `/v1/graph/paths/jobs/{id}` | Poll deep traversal job status and partial_path_ids |
| `POST` | `/v1/graph/snapshots` | Persist a TraversalSnapshot (path_ids + node_ids + edge_ids + digest) |
| `GET` | `/v1/graph/snapshots/{id}` | Retrieve a snapshot — fail-closed tenant ownership check |
| `POST` | `/v1/graph/snapshots/{id}/compare` | Diff two snapshots: added/removed node and edge IDs |
| `POST` | `/v1/graph/reconcile` | Operator-only: run silver reconciliation worker (read-only report) |

Temporal path mode is target-aware: with `as_of` and a target anchor it
reconstructs the shortest path whose vertices and edges are valid at that
instant, preserving source-to-target ordering and tenant/direction filters.
An invalid or disconnected target returns no path. Synchronous shortest and
K-shortest searches treat `max_depth` as a total hop budget, including Yen
spur prefixes; equal-cost alternatives are ordered with a stable tie-breaker.

### Agent Extensions

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/v1/agent/register` | Register a new agent with owner, model, and capabilities |
| `POST` | `/v1/agent/tasks/{id}/lifecycle` | Update task state (`started`, `paused`, `completed`, `failed`) |
| `POST` | `/v1/agent/tasks/{id}/decision` | Log an agent decision with reasoning and confidence |
| `POST` | `/v1/agent/tasks/{id}/feedback` | Submit ground truth feedback and compute `confidence_delta` |
| `GET` | `/v1/agent/{id}/graph` | Subgraph for an agent within the caller's tenant (404 unless the agent's vertex belongs to it; neighbours tagged with another tenant, or with none, are omitted) |
| `GET` | `/v1/agent/{id}/trust` | Current trust score with component breakdown (404 unless the agent's vertex belongs to the caller's tenant) |
| `POST` | `/v1/agent/{id}/a2h` | Record an agent-to-human interaction (notification, recommendation, delivery, escalation) |

## Configuration

### Feature Flags

All flags default to `false`. Enable progressively per layer.

| Environment Variable | Layer | Description |
|---------------------|-------|-------------|
| `IG_AGENT_LAYER` | L2 | Enable agent registration and task lifecycle tracking |
| `IG_COMMERCE_LAYER` | L3a | Enable payment and hiring event capture |
| `IG_X402_LAYER` | L3b | Enable x402 HTTP payment header interception |
| `IG_ONCHAIN_LAYER` | L0 | Enable on-chain action ingestion and chain listener |
| `IG_TRUST_SCORING` | L4 | Enable Trust Score composite computation |

### QuickNode Config

| Variable | Description | Default |
|----------|-------------|---------|
| `QUICKNODE_API_KEY` | QuickNode API authentication key | — |
| `QUICKNODE_ENDPOINT` | Base URL for QuickNode RPC gateway | — |
| `QUICKNODE_X402_ENABLED` | Enable x402 payment headers on RPC calls | `false` |
| `QUICKNODE_MAX_RPS` | Rate limit for RPC requests per second | `50` |

## Compliance

### Consent Purposes

5 total consent purposes presented in the SDK consent banner:

| Purpose | Status | Description |
|---------|--------|-------------|
| `analytics` | Existing | Web2 behavioral tracking |
| `marketing` | Existing | Campaign attribution and retargeting |
| `web3` | Existing | Wallet detection and transaction tracking |
| `agent` | **New** | Agent behavioral tracking and delegation |
| `commerce` | **New** | Payment capture and economic graph |

### DSR Cascade (Art. 17 Erasure)

When a Data Subject Request is received:

- `AGENT` vertices owned by the user: **deleted** (along with all edges)
- `PAYMENT` vertices involving the user: **deleted**
- `ACTION_RECORD` vertices produced by user-owned agents: **deleted**
- `CONTRACT` vertices: **pseudonymized** (deployer field hashed; on-chain data is immutable)
- Population memberships: **governed leave, not delete** — every active
  `MEMBER_OF` edge is soft-revoked (`edge_expired`) via
  `PopulationMembershipGovernor.remove_membership`, the membership row
  transitions to `left`, and each affected population's `member_count` is
  recomputed (population360 P3.3, `services/api/governance/consent/erasure_jobs.py::_erase_population_plane`).
  The erasure marks the three population dsr_propagation components
  (`population_memberships` / `population_snapshots` / `populations`) with real
  receipts — only memberships carry subject identity; snapshots and population
  objects are tenant artifacts and report honest zero rows.
- All existing H2H vertices: handled by existing DSR cascade (unchanged)

### Audit Actions (14 new)

`AGENT_REGISTERED`, `AGENT_TASK_STARTED`, `AGENT_TASK_COMPLETED`, `AGENT_DECISION_LOGGED`, `AGENT_FEEDBACK_RECEIVED`, `AGENT_NOTIFICATION_SENT`, `AGENT_RECOMMENDATION_MADE`, `AGENT_RESULT_DELIVERED`, `AGENT_ESCALATION_RAISED`, `PAYMENT_RECORDED`, `HIRE_RECORDED`, `CONTRACT_INGESTED`, `BYTECODE_SCORED`, `X402_CAPTURED`

### ROPA Processing Activities (3 new)

1. **Agent Behavioral Processing** — collection and analysis of autonomous agent task data for trust scoring
2. **Commerce Graph Processing** — recording and aggregation of payment events between humans and agents
3. **On-Chain Action Processing** — ingestion and risk scoring of smart contract deployments and calls

## Event Flow — Agent Task Lifecycle

Complete flow for an agent executing a task with chain interaction:

```
1. User launches agent
   SDK: registerAgent({ model, capabilities })
   Graph: AGENT node created + LAUNCHED_BY edge to User

2. Agent starts task
   API: POST /v1/agent/tasks/{id}/lifecycle { state: "started" }
   Graph: state_snapshot stored
   Event: AGENT_TASK_STARTED -> Unified Pipeline

3. Agent needs chain data
   RPC: x402-enabled request through QuickNode gateway (L6)
   Graph: CONSUMES edge to SERVICE, PAYMENT node for micropayment

4. Agent deploys contract
   API: POST /v1/onchain/actions { agent_id, action_type: "DEPLOY", chain_id, tx_hash, contract_address, bytecode_hash }
   Graph: ACTION_RECORD node + DEPLOYED edge to new CONTRACT node
   ML: Bytecode Risk Scorer runs -> riskScore written to CONTRACT

5. Agent hires specialist agent
   API: POST /v1/commerce/hires { hiredAgentId, terms }
   Graph: HIRED edge + PAYS edge + x402 payment captured
   Event: HIRE_RECORDED audit action

6. Task completes
   API: POST /v1/agent/tasks/{id}/lifecycle { state: "completed", confidence: 0.92 }
   Graph: Trust Score recomputed from 3 components
   Event: AGENT_TASK_COMPLETED -> Unified Pipeline

7. Ground truth feedback
   API: POST /v1/agent/tasks/{id}/feedback { groundTruth, rating }
   ML: confidence_delta = actual - predicted -> stored on AGENT node
   Event: AGENT_FEEDBACK_RECEIVED audit action

8. Unified Pipeline processing
   All events -> ClickHouse (columnar analytics)
             -> Graph DB (relationship queries)
             -> ML Pipeline (anomaly detection with 6 new features)
             -> WebSocket (real-time dashboard updates)
```

## Security Hardening (v8.1.0)

### Authentication & Authorization

- All IG endpoints are **feature-flagged** — each route checks its corresponding `IntelligenceGraphConfig` flag before execution
- All fraud service endpoints now require tenant-scoped permission checks (`fraud:evaluate`, `fraud:read`, `admin`)
- API key stubs are restricted to `LOCAL` environment only; non-local environments reject stub keys
- JWT secret validation enforced at startup — `RuntimeError` raised if default secret used in non-local environments

### Tenant Isolation

All in-memory stores are tenant-scoped:
- Agent registry keys: `f"{tenant_id}:{agent_id}"`
- x402 economic graph nodes: `f"{tenant_id}:{agent_id}"`
- Commerce service: all query methods accept and filter by `tenant_id`
- Lifecycle events and feedback records carry `tenant_id` from request context

### Input Validation

- **x402 headers:** 8KB size limit, amount validation (non-negative numeric), malformed non-JSON rejection
- **RPC gateway:** JSON-RPC method allowlists restrict reads to curated EVM/Solana methods. Sui transaction verification uses a fixed read-only GraphQL query against the tenant-configured endpoint, validates the registered network identifier, digest, sender and execution result, and does not mark settlement.
- **Gremlin queries:** Escape regex expanded to include `"`, `` ` ``, and `;` to prevent injection
- **Middleware:** `Content-Length` parsing handles malformed values gracefully

### Error Handling

- x402 capture persists transactions before event publishing; publish failures are logged but don't block capture
- Historical v8.1 behavior: the on-chain action recorder caught graph failures and retained local action records. The current recorder submits tenant-scoped mutation intents through `GraphMutationGateway`; this historical note does not describe current failure handling.
- `EventConsumer` retry uses bounded loop instead of recursive calls to prevent stack overflow
- SDK 429 retry respects `maxRetries` bound instead of infinite recursion

## Diagnostics Service (v8.1.0)

Centralized error tracking with automatic classification, circuit breakers, and health monitoring.

### Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/v1/diagnostics/health` | Quick health status (healthy/degraded/critical) |
| `GET` | `/v1/diagnostics/errors` | List tracked errors with filters (service, category, severity) |
| `GET` | `/v1/diagnostics/report` | Full diagnostics report with breakdowns and top offenders |
| `POST` | `/v1/diagnostics/errors/{fingerprint}/resolve` | Mark an error as resolved |
| `POST` | `/v1/diagnostics/errors/{fingerprint}/suppress` | Suppress alerts for a known error |
| `GET` | `/v1/diagnostics/circuit-breakers` | List all circuit breaker states |

These endpoints report platform-wide state, so they admit only platform
operators (see [Access Control](ACCESS-CONTROL.md#platform-operators)).

### Error Classification

13 categories: `RACE_CONDITION`, `SECURITY`, `DATA_INTEGRITY`, `GRAPH_MUTATION`, `EVENT_PIPELINE`, `AUTH`, `RATE_LIMITING`, `VALIDATION`, `TIMEOUT`, `DEPENDENCY`, `MEMORY`, `CONFIGURATION`, `UNKNOWN`

5 severity levels: `CRITICAL`, `HIGH`, `MEDIUM`, `LOW`, `WARNING`

### Circuit Breaker

Per-operation circuit breaker prevents cascading failures:
- **Closed** (normal) → opens after 5 consecutive failures
- **Open** (blocking) → rejects all calls for 30 seconds
- **Half-open** (testing) → allows one call through to test recovery

---

## L3b+ Control Plane — Commerce Graph Additions (v8.9.0)

The x402 Commerce Control Plane (L3b+) extends the Intelligence Graph with
vertices and edges that represent the full payment lifecycle. All additions
are written deterministically from the control plane; the graph is fully
rebuildable from Silver lake tables.

### New Vertex Types

| Vertex | Description | Tenant scope | DSR |
|---|---|---|---|
| `PAYMENT_REQUIREMENT` | HTTP 402 challenge issued for a protected resource | prefixed | pseudonymize |
| `PAYMENT_AUTHORIZATION` | Authorization granted after approval decision | prefixed | pseudonymize |
| `PAYMENT_RECEIPT` | On-chain receipt after verification | prefixed | retain (financial) |
| `SETTLEMENT` | Settlement FSM record (pending → settled/failed/disputed) | prefixed | retain |
| `ENTITLEMENT` | Access entitlement minted after settlement | prefixed | pseudonymize |
| `ACCESS_GRANT` | Final access grant record | prefixed | pseudonymize |
| `FULFILLMENT` | Fulfillment record (latency, status) | prefixed | pseudonymize |
| `APPROVAL_REQUEST` | Approval request in the approval queue | prefixed | pseudonymize |
| `APPROVAL_DECISION` | Approver's decision (approve/reject/escalate) | prefixed | pseudonymize |
| `POLICY_DECISION` | Policy engine evaluation result | prefixed | retain |
| `FACILITATOR` | Payment facilitator (Circle, Aether Local, etc.) | global | N/A |
| `STABLECOIN_ASSET` | Stablecoin asset + network (USDC/Base, USDC/Solana) | global | N/A |
| `PRICE_POLICY` | Pricing policy bound to a protected resource | per-tenant | N/A |
| `BUDGET_POLICY` | Per-agent/cluster budget constraint | per-tenant | N/A |
| `TREASURY` | Tenant treasury balance and runway | per-tenant | N/A |
| `SERVICE_PLAN` | Subscription plan definition | per-tenant | N/A |
| `PAYMENT_ROUTE` | Routing decision (facilitator + chain selected) | per-tenant | N/A |
| `ECONOMIC_CLUSTER` | Analytics cluster grouping agents by spend pattern | per-tenant | pseudonymize |

All tenant-prefixed vertices use `{tenant_id}:{vertex_id}` keys consistent with
the existing `X402EconomicGraph` pattern.

### New Edge Types

| Edge | From → To | Key Properties |
|---|---|---|
| `REQUIRES_PAYMENT` | ProtectedResource → PAYMENT_REQUIREMENT | amount_usd, chain, asset |
| `AUTHORIZED_BY` | PAYMENT_REQUIREMENT → PAYMENT_AUTHORIZATION | decided_at |
| `VERIFIED_BY` | PAYMENT_AUTHORIZATION → FACILITATOR | tx_hash, verified_at |
| `SETTLED_BY` | PAYMENT_RECEIPT → SETTLEMENT | state, retries |
| `GRANTS_ACCESS_TO` | ENTITLEMENT → ProtectedResource | scope, expires_at |
| `FULFILLED_BY` | ACCESS_GRANT → FULFILLMENT | latency_ms, status |
| `FUNDED_BY` | PAYMENT_AUTHORIZATION → TREASURY | amount_usd |
| `ACCEPTS_ASSET` | ProtectedResource → STABLECOIN_ASSET | priority |
| `GUARDED_BY_POLICY` | ProtectedResource → PRICE_POLICY/BUDGET_POLICY | active |
| `ROUTES_VIA` | PAYMENT_AUTHORIZATION → PAYMENT_ROUTE | facilitator_id |
| `REUSES_ENTITLEMENT` | AGENT → ENTITLEMENT | count, last_used |
| `RETRIED_AS` | SETTLEMENT → SETTLEMENT | reason, attempt |
| `ESCALATES_PAYMENT_TO` | APPROVAL_REQUEST → USER | reason |
| `APPROVED_BY` | APPROVAL_DECISION → USER | role |
| `GOVERNED_BY` | TENANT/AGENT → POLICY_DECISION | context |
| `CONSTRAINED_BY` | AGENT/USER → BUDGET_POLICY | role |
| `SUBSCRIBES_TO` | USER/AGENT → SERVICE_PLAN | started_at, expires_at |

### Graph Query Purposes (L3b+)

| Query | Readers | Purpose |
|---|---|---|
| `trace_payment_lifecycle(challenge_id)` | Kyber Noesis, Review | Full lifecycle trace |
| `agent_entitlements(agent_id)` | Kyber Entities, SDK preflight | Active entitlements |
| `service_revenue(service_id, window)` | Kyber Mission | Revenue rollup |
| `cluster_spend(cluster_id)` | Kyber Entities, Diagnostics | Anomaly detection |
| `policy_chain(resource_id)` | Kyber explainability | Which policies fire |
| `facilitator_performance(facilitator_id)` | Kyber Command, Diagnostics | Reliability |
| `approval_backlog(tenant_id)` | Kyber Mission | Queue depth + latency |

### L3b+ API Extensions

| Method | Path | Description |
|---|---|---|
| `POST` | `/v1/x402/challenge` | Issue PAYMENT-REQUIRED for a protected resource |
| `POST` | `/v1/x402/verify` | Submit PaymentProof → receipt |
| `POST` | `/v1/x402/settle` | Trigger settlement FSM |
| `GET` | `/v1/x402/settlements/{id}` | Settlement state |
| `GET` | `/v1/x402/explain/{challenge_id}` | Full lifecycle trace |
| `GET` | `/v1/intelligence/commerce/lifecycle/{challenge_id}` | Commerce lifecycle trace (Intelligence service) |
| `GET` | `/v1/analytics/commerce/kpi` | Commerce KPI dashboard |

### Rebuildability

All L3b+ graph state is rebuildable from Silver lake tables:
- `settlement_events` → `SETTLEMENT` vertices + `SETTLED_BY` edges
- `payment_intents` → `PAYMENT_REQUIREMENT` vertices
- `approval_requests` → `APPROVAL_REQUEST` + `APPROVAL_DECISION` vertices
- `entitlements` → `ENTITLEMENT` vertices + `GRANTS_ACCESS_TO` edges

Trigger a rebuild via the existing lake-to-graph pipeline:
```python
await economic_graph.snapshot_to_graph(tenant_id)
```

---

## Universal Intelligence Graph (v8.10.0)

The Universal Intelligence Graph extends the base graph with production-grade query infrastructure, universal envelopes, Cluster360, semantic zoom, bitemporal replay, historical comparison, Kyber fleet graph, and a boolean filter language.

See `docs/reference/source-of-truth/UNIVERSAL_GRAPH_CONTRACT.md` for the full contract reference.
See `docs/architecture/UNIVERSAL_GRAPH_ARCHITECTURE.md` for system architecture.
See `docs/reference/security/UNIVERSAL_GRAPH_SECURITY_MODEL.md` for the security model.
See `docs/operations/UNIVERSAL_GRAPH_RUNBOOK.md` for operational procedures.

### Universal Query API (v8.10.0)

New routes added to `services/api/graph/operational_intelligence/routes.py`:

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/v1/graph/query` | Universal query — BFS + boolean filter + overlays + temporal + cursor pagination |
| `POST` | `/v1/graph/facets` | Compute facet counts for a filter (node types, risk tiers, geography, etc.) |
| `POST` | `/v1/graph/compare` | Historical comparison — diff between two point-in-time snapshots |
| `POST` | `/v1/graph/replay` | Server-backed point-in-time replay (changes result set, not just labels) |
| `POST` | `/v1/graph/explain` | Query plan explanation with budget projection |
| `POST` | `/v1/graph/export` | Async export job (returns job_id; Celery-backed when `IG_EXPORT_JOBS=true`) |
| `POST` | `/v1/graph/flow` | Flow-of-funds trace via PAYS_FOR/TRANSFERS_TO/SETTLED_VIA edges |
| `GET` | `/v1/graph/capabilities` | Advertise supported operators, overlays, node types, edge types |
| `GET` | `/v1/graph/export/{job_id}` | Check export job status + download URL when complete |

### Boolean Filter Language

`POST /v1/graph/query` and `POST /v1/graph/facets` accept a structured `filter` field:

```json
{
  "filter": {
    "logic": "AND",
    "expressions": [
      {"field": "lifecycle_state", "op": "eq", "value": "active"},
      {"field": "risk_score", "op": "gt", "value": 0.7},
      {
        "logic": "OR",
        "expressions": [
          {"field": "vertex_type", "op": "eq", "value": "human"},
          {"field": "vertex_type", "op": "eq", "value": "agent"}
        ]
      }
    ]
  }
}
```

Supported operators: `eq`, `neq`, `gt`, `gte`, `lt`, `lte`, `in`, `not_in`, `exists`, `not_exists`, `contains`, `starts_with`, `between`, `relative_time`, `threshold`. Unknown operators return HTTP 400.

### Universal Envelopes

Every graph vertex and edge carries typed sub-objects:

| Envelope | Key Fields |
|----------|-----------|
| `TemporalEnvelope` | `valid_from`, `valid_to`, `recorded_at`, `superseded_at`, `lifecycle_state` |
| `ProvenanceEnvelope` | `source_system`, `observation_class`, `model_id`, `quality_score`, `evidence_refs` |
| `RiskEnvelope` | `risk_score`, `severity`, `confidence`, `reason_codes`, `alert_state` |
| `EconomicEnvelope` | `amount`, `currency`, `direction`, `rail`, `attribution_share` |
| `GovernanceEnvelope` | `tenant_id`, `consent_state`, `activation_eligible`, `jurisdiction` |
| `IdentityEnvelope` | `canonical_entity_id`, `cluster_memberships`, `resolution_state` |
| `OutcomeEnvelope` | `intended_outcome`, `observed_outcome`, `result_state`, `value` |

### Overlays

`POST /v1/graph/query` with `include_overlays: ["risk", "economic", "campaign", "geography", "consent", "confidence", "fraud", "agent"]` appends overlay data per node in the result. The `geography` overlay counts node `country`/`region` properties and says so: its `location_basis` is `graph_node_property` with unknown roles, so it is not comparable with Geographic360 or the place dashboard, which read canonical location facts.

### Semantic relationship overlay

The semantic-intelligence relationship Gold is projected into the graph as
governed `SEMANTIC_RELATES_TO` edges (directed `source_ref -> target_ref`) by
the **semantic graph projector**:

- **Scheduled worker** — WorkerSpec `semantic_graph_projector` (role
  `semantic-worker`), gated on `SEMANTIC_GRAPH_PROJECTOR_ENABLED` (default
  `false`, matching the graph layers' default-off posture); pass interval
  `SEMANTIC_GRAPH_PROJECTOR_INTERVAL_S` (default 6h).
- **Source** — durable `gold_relationship_semantic_state` rows read per tenant
  (`SemanticFactRepository`); on the in-memory local store there are no rows, so
  a pass is a no-op.
- **Governed write path** — every edge flows through the canonical
  `GraphMutationGateway` with an `edge_intent` (`operation=edge_created`,
  `actor_kind=system`, `causality_class=observed_sequence`), never a direct
  graph write. The gateway's mode (`off` / `shadow` / `enforce`, from
  `settings.temporal_observatory.mutation_gateway_mode`) decides whether the
  mutation is also recorded in the append-only ledger.
- **Relationship layer** — `SEMANTIC_RELATES_TO` is mapped to the `EXCLUDED`
  layer (a derived analytics overlay, not a human/agent interaction), so
  enforce-mode validation does not require a consent purpose.
- **Idempotent and tenant-scoped** — an edge already present for `(tenant,
  source, target)` is skipped, so repeated sweeps never duplicate; every edge
  carries the tenant on both `tenantId` and `tenant_id` properties, so one
  tenant's projection never matches another's edge.
- **Read-back** — `POST /v1/graph/semantic-overlay` returns the overlay's
  `edge_overlays` from durable Gold directly (`list_relationship_edges`), so the
  overlay is honest whether or not the projector has run; a subject filter
  restricts the edges to those touching the subject.

### Cluster360

Full Cluster360 surface available at `/clusters/:clusterId` in Aether. API routes:

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/v1/clusters` | The tenant's clusters; `meta.partial` is true when one cluster type has more than the 5,000 read at once |
| `GET` | `/v1/clusters/{cluster_id}` | Full cluster record with all 25 standard fields |
| `GET` | `/v1/clusters/{cluster_id}/members` | Paginated member list, read from the cluster's own edges |
| `GET` | `/v1/clusters/{cluster_id}/timeline` | Merge/split/growth events |
| `GET` | `/v1/clusters/{cluster_id}/graph` | Cluster subgraph |
| `GET` | `/v1/clusters/{cluster_id}/economic` | Economic summary |
| `GET` | `/v1/clusters/{cluster_id}/risk` | Risk summary + evidence |
| `GET` | `/v1/clusters/{cluster_id}/geography` | Geographic distribution: each member once, at its Geographic360 primary place (or only a requested `role`/`perspective`), with `location_basis` |

Supported cluster types: `identity`, `household`, `org`, `device`, `behavioral`, `geographic`, `economic_segment`, `campaign_cohort`, `journey`, `fraud_network`, `risk`, `dormant`, `reactivated`, `unresolved`, `wallet`.

### Semantic Zoom

Graph queries support server-backed macro→micro transitions:

- **Macro (zoom out):** `depth=0, include_clusters=true` returns `ClusterNode` aggregates (member_count, risk_score, cluster_type) without expanding individual nodes.
- **Expand (zoom in):** `anchors=[cluster_id], depth=1` expands a specific cluster into its member nodes.

Controlled by `IG_SEMANTIC_ZOOM` feature flag.

### Bitemporal Replay and Comparison

**Replay** — `POST /v1/graph/replay` with `as_of: "2026-01-01T00:00:00Z"` returns the graph as it existed at that point in time. Replay is a **knowledge-time** reconstruction (the `graph_history_replay` authority, temporal360 T2.1): the append-only mutation ledger is replayed as of τ (rows with `recorded_at <= τ`, applied in ledger insertion order — never re-sorted by wall-clock), rebuilding the vertices/edges Aether actually had at τ (`KNOWN_THEN`). The reconstruction is digest-verifiable (the same prefix always yields the same sha256) and strictly read-side — it never writes canonical state. Late-arriving rows recorded at `recorded_at <= τ` but appended later are honored idempotently; erased subjects stay terminal-tombstoned (never resurrected, so a KNOWN_THEN answer before an erasure remains a faithful audit record). Revoked edges remain in the canonical edge list flagged `revoked: true` — live reads filter them while the replay keeps the full audit trail intact. The result set is materially different (different nodes, different edges) — not just a timestamp label change.

**Comparison** — `POST /v1/graph/compare` with `as_of` and `compare_to` returns:
- `added_nodes` — nodes that appeared between the two snapshots
- `removed_nodes` — nodes that disappeared
- `changed_nodes` — nodes whose properties changed
- `added_edges` / `removed_edges` / `changed_edges` — same for edges

All nodes and edges carry `valid_from`/`valid_to`/`recorded_at`/`superseded_at` bitemporal fields.

### Kyber Fleet Graph and Operator Access

Available at `/noesis/fleet` in the Kyber console. Controlled by `IG_FLEET_GRAPH` feature flag.

**Fleet graph** shows the platform universe: tenant operational envelopes connected to their SDK, connector, pipeline, and model nodes.

**Tenant portfolio table** — all tenants × (graph_size, event_throughput, freshness, sdk_health, connector_health, fraud_volume, query_latency).

**Privileged operator entry** — Kyber operators call `POST /v1/kyber/operator/tenant-entry` with `access_reason` and `purpose`. An immutable audit record is created. An "OPERATOR SESSION ACTIVE — all actions audited" banner is shown. Exit via `DELETE /v1/kyber/operator/tenant-entry`.

### ObservationClass Visual Treatment

Aether graph nodes are styled based on `observation_class`:

| Class | Visual | Meaning |
|-------|--------|---------|
| `observed` | Solid border | Directly measured |
| `deterministic` | Solid border (dimmed) | Rule-resolved |
| `probabilistic` | Dashed border | ML confidence |
| `predicted` | Dotted border + future label | Model prediction |
| `derived` | Semi-transparent | Computed |
| `manually_asserted` | Solid + annotation icon | Human-annotated |

Predicted nodes must never render with the same visual weight as observed nodes.

## Agent financial activity in the Economic overlay

Aether groups agent observations by provider, activity, rail and recognized
network within a tenant. Select **Economic** to distinguish wallets, rails
and cards, x402, perpetuals, markets, blockchain sources and MCP tools.
The legend counts visible nodes. Open a financial activity node to inspect
the source, rail and network. One node can represent many records, so these
counts cannot measure transaction volume or settled value.

The financial investigation panel uses the same tenant series IDs as
the projector. It attaches temporary evidence labels to visible series.
Receipt lineage follows explicit earlier observations with shared actors.
A comparison highlights overlapping instruments or providers without
creating persistent identity, authority or ownership edges.

The [MCP feed reader](../product/public/developers/mcp-feeds.md) groups reports
by source, integration, activity and configured dimensions. A feed links
to its MCP server. Explicitly mapped subjects can link to the feed through
`ENRICHED_BY`. Those links describe context only. The inspector shows
timestamped values for opt-in public samples, including market and DeFi
data. Sequential backfills preserve newer samples.
The inspector can retrieve one report and its explicit predecessor. A
series aggregates activity from multiple subjects. Only the selected
report identifies which roles occurred together. A matching dated
delegation is separate evidence and grants no action authority. The delegation
read compares a reported action with the recorded grant and answers inside,
outside or unknown.

## External agent execution evidence

The external-agent observation path adds tenant-scoped `AgentExecutionRun`
vertices linked to registered deployments, task references, and outcome
references. Source-reported task actions, tool calls, triggers, policy decisions,
and delegation references are represented as bounded `ActionRecord` and
`DecisionRecord` evidence connected to the run. These records preserve event
IDs and observed times so graph traversal can show the reported sequence.

Deployment source identity is linked to a canonical Agent only through the
explicit tenant-admin binding authority, keyed by tenant, source namespace, and
source agent reference. Missing, ambiguous, stale, or cross-tenant bindings
fail closed. This is a separate audited relationship and does not enable
automatic identity merging. The source event and run explanation remain
evidence, not a claim about hidden model reasoning or a guarantee that a
reported policy was enforced.

An exact same-tenant payment-intent or settlement-event reference can add an
`EXCLUDED` `CORRELATED_WITH_ECONOMIC_RECORD` edge when the record has
server-authoritative x402 provenance and its agent reference matches the
validated deployment. A source delegation reference can link an action to an
exact same-tenant canonical Delegation. The target source reference uses the
explicit `delegated_to_namespace`; no actor-namespace fallback is used. Where
explicit actor and target bindings resolve, the backend evaluates the delegation record's endpoints,
status, effective/revocation window, action, resource, and supported amount
limit at the source-reported event time. The separate evaluation is
`within_scope`, `out_of_scope`, or `indeterminate`; source-supplied action,
resource, and event time remain claims. It does not establish execution. In
the absence of a server-owned execution receipt, occurrence remains
`source_reported` and unverified. Canonical `DELEGATES`, `GRANTED_BY`, and
`GRANTED_TO` relationships continue to come from delegation authority records.

### Cross-role correlation edges

The agent correlation runtime (`services/api/actions/agent_correlation/`)
joins observations from different source roles: an agent's task, its tool
call, the system-of-record effect, the authority behind it, and network
corroboration. Only a `linked` verdict (deterministic binding, cryptographic
attestation, or a verified authority record) projects. Each observation becomes
an `ActionRecord` vertex, and the verdict becomes one `EXCLUDED`
`CORRELATED_ACROSS_SOURCES` edge from the earlier observation to the later one.
The edge carries `evidence_class`, `join_key`, `supporting_keys`, both roles,
`verdict_id` (as `source_event_id`), and lineage properties with
`resolution_method` `deterministic`, `attested`, or `authority_record`.
Candidates (timing, provider-reported actor, or infrastructure matches) and
conflicting tokens stay in the verdict store and the chain view; they never
become graph edges. See the
[agent source roles blueprint](blueprints/universal-connector-runtime/agent-source-roles.md).

### Agent communication edges (WO-15)

Agent communication (`services/api/actions/agent_communication/`, behind
`FEATURE_AGENT_COMMUNICATIONS`) never graphs messages one by one. They stay in
`agent_communication_observations`. Each relationship gets one durable `A2A`
edge per (sender, target, edge type). The edge is keyed by an idempotency key
over that triple. Its `source_event_id` is the first observation that
supported it, and its `resolution_method` is `source_reported`. The edges are:

* `MESSAGED` (Agent → Agent) for direct and group messages;
* `DELEGATED_TO` (Agent → Agent) when the message carries a delegation id;
* `AGENT_USED_TOOL_OBS` for tool calls, to the same per-tenant tool vertex the
  Silver projector writes;
* `WROTE_RESOURCE` / `READ_RESOURCE` (Agent → `SharedResource`) for observed
  shared-resource writes and reads.

Both ends must be canonical Agents resolved through an exact two-way
deployment binding. An unresolved sender or recipient gets no vertex and no
edge. Writes go through the mutation gateway. No backend upserts edges by
key, and the gateway's `off` mode projects every edge. So the projector first
claims each edge's idempotency key in `agent_communication_graph_edges` with
an atomic insert-if-absent, and only the winning claim writes the edge. A
failed write releases its claims. A claim still pending after five minutes is
treated as abandoned and taken over. Claim rows hold the tenant, the hashed
key and the claim state, never an agent id.

Each of these edge types is a registered relationship predicate in
`relationship-predicate-registry.json` (family `AGENTIC`, source kind
`AGENT`, `EVENT_INSTANT`, existence only): `AGENT_MESSAGED`,
`AGENT_DELEGATED_TO` (non-reciprocal), `AGENT_WROTE_RESOURCE`,
`AGENT_READ_RESOURCE` and `AGENT_CALLED_TOOL`. Relationship 360 therefore
labels them as registered, not as `unmapped_graph_edge_type`. An edge records
that contact happened. It never asserts authority; that is the contact
assessment's job.

Communication edges are communication metadata, so graph reads gate them on
the same `agent_behavior` permission as the communication routes. The auth
middleware sets a per-request flag (`set_communication_graph_access` in
`shared/graph/graph.py`) from the caller's permissions; it starts denied before
authentication. When denied, `GraphClient` vertex, edge, neighbor and k-hop
reads drop edges whose `provenance` is `agent_communication` and hide
`SharedResource` vertices, and the k-hop path skips the backend traversal so
it cannot route around the filter. Governed graph change reads withhold the
same rows. Background jobs outside a request keep full access.

### Trading observability edges (WO-18)

Trading observations (`connectors/external_account_observability/`, behind
`FEATURE_TRADING_OBSERVABILITY`, ADR-015) stay in the observation store; orders,
fills and positions are never vertices. `trading_graph.py` projects one durable
edge per relationship (`source_event_id` is `rel:<type>:<from>:<to>`), so an
edge shows that a role existed, not how many trades it covered. Five new edges
are `EXCLUDED`-layer topology: `ACTED_ON_PORTFOLIO` and
`OWNS_REPORTED_PORTFOLIO` (Human/Agent → `TradingAccount`),
`PORTFOLIO_ROUTED_VIA` (to the App, Protocol or venue of each `known` route
step), `PORTFOLIO_REFERENCES_INSTRUMENT` and `PORTFOLIO_USES_WALLET`. A
reported principal adds the existing `DELEGATES_TRADING_TO` (H2A) for a human
principal or `DELEGATED_TO` (A2A) for an agent one. All carry
`consent_purpose=financial_activity` and the observation's `mode`.

Spawn and delegation facts from agents without a validated deployment also
project bounded `SPAWNED_SUBAGENT` / `DELEGATED_TO` edges per (parent, child)
through the mutation gateway. The edge source is the reporting agent; a payload
naming a different parent emits no edge. Agent behavior intelligence reads
these edges and Silver facts but never writes canonical graph facts
(ADR-AB-008); inferred influence stays a separate, labelled projection.

Kyber source-to-outbox reconcile/repair remains distinct from the read-only
`GET /v1/admin/kyber/agent-telemetry/graph-projection/state-check` endpoint.
The state check compares a bounded set of known tenant source references with
graph state and reports consistency, partial coverage, or findings; it can
surface missing/extra/mismatched links and unresolved/unauthorized evidence.
It is best-effort, non-snapshot, and limited to the supported agent execution,
economic, delegation, and identity link families. It neither mutates the graph
nor certifies all graph contents. The optional public xAI catalog remains a
separate platform-scoped source; tenant graph queries do not include its nodes,
and no public slug is joined to a tenant deployment or canonical Agent.
