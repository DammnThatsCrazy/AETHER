---
title: Agentic Commerce — Day-1 Build Specification
slug: concepts/agentic-commerce-spec
section: concepts
visibility: I
audience: [architect, dev-senior]
status: stable
since_version: 0.1.0
source_files: [services/api/value/commerce/, services/api/value/x402/, services/api/actions/agent/economic.py, services/api/actions/agent_marketplace/authority.py, services/api/actions/agent_marketplace/identity_binding.py, services/api/actions/agent_marketplace/graph_state_check.py, services/api/actions/agent/deployment_routes.py, services/api/alembic/versions/20261011_agent_deployment_identity_bindings.py, services/api/alembic/versions/20261011_agent_delegated_to_namespace.py, services/api/alembic/versions/20261023_commerce_intent_authority.py, services/api/ingestion/silver/projectors/agent_execution_projector.py, services/api/value/economic/economic360_contracts.py, services/api/value/economic/operation_linkage.py, services/api/value/economic/journey_operation_evidence.py, services/api/value/economic/economic360_provider.py, services/api/identity/profile/agent.py, services/api/ingestion/ingestion/lifecycle_worker.py, services/api/ingestion/silver/projectors/silver_graph_projector.py, services/api/repositories/repos.py, services/api/workers/profile360_workers/workers.py, services/api/connectors/integrations/providers/payment_rails/models.py, services/api/connectors/integrations/providers/payment_rails/service.py, services/api/connectors/integrations/providers/payment_rails/stripe_onramp.py, packages/shared/contracts/intelligence-projection-registry.json, packages/sdk/server/src/agent-telemetry.ts]
canonical_owner: commerce@aether
estimated_read_minutes: 45
toc_depth: 3
reviewed_source_commits:
  - commit: "d1173be9"
    reason: "Reviewed the slot cap lift: exact, complete Location360 related joins, Support360 participants and conversation history, Commerce360 product risk and directly evidenced Account360 risk now read available with their limit kept as a disclosed limitation; truncated, incomplete or invalid reads stay degraded. Build spec statements are unchanged."
  - commit: "482948261"
    reason: "Reviewed 482948261 (Codex findings on fleet hypotheses, bounded lineage reads and journey handoff): repositories/repos.py only gains the additive BaseRepository.insert_if_absent and replace_if_matches conditional-write primitives, deployment_routes.py reads lineage through a shared bounded reader that reports truncation, middleware.py lets site-bound publishable keys reach the two journey-handoff POSTs, and route_registry.yaml classifies the /sdk/journey-handoff prefix; nothing this doc describes changed behavior, so no body change was required."
  - {'commit': '1a34c58c', 'reason': 'Reviewed 5f221db1 and 1a34c58c: Profile360 slot freshness from per-tenant source watermarks (freshnessPolicy.slots in the projection registry, frame runtime evaluation) and watermark-advancing decorators on existing repository writes. Write semantics, return values and endpoints are unchanged; this document needs no other change.'}
  - {'commit': '01beec62', 'reason': 'Reviewed 01beec62: Outcome360 accepts entity subjects matching only same-id human (user) outcome rows, and Profile360 value_summary / economic_value_context bind it for entity subjects; this document needs no other change.'}
  - {'commit': '547276e8', 'reason': 'Reviewed f28b09f3..547276e8 (Codex review follow-ups on #882): expiring, releasable objective-repair lease; Profile360 value freshness bound to computed economic results and AI execution facts (conversions no longer advance it); full staging Access Kit MCP state carried through lifecycle wake/sleep plans with a stricter Terraform agreement guard; W3 leak check across slot states and admin key for reconciliation. Docs describing these behaviors are updated; the rest need no change.'}
  - {'commit': 'ae1c16eb', 'reason': 'Reviewed c1fb7572..ae1c16eb (WO-08 slot proofs): revenue events carry a CampaignResolver-validated canonical campaign onto Silver revenue rows and canonical commerce activity; canonical-profile commerce evidence also reads SDK user ids resolved to the exact entity; Account360 account_summary is available on the exact identity with lifecycle explicitly unknown; the generic comms webhook accepts provider profile and catalog records in its own namespace; account360, value360, risk360 and signals360 slots gained precise partial reasons. Updated the Experience 360 commerce paragraph for campaign scope validation and profile alias reads.'}
  - commit: "2db88c7cc"
    reason: "Reviewed 2db88c7cc (Workstream B origin coverage): repositories/repos.py only gains the additive BaseRepository.find_page_desc newest-first keyset read (JSONB-mode tables; explicit-column tables raise NotImplementedError); no repository this doc describes changed behavior, so no body change was required."
source_hashes:
  "packages/sdk/server/src/agent-telemetry.ts": "sha256:0f5968d9a03c8924c2f35571a670e2e35077cccd2c934a73332214d833f3504d"
  "packages/shared/contracts/intelligence-projection-registry.json": "sha256:08b965375acaa58c7ec72b606322cf9fe488a65040b13636a57b231546ba7e97"
  "services/api/actions/agent/deployment_routes.py": "sha256:28713125e212c7a94e8cff330f8928200234ce6961367a65bdad4b1f0f3305ba"
  "services/api/actions/agent/economic.py": "sha256:57db261d861b4a7cef64b7092b78cdff7d274ce0040400e30f1de4fd75f2da73"
  "services/api/actions/agent_marketplace/authority.py": "sha256:b136984919ab302e7140815f5984f4cfad11494c3a591853af33d4c741a88b29"
  "services/api/actions/agent_marketplace/graph_state_check.py": "sha256:595617063afe604a7a5b1c421fa73916141a37b374a008606bb6dab460cd0983"
  "services/api/actions/agent_marketplace/identity_binding.py": "sha256:0508f1094a8d369cd6c02004a18456c4b21b3b15f7160742d0ba6c9155aae352"
  "services/api/alembic/versions/20261011_agent_delegated_to_namespace.py": "sha256:446edfe924829cc75d627af169fb12c975f11f2ab13cf17b735ff14a8fed1c10"
  "services/api/alembic/versions/20261011_agent_deployment_identity_bindings.py": "sha256:ab8553556c2c9d6e0e46fe55899132946dcfef9c432b8aed72d394da8e5a3269"
  "services/api/alembic/versions/20261023_commerce_intent_authority.py": "sha256:81dbf80e8646034fe5f2b51e616ee71c4c758b6a4380b3ee44ff5ce114156e38"
  "services/api/connectors/integrations/providers/payment_rails/models.py": "sha256:f2d1ff390c71a12585f368c9c8f4790086c299743bf17c2394960a1636e3898a"
  "services/api/connectors/integrations/providers/payment_rails/service.py": "sha256:8615522255ece447d79553ce55a04a832202862b8627277f45a2b2472c2aa554"
  "services/api/connectors/integrations/providers/payment_rails/stripe_onramp.py": "sha256:6af9d03e0ea4d75f956855e0b8c779949a9f301ada8e67270be9139b6bf1fc44"
  "services/api/identity/profile/agent.py": "sha256:28e8fce8fb1971ee3bf1c0c4869f3013eebe833a33def2f7a09e3b724fc2e5a7"
  "services/api/ingestion/ingestion/lifecycle_worker.py": "sha256:ce75e7b9566aead77908aed4764a361d12d5bd1783516fd3adb29cd3c26d5414"
  "services/api/ingestion/silver/projectors/agent_execution_projector.py": "sha256:b4fe68a9c8ea2faa3e4e2c6ad4b3f2e865d0b15dfe2563efd565bdea86fa06ba"
  "services/api/ingestion/silver/projectors/silver_graph_projector.py": "sha256:2a49a255b2efa3344a709cf243e4b03f33873a44f0afaff748a23ba05aa81cc0"
  "services/api/repositories/repos.py": "sha256:146f9f08ef5f2b9eb2c50e9251b0f609db9661b031b61202756b293c6a2b2b0c"
  "services/api/value/commerce/": "sha256:69f2e8d8709e7877d1bab9c06a32933dc1daa3782860e695379618a22fcb19c1"
  "services/api/value/economic/economic360_contracts.py": "sha256:8a3053f8e23ed369850714d8e77525135dd8f4b2085ead3c89273f741923f4f5"
  "services/api/value/economic/economic360_provider.py": "sha256:e78f5f338bc15084ea11dbaa2b012df10964d9f7fec289cc62dc1eb82a4cb718"
  "services/api/value/economic/journey_operation_evidence.py": "sha256:ffe34b87313cfb50b98b9356f786830a96e741e99d8db957add309f80f53b0ab"
  "services/api/value/economic/operation_linkage.py": "sha256:0f663fa20e86fdeaf99d9f27afebdb603423887458b5bbdd0c3450baecd5b9d4"
  "services/api/value/x402/": "sha256:13bc5a2f04fd1bb030a372940808b7b8c1bab58067b161768d9dedb778d5282f"
  "services/api/workers/profile360_workers/workers.py": "sha256:2e38b6a9e27174adb31de0cc93582d0515fbc8a00c17e0986a9ec0b96de3ade5"
---
# Aether Agentic Commerce — Day-1 Build Specification

> **Superseded in part by [ADR-012](decisions/ADR-012-observation-only-everywhere.md).**
> Aether is observation-only. The control-plane parts of this spec — 402
> challenge middleware, protected resources, pricing, budget policies, the
> mandatory approval workflow, entitlements and access grants, the signer
> authority, the settlement tracker and reconciliation worker, commerce
> metering, the Kyber approval queue, server-side MCP tool invocation and the
> agent execute route — were removed. What remains: x402 capture,
> on-chain settlement observation (`value/x402/settlement_observer.py`), the
> lifecycle mapper and the historical commerce store. Read the rest of this
> document as design history, not current behaviour.


**Document:** Production build spec for extending Aether's x402/commerce/graph foundation into a fully productized Aether-native Agentic Commerce control plane.
**Scope:** Extension of existing monorepo. Not a rewrite. Not a refactor.
**Status note:** two parts of this spec were not built and were removed as dead code: the typed event layer (`shared/events/economic_topics.py`, `economic_schemas.py`; the commerce lifecycle publishes plain payloads on the existing `EventTopic.COMMERCE_*` topics) and the separate approvals router (`x402/approvals_routes.py`; approvals are served by `approvals_router` in `x402/commerce_routes.py` under `/v1/approvals`). References below to those files describe the original design only.
**Day-1 GA anchor:** All Aether-native protected resource classes, mandatory approval on all spend classes, USDC on Base + Solana.
**External providers:** Designed-in, shipped second-wave.

**Current implementation boundary (October 15, 2026):** The repository now
has a versioned, evidence-only `EconomicOperationLink` for exact-reference
commerce order, payment, refund and settlement evidence plus tenant-scoped
agent intent, authorization, execution and settlement records. Commerce
evidence is knowledge-time reconstructable and can flow into Journey/Economic360
only when a persisted journey step contains the source-shared order reference.
The link never executes payments, infers payout settlement, attaches an order to
a person, or replaces the provider-owned lifecycle. A source-authoritative
settlement can be stored and linked only to explicit provider/payment IDs; no
current processor adapter emits that evidence. Signed Stripe refunds remain
separate facts only when the webhook supplies exact order/payment/refund IDs;
other provider correction feeds and live provider certification remain open.

The 360 build adds a separate, read-only Commerce360 product/offer path over
immutable tenant-scoped catalog revisions. Exact product and offer references
carry source evidence; conversion line items do not create or infer catalog
records. Catalog revisions come from provider `commerce.product.updated`
deliveries (authoritative) and from SDK `product_viewed` events, which write a
`source_provider=sdk` revision only when the product is not yet catalogued
(by its ID or, for a provider product, its native ID); readers rank any
provider revision above SDK revisions. Provider products and offers are keyed
`{provider}:{account}:{native_id}`, so equal native IDs from different
providers or accounts never collide, and offers a later product snapshot no
longer lists are retired as of that snapshot, even when it arrives after a newer
one (as-of reads show the gap; the newer revision decides the current state).
SDK observations keyed by a bare native ID reach a provider product or offer
only when that native ID names exactly one of them for the tenant. The
`commerce.catalog_backfill` job rebuilds qualified rows from stored product
events, hydrating payloads that Bronze compaction moved to object storage. A
tenant with any unrecoverable event keeps its legacy rows, and cleanup only
removes a legacy row whose qualified replacement exists, so a product whose
events expired under Bronze retention is kept. This projection does not add checkout, payment, price/availability,
or execution authority to the agentic commerce control plane. The
`availability_price` slot exposes exact catalog lifecycle revisions and
provenance. Provider product syncs (Shopify, Stripe, WooCommerce, TikTok Shop) now carry each variant's price, currency, `available` flag and stock onto its offer revision, so `availability_price` is available when every live offer reports its terms: a provider snapshot at the revision's `observedAt`, not a live inventory or pricing feed. A partial set stays degraded with price and availability unknown.

Commerce360 also has an `intent` path for explicit declarations against
an exact tenant-owned product or offer. `POST /v1/commerce/intents` requires
`commerce:write` and an authenticated human principal; it stores immutable,
idempotent revisions with actor, effective and observed times, and evidence.
Views, cart changes, checkout starts, and payment attempts do not create an
intent. The routes mount behind `IG_COMMERCE_LAYER` (on in staging, off in
production). The slot reads available when a declaration exists for the exact
product or offer; it discloses, rather than gates on, the limits: agent-authored
declarations, SKU/checkout subjects and a freshness threshold are not read, and
the projection never grants purchase or execution authority.

Agent360's capabilities slot exposes bounded persisted `capability.invoke`
policy evaluations with exact Agent, capability, grant reference, outcome, and
time. These evaluations are not linked to observed MCP calls. A separate
authenticated `POST /v1/agents/{agent_id}/executions/{execution_id}/resources/read`
path now performs exact MCP resource reads under a dedicated read grant and
records a bound receipt with the provider result digest on success. This proves
the recorded resource-read attempt and result status, not a mutation or any
external effect; broader effective tool authorization and tool execution
evidence remain open.

The current x402 approval records can also bind one server-created execution
ID and action to a typed approval decision history. Execution360 accepts that
history only after exact tenant, execution, approval, action, and resource
checks. It reports AETHER's recorded decision, not an external execution or
payment outcome. Commerce order reconciliation preserves provider-supplied
payment rail, flow, asset, chain, and transaction evidence at its own
observation time; later evidence can enrich the ledger without rewriting what
was known earlier. These are bounded authority and provenance additions to
the original design below. The proposed graph-as-lifecycle-truth and broader
operator control flows in this build specification remain design targets;
the 360 providers compose governed reads from the owning records.

Economic360 attribution governance is a separate bounded evidence path: a
validation decision is accepted only for the exact tenant and completed run,
and only when its model configuration and recorded snapshot match the current
effective configuration lineage. The decision is deterministic and unique per
tenant/run; the projection exposes its evidence reference and records
`exact_config_lineage_validated` while calibration remains `unvalidated`.
An authenticated tenant administrator can record a separate approval or
rejection bound to that exact validated run, configuration, and validation
decision; the projection exposes the decision and evidence reference when the
binding is valid. Approval is human governance evidence, not model performance
or calibration validation. This attribution governance does not change the
commerce operation links described above.

The confidence slot's governance authority binds these exact provenance and
approval records, not calibrated confidence. Its separate authenticated
`confidence-evaluation` route computes bounded canonical credit touchpoint
temporal eligibility under `value-credit-temporal-eligibility.v1`. Economic360
rejoins the exact source samples and manifest before projecting the evaluation
and its actor/authorization evidence. Temporal eligibility neither validates
causal contribution or credit weights nor calibrates the reported score.

---

## 1. Executive Summary

Aether already has a capture-side x402 subsystem (L3b) and a commerce layer (L3a) that observe and record payments into a graph. This spec upgrades both into a **graph-native commerce control plane** that issues challenges, governs spend via mandatory approvals, verifies and settles payments, mints entitlements, and grants access — all surfaced through Kyber as the operator command surface.

**What changes:**
- `services/api/value/x402` becomes a full control plane (challenge → verify → settle → entitle → grant) on top of existing capture code.
- `services/api/value/commerce` gains economic analytics, policy evaluation, and treasury/budget modeling.
- `shared/graph` adds 18 new vertex types and 22 new edge types formalizing the full commerce lifecycle.
- A new `services/api/value/x402/approvals.py` implements mandatory operator approval for every spend class.
- Kyber's 8 existing pages each gain real, audited, RBAC-gated economic actions wired to new `lib/api/commerce.ts`, `approvals.ts`, `entitlements.ts`, `resources.ts` adapters with Zod schemas.
- The lake gains Silver/Gold tables for the full commerce lifecycle, deterministically rebuildable into graph state.
- Stablecoin intelligence covers USDC/Base and USDC/Solana at GA with an extensible asset/network/facilitator registry.

**What does NOT change:**
- Neptune/GraphClient is preserved.
- Kafka topics are extended, not replaced.
- Kyber's architecture (lib/api adapters, Zod, feature-hooks, PermissionGate, mocked/live modes, Lab replay) is preserved as-is.
- Existing capture endpoints remain for backward compatibility with v1 x402 ingestion.
- Existing commerce `PaymentRecord` / `AgentHireRecord` models remain as legacy entry points; new flows use canonical internal schemas.

**Day-1 GA coverage:**
- Unified Protected Resource Registry covering all Aether APIs, agent tools, priced endpoints, and service plans.
- x402 v2-native challenge issuance with v1-compatible ingest.
- Mandatory approval on every spend class, configurable but defaulted-on.
- USDC on Base + Solana with facilitator-aware verification and local verification fallback.
- Payment-Identifier idempotency and SIWX-backed entitlement reuse.
- Full lifecycle persistence, Kyber operator actions on all 8 pages, compliance audit coverage, diagnostics/replay/reconciliation tooling.

**Out of Day-1 scope (architected, not shipped):**
- External third-party paid resource providers (second wave).
- Marketplace/discovery features.
- Auto-approved spend classes (mandatory approval everywhere at GA).
- Non-USDC stablecoins, non-Base/Solana rails (asset registry extensible).


---

## 2. Architecture Deltas From Current Aether

### 2.1 Existing (preserved)

| System | Current state | Preserved role |
|---|---|---|
| `services/api/value/x402/interceptor.py` | Parses 3 HTTP headers, builds `CapturedX402Transaction` | Legacy v1 ingest path; delegates to control plane |
| `services/api/value/x402/economic_graph.py` | In-memory subgraph + Neptune snapshots (`PAYS`, `CONSUMES`) | Continues as analytics projection; writes extended by control plane |
| `services/api/value/x402/routes.py` | `/v1/x402/capture`, `/graph`, `/agent/{id}` | Kept; augmented with new control-plane routes |
| `services/api/value/commerce/models.py` | `PaymentRecord`, `AgentHireRecord` | Kept as downstream analytics records, fed by control plane |
| `shared/graph/graph.py` | VertexType/EdgeType enums, GraphClient, Gremlin queries | Extended with 18 vertex types + 22 edge types |
| `shared/events/events.py` | `Topic` enum, `EventProducer` | Extended with 24 new commerce lifecycle topics |
| `middleware/middleware.py` | Auth + rate-limit + extraction defense | Gains optional `challenge_middleware` hook for protected resources |
| Kyber `lib/api`, `lib/schemas`, feature hooks, PermissionGate | Centralized adapter pattern with Zod validation | Reused verbatim; new adapters added under same patterns |

### 2.2 New (additive)

| Component | Path | Purpose |
|---|---|---|
| Commerce Control Plane | `services/api/value/x402/control_plane.py` | Orchestrates challenge → approval → verify → settle → entitle → grant |
| Challenge Middleware | `services/api/value/x402/challenge_middleware.py` | FastAPI middleware/hook that returns HTTP 402 with PAYMENT-REQUIRED for protected resources |
| Verification Engine | `services/api/value/x402/verification.py` | Facilitator-aware + local verification, chain/asset-specific verifiers |
| Settlement Tracker | `services/api/value/x402/settlement.py` | Multi-state settlement FSM (pending/verifying/settled/failed/disputed) |
| Entitlement Service | `services/api/value/x402/entitlements.py` | Access grant issuance, reuse, expiry, revocation, SIWX binding |
| Policy Engine | `services/api/value/x402/policies.py` | Price/budget/treasury/asset/network policy evaluation |
| Budget Policy CRUD | `services/api/value/x402/commerce_routes.py` (`POST/GET /v1/x402/policies/budget`, `GET /v1/x402/policies/budget/{subject_id}`) | Per-subject daily/monthly/per-tx cap management. Caps are enforced by the Policy Engine before requests reach the approval queue. |
| Approval Service | `services/api/value/x402/approvals.py` | Mandatory approval workflow (request/queue/assign/decide/expire/revoke) |
| Facilitator Registry | `services/api/value/x402/facilitators.py` | Approved facilitator list, routing, health tracking |
| Pricing Engine | `services/api/value/x402/pricing.py` | Resource→price resolution with tenant overrides |
| Idempotency Store | `services/api/value/x402/idempotency.py` | Payment-Identifier dedupe, Redis-backed |
| Protected Resource Registry | `services/api/value/x402/resources.py` | Unified registry of all Aether-native protected resources |
| Economic Analytics | `services/api/value/commerce/economic_analytics.py` | Service revenue, cluster spend, facilitator performance, reuse metrics |
| Graph Schema Extensions | `shared/graph/economic_schema.py` | New VertexType/EdgeType constants for commerce lifecycle |
| Graph Mutations | `shared/graph/economic_mutations.py` | Deterministic builders: challenge→graph, approval→graph, settlement→graph |
| Event Topics | `shared/events/economic_topics.py` | 24 commerce lifecycle topics |
| Event Schemas | `shared/events/economic_schemas.py` | Pydantic schemas for every commerce event payload |

### 2.3 Conceptual shift

| Before | After |
|---|---|
| x402 = **observer** that captures headers | x402 = **control plane** that issues challenges + captures legacy headers |
| Graph = **projection** of past payments | Graph = **source of truth** for lifecycle state (challenge/approval/grant/settle) |
| Kyber = **dashboard** | Kyber = **operator command surface** with audited actions |
| Commerce = **record-keeping** | Commerce = **governed workflow** with mandatory approvals |
| Approval = N/A | Approval = **first-class domain** across all layers |

### 2.4 Cross-domain economic operation linkage

The commerce reconciliation read now adds an `operationLink` projection to
`GET /v1/commerce/reconciliation/order-payments`. It links the provider-owned
commerce order and payment records only through their explicit shared
`commerce_order_ref`, retains provider namespaces and evidence references, and
surfaces partial, unresolved and conflicting matches. The source ledger retains
distinct order revisions with source-valid and first-observed timestamps;
stale revisions remain visible without replacing the current source view.
Agent reversal relations are included only from an explicit source
`reverses_settlement_event_id`. Source-authoritative processor settlement
outcomes can also be recorded with exact payment references and are linked by
`settled_by`; the projection carries no amount or independent payment status.
It never infers payout settlement from a completed payment, and no current
processor adapter supplies this settlement evidence.

This linkage is an Aether projection for navigating evidence across domains.
The existing agent economics read also links `PaymentIntent` records to
tenant-scoped authorization, executor and settlement records when their
explicit IDs and ownership fields match. Authorization links additionally
require the authoritative `PaymentRequirement` to match tenant, challenge and
agent requester. Missing or mismatched source records remain unlinked. These
links are also included in the existing Agent 360 `x402_flows` projection.
Server-authoritative lifecycle events materialize existing PaymentIntent and
SettlementEvent graph types and registered edges through
`GraphMutationGateway`; the authorization owner writes the existing
PaymentRequirement → PaymentAuthorization edge. Agent 360 links exact-matched
executor records in its evidence view. No execution edge is projected because
the registered SettlementEvent → Execution edge would assert a causal relation
that the current source records do not prove. The graph and these projections do not
become the source of truth for intent, authorization, execution or settlement;
those remain with their existing control-plane and source-specific authorities.
Exact commerce references now propagate into Journey and Economic360 evidence,
and the commerce ledger reconstructs order, payment, refund and settlement
knowledge at an `as_of` cutoff. Agent-intent historical reconstruction,
provider correction feeds beyond the signed Stripe refund path, and production
journey evidence remain open. Linked source references retain source event
time, validity/revision time where available, and first-persisted time where
available without conflating source time with ingestion time.

The current Value360 payment slice carries source-native payment-rail and
on-chain details through the same exact-order ledger path. Stripe
PaymentIntents map to a specific Web2 rail only when one explicit payment
method is present; unknown or ambiguous method types remain unclassified.
Stripe crypto-onramp evidence joins only when metadata supplies an exact
commerce order reference and the source supplies a valid fiat amount/currency.
Signed Stripe subscription events are account contract records
(`value/commerce/subscription_contracts.py`), never funding sessions; they carry
no amounts and bind to an account only through the tenant's exact
`metadata.aether_account_id` tag. Event ordering and the write are one
compare-and-set, so overlapping deliveries cannot let an older event land last.
Value360 labels Web2 only for explicit supported card, ACH, wire, SEPA, or
bank-transfer rails. It labels Web3 only when an exact linked payment has an
explicit crypto flow or on-chain rail, a complete native amount/asset/chain
side, and an exact transaction-hash evidence reference. Wallet addresses,
normalized non-USD values, aggregates, and attribution are not inferred; source
coverage, policy, and freshness remain unknown.

The shared Experience 360 frame route is a read-only consumer of these
authorities. Campaign and Journey commerce links require exact same-tenant
`commerce_order_ref` evidence; episode-linked payment evidence remains unknown
until a canonical episode-to-order reference is available. A revenue event is
campaign-scoped only when it names its canonical campaign
(`context.campaign.canonicalCampaignId` or
`context.acquisitionEvidence.canonicalCampaignId`) and the Silver dispatcher's
CampaignResolver confirms that UUID for the tenant; the revenue row and its
canonical commerce activity then carry the campaign beside the order
reference. UTM-only, conflicting, unknown or client-supplied claims never scope
an order. Canonical activity keys a profile's commerce by the SDK user id it was
observed under, so a canonical profile's Commerce 360 and Economic360 commerce
evidence also reads the SDK user ids identity resolution currently resolves to
that exact entity; an unavailable or truncated alias read stays partial. Operating cost,
gross value, measured outcomes, payment, and settlement remain separate facts.

External-agent run evidence accepts optional caller-reported payment-intent
and settlement-event IDs. The resolver requires an exact same-tenant match to
server-authoritative x402 rows and a matching `agent_id` from the validated
deployment registry. Amount, currency, provider, protocol and lifecycle state
come from those rows. The ActionRecord links are correlation evidence only;
they do not prove causality, settlement finality, or the source's action claim.
A tenant administrator can explicitly bind the deployment's source namespace
and agent reference to an existing canonical Agent through the tenant-scoped
identity-binding authority. Missing or ambiguous bindings fail closed; this is
separate from automatic identity resolution and does not turn source telemetry
into merge evidence. A supplied delegation ID is resolved only to a canonical
same-tenant Delegation. The delegated-to source reference carries an explicit
`delegated_to_namespace`; the resolver does not infer the target namespace from
the actor. Missing or invalid namespace leaves target binding unresolved. When
both parties resolve, the backend evaluates the
canonical grant's status, effective/revocation window, endpoints, action,
resource and supported amount limit at the source-reported event time. The
result is `within_scope`, `out_of_scope`, or `indeterminate`; action, resource,
and event time remain source-asserted inputs. Evaluation is policy evidence,
not proof that an external action occurred: absent a server-owned execution
receipt, occurrence remains `source_reported` and `verified=false`.

The Kyber graph-projection state check is a separate bounded, read-only
comparison of known tenant source references with graph vertices and edges. It
can report missing, extra, mismatched, unresolved, or unauthorized findings,
but it is best-effort and non-snapshot; it does not mutate, drain, replay, or
certify the whole graph.


---

## 3. Monorepo Module-by-Module Change List

### 3.1 Backend — `services/api/`

**`services/api/value/x402/` (extend)**
- `models.py` — ADD: `PaymentChallenge`, `PaymentAuthorization`, `SettlementRecord`, `Entitlement`, `AccessGrant`, `ApprovalRequest`, `ApprovalDecision`, `PolicyDecision`, `PricePolicy`, `BudgetPolicy`, `AcceptedAsset`, `AcceptedNetwork`, `FacilitatorRecord`, `ProtectedResource`, `ServicePlan`, `FulfillmentRecord`, `PaymentRoute`.
- `control_plane.py` — NEW. Stateful orchestrator. `X402ControlPlane.handle_request()`, `.issue_challenge()`, `.request_approval()`, `.apply_decision()`, `.verify_payment()`, `.settle()`, `.mint_entitlement()`, `.grant_access()`, `.record_fulfillment()`.
- `challenge_middleware.py` — NEW. `ChallengeMiddleware` FastAPI middleware. Consults `resources.py` registry, returns 402 with PAYMENT-REQUIRED header, honors `X-Payment-Identifier` for idempotency, honors SIWX for entitlement reuse.
- `verification.py` — NEW. `VerificationEngine` with `FacilitatorVerifier` and `LocalVerifier` strategies. Per-chain verifiers (`BaseUSDCVerifier`, `SolanaUSDCVerifier`). Validates tx_hash, amount, recipient, chain. Payment-proof verification also enforces a fail-closed tenant signer gate (`signer_authority.py` consulted at the proof boundary): a tenant that has registered signer references only accepts proofs from an active, tenant-authorized signer, while tenants with no signer registry are unaffected.
- `settlement.py` — NEW. `SettlementTracker` FSM: `pending → verifying → settled | failed | disputed`. Retries with backoff. Reconciliation hooks.
- `entitlements.py` — NEW. `EntitlementService.mint()`, `.lookup()`, `.reuse()`, `.revoke()`, `.expire()`. SIWX binding via `SIWXBinding` model.
- `policies.py` — NEW. `PolicyEngine.evaluate()` returns `PolicyDecision` (allow/deny/require_approval/reduce_scope). Combines price/budget/treasury/asset/network policies.
- `approvals.py` — NEW. `ApprovalService` with queue, assignment, decision, escalation, expiry, revoke, replay. Mandatory for all spend classes at GA.
- `facilitators.py` — NEW. `FacilitatorRegistry` with approved facilitators, health checks, routing preference.
- `pricing.py` — NEW. `PricingEngine.resolve_price(resource_id, tenant_id, context)` with tenant overrides and plan discounts.
- `idempotency.py` — NEW. `IdempotencyStore` Redis-backed, keyed by Payment-Identifier + tenant.
- `resources.py` — NEW. `ProtectedResourceRegistry` with registration, classification, lookup. Seeded with all Aether-native protected resources.
- `routes.py` — EXTEND: add `POST /v1/x402/challenge`, `POST /v1/x402/verify`, `POST /v1/x402/settle`, `GET /v1/x402/entitlements/{id}`, `POST /v1/x402/access/preflight`, `GET /v1/x402/resources`, `POST /v1/x402/resources`, `GET /v1/x402/facilitators`, `GET /v1/x402/policies`, `POST /v1/x402/policies/simulate`, explainability endpoints.
- `interceptor.py` — KEEP. Legacy v1 ingest delegates to `control_plane.handle_legacy_capture()`.
- `economic_graph.py` — KEEP. Writes tenant-scoped vertex IDs (`{tenant_id}:{entity_id}` format) and deterministic edge IDs (`{tenant_id}:{capture_id}:pays`) directly via `snapshot_to_graph()`; idempotent on replay.
- `lifecycle_mapper.py` — NEW. `X402LifecycleMapper` routes 14 canonical x402 lifecycle events (`x402_payment_intent_created`, `x402_payment_settled`, `x402_payment_failed`, etc.) to repositories with full tenant isolation.

**`services/api/value/x402/approvals_routes.py`** (NEW)
- `GET /v1/x402/approvals` (queue), `POST /v1/x402/approvals/{id}/assign`, `.../decide`, `.../escalate`, `.../revoke`, `.../replay`, `.../evidence`, `.../preview`.

**`services/api/value/commerce/` (extend)**
- `models.py` — KEEP. Add `ServiceRevenueRecord`, `ClusterSpendSnapshot`, `TreasuryBalance`.
- `routes.py` — EXTEND: `/v1/commerce/revenue/{service_id}`, `/v1/commerce/cluster/{cluster_id}/spend`, `/v1/commerce/treasury`, `/v1/commerce/facilitators/performance`.
- `economic_analytics.py` — NEW. Aggregates from Gold lake + graph queries.

**`services/api/actions/agent/` (extend)**
- `economic.py` — NEW. `AgentEconomicViews` provides `budget_view()` (spend aggregation from `SettlementEventRepository`, pending count, success rate), `delegation_policy_view()` (active granted/received delegations, subagent slice keyed by `source=agent_subagent_spawned`), and `full_economic_profile()` (merged response). Wired to `GET /v1/commerce/agents/{id}/economics`.
- `lifecycle_mapper.py` — NEW. `AgentLifecycleMapper` routes 19 canonical agent lifecycle events (`agent_registered`, `agent_task_created`, `agent_subagent_spawned`, etc.) to graph mutations and repositories; all vertex IDs tenant-scoped as `{tenant_id}:agent:{agent_id}`. `_handle_subagent_spawned` also writes a `DelegationRepository` record (deterministic ID: `{tenant_id}:{parent}:spawned:{child}`) so `Profile360Composer` and `delegation_policy_view()` find spawned subagents via the standard grantor query.

**`services/api/intelligence/intelligence/` (extend)**
- Add graph query helpers for economic path tracing: `trace_payment_lifecycle(challenge_id)`.

**`services/api/intelligence/analytics/` (extend)**
- Add commerce KPI aggregators: spend rate, approval latency, settlement degradation, reuse rate.

**`services/api/governance/diagnostics/` (extend)**
- Add diagnostics for: verification failures, settlement timeouts, approval expirations, duplicate payments, reconciliation drift.

**`services/api/identity/identity/` (extend)**
- Add SIWX session binding for entitlement reuse.

**`shared/graph/` (extend)**
- `graph.py` — EXTEND `VertexType` with new node constants (TASK, TOOL, OUTCOME, POLICY, CAPABILITY, AGENT_ECONOMIC_IDENTITY, etc.) and `EdgeType` with new relationship constants (OWNS_AGENT, CREATED_TASK, DECOMPOSED_INTO, SPAWNED_SUBAGENT, CALLED_TOOL, DELEGATED_TO, etc.).
- `economic_schema.py` — NEW. Documents owner/tenant/provenance/DSR/visualization per vertex/edge.

**`services/api/value/x402/` (additional files)**
- `economic_mutations.py` — NEW (in `services/api/value/x402/`, not `shared/graph/`). Deterministic graph builders for each x402 lifecycle stage.

**`shared/events/` (extend)**
- `events.py` — EXTEND `Topic` enum.
- `economic_topics.py` — NEW. 24 topic constants.
- `economic_schemas.py` — NEW. Pydantic event payload schemas.

**`shared/auth/` (extend)**
- `auth.py` — ADD scopes: `commerce:challenge`, `commerce:verify`, `commerce:settle`, `commerce:approve`, `commerce:admin`, `commerce:review`, `commerce:policy`, `approvals:read`, `approvals:write`, `entitlements:read`, `entitlements:write`, `resources:admin`. Add Kyber roles: `viewer`, `operator`, `approver`, `admin`.

**`repositories/` (extend)**
- `challenges_repo.py`, `approvals_repo.py`, `entitlements_repo.py`, `settlements_repo.py`, `resources_repo.py`, `policies_repo.py`, `facilitators_repo.py`. All Postgres-backed with tenant isolation. Outside local, `CommerceStore` stores each object under the row id `{tenant}:{object id}` (the model keeps its own id field), so seeded ids such as `fac_circle_v2` and client-chosen resource ids exist once per tenant; a row keyed by the bare id is still read when it belongs to the tenant.

**`config/` (extend)**
- `settings.py` — ADD: `commerce_base_rpc`, `commerce_solana_rpc`. (`commerce_approval_required_all`, `commerce_default_facilitator`, `commerce_enable_v2` and `commerce_feature_flag` were specified here but no code ever read them; they are retired. Mandatory approval is the `DEFAULT_APPROVAL_REQUIRED_ALL` constant in `services/api/value/x402/policies.py`.)

**`middleware/middleware.py` (extend)**
- Wire `ChallengeMiddleware` as optional hook before route dispatch for registered protected resources.

### 3.2 Kyber — `apps/kyber-web/`

**New feature modules (`src/features/`)**
- `commerce/` — hooks for revenue, treasury, spend timeline.
- `approvals/` — queue, decision, evidence, replay hooks.
- `entitlements/` — issuance, reuse, revoke hooks.
- `settlement/` — settlement state, retry, reconciliation hooks.
- `policies/` — policy read, simulate, edit hooks.
- `facilitators/` — registry, health, routing hooks.
- `resources/` — protected resource registry hooks.

**New adapters (`src/lib/api/`)**
- `commerce.ts`, `approvals.ts`, `entitlements.ts`, `resources.ts`, `settlement.ts`, `policies.ts`, `facilitators.ts`.

**New schemas (`src/lib/schemas/`)**
- `commerce.ts`, `approvals.ts`, `entitlements.ts`, `resources.ts`, `settlement.ts`, `policies.ts`, `facilitators.ts`. Full Zod coverage.

**New components (`src/components/`)**
- `commerce/` — SpendTimeline, RevenueCard, TreasuryPanel, RailBreakdown, FeeEliminationGauge.
- `approvals/` — ApprovalQueue, ApprovalCard, DecisionForm, EvidencePanel, EscalationRouter, GraphImpactPreview.
- `entitlements/` — EntitlementList, EntitlementDetail, ReuseHistory, RevokeDialog.
- `economics/` — ClusterEconomicsView, FacilitatorPerformance, SettlementStatusStrip.

**Fixtures (`src/fixtures/`)**
- `commerce.ts`, `approvals.ts`, `entitlements.ts`, `resources.ts`, `settlement.ts` — deterministic scenarios for Lab replay and tests.

**Page extensions (`src/pages/`)**
- No new top-level pages. Existing 8 pages (Mission, Live, Noesis, Entities, Command, Diagnostics, Review, Lab) each gain commerce-aware panels per §8.

### 3.3 Docs — `docs/`

- `docs/architecture/COMMERCE-CONTROL-PLANE.md` — architecture
- `docs/architecture/APPROVAL-MODEL.md` — operator workflows
- `docs/architecture/PROTECTED-RESOURCES.md` — registration guide
- `docs/architecture/STABLECOIN-RAILS.md` — asset/network/facilitator matrix
- `docs/reference/Kyber-OPERATOR-GUIDE.md` — operator handbook
- `docs/operations/SUPPORT-DEBUG-GUIDE.md` — incident playbook
- `docs/architecture/INTELLIGENCE-GRAPH.md` — amend with L3b control-plane additions


---

## 4. Graph Schema Specification

All additions live in `shared/graph/graph.py` (enum extensions) and are documented in `shared/graph/economic_schema.py`.

### 4.1 New Vertex Types

| Vertex | Owner | Tenant | Provenance | Audit | DSR | Source of truth |
|---|---|---|---|---|---|---|
| `PAYMENT_REQUIREMENT` | control_plane | prefixed | challenge issued | required | pseudonymize on user DSR | control_plane.issue_challenge |
| `PAYMENT_AUTHORIZATION` | control_plane | prefixed | approval decision | required | pseudonymize | approvals.apply_decision |
| `PAYMENT_RECEIPT` | verification | prefixed | verify step | required | retain (financial record) | verification.verify |
| `SETTLEMENT` | settlement | prefixed | FSM transition | required | retain | settlement FSM |
| `ENTITLEMENT` | entitlements | prefixed | mint/reuse | required | pseudonymize | entitlements.mint |
| `ACCESS_GRANT` | control_plane | prefixed | grant step | required | pseudonymize | control_plane.grant_access |
| `FACILITATOR` | facilitators | per-tenant copy (seeded ids such as `fac_circle_v2`) | seed + admin registration | required | N/A | facilitators registry |
| `PRICE_POLICY` | pricing | per-tenant | admin/policy UI | required | N/A | policies repo |
| `BUDGET_POLICY` | policies | per-tenant | admin/policy UI | required | N/A | policies repo |
| `TREASURY` | commerce | per-tenant | treasury config | required | N/A | treasury repo |
| `STABLECOIN_ASSET` | facilitators | per-tenant copy (seeded) | seed + admin | required | N/A | asset registry |
| `SERVICE_PLAN` | commerce | per-tenant | admin | required | N/A | plans repo |
| `PAYMENT_ROUTE` | facilitators | per-tenant | routing decision | required | N/A | route selection |
| `FULFILLMENT` | control_plane | prefixed | fulfillment record | required | pseudonymize | control_plane.record_fulfillment |
| `POLICY_DECISION` | policies | prefixed | evaluation | required | retain | PolicyEngine.evaluate |
| `APPROVAL_REQUEST` | approvals | prefixed | requester | required | pseudonymize | approvals.request |
| `APPROVAL_DECISION` | approvals | prefixed | approver | required | pseudonymize | approvals.decide |
| `ECONOMIC_CLUSTER` | analytics | per-tenant | clustering job | optional | pseudonymize | analytics projection |

All tenant-prefixed vertices use `{tenant_id}:{vertex_id}` keys (consistent with existing `X402EconomicGraph` pattern).

### 4.2 New Edge Types

| Edge | From → To | Properties | Creation path |
|---|---|---|---|
| `REQUIRES_PAYMENT` | ProtectedResource → PAYMENT_REQUIREMENT | amount_usd, chain, asset | challenge issuance |
| `OFFERS_PAYMENT_OPTION` | PAYMENT_REQUIREMENT → STABLECOIN_ASSET | preferred, priority | price policy |
| `AUTHORIZED_BY` | PAYMENT_REQUIREMENT → PAYMENT_AUTHORIZATION | decided_at | approval decision |
| `VERIFIED_BY` | PAYMENT_AUTHORIZATION → FACILITATOR | tx_hash, verified_at | verification |
| `SETTLED_BY` | PAYMENT_RECEIPT → SETTLEMENT | state, retries | settlement FSM |
| `GRANTS_ACCESS_TO` | ENTITLEMENT → ProtectedResource | scope, expires_at | entitlement mint |
| `FULFILLED_BY` | ACCESS_GRANT → FULFILLMENT | latency_ms, status | fulfillment record |
| `FUNDED_BY` | PAYMENT_AUTHORIZATION → TREASURY | amount | treasury deduction |
| `PRICES_IN` | SERVICE_PLAN → STABLECOIN_ASSET | unit_price | plan config |
| `ACCEPTS_ASSET` | ProtectedResource → STABLECOIN_ASSET | priority | resource policy |
| `PREFERS_NETWORK` | TREASURY → Chain | priority | treasury config |
| `CONSTRAINED_BY` | AGENT/USER → BUDGET_POLICY | role | policy binding |
| `SUBSCRIBES_TO` | USER/AGENT → SERVICE_PLAN | started_at, expires_at | subscription |
| `REUSES_ENTITLEMENT` | AGENT → ENTITLEMENT | count, last_used | SIWX reuse |
| `RETRIED_AS` | SETTLEMENT → SETTLEMENT | reason, attempt | retry |
| `ESCALATES_PAYMENT_TO` | APPROVAL_REQUEST → USER | reason | escalation |
| `GUARDED_BY_POLICY` | ProtectedResource → PRICE_POLICY/BUDGET_POLICY | active | policy binding |
| `ROUTES_VIA` | PAYMENT_AUTHORIZATION → PAYMENT_ROUTE | facilitator_id | route selection |
| `APPROVED_BY` | APPROVAL_DECISION → USER | role, consent_purpose | approver |
| `REJECTED_BY` | APPROVAL_DECISION → USER | reason, consent_purpose | rejecter |
| `REQUESTS_APPROVAL_FROM` | APPROVAL_REQUEST → USER | priority | queue assignment |
| `GOVERNED_BY` | TENANT/AGENT → POLICY_DECISION | context | policy eval |

Existing edges (`PAYS`, `CONSUMES`, `HIRED`, `DELEGATES`, `LAUNCHED_BY`, etc.) retained and continue to be written by `economic_graph.snapshot_to_graph()` alongside new edges.

### 4.3 Graph query purposes

| Query | Reader | Purpose |
|---|---|---|
| `trace_payment_lifecycle(challenge_id)` | Kyber Noesis, Review | full lifecycle trace for one payment |
| `agent_entitlements(agent_id)` | Kyber Entities, SDK preflight | active entitlements per agent |
| `service_revenue(service_id, window)` | Kyber Entities, Mission | revenue rollup |
| `cluster_spend(cluster_id)` | Kyber Entities, Diagnostics | cluster anomaly detection |
| `policy_chain(resource_id)` | Kyber Entities, explainability | which policies fire |
| `facilitator_performance(facilitator_id)` | Kyber Command, Diagnostics | facilitator reliability |
| `approval_backlog(tenant_id)` | Kyber Command, Mission | queue size + latency |

### 4.4 Kyber visualization mapping

| Graph object | Kyber rendering |
|---|---|
| PAYMENT_REQUIREMENT | Noesis node, Review detail card, Mission recommendation |
| APPROVAL_REQUEST | Noesis node, Review queue item, Command backlog |
| ENTITLEMENT | Entities timeline, Noesis node, Entity 360 |
| SETTLEMENT | Diagnostics strip, Noesis edge, Entity history |
| POLICY_DECISION | Explainability drawer across Review/Diagnostics/Entities |
| FACILITATOR | Command subsystem card, Diagnostics health |
| TREASURY | Entities (tenant view), Mission treasury panel |


---

## 5. API Specification

All routes require `request.state.tenant` (JWT or API key) and explicit `require_permission()` checks. All responses use existing `APIResponse` envelope. All inputs validated via Pydantic.

### 5.1 Control Plane (`services/api/value/x402/routes.py`)

| Method | Path | Scope | Purpose |
|---|---|---|---|
| POST | `/v1/x402/challenge` | `commerce:challenge` | Issue PAYMENT-REQUIRED for a protected resource + context |
| POST | `/v1/x402/verify` | `commerce:verify` | Submit PaymentProof for verification |
| POST | `/v1/x402/settle` | `commerce:settle` | Trigger/query settlement for a receipt |
| GET | `/v1/x402/receipts/{capture_id}` | `x402:read` | Retrieve receipt |
| GET | `/v1/x402/settlements/{id}` | `x402:read` | Retrieve settlement state |
| POST | `/v1/x402/access/preflight` | `x402:read` | SDK: can agent X access resource Y? |
| GET | `/v1/x402/entitlements/{id}` | `entitlements:read` | Entitlement detail |
| GET | `/v1/x402/entitlements?agent_id=` | `entitlements:read` | Agent's active entitlements |
| POST | `/v1/x402/entitlements/{id}/revoke` | `entitlements:write` | Revoke entitlement |
| GET | `/v1/x402/explain/{challenge_id}` | `x402:read` | Explainability for a payment lifecycle |

### 5.2 Protected Resources

| Method | Path | Scope | Purpose |
|---|---|---|---|
| GET | `/v1/x402/resources` | `resources:admin` or `x402:read` | List all protected resources |
| POST | `/v1/x402/resources` | `resources:admin` | Register new protected resource |
| PATCH | `/v1/x402/resources/{id}` | `resources:admin` | Update classification/price |
| GET | `/v1/x402/resources/{id}` | `x402:read` | Resource metadata + pricing + accepted assets |
| GET | `/v1/x402/resources/{id}/policy` | `x402:read` | Active policy chain |

### 5.3 Policies

| Method | Path | Scope | Purpose |
|---|---|---|---|
| GET | `/v1/x402/policies` | `commerce:policy` | List policies |
| POST | `/v1/x402/policies` | `commerce:policy` | Create policy |
| PATCH | `/v1/x402/policies/{id}` | `commerce:policy` | Update policy |
| POST | `/v1/x402/policies/simulate` | `commerce:policy` | Dry-run policy against context |
| GET | `/v1/x402/policies/decisions/{id}` | `x402:read` | Decision rationale |

### 5.4 Facilitators & Assets

| Method | Path | Scope | Purpose |
|---|---|---|---|
| GET | `/v1/x402/facilitators` | `x402:read` | List approved facilitators |
| POST | `/v1/x402/facilitators` | `commerce:admin` | Register facilitator |
| GET | `/v1/x402/facilitators/{id}/health` | `x402:read` | Health + performance metrics |
| GET | `/v1/x402/assets` | `x402:read` | Approved stablecoin assets + networks |
| POST | `/v1/x402/assets` | `commerce:admin` | Register asset |

### 5.5 Approvals (design; served by `approvals_router` in `services/api/value/x402/commerce_routes.py`)

| Method | Path | Scope | Purpose |
|---|---|---|---|
| GET | `/v1/approvals` | `approvals:read` | Queue with filters (status, priority, assignee) |
| GET | `/v1/approvals/{id}` | `approvals:read` | Approval detail + evidence |
| POST | `/v1/approvals/{id}/assign` | `approvals:write` | Assign approver |
| POST | `/v1/approvals/{id}/decide` | `approvals:write` + `commerce:approve` | approve/reject/escalate/hold |
| POST | `/v1/approvals/{id}/escalate` | `approvals:write` | Escalate to higher authority |
| POST | `/v1/approvals/{id}/revoke` | `approvals:write` | Revoke prior approval |
| POST | `/v1/approvals/{id}/replay` | `approvals:read` | Deterministic replay in Lab |
| GET | `/v1/approvals/{id}/evidence` | `approvals:read` | Full evidence bundle |
| GET | `/v1/approvals/{id}/preview` | `approvals:read` | Graph impact preview |

### 5.6 Commerce Analytics (`services/api/value/commerce/routes.py` extend)

| Method | Path | Scope | Purpose |
|---|---|---|---|
| GET | `/v1/commerce/revenue/{service_id}` | `commerce:read` | Service revenue over window |
| GET | `/v1/commerce/agents/{id}/economics` | `commerce:read` | Agent economic profile |
| GET | `/v1/commerce/cluster/{id}/spend` | `commerce:read` | Cluster spend analytics |
| GET | `/v1/commerce/treasury` | `commerce:admin` | Treasury balance + runway |
| GET | `/v1/commerce/facilitators/performance` | `commerce:read` | Performance matrix |

### 5.7 Admin

| Method | Path | Scope | Purpose |
|---|---|---|---|
| GET | `/v1/admin/tenants/{id}/commerce` | `commerce:admin` | Tenant commerce settings |
| PATCH | `/v1/admin/tenants/{id}/commerce` | `commerce:admin` | Update settings (approval posture, budgets, etc.) |
| GET | `/v1/admin/tenants/{id}/commerce/diagnostics` | `commerce:admin` | Reconciliation drift, stuck approvals |

### 5.8 SDK APIs (public)

| Method | Path | Scope | Purpose |
|---|---|---|---|
| POST | `/v1/sdk/x402/preflight` | `x402:read` | Resource availability + price quote |
| GET | `/v1/sdk/x402/entitlement/status` | `entitlements:read` | Active entitlement lookup |
| GET | `/v1/sdk/x402/receipts/{id}` | `x402:read` | Receipt retrieval |
| GET | `/v1/sdk/x402/stream` | `x402:read` | SSE/WebSocket for commerce events |

### 5.9 Error contracts

Typed errors (all using existing error patterns):
- `ChallengeRequiredError` (402)
- `ApprovalPendingError` (202 Accepted with approval_id)
- `ApprovalDeniedError` (403)
- `PolicyDeniedError` (403 with decision_id)
- `SettlementPendingError` (202)
- `SettlementFailedError` (402 retry-after)
- `UnsupportedAssetError` (400)
- `UnsupportedNetworkError` (400)
- `DuplicatePaymentError` (409 with existing capture_id)
- `EntitlementExpiredError` (401)
- `FacilitatorUnavailableError` (503)

Every route has: request schema, response schema, example payloads, integration tests, OpenAPI docs.


---

## 6. Event and Lake Specification

### 6.1 New Event Topics (`shared/events/economic_topics.py`)

All follow existing `aether.<domain>.<entity>.<action>` convention.

| Topic | Producer | Consumers |
|---|---|---|
| `aether.commerce.challenge.issued` | control_plane | lake, graph_mutations, analytics, Kyber stream |
| `aether.commerce.requirement.generated` | control_plane | lake |
| `aether.commerce.approval.requested` | approvals | lake, Kyber Command/Mission |
| `aether.commerce.approval.assigned` | approvals | lake, Kyber |
| `aether.commerce.approval.approved` | approvals | control_plane, lake, audit |
| `aether.commerce.approval.rejected` | approvals | control_plane, lake, audit |
| `aether.commerce.approval.escalated` | approvals | lake, Kyber |
| `aether.commerce.approval.expired` | approvals | lake, diagnostics |
| `aether.commerce.approval.revoked` | approvals | control_plane, lake, audit |
| `aether.commerce.payment.submitted` | control_plane | verification |
| `aether.commerce.verification.started` | verification | lake |
| `aether.commerce.verification.succeeded` | verification | settlement, lake |
| `aether.commerce.verification.failed` | verification | diagnostics, lake |
| `aether.commerce.settlement.started` | settlement | lake |
| `aether.commerce.settlement.pending` | settlement | lake, Kyber |
| `aether.commerce.settlement.completed` | settlement | entitlements, lake |
| `aether.commerce.settlement.failed` | settlement | diagnostics, lake |
| `aether.commerce.entitlement.granted` | entitlements | control_plane, lake |
| `aether.commerce.entitlement.reused` | entitlements | analytics, lake |
| `aether.commerce.entitlement.revoked` | entitlements | lake, audit |
| `aether.commerce.entitlement.expired` | entitlements | lake |
| `aether.commerce.access.granted` | control_plane | lake, fulfillment |
| `aether.commerce.access.denied` | control_plane | diagnostics, lake, audit |
| `aether.commerce.policy.denied` | policies | diagnostics, audit |
| `aether.commerce.facilitator.route_selected` | facilitators | lake |
| `aether.commerce.kyber.action_logged` | kyber_api | audit, lake |
| `aether.commerce.operator.action_logged` | any | audit, lake |
| `aether.commerce.replay.executed` | lab/approvals | audit |
| `aether.commerce.reconciliation.task_created` | settlement/diagnostics | Kyber Diagnostics |
| `aether.commerce.reconciliation.task_resolved` | diagnostics | lake, audit |

### 6.2 Event Schemas (`shared/events/economic_schemas.py`)

Every topic has a typed Pydantic payload with: `tenant_id`, `correlation_id`, `challenge_id` (if applicable), `actor_id`, `actor_type`, and domain-specific fields. Versioned (`schema_version`). Serialized via existing `Event.serialize()`.

### 6.3 Lake Tiers

**Bronze (raw)** — S3 partitioned by `tenant_id/date/topic/`:
- `commerce_events_raw/` — every event as JSONL

**Silver (normalized)** — Parquet, partitioned by tenant + day:
- `commerce_challenges/` — one row per challenge
- `commerce_approvals/` — one row per approval request (+ decision columns)
- `commerce_verifications/` — one row per verification attempt
- `commerce_settlements/` — one row per settlement FSM transition
- `commerce_entitlements/` — one row per grant/reuse/revoke/expire
- `commerce_access_grants/` — one row per grant
- `commerce_fulfillments/` — one row per fulfillment
- `commerce_policy_decisions/` — one row per evaluation

**Gold (aggregates)** — ClickHouse/Iceberg:
- `gold_spend_rate_1h` — spend per tenant per service per hour
- `gold_approval_latency` — percentiles per queue per day
- `gold_approval_volume` — counts per status per tenant per day
- `gold_service_revenue` — revenue per service per window
- `gold_settlement_health` — success/fail/pending rates per facilitator per chain
- `gold_facilitator_performance` — latency, verify rate, settle rate
- `gold_entitlement_reuse` — reuse count per entitlement per day
- `gold_duplicate_payment_risk` — dedup hits per tenant
- `gold_stablecoin_rail_usage` — volume per asset per network per day
- `gold_cluster_economic_anomalies` — cluster spend z-scores
- `gold_policy_denial_reasons` — top denial reasons per tenant

### 6.4 Rebuildability

Graph state in Neptune for commerce vertices/edges MUST be deterministically rebuildable from Silver tables. `shared/graph/economic_mutations.py` exposes:
- `rebuild_from_silver(tenant_id, since)` — replays commerce Silver records into graph mutations
- `verify_graph_consistency(tenant_id)` — compares Silver aggregates to graph traversal counts
- `reconciliation_drift(tenant_id)` — returns drift per vertex/edge type

This is exercised by the nightly reconciliation job and exposed via Diagnostics API.


---

## 7. Approval Model Specification

### 7.1 Mandatory approval at GA

At launch, **every spend-bearing access path** passes through `ApprovalService`. Mandatory approval is the Day-1 default (`DEFAULT_APPROVAL_REQUIRED_ALL` in `services/api/value/x402/policies.py`); it is not a config flag and cannot be set to false by self-service. Per-tenant opt-down requires explicit admin action with audit record.

### 7.2 States & transitions

```
pending → assigned → (approved | rejected | escalated | expired | revoked)
escalated → assigned (reassignment) | approved | rejected | expired
approved → revoked
```

All transitions persist to `approvals` Postgres table + emit event + write graph edge + write audit record.

### 7.3 ApprovalRequest model

```
ApprovalRequest {
  id, tenant_id, challenge_id, resource_id, requester_id (agent/user),
  amount_usd, asset, network, facilitator_id, priority (low|normal|high|critical),
  reason, context (dict), policy_decision_id, created_at, expires_at,
  status, assigned_to, decided_at, decided_by, decision_reason,
  escalation_chain[], evidence_bundle_url, replay_hash
}
```

### 7.4 Queue & assignment

- Queue backed by Postgres with Redis index for fast filter/sort.
- Default assignment: round-robin within approver pool, with capacity limits.
- Manual assignment from Kyber Command/Review.
- SLA: `normal` expires in 1h, `high` in 15m, `critical` in 5m. Configurable per tenant.

### 7.5 Decision inputs

Approver sees in Kyber Review:
- Challenge detail + resource detail
- Policy decision chain with rationale
- Budget/treasury impact preview
- Requester economic history (spend rate, denial rate)
- Duplicate-payment risk flag
- Facilitator health
- Graph impact preview (which edges/vertices will be written)
- Evidence bundle (related receipts, prior approvals, linked entitlements)

### 7.6 Override

`decide(action=override, reason=required)` allows admin-level bypass of a policy-denied request. Override is:
- Requires `commerce:admin` scope
- Always audited with reason
- Always emits `approval.approved` event with `override=true` flag
- Flagged in Kyber Review with distinct visual treatment

### 7.7 Replay

`POST /v1/approvals/{id}/replay` executes the approval in deterministic mock mode in Lab:
- Re-evaluates policies with original context
- Shows decision tree
- Does not mutate graph or emit production events
- Writes to `commerce_replay_log` table

### 7.8 Revoke

Approved requests can be revoked before settlement. Revoke:
- Cancels pending settlement attempts
- Marks entitlement (if minted) as revoked
- Emits `approval.revoked` + `entitlement.revoked` events
- Audits

### 7.9 Enforcement points

| Point | Enforcement |
|---|---|
| `ChallengeMiddleware` | Issues challenge but does not grant access until approval present |
| `control_plane.apply_decision` | Rejects if approval missing/expired/revoked |
| `entitlements.mint` | Requires valid approval_id in input |
| `graph writes` | `GRANTS_ACCESS_TO` edge never written without approval reference |


---

## 8. Kyber Integration Specification by Page

All pages follow: feature module → data hook → adapter → Zod schema → PermissionGate → action handler → real API → real event → audit. Degrades read-only if permission insufficient. Production default is observer posture.

### 8.1 Mission

| Panel | Feature module | Adapter | Permission | Actions |
|---|---|---|---|---|
| Recommended Actions | `features/commerce` | `lib/api/commerce.ts` | `commerce:read` / `approvals:write` | Acknowledge, assign, open approval queue, jump to Review |
| Approval Backlog Summary | `features/approvals` | `lib/api/approvals.ts` | `approvals:read` | Open queue, approve/reject/escalate if authorized |
| Treasury Runway | `features/commerce` | `lib/api/commerce.ts` | `commerce:read` | Open Treasury detail in Entities |
| Incidents | existing | existing | existing | Trigger safe incident actions (already supported) + commerce incident surfacing |

Empty/error/loading: skeleton cards; error states show retry + link to Diagnostics.

### 8.2 Live

| Panel | Feature module | Adapter | Permission | Actions |
|---|---|---|---|---|
| Event Stream (commerce) | existing + `features/commerce` | existing + commerce SSE | `commerce:read` | Acknowledge, route, escalate, inline approve/reject if authorized |
| Inline payment/approval | `features/approvals` | `lib/api/approvals.ts` | `approvals:write` | Approve/reject directly from stream row |
| Pivot | existing | existing | N/A | Jump to Review/Diagnostics/Entity detail |

### 8.3 Noesis (Graph Operator UI)

| Panel | Feature module | Adapter | Permission | Actions |
|---|---|---|---|---|
| Graph Canvas | existing + commerce nodes | `lib/api/commerce.ts` + existing graph api | `commerce:read` | Inspect, trace payment lifecycle |
| Object Actions | `features/approvals`, `features/entitlements` | adapters | `approvals:write`, `entitlements:write` | Apply hold, revoke entitlement, open explainability |
| Economic Path Trace | `features/commerce` | `lib/api/commerce.ts` | `commerce:read` | Trace challenge → grant across graph |
| Diff/Compare | existing | existing | `commerce:read` | Compare state transitions side-by-side |

### 8.4 Entities

| Panel | Feature module | Adapter | Permission | Actions |
|---|---|---|---|---|
| Entity Economic Profile | `features/commerce` | `lib/api/commerce.ts` | `commerce:read` | View spend, revenue, entitlements |
| Policy Posture Editor | `features/policies` | `lib/api/policies.ts` | `commerce:policy` | Update budget/asset/network constraints |
| Entitlement Management | `features/entitlements` | `lib/api/entitlements.ts` | `entitlements:write` | Refresh, revoke entitlements |
| Treasury Config | `features/commerce` | `lib/api/commerce.ts` | `commerce:admin` | Apply treasury preferences |
| Approval/Settlement History | `features/approvals`, `features/settlement` | adapters | `approvals:read`, `x402:read` | Inspect history |

### 8.5 Command

| Panel | Feature module | Adapter | Permission | Actions |
|---|---|---|---|---|
| Commerce Subsystem | `features/commerce` | `lib/api/commerce.ts` | `commerce:read` | View facilitator health, queue depth, assign ownership |
| Approval Backlog | `features/approvals` | `lib/api/approvals.ts` | `approvals:read` | Reroute queue, escalate SLAs |
| Incident routing | existing | existing | existing | Acknowledge/escalate commerce incidents |

### 8.6 Diagnostics

| Panel | Feature module | Adapter | Permission | Actions |
|---|---|---|---|---|
| Verification Failures | `features/commerce` | `lib/api/commerce.ts` | `commerce:read` | Open detail, trigger recheck |
| Settlement Drift | `features/settlement` | `lib/api/settlement.ts` | `commerce:read` | Open reconciliation task |
| Approval Expirations | `features/approvals` | `lib/api/approvals.ts` | `approvals:read` | Reassign, extend SLA |
| Reconciliation Tasks | `features/settlement` | `lib/api/settlement.ts` | `commerce:admin` | Resolve/suppress |
| Safe Replay/Recheck | `features/commerce` | `lib/api/commerce.ts` | `commerce:read` | Trigger safe replay |

### 8.7 Review

| Panel | Feature module | Adapter | Permission | Actions |
|---|---|---|---|---|
| Approval Queue | `features/approvals` | `lib/api/approvals.ts` | `approvals:read` | Filter, assign |
| Decision Form | `features/approvals` | `lib/api/approvals.ts` | `commerce:approve` | Approve, reject, escalate, annotate, require follow-up |
| Evidence Panel | `features/approvals` | `lib/api/approvals.ts` | `approvals:read` | Review evidence bundle |
| Graph Impact Preview | `features/approvals` | `lib/api/approvals.ts` | `approvals:read` | Preview graph writes before decision |
| Compare Evidence | `features/approvals` | `lib/api/approvals.ts` | `approvals:read` | Side-by-side with similar cases |

### 8.8 Lab

| Panel | Feature module | Adapter | Permission | Actions |
|---|---|---|---|---|
| Commerce Flow Replay | `features/commerce` | `lib/api/commerce.ts` | `commerce:read` | Deterministic replay of full lifecycle |
| Approval Scenario Replay | `features/approvals` | `lib/api/approvals.ts` | `approvals:read` | Replay with mutated policies |
| Settlement Scenario | `features/settlement` | `lib/api/settlement.ts` | `commerce:read` | Simulate pending/failed/disputed |
| Evidence Export | `features/approvals` | `lib/api/approvals.ts` | `approvals:read` | Export bundle for audit |
| Parity Check | existing | all adapters | `commerce:read` | Mock vs live parity tests |

### 8.9 Kyber technical integration rules (applied to all)

- Every adapter call passes through Zod validation at response boundary.
- Every mutation passes through PermissionGate.
- Every action emits `aether.commerce.kyber.action_logged` event with: `page`, `action`, `actor_id`, `tenant_id`, `target_id`, `result`.
- Mock mode: uses fixtures in `src/fixtures/commerce.ts` etc., no network.
- Staging: hits staging backend, real data, non-production events.
- Production: defaults to observer posture; action permissions must be explicitly granted via RBAC.
- Lab replay is deterministic: fixtures + replay seeds stored in `src/fixtures/commerce-replay/`.
- Every action-capable panel has e2e Playwright test covering auth/gated/loading/empty/error/success paths.


---

## 9. Stablecoin Support Specification

### 9.1 Day-1 assets

| Asset | Chain | Network | CAIP-2 | Contract/Mint | Decimals | Facilitator compat |
|---|---|---|---|---|---|---|
| USDC | Base | mainnet | `eip155:8453` | `0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913` | 6 | Aether-local, Circle, facilitator-v2 |
| USDC | Solana | mainnet | `solana:mainnet` | `EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v` | 6 | Aether-local, Circle, facilitator-v2 |

These two were the launch set. The networks accepted now are listed in [Stablecoin rails](STABLECOIN-RAILS.md).

### 9.2 Asset metadata (`STABLECOIN_ASSET` vertex)

```
{
  symbol, chain, network, caip2, issuer, contract_address, decimals,
  settlement_scheme (on-chain|facilitator|hybrid),
  facilitator_ids[], tenant_allow_state, treasury_preference_score,
  normalization_rules, risk_metadata, resource_compatibility[],
  created_at, active
}
```

### 9.3 Extensibility

- Adding a new asset = inserting a `STABLECOIN_ASSET` vertex + config. No code change.
- Adding a new network = adding chain metadata + verifier plugin in `verification.py`.
- Adding a new facilitator = `POST /v1/x402/facilitators` with endpoint, capabilities, approved asset list.
- Per-tenant asset allow/deny via `ACCEPTS_ASSET` edges with `tenant_id` property.

### 9.4 Verification by chain

- **Base (USDC):** `BaseUSDCVerifier` validates tx_hash on Base RPC, checks ERC-20 Transfer event, confirms recipient/amount/confirmations.
- **Solana (USDC):** `SolanaUSDCVerifier` validates signature on Solana RPC, checks SPL Transfer, confirms recipient/amount/slot.

Both support facilitator-delegated verification as primary with local verification as fallback.

### 9.5 Out of scope

- Trading, swapping, or price discovery.
- Non-stablecoin assets.
- Non-Base/non-Solana rails (architected, not shipped).
- External provider asset catalogs (second wave).


---

## 10. Auth / Compliance / Audit Specification

### 10.1 New permission scopes (`shared/auth/auth.py`)

- `commerce:challenge`, `commerce:verify`, `commerce:settle`
- `commerce:approve`, `commerce:review`, `commerce:policy`
- `commerce:admin`, `commerce:read`
- `approvals:read`, `approvals:write`
- `entitlements:read`, `entitlements:write`
- `resources:admin`

### 10.2 Kyber roles

| Role | Scopes |
|---|---|
| viewer | `*:read` only |
| operator | viewer + `approvals:write`, `entitlements:write`, `commerce:settle` |
| approver | operator + `commerce:approve`, `commerce:review` |
| admin | all commerce scopes including `commerce:admin`, `resources:admin`, `commerce:policy` |

### 10.3 Tenant isolation

All commerce vertices use tenant-prefixed keys. All Postgres queries filter by `tenant_id`. All events carry `tenant_id`. Cross-tenant reads denied at repo layer. Admin dashboards require explicit `tenant_scope=` parameter with audit.

### 10.4 DSR / GDPR cascade

Extend `gdpr/data_subject_rights/dsr_engine.py`:

| Object | DSR action |
|---|---|
| PAYMENT_REQUIREMENT | pseudonymize requester_id |
| APPROVAL_REQUEST/DECISION | pseudonymize requester/approver |
| ENTITLEMENT | pseudonymize holder |
| ACCESS_GRANT | pseudonymize holder |
| FULFILLMENT | pseudonymize |
| PAYMENT_RECEIPT / SETTLEMENT | retain (financial record obligation) but pseudonymize PII fields |

Cascade: user DSR → user's agents → agents' entitlements/approvals → pseudonymize across all commerce vertices.

### 10.5 Audit actions (`audit_engine.py`)

Add: `CHALLENGE_ISSUED`, `APPROVAL_REQUESTED`, `APPROVAL_DECIDED`, `APPROVAL_OVERRIDE`, `APPROVAL_REVOKED`, `VERIFICATION_COMPLETED`, `SETTLEMENT_COMPLETED`, `ENTITLEMENT_MINTED`, `ENTITLEMENT_REVOKED`, `ACCESS_GRANTED`, `ACCESS_DENIED`, `POLICY_DENIED`, `RESOURCE_REGISTERED`, `RESOURCE_UPDATED`, `FACILITATOR_REGISTERED`, `TREASURY_UPDATED`, `POLICY_UPDATED`, `KYBER_ACTION`, `COMMERCE_OVERRIDE`.

Every transition persists to audit store with actor, timestamp, tenant, correlation_id, before/after state.

### 10.6 Privacy-aware field masking

Extend `shared/privacy/access_control.py`:
- `tx_hash`: `internal` tier, visible to `operator+`
- `wallet_address`: `confidential`, visible to `compliance+`
- `amount_usd`: `internal`, visible to `operator+`
- `payer_agent_id`: `internal`, masked for `viewer`
- `approval reason`: `confidential`, visible to `approver+`

### 10.7 Replay protection

- `Payment-Identifier` required on all verify submissions, Redis TTL 24h, dedupe returns existing capture.
- SIWX nonces for entitlement reuse.
- Settlement FSM idempotent on tx_hash.

### 10.8 Rate limiting / abuse controls

- Existing tier-based rate limiter extended with commerce-specific buckets: `challenge_rpm`, `verify_rpm`, `approval_rpm`.
- Per-tenant hard caps on pending approvals (default 10k) and open entitlements.
- Suspicious duplicate-payment pattern → circuit breaker halts tenant commerce ops + Diagnostics alert.

### 10.9 Mandatory approval enforcement

Enforced at 4 layers (see §7.9) — any bypass attempt emits `commerce.override` audit and alerts on Command page.


---

## 11. Observability / Support Specification

### 11.1 Metrics (Prometheus, extending existing `metrics` interface)

- `commerce_challenges_issued_total{tenant,resource,asset,network}`
- `commerce_approvals_requested_total{tenant,priority}`
- `commerce_approvals_decided_total{tenant,decision}`
- `commerce_approval_latency_seconds{tenant,priority}` (histogram)
- `commerce_verifications_total{tenant,facilitator,result}`
- `commerce_settlement_duration_seconds{facilitator,chain}` (histogram)
- `commerce_settlement_state{tenant,state}` (gauge)
- `commerce_entitlements_active{tenant}` (gauge)
- `commerce_entitlement_reuse_total{tenant}`
- `commerce_access_granted_total{tenant,resource}`
- `commerce_access_denied_total{tenant,reason}`
- `commerce_policy_denials_total{tenant,policy_type}`
- `commerce_facilitator_health{facilitator}` (gauge)
- `commerce_duplicate_payment_detected_total{tenant}`
- `commerce_graph_mutations_total{vertex_type,edge_type}`
- `commerce_reconciliation_drift{tenant,type}` (gauge)

### 11.2 Structured logs

Every commerce operation logs with: `correlation_id`, `tenant_id`, `challenge_id`, `actor_id`, `resource_id`, `action`, `result`, `duration_ms`. Logs route to existing logger infrastructure.

### 11.3 Trace IDs / request IDs

Extend existing `X-Request-ID` correlation through challenge → approval → verify → settle → entitle → grant → fulfill, all sharing a single `correlation_id`.

### 11.4 Diagnostics endpoints

- `GET /v1/diagnostics/commerce/health` — health of all commerce subsystems
- `GET /v1/diagnostics/commerce/stuck-approvals` — list stuck approvals
- `GET /v1/diagnostics/commerce/settlement-drift` — pending/failed settlements
- `GET /v1/diagnostics/commerce/reconciliation` — graph vs silver drift
- `POST /v1/diagnostics/commerce/replay/{correlation_id}` — safe replay
- `POST /v1/diagnostics/commerce/recheck/{settlement_id}` — force recheck

As implemented, every `/v1/diagnostics/**` route except the tenant's own SDK
heartbeat, health and silent-SDK routes admits only platform operators.

### 11.5 Circuit breakers

- Facilitator failure rate > 20% over 5m → pause that facilitator, route around it.
- Tenant duplicate-payment spike > 10/min → halt tenant commerce, Diagnostics alert.
- Settlement failure rate > 15% → page Command with incident.

### 11.6 Dashboards (Grafana)

- Approval Queue dashboard
- Settlement Health dashboard
- Facilitator Performance dashboard
- Stablecoin Rail Usage dashboard
- Commerce Revenue dashboard
- Reconciliation Drift dashboard

### 11.7 Alerts

- Approval latency p95 > SLA → warn
- Settlement failure rate > 5% for 10m → critical
- Facilitator health down → critical
- Reconciliation drift > 0 → warn (daily job)
- Mandatory approval bypass attempt → critical

### 11.8 Reconciliation tools

Nightly job: `reconcile_commerce(tenant_id)`:
1. Reads Silver tables
2. Replays into temp graph
3. Diffs against production graph
4. Writes drift records to `commerce_reconciliation_tasks`
5. Surfaces in Kyber Diagnostics

### 11.9 Retry / dead-letter

- Verification retries: 3 attempts with exponential backoff before failure.
- Settlement retries: configurable per facilitator, default 5 attempts over 30m.
- Dead-letter queue for events that fail consumer processing 5x → Diagnostics surface.

### 11.10 Support answer coverage

Every support-required question in §17 has a direct diagnostic path:

| Question | Answer via |
|---|---|
| Why denied? | `GET /v1/x402/explain/{challenge_id}` → decision tree |
| Why approval required? | policy_decision_id on challenge |
| Who approved/rejected? | approval.decided_by, audit record |
| Why retried? | settlement retries[] on receipt |
| Why entitlement reused/expired? | entitlement.reuse_count, .expires_at, audit |
| Why Kyber escalated? | event `approval.escalated` with reason |
| Which policy fired? | policy_decision.active_rules[] |
| Which facilitator/network/asset? | route on authorization |
| Settlement pending/failed? | settlement.state + retries |
| What graph state written? | `GET /v1/x402/explain/{id}` returns graph diff |
| Kyber mock vs live? | event carries `kyber_mode` field |

### 11.11 Runbooks

See §14.


---

## 12. Full Testing Plan

### 12.1 Backend unit tests (`tests/unit/commerce/`)

- `test_x402_v2_challenge_normalization.py`
- `test_x402_v1_legacy_compat.py`
- `test_price_policy_resolution.py`
- `test_budget_treasury_policy.py`
- `test_approval_routing.py`
- `test_approval_expiry.py`
- `test_approval_mandatory_enforcement.py`
- `test_entitlement_evaluation.py`
- `test_entitlement_siwx_reuse.py`
- `test_settlement_fsm.py`
- `test_settlement_retry.py`
- `test_idempotency.py`
- `test_asset_network_compatibility.py`
- `test_facilitator_selection.py`
- `test_facilitator_failover.py`
- `test_auth_scopes.py`
- `test_graph_mutation_builders.py`
- `test_graph_rebuild_determinism.py`
- `test_policy_engine.py`
- `test_policy_simulation.py`

### 12.2 Backend integration tests (`tests/integration/commerce/`)

- `test_end_to_end_happy_path.py` — challenge → approval → pay → verify → settle → entitle → grant → fulfill
- `test_approval_reject_path.py`
- `test_approval_expire_path.py`
- `test_approval_revoke_cascade.py`
- `test_approval_override.py`
- `test_all_aether_native_resources.py` — every registered protected resource class
- `test_duplicate_payment_path.py`
- `test_settlement_pending_path.py`
- `test_settlement_failed_retry.py`
- `test_policy_denied_path.py`
- `test_unsupported_asset.py`
- `test_unsupported_network.py`
- `test_cross_tenant_isolation.py`
- `test_lake_to_graph_rebuild.py`
- `test_entitlement_reuse_flow.py`
- `test_siwx_session_binding.py`
- `test_facilitator_outage_failover.py`
- `test_legacy_v1_capture_still_works.py`

### 12.3 Contract tests (`tests/contract/`)

- API schema contracts (OpenAPI snapshot + breaking-change detection)
- Event schema contracts (version pinning + forward compatibility)
- SDK compatibility (web, react-native, iOS, android)
- Kyber adapter Zod parity
- Permission enforcement per route

### 12.4 Kyber tests (`apps/kyber-web/src/test/`)

Per page (Mission, Live, Noesis, Entities, Command, Diagnostics, Review, Lab):
- Action-capable panels render with correct permissions
- Inline action states (loading/success/error/denied)
- Mock vs live parity
- Production read-only fallback
- PermissionGate enforcement
- Zod validation rejects malformed responses
- E2E Playwright: auth → navigate → action → verify backend effect → verify audit

Specific flows:
- Review: approve, reject, escalate, annotate
- Diagnostics: resolve, replay, recheck
- Entities: policy edit, entitlement revoke
- Noesis: graph action, hold application
- Mission/Live: inline actions
- Lab: replay determinism, evidence export

### 12.5 End-to-end tests (`tests/e2e/`)

- `e2e_h2a_delegated_purchase.py` — user delegates agent to buy access
- `e2e_a2a_paid_service_invocation.py` — agent pays another agent
- `e2e_mandatory_approval_flow.py` — approval gates every spend class
- `e2e_a2h_escalation.py` — agent escalates to human
- `e2e_team_policy_propagation.py` — admin policy changes cascade
- `e2e_kyber_action_full_trace.py` — Kyber action → backend effect → audit → graph
- `e2e_evidence_trail.py` — evidence consistent across Review/Diagnostics/Entities/Noesis

### 12.6 Regression / perf / failure tests

- Existing graph layers still intact (snapshot tests on legacy endpoints)
- Legacy x402 capture still functions
- ML outputs unchanged
- WebSocket fan-out under load (1k concurrent clients)
- Dependency degradation (Redis/Postgres/facilitator outage)
- Malformed payloads (fuzz testing on challenge/verify/settle endpoints)
- Stale entitlement handling
- Replay/idempotency contention (parallel identical Payment-Identifier)
- Neptune failover

### 12.7 Coverage gates

- Unit: ≥ 85% on new modules
- Integration: 100% of lifecycle paths
- E2E: 100% of locked requirements
- Contract: 100% of new API/event schemas
- Kyber: 100% of action-capable panels

### 12.8 CI enforcement

All tests must pass in CI before merge. Contract tests block breaking changes. Kyber Playwright must pass on mock + staging.


---

## 13. Rollout / Migration Plan

### 13.1 Feature flags

- `COMMERCE_CONTROL_PLANE_ENABLED` (master flag, default off)
- `COMMERCE_CHALLENGE_MIDDLEWARE_ENABLED` (per-tenant)
- `COMMERCE_FACILITATOR_VERIFY_ENABLED` (per-facilitator)
- `COMMERCE_LOCAL_VERIFY_FALLBACK` (default true)
- `COMMERCE_KYBER_ACTIONS_ENABLED` (per-role, per-page)
- `IG_X402_LAYER` (existing, kept on)

### 13.2 Phased rollout

**Phase 0 — Code landed, flag off (Week 0)**
- All new modules merged behind flags.
- Existing capture path unaffected.
- Schema migrations applied (new Postgres tables).
- Neptune schema extended (enum additions, no backfill required).

**Phase 1 — Internal tenant, mock facilitators (Week 1)**
- Flag on for internal dev tenant.
- Mock facilitator for local verification.
- Kyber in mock mode.
- Full lifecycle exercised via e2e tests.

**Phase 2 — Internal tenant, real Base/Solana verifiers (Week 2)**
- Real verifiers wired.
- Facilitator registry seeded.
- Kyber staging mode.
- Diagnostics + reconciliation validated.

**Phase 3 — Pilot tenant (Week 3)**
- One friendly pilot tenant onboarded.
- All Aether-native protected resources registered.
- Mandatory approval enforced.
- Kyber operator training.

**Phase 4 — GA (Week 4)**
- Flag enabled for all tenants.
- All protected resources covered.
- Kyber action RBAC deployed.
- Runbooks published.

**Phase 5 — External providers (post-GA)**
- Second-wave scope, architected but deferred.

### 13.3 Migration of existing x402 data

- Existing `CapturedX402Transaction` records are treated as legacy v1 captures.
- Backfill job: for each legacy capture, emit synthetic `PAYMENT_REQUIREMENT` → `PAYMENT_RECEIPT` → `SETTLEMENT` (state=completed) → `ENTITLEMENT` (state=expired) vertices so historical data aligns with new schema. No mandatory approval retroactively synthesized.
- Backfill is idempotent, resumable, tenant-scoped, opt-in per tenant.

### 13.4 Rollback plan

- Disable `COMMERCE_CONTROL_PLANE_ENABLED` → new challenges fail open to existing capture flow.
- Rollback graph mutations: `shared/graph/economic_mutations.py` has inverse mutators for every forward mutator.
- Event consumers are additive; disabling flag stops event production, consumers idle.
- Postgres migrations are additive (new tables only); no destructive changes.

### 13.5 Schema migrations

- `migrations/YYYYMMDD_commerce_tables.sql` — creates all Postgres tables.
- `migrations/YYYYMMDD_commerce_indexes.sql` — indexes on tenant_id, challenge_id, approval status, settlement state.
- `migrations/YYYYMMDD_commerce_seed.sql` — seeds assets (USDC Base/Solana), default policies.

### 13.6 SDK rollout

- Web SDK: `X402PaymentEvent` already exists; add preflight client, entitlement status client.
- New SDK version bump (minor, non-breaking).
- Published after backend GA.


---

## 14. Risks and Mitigations

| Risk | Severity | Mitigation |
|---|---|---|
| Mandatory approval creates SLA pressure | High | Auto-assignment, tiered SLAs, high-capacity approver pools, Command-page SLA dashboards |
| Facilitator outage halts paid flows | High | Multi-facilitator failover, local verification fallback, circuit breakers |
| Graph write volume spikes | Med | Batch graph mutations, existing 30s snapshot cadence preserved, backpressure |
| Duplicate payments | High | Payment-Identifier idempotency + Redis TTL + SIWX nonces + FSM idempotency |
| Kyber action loops (unintended cascading approvals) | Med | Idempotent action keys, confirm-before-write on graph mutations, replay isolation |
| Reconciliation drift between graph and lake | Med | Nightly job, drift metric, Diagnostics surface, deterministic rebuild |
| Legacy v1 capture drift | Med | Keep legacy path functional; back-compat tests; canonicalize via `control_plane.handle_legacy_capture` |
| RBAC gaps in Kyber | High | PermissionGate on every panel, production default observer, test coverage of denied paths |
| Override abuse | High | Admin-only scope, mandatory reason, audit trail, Command alert |
| Approval backlog stalls | High | SLA alerts, escalation chain, backlog gauges, auto-expiry |
| Cross-tenant leakage | Critical | Tenant-prefixed graph keys, repo-level tenant filters, integration test |
| Base/Solana RPC failures | Med | RPC pool, retries, fallback facilitator |
| Mock/live parity drift | Med | Parity tests in Lab, schema contracts |
| Event consumer lag | Med | DLQ, consumer lag alerts, backpressure |
| Audit log bloat | Low | Retention policy, compression, existing audit infra |
| Documentation drift | Med | Docs-as-code, PR checklist requires doc update, CHANGELOG enforced |
| External provider design debt | Low | Architected in asset/facilitator registry; clearly deferred |


---

## 15. Open Product Decisions Still Requiring Confirmation

1. **Approver pool composition** — Who are the default approvers per tenant? Product ops, tenant admins, or dedicated commerce-approver role? *(Recommendation: tenant admins as Day-1 default with opt-in dedicated pool.)*
2. **Default SLA values** — Confirm 5m/15m/1h for critical/high/normal or adjust per operational capacity.
3. **Treasury model** — Per-tenant single treasury vs per-agent sub-budgets at GA? *(Recommendation: per-tenant treasury + optional per-agent sub-budgets, configurable.)*
4. **Legacy v1 capture sunset** — Keep indefinitely or sunset N months post-GA?
5. **Override visibility** — Should override events surface to tenant admins or only internal ops?
6. **Facilitator cost model** — Do we charge per verification, or absorb? Affects treasury accounting.
7. **Entitlement TTL defaults** — 1h? 1 day? Per-resource configurable? *(Recommendation: per-resource, defaulted to 15m for ephemeral, 24h for subscription.)*
8. **SIWX scope** — Which chains/wallets for SIWX reuse at GA? *(Recommendation: Base + Solana only at GA, matching rail scope.)*
9. **Operator training requirement** — Is live Kyber action access gated on training certification?
10. **Evidence bundle retention** — 90 days? 1 year? Audit requirement dictates.
11. **Cross-tenant analytics** — Allowed for global Aether ops? If yes, what anonymization?
12. **External provider integration priority** — Which external providers first in second wave?

---

## 16. Final Definition of Done

The Agentic Commerce Day-1 build is complete only when **every** item below is true and verified:

**Coverage**
- [ ] Every Aether-native protected resource class is registered in the Protected Resource Registry.
- [ ] Every spend class is behind mandatory approval by default.
- [ ] USDC on Base and USDC on Solana are fully operational through verification and settlement.

**Enforcement**
- [ ] Approval is enforced before final paid access at all 4 enforcement layers (middleware, control_plane, entitlements, graph writes).
- [ ] No access grant exists without a corresponding approved `APPROVAL_REQUEST`.
- [ ] Mandatory approval cannot be self-service disabled.

**Lifecycle persistence**
- [ ] Challenge, approval, verification, settlement, entitlement, access grant, fulfillment all persist to Postgres + Silver lake + graph.
- [ ] Graph state is deterministically rebuildable from Silver tables.
- [ ] Every lifecycle transition emits a typed event with correlation_id.

**Kyber**
- [ ] All 8 Kyber pages expose real, audited commerce actions per §8.
- [ ] Every action hits a real API, emits a real event, writes an audit entry.
- [ ] PermissionGate enforced on every action; production defaults to observer.
- [ ] Mock/staging/live parity validated by Lab tests.
- [ ] No fake "live" controls, no placeholder actions.

**Graph explainability**
- [ ] `GET /v1/x402/explain/{challenge_id}` returns full lifecycle trace.
- [ ] Graph queries answer: why access, why denied, which policy, which facilitator.

**Compliance & audit**
- [ ] Every approval/settlement/entitlement/access/policy transition is audited.
- [ ] DSR cascade covers all commerce vertex types.
- [ ] Tenant isolation verified by integration test.
- [ ] Privacy field masking applied per tier/role.

**Support**
- [ ] Every question in §11.10 has a working diagnostic path.
- [ ] Runbooks published for: stuck approval, failed settlement, facilitator outage, reconciliation drift, override review.
- [ ] Diagnostics endpoints live and tested.

**Admin**
- [ ] Admins can configure tenant commerce settings safely (approval posture, budgets, facilitators, assets, treasury).
- [ ] Config changes audited.

**Docs**
- [ ] `COMMERCE-CONTROL-PLANE.md`, `APPROVAL-MODEL.md`, `PROTECTED-RESOURCES.md`, `STABLECOIN-RAILS.md`, `Kyber-OPERATOR-GUIDE.md`, `SUPPORT-DEBUG-GUIDE.md` all published.
- [ ] `INTELLIGENCE-GRAPH.md` amended with L3b control plane.
- [ ] CHANGELOG updated with migration notes.
- [ ] No documentation drift from code.

**Tests**
- [ ] Unit coverage ≥ 85% on new modules.
- [ ] All integration lifecycle paths tested.
- [ ] All e2e locked-requirement flows tested.
- [ ] Contract tests pin API/event schemas.
- [ ] Kyber Playwright covers all action-capable panels.
- [ ] All tests pass in CI.

**Rollout**
- [ ] All new code behind feature flags.
- [ ] Phased rollout plan executed through Phase 4 GA.
- [ ] Rollback plan validated in staging.
- [ ] Schema migrations are additive and reversible.

**Cleanliness**
- [ ] No stubs in core paths.
- [ ] No TODO-only branches.
- [ ] No placeholder APIs.
- [ ] No graph writes that nothing reads.
- [ ] No pages without real backend effects.
- [ ] No unowned operational paths.
- [ ] No untested critical flows.

When all boxes are checked, Agentic Commerce ships.
