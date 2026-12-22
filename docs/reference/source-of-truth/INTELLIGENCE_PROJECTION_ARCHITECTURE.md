---
title: Intelligence Projection Architecture
slug: source-of-truth/intelligence-projection-architecture
section: reference
visibility: I
audience: [architect, dev-senior]
status: stable
since_version: 0.1.0
source_files: [packages/shared/contracts/intelligence-projection-registry.json, scripts/lib/intelligence_projection_validation.py, scripts/validate_intelligence_projections.py, services/api/shared/intelligence_projections/__init__.py, services/api/shared/intelligence_projections/contracts.py, services/api/shared/intelligence_projections/errors.py, services/api/shared/intelligence_projections/generated_registry.py, services/api/shared/intelligence_projections/provider.py, services/api/shared/intelligence_projections/readiness.py, services/api/shared/intelligence_projections/registry.py]
last_synced_commit: 99736fed
canonical_owner: platform@aether
estimated_read_minutes: 10
toc_depth: 3
---

# Intelligence Projection Architecture

A **360** is an **intelligence projection over canonical Aether truth**. It is
**not a competing system of record**. The authoritative decision record is
`docs/architecture/decisions/ADR-010-intelligence-projection-plane.md`; this document is
the enforceable source of truth for the plane's contracts, inventory,
migration rules, and anti-patterns. When this document and the registry
disagree, the registry and its validator win.

## 1. Definition

A 360 composes a view by **reading canonical authorities** — identity,
relationship facts, graph, evidence, temporal, measurement, UPR, and the rest
of the curated `AUTHORITY_INDEX` — and, when it writes, **writes only through
the Graph Mutation Gateway** (`MutationIntent` → `GraphMutationGateway.apply`).
`ownsCanonicalTruth` is structurally `false` for every projection; the
architecture validator hard-fails on anything else.

- **Projections read Gold.** Silver projectors write Silver; projections read
  Gold and the canonical planes. The projector-ownership registry is never an
  authority of a projection.
- **Reads are scoped.** Every projection request is tenant-scoped,
  server-authoritative, and bounded (`PageRequest`, `TimeRangeFilter`,
  `as_of` from the temporal kernel).
- **Writes are gated.** Default `graphMutationPolicy` is `read_only` (no write
  path at all). `canonical_gateway_only` projections write only through the
  gateway.
- **Claims are evidenced.** Every claim in a projection result carries a
  reused `EvidenceRef`; a claim that cannot be grounded is a typed section
  state, never a silent assertion.

## 2. The tetris inventory — what exists today

The technical projection registry currently has **25 projections**: 9 are
marked `implemented` and 16 are `in_flight`. These are projection-plane
convergence states, not claims that all product 360 requirements are complete.
The registry is the authoritative technical inventory and maps each projection
to its routes, surfaces, services, dependencies, and declared pending
authorities.

The product 360 contract is a separate catalog in the same registry. It has
**19 product surfaces** with subject kinds, required and optional domain slots,
canonical authority references, candidate projection/section bindings,
policy, freshness, evidence, and lens requirements. As of 2026-12-22, all 19
are marked `source_aligned`, confirming that the product contract has been
reconciled with the original full blueprint. This is a catalog-level source
alignment state; it does not attest that every required slot has a complete
provider path. A `catalog_only` binding is a declared requirement, not proof
that a provider path is live. The complete surface list and slot matrix is
published in [`docs/product/360-surfaces.md`](../../product/360-surfaces.md).

The shared authenticated frame route, composition and policy contracts,
direct provider paths for selected slots, and route-level matrix coverage are
implemented across the catalog. The matrix proves request routing, tenant
scope, policy ordering, and composition behavior; it does not turn an unbound
slot or an `in_flight` projection into a completed provider. Remaining work
includes agent action-scoped authority, external execution receipts, and
provider convergence across required slots.

### Surface capability catalog (21 entries) — `packages/shared/contracts/surface-capability-registry.json`

This exploration/query capability catalog is distinct from the 19 product
360 surfaces: `graph`, `profile360`, `campaign360`, `cluster360`, `geo`,
`journeys`, `timeline`, `product_intelligence`, `temporal_observatory`,
`comparison_workbench`, `outcome360`, `economic360`, `connection360`,
`support360`, `infrastructure360`, `social360`, `temporal360`, `risk360`,
`population360`, `geographic360`, and `fraud360`. Temporal modes are
`window|as_of|compare|relative`. A surface capability declaration alone does
not attest provider coverage. Projection providers are registered at boot;
the shared Experience360 frame route composes governed reads, and
`infrastructure360` additionally owns the read-only `/v1/infrastructure`
route classified in `config/route_registry.yaml`.

### Per-projection inventory

| id | kind | existing work today (mounted routes / services) | `surfaceIds` (resolved) | declared gaps (`pending`) |
|---|---|---|---|---|
| profile360 | entity_360 | `/v1/profile360`, `/v1/profile`; `services/api/identity/profile/` aggregator/composer; `profile360` surface + tenant & Kyber pages | profile360 | — |
| agent360 | agentic_360 | `/v1/agent`, `/v1/agents`, `/v1/profile360/{type}/{id}` (AgentProfile360Composer); `services/api/actions/agent/`, `agentic_observability` | profile360 | — |
| relationship360 | relationship_360 | `/v1/graph` (relationship paths, H2H/A2A layers), `/v1/semantic` (`gold_relationship_semantic_state`), `/v1/entities` | graph, profile360 | — |
| social360 | relationship_360 | `/v1/profile/{id}/social-intelligence` (single endpoint, served by the profile handler) | profile360 | thin — folded into profile |
| episode360 | sequence_360 | `/v1/journeys`, `/v1/events`; `services/api/journeys/measurement/episodes/`; exact episode-recorded observation and canonical outcome ID joins | journeys, timeline | spine `journey_continuity`; full activity/session, policy, and freshness coverage |
| communication360 | sequence_360 | `/v1/comms`, `/v1/contact`, `/v1/delivery`, `/v1/notifications`; `services/api/journeys/comms/repository` feeds profile summary | timeline, profile360 | metricRefs: `email_open_rate`/`click`/`reply` resolve |
| execution360 | sequence_360 | historical `/v1/agents/{id}/executions` rows, `/v1/agent/runs`, `/v1/jobs`, `/v1/flows`, `/v1/computations`; exact `workflow_run` joins through stored tenant-scoped AgentExecution references and matched invocation evidence | timeline | workflow-wide step coverage, standalone run and telemetry joins, external execution receipts |
| workflow360 | context_360 | shared frame route; `services/api/intelligence/workflow/`; exact tenant/run invocation, AgentExecution, trigger, approval, and referenced outcome evidence | timeline | workflow definitions/state, complete steps and actors, causal outcome attribution, risk, policy, freshness |
| signals360 | context_360 | shared frame route; `services/api/intelligence/signals/`; exact SDK event classification and source-event campaign touchpoint joins | profile360 | source attribution, semantic normalization, risk authority, complete subject coverage, freshness |
| temporal360 | context_360 | **`implemented`** (T2.4) — `Temporal360Provider` in `services/api/graph/temporal360/`; the `graph_history_replay` spine resolved by a read-side knowledge-time reconstruction (`shared/graph replay_state` + ledger-prefix reads, `services/api/graph/temporal360/history_replay.py`); reads bitemporal `as_of`/`compare` | temporal360 | — (zero pending; `converged`, `docs/architecture/blueprints/temporal360.md`) |
| geographic360 | context_360 | **`implemented`** (G4.5) — `Geographic360Provider` in `services/api/graph/geographic360/` over governed location facts (`LocationFactRepository`, table `location_facts`, in-memory/asyncpg); reads canonical `location_facts` (`geo` legacy service); `context_capsule_semantics` spine resolved (`services/api/graph/geographic360/capsule_semantics.py`); DSR coverage — `location_facts` revoke | geographic360 | — (zero pending; `converged`, `docs/architecture/blueprints/geographic360.md`; `projectionDependencies profile360/temporal360` remain `in_flight` → region/posture lenses degrade, never lie) |
| population360 | context_360 | **`implemented`** (P3.5) — `Population360Provider` in `services/api/identity/population360/` over governed membership (`PopulationMembershipGovernor`, MEMBER_OF-via-gateway, append-only `population_definition_versions`, DSR coverage — `services/api/identity/population`); `grouping_membership` spine resolved | population360 | — (zero pending; `converged`, `docs/architecture/blueprints/population360.md`; `projectionDependencies profile360/relationship360` remain `in_flight` → demographic lens / relationship semantics degrade, never lie) |
| cluster360 | operational_workbench | `/v1/clusters`; `cluster360` surface + tenant page | cluster360, graph | — |
| outcome360 | measurement_360 | **`implemented`** (S2) — `Outcome360Provider` in `services/api/journeys/measurement/outcome/`; reads outcome ledger + measurement engine (`gold_materializer`, `journey_compiler`); reads canonical `outcome_facts`/`measurement_contract`/`graph`/`evidence` | campaign360, outcome360 | — (zero pending; `migrationMode: converged`, `docs/architecture/blueprints/outcome360.md`) |
| economic360 | measurement_360 | **`implemented`** (S3) — `Economic360Provider` in `services/api/value/economic/`; reads `ai_costs`/`ai_models`/`computed_results`/`value_diagnostics` + `economic-metrics.ts` taxonomy; USD-safe value semantics (`value.value`), no cross-currency sums | campaign360, product_intelligence, economic360 | — (metricRefs `revenue`/`campaign_spend`/`campaign_roas`/`campaign_cac`/`campaign_ltv` all resolve; zero pending; `converged`, `docs/architecture/blueprints/economic360.md`; `projectionDependencies profile360/relationship360` remain `in_flight` → those sections degrade, never lie) |
| commerce360 | context_360 | shared frame route; `Commerce360Provider` reads tenant-scoped product/offer catalog lifecycle evidence | product_intelligence | inventory availability, current offer price, and freshness |
| campaign360 | measurement_360 | `/v1/campaigns`, `/v1/campaign-sources`, `/v1/mapping-review`, `/v1/campaign-quality`; campaign materializer; measurement campaign engine | campaign360, comparison_workbench | metricRefs `conversion_rate`/`attributed_conversions`/`revenue`/`touchpoints` resolve |
| risk360 | risk_360 | `/v1/risk-overlays` (`FEATURE_RISK_OVERLAYS`: classified in the route registry, on in staging, off by default and in production), `/v1/capability-risk`; CIS gateway | graph, comparison_workbench | flag-gated today |
| fraud360 | risk_360 | `/v1/fraud`, `/v1/fraud/networks`; `services/api/intelligence/fraud/`, `fraud_networks/` | graph | — |
| source360 | operational_workbench | `/v1/imports`, `/v1/kyber/imports`, `/v1/providers`; UPR; `services/api/journeys/traffic/classifier.py` | campaign360 | — |
| connection360 | operational_workbench | `/v1/integrations/connectors`, `/v1/provider-connections`, `/v1/client-sync`; `provider_runtime` connections/credentials/health | (**new surface `connection360` added in P0**) | spine `reconciled_control_plane` (`in_flight` as of the Post-734 Program A+B slice; formerly a pending authority) |
| support360 | operational_workbench | `services/api/journeys/support360/`; canonical case lifecycle plus case-linked, body-suppressed communication metadata using exact tenant, provider connection, and source case keys | support360 | callbacks, participants, SLA, journeys, agent assignment, risk, value, outcome, source-history completeness, freshness |
| infrastructure360 | infrastructure_360 | **`implemented`** (S4) — 19th projection; `Infrastructure360Provider` in `services/api/graph/infrastructure/` (read-only, `graphMutationPolicy: read_only`, no write path); `GET /v1/infrastructure/{subject_kind}/{subject_id}` + `/health` (classified in `config/route_registry.yaml`); reads `infrastructure_facts`/`infrastructure_state`/`deployments` authorities over the `infrastructure_model` spine | infrastructure360 | — (zero pending; `converged`, `docs/architecture/blueprints/infrastructure360.md`) |
| memory360 | context_360 | shared frame route; tenant memory records, semantic graph, consent decisions, and evidence | profile360 | complete source links, current policy evaluation, and freshness |

**Tetris mechanics.** Existing technical projection rows (all 24) sit on the board with their
real coordinates (routes → `legacyBindings`, surfaces → `surfaceIds`, metrics
→ `metricRefs`). Nine projections are currently marked `implemented`; the
other fifteen remain `in_flight`, including `agent360`, `execution360`, and
`workflow360`.
One unformalized spine (`journey_continuity`) remains a declared pending
authority for `episode360`. `reconciled_control_plane` is now an `in_flight`
spine with a real registry row, so `connection360`'s hard dependency resolves
directly and its earlier pending-authority declaration was removed. The 19 product-surface contract rows are
source-aligned and still have unbound required subject/slot combinations.
These are the current follow-up pieces; they are not considered closed by the
catalog or generic frame route. Earlier vertical slices such as
`outcome360`, `economic360`, `infrastructure360`, `temporal360`,
`population360`, and `geographic360` were built on the base, then their
dependencies formalized in the canonical spine registry
(`packages/shared/contracts/spine-registry.json`) as
`implementationState:"implemented"` rows so each projection's `hardDependency`
resolves through the spine plane rather than a pending declaration; the
projection validator derives its resolved-spine index from that registry rather
than a hand-maintained list. New providers and slot bindings must close against
their canonical authorities and preserve evidence, policy, freshness, and
actor/authority semantics before a product surface is called complete.

The latest provider wave binds four additional partial paths. Identity360
`namespace_map` resolves only an exact recorded `source_system_id` to the
loaded provider runtime registry; it does not infer from namespace prefixes,
and registry freshness is unknown. Signals360 `campaign_links` reads exact
tenant/source-event touchpoints and emits a link only after the same tenant's
CampaignRepository resolves the canonical campaign. Episode360
`conversion_events` joins only exact episode-recorded outcome IDs and admits
registered conversion definitions with canonical evidence. Workflow360
`outcomes` joins only outcome IDs on exact tenant/run AI invocation facts and
reports association without workflow causality. All four paths retain unknown
or partial status where coverage, policy, freshness, or lineage is incomplete;
the projections remain `in_flight` and no product surface is complete by this
binding alone.

## 3. Registry ownership + generated artifacts

The **Intelligence Projection Registry**
(`packages/shared/contracts/intelligence-projection-registry.json`) is the
single canonical registry for the 25 technical projections and the separate
19-surface product catalog. `schemaVersion` /
`contractVersion` are present; vocab arrays (`projectionKinds`,
`implementationStates`, `graphMutationPolicies`, `sectionStates`,
`temporalModes`, `migrationModes`, `subjectKinds`) are non-empty unique
`lower_snake` idents; every per-entry field is present and typed;
`ownsCanonicalTruth` is `false` for all 24. `implementationState` is repo
metadata, **not** readiness (see `docs/architecture/decisions/ADR-010-intelligence-projection-plane.md` §D3).

Generated artifacts (via `scripts/generate_platform_contracts.py`, the
`REGISTRIES` table) — **never hand-edited**; regenerate with
`make repo-doctor-fix`:

| Artifact | Contents |
|---|---|
| `packages/shared/intelligence-projections_generated.ts` | `intelligenceProjectionsContractVersion`, `intelligenceProjectionIds`/`IntelligenceProjectionId`, kinds/states/section-states, `intelligenceProjectionDefinitions` (sorted by id), `projectionDependencyGraph`, `pendingAuthorities`, `pendingReferences` |
| `services/api/shared/intelligence_projections/generated_registry.py` | `INTELLIGENCE_PROJECTION_DEFINITIONS`, `PROJECTION_DEPENDENCY_GRAPH`, `PROJECTION_SURFACE_MAP`, `PROJECTION_CAPABILITY_MAP`, vocab constants, `__all__` (sorted) |
| `docs/_generated/intelligence-projection-registry-table.md` | per-projection table: id/kind/state/spines/proj-deps/surfaces/capability keys/graph policy/authorities/legacy routes/blueprint link |
| `docs/_generated/intelligence-projection-dependency-graph.md` | Mermaid `flowchart LR`; hard-dep solid, proj-dep dashed, optional dotted; `## Pending resolutions` table |

Every emitter sorts by projection id; generation is order-stable
(byte-identical across row reorder), and `scripts/generate_platform_contracts.py
--check` enforces it. Rollback is additive: delete a row + regenerate; other
rows stay byte-stable.

## 4. Relationship to adjacent planes

| Adjacent plane | Relationship to the projection plane |
|---|---|
| **Silver projector-ownership registry** | Separate authority. Projectors WRITE Silver; projections READ Gold. The projector registry is never a canonical authority of a projection (validator forbids it; it may appear only as an input ref). |
| **Graph Mutation Gateway** | The write path. Projections default `read_only`; `canonical_gateway_only` projections write only via `GraphMutationGateway.apply(MutationIntent)` (`off\|shadow\|enforce`, `replay_ledger()` digest). |
| **Exploration Fabric** | Surface join. Projections JOIN `surface-capability-registry.json`; `surfaceIds ⊆` the surface registry. The projection registry never defines surfaces. S6 migration seam — the implemented 360 surfaces (`outcome360`/`economic360`/`infrastructure360`, then the context-360 `temporal360` at T2.3, `population360` at P3.5 and `geographic360` at G4.5) surface in exploration through `services/api/journeys/exploration/adapters/projection.py::ProjectionSurfaceAdapter`, which maps the surface to its projection id and runs the projection through the S1 engine for the tenant-scoped subject, reshaping the engine result into the exploration `AdapterResult` envelope (digest, per-section state, degradation; fail-isolated + content-free, `populated=False` on a missing provider). Registered only for 360s that previously had no adapter — an already-owned surface is never shadowed. |
| **Readiness vocabulary** | No parallel ladder. `implementationState` never maps to readiness; `readiness.py` maps it to presentation-only tokens and is asserted to never emit a certification token or `production_ready`. |
| **Measurement plane** | An authority (`shared/measurement`, computation substrate). `metricRefs` resolve against `metric-registry.json`; economic/outcome metrics not yet in the registry stay in `pendingReference`. |
| **UPR** | An authority (`services/api/connectors/provider_runtime/`). `connection360`/`source360` read connections/credentials/health from it; the `ProviderRegistry` mirrors the UPR `ProviderRegistry` shape. |
| **Temporal kernel + bitemporal ledger** | An authority (`shared/temporal/`, graph mutation gateway ledger). `temporal360` reads bitemporal `as_of`/`compare`; the `graph_history_replay` spine is resolved by the read-side knowledge-time reconstruction (`shared/graph replay_state` + ledger-prefix reads) built in `services/api/graph/temporal360/history_replay.py`. |
| **Fraud engines / governance / CIS / model governance** | Authorities the risk projections (`risk360`, `fraud360`) read. The projection plane re-implements none of them. |

**Presentation-only readiness, on paper.** The projection plane's presentation
tokens — `queued`, `converging`, `converged`, `retired` (from `readiness.py`) —
are projection-CONVERGENCE tokens in the projection plane's OWN namespace, NOT
readiness tokens. They are therefore deliberately excluded from
`packages/shared/contracts/readiness-vocabulary.json`: that file's `singleSource`
rule governs the readiness/certification token consumers (the Python
`CredentialReadiness` enum and the TypeScript `CapabilityState` union) only, and
the projection plane is none of those consumers. The plane never emits a
certification token and never emits `production_ready` (a claim dimension, not a
state); `readiness.py` asserts both at import time, and the test suite proves
disjointness from `CredentialReadiness` without importing the certification
plane at runtime.

## 5. Runtime provider protocol

The runtime lives in `services/api/shared/intelligence_projections/`
and ships as a library whose provider modules never auto-wire at import — in P0
there was no `main.py` wiring and no public projection route. The plane is
brought live explicitly, at boot, through a single seam — §6 *Plane-live
enforcement*:

- **`provider.py`** — `IntelligenceProjectionProvider` is a `typing.Protocol`
  (`projection_id`, `contract_version`, `async project(request, context) ->
  ProjectionResult`). There is **no `Base360` superclass**. A provider must not
  mutate canonical state outside the gateway and must raise only
  `ProjectionError` subclasses.
- **`registry.py`** — `ProviderRegistry(registry_data=generated_registry.INTELLIGENCE_PROJECTION_DEFINITIONS)`:
  `register` (asserts projection_id in registry, contract-version compatible,
  rejects duplicate different-object), `unregister`, `get`,
  `availability()` (never infers readiness from import success),
  `build_context()` (computes `dependency_state`), `project()` (guard-wraps
  each provider → `degraded` on failure, `ProjectionNotFound` when
  unregistered), `supported_contracts()`.
- **Fail isolation.** A missing dependency → `dependencyState[dep] =
  "missing"` and the dependent sections `missing`; incompatible → `degraded`;
  optional dep absent → `not_applicable`; one provider raising → only its
  result `degraded` while others stay `available`. One broken projection cannot
  take down the plane.
- **Shared contracts** — `contracts.py` (`ProjectionRequest`,
  `ProjectionContext`, `ProjectionResult`, `ProjectionSection`,
  `ClaimEnvelope`, typed `SectionState`) reuse `ContractModel`, `EntityRef`,
  `EvidenceRef`, `PageRequest`, `PageInfo`, `TimeRangeFilter` from
  `services/api/graph/operational_intelligence/models.py`. **No redefinitions.**

**Consumption seams (S6)** — projections surface OUT of the plane through two
thin, read-only seams, neither of which registers here or re-declares a
contract:
- The **exploration surface seam**
  (`services/api/journeys/exploration/adapters/projection.py::ProjectionSurfaceAdapter`)
  backs the implemented 360 exploration surfaces by running each surface's
  projection through the S1 engine (`ProjectionRuntime` → `ProjectionExecutor`)
  — see the **Exploration Fabric** row in §4 and
  `EXPLORATION_FABRIC.md`.
- The **Noesis read seam**
  (`services/api/intelligence/noesis/adapters/projection_intelligence_adapter.py`) answers a
  `projection_read` for one registered projection id behind the existing Noesis
  tenant/permission gate, returning the projection digest + per-section state;
  an unknown id / invalid subject kind / missing provider / engine error
  degrades to a static content-free reason (`unknown_projection` /
  `invalid_subject_kind` / `provider_unavailable` / `projection_failed`) and
  answers `sufficient=False` — never a synthesized result.

## 6. Vertical-slice DoD + migration rules

The Definition-of-Done every follow-up 360 PR must satisfy before flipping its
registry row to `implemented` is
`docs/reference/source-of-truth/INTELLIGENCE_PROJECTION_VERTICAL_SLICE_CHECKLIST.md`.

**Add** a projection: register → `in_flight` → `implemented`.
- `registered`: non-empty `implementationBlueprint`; may have empty bindings;
  unresolved refs MUST be declared pending.
- `in_flight`: non-empty `legacyBindings` resolving to real
  routes/surfaces/services (`inventory_integrity`); pending refs legal.
- `implemented`: `legacyBindings.migrationMode == "converged"`, zero pending,
  zero unresolved refs — hard validator failure otherwise.

**Remove** a projection: delete the entry + regenerate. Other rows are
byte-stable (order-stable, additive rollback).

**Converge** existing work: swap `legacyBindings.adapter` for a real provider
(Protocol + `ProviderRegistry.register`), converge the surfaces/metrics it
resolves, land the vertical slice, then flip to `implemented`.

**Plane-live enforcement (registration at mount)**: a provider is **not live**
until it is registered at the boot seam. `main.py`'s `lifespan` startup calls
`dependencies.projection_plane.register_implemented_projection_providers`
(`services/api/dependencies/projection_plane.py`), which
registers exactly the providers listed in `IMPLEMENTED_PROJECTION_IDS` on the
global runtime `projection_registry`. Landing a vertical slice therefore means
adding its provider module to that seam **in the same change that flips the row
to `implemented`** — otherwise the projection stays unregistered and its surface
degrades to `provider_unavailable` instead of composing live. Provider modules
keep their caller-driven `register_provider(registry)` contract and never mutate
the global at import time; the seam is the sole production caller and is
idempotent across repeated boot entries (an id already registered is left
untouched).

**Pending-ref rules**: unresolved refs are legal only when declared
`pendingAuthority`/`pendingReference` with `{id, kind, reason,
resolvesInProjection}`; undeclared unresolved → error in any state; a pending
declaration whose target now resolves is a dangling declaration → error; an
`implemented` projection must have zero pending and zero unresolved.

**Order-resilience rules**: registration is order-independent (the validator
gates claims, not additions); generation is sorted-by-id and byte-stable; the
runtime is fail-isolated per projection; rollback is delete-entry +
regenerate; new surfaces/metrics are appended, never rewritten.

## 7. Anti-patterns (forbidden)

- **A second canonical owner.** Any projection with `ownsCanonicalTruth:
  true`, or that writes canonical state outside the Graph Mutation Gateway,
  fails validation and review.
- **Readiness from `implementationState`.** Deriving a certification token,
  `production_ready`, or any readiness ladder position from `implemented` is
  forbidden; `readiness.py` is presentation-only and asserted against it.
- **Silent unresolved refs.** A cross-registry ref that does not resolve and
  is not declared pending fails in any state.
- **`implemented` with pending refs.** Zero pending, zero unresolved, and
  `converged` bindings are hard requirements; anything less is a lie the
  validator rejects.
- **A parallel surface / metric / readiness authority.** Surfaces stay owned
  by the surface registry, metrics by the metric registry, readiness by its
  own vocabulary; the projection plane never re-defines any of them.
- **A generic public 360 route.** Projection routes exist only as `legacyBindings`
  references to prefixes already classified in `config/route_registry.yaml`
  (default-deny ratchet). A projection may add a new classified prefix only as
  part of its vertical slice — `infrastructure360` did so with the read-only
  `/v1/infrastructure` (every route a GET; no generic catch-all).
- **Second EntityRef / EvidenceRef / PageRequest / time-range.** Projection
  contracts reuse the canonical primitives; re-declaring any of them is a
  parity/imports failure.

## Related

- `docs/architecture/decisions/ADR-010-intelligence-projection-plane.md` — the decision
  record (Context / Decision / Consequences).
- `docs/reference/source-of-truth/INTELLIGENCE_PROJECTION_VERTICAL_SLICE_CHECKLIST.md`
  — the Definition-of-Done checklist.
- `docs/reference/source-of-truth/PROJECTION_ENGINE_ARCHITECTURE.md` — the higher
  orchestration layer (lens composition algebra, projection IR / compiler /
  planner / executor / digest, typed degradation, `G @ C` context operator,
  cross-360 `composition`)
  that runs projections through this plane's `ProviderRegistry`.
- `docs/reference/source-of-truth/BACKEND_INTELLIGENCE_ARCHITECTURE.md` — the additive
  target architecture this plane is a part of.
- `docs/_generated/intelligence-projection-registry-table.md`,
  `docs/_generated/intelligence-projection-dependency-graph.md` — generated
  twins (regenerated, never hand-edited).
