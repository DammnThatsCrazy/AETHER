---
title: Reconciled Control Plane — Architecture (§0–40 lane)
slug: architecture/reconciled-control-plane
section: architecture
visibility: I
audience: [architect, dev-senior]
status: experimental
since_version: "0.1.0"
source_files:
  - services/api/connectors/managed_integrations/
  - services/api/ingestion/sdk_distribution/control_plane.py
  - scripts/validate_sdk_control_plane_seam.py
  - services/api/governance/kyber/access/
  - services/api/alembic/versions/20260906_rcp_managed_integrations.py
  - services/api/alembic/versions/20260906_rcp_change_sets.py
  - services/api/alembic/versions/20260906_rcp_execution.py
  - services/api/alembic/versions/20260906_rcp_admission.py
  - services/api/alembic/versions/20260906_rcp_simulation.py
  - services/api/alembic/versions/20260906_rcp_schema_mapping.py
  - services/api/alembic/versions/20260906_rcp_source_authority.py
  - services/api/alembic/versions/20260906_rcp_rollouts.py
  - services/api/alembic/versions/20260906_rcp_fleet_update.py
  - config/route_registry.yaml
  - services/api/main.py
  - services/api/config/settings.py
  - packages/shared/managed-integrations.ts
reviewed_source_commits:
  - commit: "3906b500a"
    reason: "Reviewed the 360 PR route and main.py diffs: new Social360 and Workflow tenant routes do not change reconciled-control operator routes, grants, or rollout behavior."
  - commit: "482948261"
    reason: "Reviewed 482948261 (Codex findings on fleet hypotheses, bounded lineage reads and journey handoff): repositories/repos.py only gains the additive BaseRepository.insert_if_absent and replace_if_matches conditional-write primitives, deployment_routes.py reads lineage through a shared bounded reader that reports truncation, middleware.py lets site-bound publishable keys reach the two journey-handoff POSTs, and route_registry.yaml classifies the /sdk/journey-handoff prefix; nothing this doc describes changed behavior, so no body change was required."
  - commit: "7a8c1db94"
    reason: "Reviewed a581439c6 and 7a8c1db94 (Workstream B origin attribution): main.py only mounts the origin router beside the agent correlation router when agent correlation is enabled and adds X-Aether-Origin-Receipt to the CORS expose list; nothing this doc describes changed, so no body change was required."
  - {'commit': '1e1db6a97', 'reason': 'Reviewed b1b72ff3e..1e1db6a97 (Workstream E): main.py mounts the read-only runtime reads router; the control plane, its flags and scheduler wiring are unchanged.'}
  - {'commit': '1cdfaaa3b', 'reason': 'Reviewed config/route_registry.yaml (Workstream E): adds /v1/executions and /v1/devices to known_prefixes for the always-mounted runtime reads; no financial or control-plane policy this doc describes changes.'}
  - {commit: "08d841b66", reason: "Reviewed 33f94fd1a..08d841b66 (agent sessions import, merged from development): settings.py adds the default-off AgentSessionImportConfig, main.py mounts /v1/agent-sessions only with AGENT_SESSION_IMPORT_ENABLED (development only; off in the staging and production flag files), and the route registry and service classification list it as experimental intake. Nothing this document describes changes."}
source_hashes:
  "config/route_registry.yaml": "sha256:bb3f6208d57831a160ea256e604db3e1454853ec9abf922cb51020ce23802ff5"
  "packages/shared/managed-integrations.ts": "sha256:2dda9d93a55a544dcf79b22f810d78003a49ac9593a0ccaedba243d53af1533d"
  "scripts/validate_sdk_control_plane_seam.py": "sha256:321dbeec981f9542054e4be9c70f804414b027befeeb11d5eef4342f6c25f3af"
  "services/api/alembic/versions/20260906_rcp_admission.py": "sha256:ac836b9f4fc08cb325444f9447689efc05031157e0b52d7dc2402d04b7514a1e"
  "services/api/alembic/versions/20260906_rcp_change_sets.py": "sha256:173adc0310aabe04f976646217d35c24871597fd4a2e8c6aa23703afae14e988"
  "services/api/alembic/versions/20260906_rcp_execution.py": "sha256:b1d8f4a50733d35aeb4d6e27c92f5b9a616b7b02092875011ebf8af7d0751d90"
  "services/api/alembic/versions/20260906_rcp_fleet_update.py": "sha256:7465ef0db822f50ce44de034c54a035fa25bed734e462e52b037987bf4f89ee7"
  "services/api/alembic/versions/20260906_rcp_managed_integrations.py": "sha256:51de3584a6cbb9053056c8e3d74d35f41c8e2a2c80d96813f05a2f9f3b4231af"
  "services/api/alembic/versions/20260906_rcp_rollouts.py": "sha256:fa4e7df5a34b0289c893f7ec70a0a5056d48ee74ffd56207ca0ac23817afdfaf"
  "services/api/alembic/versions/20260906_rcp_schema_mapping.py": "sha256:e691acb7903a9758863e19c409d6e03847f40402191b557b39d68e7aa6f0d324"
  "services/api/alembic/versions/20260906_rcp_simulation.py": "sha256:5cd8ba5cb69c8ce31e3ba2dee9f858801f4318d18f94486ecb6e63d9ac43e55f"
  "services/api/alembic/versions/20260906_rcp_source_authority.py": "sha256:fbe0314a760672d8863145c96d73ee63602bf2fbc1c62ef6caa26eabd88574e1"
  "services/api/config/settings.py": "sha256:6a2315e11e89eec4af016da360ec23c21761a8fab1162d6c7720858cd37c4aeb"
  "services/api/connectors/managed_integrations/": "sha256:fac8a76279d93c390bc21f93fe93c5728c445732dfa0584f0b38e151d68efd67"
  "services/api/governance/kyber/access/": "sha256:1088e82864d9f6bab23766f4622899dc56a50587f58ec57fb7c3ee52c7a6d8ab"
  "services/api/ingestion/sdk_distribution/control_plane.py": "sha256:d49325a1264f40d124a17722f1742b6a08a8342cd93b9ff0b3d0bcf22b73d17b"
  "services/api/main.py": "sha256:701142951b1ac8ebd8c5da478a88c5515706557c884906162446006324d159ac"
---

# Reconciled Control Plane — Architecture (§0–40 lane)

The **Reconciled Control Plane** is Aether's operational authority that
continuously converges every managed integration — SDKs, connectors, provider
connections, webhooks, imports, curated feeds — toward an authorized, healthy,
supportable desired state: *install once, continuously reconcile*. Its doctrine
is: **the SDK observes; the control plane manages; the backend reasons.**

This page records the architecture of the §0–40 build as it stands after Phases
0–4 landed on the `feat/reconciled-control-plane` lane — the full loop from
drift classification through planning, approval-gated execution, and
progressive delivery — and, just as importantly, the boundary of what the lane
deliberately does **not** do. Phase-by-phase sequencing and evidence live in
[`docs/architecture/plans/RECONCILED_CONTROL_PHASES.md`](plans/RECONCILED_CONTROL_PHASES.md)
and
[`docs/product/productization/reconciled-control-plane/EXECUTION_STATE.md`](../product/productization/reconciled-control-plane/EXECUTION_STATE.md).

## Governing spec

The canonical spec is the external *Aether Reconciled Control Plane Blueprint*
(sections 0–40 reviewed at Phase-0 planning time; the §41+ remainder is
reserved and governs day-1 production activation). Vocabulary provenance is
cited inline per symbol. What each phase contributed to the architecture. Phase 3's source authority,
simulation and schema mapping and Phase 4's rollout engine and fleet controller were
never wired and are deleted; their tables remain:

| Phase | Architectural contribution |
|---|---|
| 0 | Managed-integration abstraction (§6, CP-12 typed availability), desired-state assembly (§22/§28), evidence-backed observed-state sensors (§24/§15), reconcile **classification** (§32 steps 1–11), durable `managed_integrations` + `reconcile_runs` |
| 1 | ChangeSet **planning**: §33 taxonomy, §34 status vocabulary, §39 risk engine + automation authority, blast-radius over the managed-integration graph, §35 concurrency/idempotency guards, durable `change_sets` |
| 2 | ChangeSet **execution** (CP-08 lifted, scoped): §36 typed actuator registry, §34 state-machine executor, verify-or-rollback (§32.19–20), LKG only after verification, evidence records + ActionRequired (§12.13–12.14), approval gating by §21 role, durable execution tables |
| 3 | Loop closing from real integrations: §16 admission, §17 discovery, §18 mapping candidates, §19 source authority + equivalence keys, §25/§38 schema pipeline with auto-promotion gates, §20 dry-run/digital twin, §37 simulation/shadow (no-mutation), flag-gated §32/§35 scheduler |
| 4 | Progressive delivery: §40 rings as generic rollout infrastructure, §12.8 rollout engine with §12.9 health-gated canary, §29 fleet controller over §28 channels + §30 platform-behavior policy, Kyber console capability vocabulary (§21, §3.2) |

Everything from §32 step 12 onward (ChangeSet generation, blast radius, risk,
automation authority, simulate/shadow, approval, execution, verify/rollback,
last-known-good, evidence, action-required, progressive rings) is therefore **in
scope of the lane** — but every capability ships flag-gated OFF and is exercised
by tests only until a §41+ review lifts the boundary.

## Lane boundary

| The lane is | The lane is not |
|---|---|
| Plan → approve → execute → progressively deliver change over managed integrations, through typed actuators on governed paths | Production activation: no switch is flipped; the scheduler is idle until its master switch + kill-switch turn on behind the §41+ review |
| Operator-only review surface (read-only GETs: integrations, change-sets, approvals, action-required) | A tenant console: the `reconciled_control` domain carries no tenant grant (Phase-0 governance decision, unchanged) |
| Actuators / executor — exercised by tests only | Autonomous tenant delivery: there is no rollout engine or fleet planner |
| Additive durable tables + contract twins (Data-Exchange pattern) | New event family, renumbered planes, parallel manifest service, new collection authority, or any SDK behavior change |

## Layout

```
packages/shared/managed-integrations.ts            TS contract twin (canonical const arrays + interfaces)
services/api/services/
  managed_integrations/
    contracts.py         Python mirror (tuples + pydantic view models)
    flags.py             function-local OFF-by-default flag reads
    availability.py      CP-12 typed-availability helpers (never fabricate)
    desired_policy.py    desired-state assembly from release-channel policy (§28)
    sensors.py           read-only observed-state adapters over existing authorities (§12.2)
    reconciler.py        desired-vs-observed classification (§32 steps 1–11)
    change_planning.py   candidate ChangeSet generation + blast radius + risk + authority (§32.12–15)
    actuators.py         typed actuator registry (§36, day-1 kinds)
    executor.py          §34 state-machine executor: verify / commit / rollback / LKG-after-verify
    admission.py         §16 admission lifecycle (no forced exit)
    scheduler.py         flag-gated periodic reconcile+plan+execute loop (rides `maintenance`)
    *_repository.py      one module-local store per engine (in-memory mirror of the tables)
    routes.py            read-only operator router (6 GETs, operator-gated)
  kyber/access/
    capabilities.py      `kyber.reconciled_control.read` (D4 evidence vocabulary)
    roles.py             `_READ_EVIDENCE` template grant (rides with kyber.audit.read)
  config/settings.py     ReconciledControlPlaneConfig (flags, all default OFF)
  main.py                flag-gated router mount (default OFF)
  alembic/versions/      20260906_rcp_{managed_integrations,change_sets,execution,
                         admission,simulation,schema_mapping,source_authority,
                         rollouts,fleet_update}.py — additive tables
                         (simulation, schema_mapping, source_authority and
                         fleet_update tables remain; the engines that wrote
                         them were removed as never wired)
config/route_registry.yaml     six kyber_routes declarations (D4, action_class 0)
config/storage_policies.yaml   17-field rows for every RCP table
tests/contracts/test_managed_integrations_parity.py   twin parity gate
tests/unit/reconciled_control/   vocab + engine + console + flag-OFF parity tests
services/api/tests/managed_integrations/   repo round-trip tests
```

## Key decisions

**Governance domain `reconciled_control`.** The surface is an Olympus
operator-only domain added to the `GovernanceDomain` twin (TS union + Python
Literal) and granted explicitly to `olympus_operator` (read, aggregate) and
`olympus_admin` (full) — but **not** added to `ALL_DOMAINS`, mirroring the
`kyber_*` operating-plane domains. Real enforcement at the route is the Kyber
operator gate (`require_kyber_operator`), the same gate provider-catalog and
provider-runtime admin routes use.

**Console surfacing (Phase 4).** The Phase-0 decision to hold back any
`kyber_routes` capability declaration is closed: `kyber.reconciled_control.read`
is a first-class Kyber console capability (domain `reconciled_control`, action
read, scope `all_tenants_aggregate`, disclosure D4 event evidence), rides the
`_READ_EVIDENCE` role-template grant beside `kyber.audit.read` (the
operator-derived-records precedent), and backs six `kyber_routes` declarations
over the operator GET surface. The declarations are ADD-authority only; they
engage denial when the routes are mounted **and**
`KYBER_BACKEND_AUTHZ_ENFORCED` is on (default OFF in local/dev, default ON for
deploy targets). The capability never implies mutation authority and stays out
of `kyber_admin` aggregates.

**CP-12 distinctness.** `missing`, `empty`, `zero`, `degraded` and
`not_applicable` remain distinct — no operator surface fabricates
zero/empty for missing evidence. `availability.py` only ever emits a value it
can defend; ambiguity resolves to `unknown`. The reconciler never classifies
`actionable` from missing evidence: an absent observation yields `unknown` with
a note, never a fabricated drift. Health gates (Phase 4) inherit this:
missing evidence is a `not_observable` violation, and the only availability
values a gate may pass are `available` and `empty`.

**Evidence-backed observed state.** `sensors.py` adapters are read-only and
pure over already-fetched authority records (SDK health/heartbeat, provider
runtime connection, capability activation). Missing records → availability
`missing` + provenance `unknown`/`backend_verified`; nothing is inferred from
the absence of bytes. A provider connection that needs a credential but has
none surfaces `provider_state=credential_missing` — a fail-closed sentinel the
reconciler treats as `blocked`, not as drift to auto-remediate.

**Desired state is policy, not invention.** `build_desired_state` assembles a
`DesiredStateSpec` from the tenant's release channel (§28, default
`managed_stable`) — the channel resolves to an inclusive floor inside the
canonical SDK version bands — plus capability requirements the caller asserts
explicitly. Nothing auto-derives a capability set; that would invent policy.

**Execution is a state machine, not a script.** The §34 ChangeSet state
machine is the single transition authority (Phase 2); illegal transitions fail
closed from the start. Verification (technical + semantic) precedes
commit-or-rollback, and last-known-good is established **only after**
verification passes (§12.12) — a rolled-back or unverified change never
becomes the LKG reference. Every attempted change leaves an evidence record
(§12.13) with its epistemic kind labeled (§12.15); a rollback carries the
LKG ref and queue/replay policy.

**Progressive delivery follows the ring law (§40).** Ring order is fixed —
`olympus_internal → test_tenants → 1% → 5% → 20% → 50% → 100%` — one ring at a
time, and the delivered percentage always tracks the current stage
(`ring_percentage` helper, contracts.py). Rollout state is durable: `rollouts`
rows carry the §12.8 contract fields plus coordinator-approved `paused_reason`
and `end_state` (`completed`/`rolled_back`) columns, so an auto-pause or
auto-rollback from a §12.9 health-gate breach is never an in-memory accident.

**Channel semantics and platform behavior (§28–§30).** A release channel
auto-delivers exactly the classes its name promises — `security_auto` delivers
security-class updates, `patch_auto` patches, `compatible_auto` compatible,
`managed_stable` the managed-stable band — and `latest` is rejected on
**every** channel: managed_stable is never uncontrolled latest. §30
platform-upgrade behaviors are mirrored only where a kind is evidenced; an
unmapped kind resolves to `review`/`unknown`, never a guessed token, and
host-mediated rows resolve to the `action` execution path (no hidden promise
rewriting customer-controlled binaries). No-policy tenants default to
`review`.

**Durable, decoupled stores.** Each engine owns a module-local store that is
the in-memory mirror of its additive table (migration files are
`SCHEMA_SQL`-identical to the repositories, so the in-memory path under
`AETHER_ENV=local` mirrors the columnar path). No foreign key links
`reconcile_runs` to `managed_integrations`: the reconciler must record an
evidence-backed `unknown`/`missing` run for an integration that has never been
registered. Tenancy is enforced in repository SQL.

## Reconcile result semantics (§32)

| Result | Meaning |
|---|---|
| `match` | Desired == observed on every reconciled dimension. |
| `acceptable_drift` | Only tracked-but-tolerated drift (e.g. a deprecated-but-served runtime at the `managed_stable` floor → `release_support_drift`). |
| `actionable_drift` | Drift the lane turns into a ChangeSet: version, capability, schema, health, fleet-identity, or below-served release support. |
| `blocked` | An upstream authority is fail-closed (required provider credential absent). |
| `unknown` | Evidence is stale or entirely absent — never classified from missing evidence. |

## Invariants honored

1. No operator surface fabricates `zero`/`empty` for missing evidence (CP-12);
   health gates pass only `available`/`empty` and treat missing evidence as
   `not_observable`.
2. No mutation outside the governed executor path: the plane applies change
   only through typed actuators on an approved, flag-gated path (Phase-2
   scoped CP-08 lift); the scheduler stays idle while its master switch is OFF,
   and the fleet controller composes plans but never self-executes.
3. Staging enables the plane, reconciler and scheduler. On each cycle the
   maintenance worker scans configured connector metadata when consent V2 and
   integration discovery are enabled. A detection cannot activate an integration.
   Reconciliation, planning and execution each require their own level of
   recorded tenant and environment authority. Production switches remain off.
4. Registered rows carry tenant scope and reads are tenant-scoped (operator
   aggregate reads are explicit and gated by the Kyber operator identity).
5. The `reconciled_control` domain never implies authority to mutate
   integration state — it is kept out of `ALL_DOMAINS` and `kyber_admin`
   aggregates; the console capability is read-only (D4) evidence.
6. Progressive rings never bypass policy: delivery above 0% reaches tenants
   only under tenant update policy + §21 approvals, and no channel ever
   resolves to uncontrolled `latest`.
7. Unknowns are never coerced: an unmapped §30 behavior, an unknown drift
   type, or missing evidence resolves to `review`/`unknown`/`not_observable`
   — never to a fabricated token.

## SDK site installs as managed integrations

The plane's observed-state adapters read *installed SDKs* — health agents that
send recurring heartbeats and scores. A **site install** is a different thing:
one property a tenant pasted the one-tag snippet onto, which reports its install
handshake exactly once. It had no adapter, so it had no representation: a site
whose loader was blocked by a CSP header, or whose bundle never resolved, looked
to the plane precisely like a tenant who had never installed anything.

That is the same ambiguity the SDK distribution layer's install verifier exists
to remove, one layer down — and the two are now joined at one seam:

```text
services/api/ingestion/sdk_distribution/            services/api/connectors/managed_integrations/
  install_verifier.py                   sensors.py
    describe_site_install() ─────────▶    observed_from_site_install()
      (the read view of a site's            (the observed-state snapshot:
       install handshake)                     availability, runtime version,
                                              health, source identity)
  control_plane.py
    register_site_install() ─────────▶    repository.register() + admission.admit()
      (a registered site becomes a          (the §6 registration row and the
       managed integration)                  §16 admission walk)
```

**The dependency runs one way.** The plane owns `ObservedStateSnapshot`, the
§6 kind vocabulary and the §16 admission lifecycle; nothing under
`services/api/connectors/managed_integrations` imports the SDK distribution layer. That is what
lets the plane be reasoned about — and shipped — without an SDK install path
existing, and `scripts/validate_sdk_control_plane_seam.py` fails if the edge is
ever reversed.

**Provider connections join the same way.**
`services/api/connectors/provider_runtime/control_plane.py` registers and admits
each connection, supplies its state to the scheduler, and tests a failed
connection again for an approved ChangeSet. The Provider Runtime keeps the
credentials and every state move, and the plane does not import it.

**Registration is at site creation, not at first install signal.** A site that
never installs is the one worth seeing, and a site with no handshake has nothing
to project — registering on first signal would leave exactly the broken installs
outside the plane's view.

**The CP-12 mapping is the point.** Four states, and the distinctions between
them are the whole reason the verifier exists:

| Site install state | Availability | Provenance | Why |
|---|---|---|---|
| no record / `awaiting_first_signal` | `missing` | `unknown` | Registered, never observed. The absence *is* the finding; nothing is inferred from the silence. |
| `loaded` / `live` | `available` | `runtime_reported` | The handshake ran, and the loader reported it. |
| `failed` | `degraded` | `runtime_reported` | The record exists and says the install is broken. `missing` would hand the reconciler "nothing to reconcile" for the one install that most needs a ChangeSet. |
| anything unrecognized | `unknown` | `unknown` | Ambiguity resolves to `unknown`, never to the nearest label. |

**One version authority.** The distribution layer derives a site's
`drift_status` and `compatibility_tier` from its `loader_version` through
`sdk_version_tiers`; the plane reconciles the same field, classified through the
same module. A second classifier would agree until the day it silently did not,
and the disagreement would surface as the plane calling an install out of
support that the install page calls supported.

**The handshake's age is reported, never thresholded.** `sensors` sets
`observed_at` to when the snapshot was assembled and carries the handshake's own
instant in `last_successful_observation_at`. These are one-shot install signals,
not heartbeats: a site installed a year ago is still correctly installed, and
calling its record stale would invent a health problem out of a working
integration.

**Boundaries held.** The distribution layer observes and registers; it never
builds a ChangeSet, drives an actuator, or plans a rollout — the seam gate keeps
it out of the mutation path (CP-08). Registration writes into the plane's
stores, so it is gated on the plane's master switch: with
`AETHER_RECONCILED_CONTROL_PLANE_ENABLED` unset (the default) a tenant
installing the SDK accumulates no control-plane rows. And the registration call
swallows its own failures, because it runs on a path where the site record is
already durable and a plane store must not turn a working install into a 5xx.

