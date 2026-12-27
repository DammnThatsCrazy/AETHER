---
title: High-Cardinality Agent Lineage
slug: architecture/high-cardinality-agent-lineage
section: architecture
visibility: I
audience: [architect, dev-senior, ops, security]
status: experimental
since_version: 0.1.0-alpha.0
source_files: [services/api/actions/agent_lineage/engine.py, services/api/actions/agent_lineage/service.py, services/api/actions/agent_lineage/repository.py, services/api/actions/agent_lineage/routes.py, services/api/actions/agent_lineage/fleet.py, services/api/actions/agent_lineage/checkpoint.py, services/api/actions/agent_lineage/trail.py, services/api/actions/agent_lineage/calibration.py, services/api/alembic/versions/20261130_agent_lineage_corrections.py, services/api/ingestion/silver/projectors/agent_execution_projector.py, services/api/governance/admin/operator_aggregates.py, scripts/agent_lineage_e2e_proof.py, services/api/intelligence/risk360/fanout.py, services/api/shared/agent_lineage/vocabulary.py, services/api/shared/agent_lineage/models.py, packages/shared/agent-lineage.ts]
canonical_owner: graph@aether
---

# High-Cardinality Agent Lineage

One human or organization may act through a handful of agents or through hundreds of
thousands of them. This design answers one question at any size: who caused,
authorized, operated, delegated, influenced or benefited from this machine activity,
and what evidence supports that? Measured results are in
[the scale proof ledger](../product/productization/agent-lineage-scale-proof-ledger.md).
That ledger is a measurement, not a production readiness claim.

## How much Aether knows versus how much a request returns

```text
Bronze evidence -> Silver execution facts -> resolution -> lineage read model
                -> aggregate, cluster, paginate -> bounded response
```

The 500-node and 2,000-edge graph budgets limit one response. They never limit what is
known. A principal with 74,281 agents is read through a summary, then clusters, then a
branch, then one agent. Three query modes follow from this: interactive pages inside
the budgets, pre-aggregated analytical reads, and full extraction as an asynchronous
export job.

## Where each thing lives

| Concern | Location |
|---|---|
| Vocabularies and wire models | `services/api/shared/agent_lineage/`, twin `packages/shared/agent-lineage.ts` |
| Observation contexts | `packages/shared/contracts/observation-envelope-registry.json` |
| Execution facts | `services/api/ingestion/silver/projectors/agent_execution_projector.py` |
| Bulk resolver | `services/api/actions/agent_lineage/engine.py` |
| Fold checkpoint | `services/api/actions/agent_lineage/checkpoint.py` |
| Action trail fold | `services/api/actions/agent_lineage/trail.py` |
| Operator aggregates | `services/api/governance/admin/operator_aggregates.py` |
| Read model stores | `services/api/actions/agent_lineage/repository.py` |
| Reconcile and reads | `services/api/actions/agent_lineage/service.py`, `routes.py`, `jobs.py` |
| Fan-out analysis | `services/api/intelligence/risk360/fanout.py` |
| Surfaces | Profile360 and Agent360 panels in `apps/aether-web/src/features/agent360/`, Kyber `apps/kyber-web/src/pages/agent-lineage/` |

The tables are `principal_agent_lineage`, `principal_agent_lineage_summary`,
`principal_agent_lineage_clusters`, `agent_lineage_nodes`, `agent_lineage_restatements`,
`agent_lineage_runs`, `agent_lineage_fold_checkpoints`, `agent_lineage_tenant_state` and
`agent_lineage_principal_bindings`. The first seven are derived: dropping them loses no
evidence. Tenant state holds an erasure counter that
stops a worker reusing a fold read before an erasure. Bindings are tenant declarations,
which are inputs.

## Resolution

Facts fold into per-agent state in any order, and a replayed event id changes nothing.
`as_of` comes from the evidence rather than the clock, so rebuilding the same evidence
produces identical rows. Each `resolve()` pass then derives the following.

**Canonical parent.** Each agent keeps one parent: observed parents first, then
strongest evidence, earliest time and id. Competing parents mark the row `partial`.
With one parent per agent the topology is a functional graph, so traversal is iterative
and linear. Depth past the processed limit (64, never below the durable minimum of 32)
becomes `depth_limited` and truncates the summary's disclosure.

**Cycles.** Walking parent pointers finds each cycle once. It is cut at a deterministic
anchor, its members are marked `cyclic`, agents hanging below it are `partial`, and
anything inherited across it is capped at inferred. Cycles do not crash traversal,
inflate counts or hide members.

**Principal links.** A link is a principal, an evidence class and the authority it
rests on.

| Source | Evidence class | Attribution |
|---|---|---|
| Grant its own grantor made, over an unowned agent or as its registered owner | `VERIFIED_AUTHORITY` | verified |
| Agent registered by its owner | `DETERMINISTIC_BINDING` | verified |
| Attestation | `CRYPTOGRAPHICALLY_ATTESTED` | verified |
| Claim with a provider binding | `PROVIDER_ASSERTED` | inferred |
| Tenant declaration, or a grant or owner someone else asserted | `TENANT_DECLARED` | inferred |
| Shared deployment, gated on count and share | `INFRASTRUCTURE_CORRELATED` | suspected cluster |
| Reported claim with no binding | none | unresolved, under `unattributed` |

A link inherited down the tree is only as strong as its weakest hop. A parent reporting
a spawn with attested or reconciled evidence is a deterministic hop, and otherwise a
provider-asserted hop. `deployment_verified` is not proof: it says the deployment id
exists in the tenant, and no credential is bound to a deployment. An agent's own statement of its parent carries no attribution,
so an impostor naming a verified orchestrator as parent appears as an unresolved
candidate rather than a verified member of that fleet.

A non-proof link that a proof link contradicts is demoted to `unresolved`, not dropped,
and both rows list `competing_principal_ids`. Two weak claims both stay inferred. An
id named as a principal that is also seen reporting as an agent is not attribution,
which keeps human and agent identities apart. A ref in someone else's spawn or binding
is only a claim, so it cannot turn a principal into an agent. Bindings from different
sources never supersede each other. Behavioral risk inputs count verified links only,
so neither a self-claimed child nor a grant someone else wrote can raise the risk of the
principal it names. Inferred links are reported beside them, not added to them.

**Authority.** A grant's `delegation_allowed` and `maximum_delegation_depth` carry down
the chain. Descendants past them are `out_of_scope`, and revoked or expired authority
marks its whole branch. They stay in the projection, marked, because historical agents
must remain traceable.

**Clusters.** Fleets, swarms, execution, infrastructure and delegation clusters are
analytic groupings stating their `bases`. `implies_common_control` is true only when
every member is verified and no basis is weak. Without a principal, a group is a
`suspected_cluster`.

## Incremental maintenance and correction

Only changed agents and their descendants are re-derived. A property test folds the
same evidence in batches, including authority arriving mid-stream, and requires the
rows to equal a full rebuild. Authority records and bindings are versioned, so a stale
record cannot undo a correction. Restated rows are logged; past the log cap they are
counted, and the count is stored.

With an unchanged evidence clock the engine recomputes affected trees,
including both the former and new roots of a moved node. A clock advance
refreshes all activity windows. Reconciliation still benefits from batching.

## Sub-agent identity under a deployment

The deployment registry decides which agent a validated deployment speaks for. A
sub-agent runs inside its orchestrator's deployment, so its events carry that
deployment. The Silver projector keeps the sub-agent's claimed id, namespaced under the
deployment's registered agent: `orch` claiming `worker-7` is stored as
`orch/worker-7`. Parent, child, root and agent delegation-target references in the same
event are scoped the same way, so the lineage joins. The registered agent itself stays
`orch`. A deployment can therefore describe only agents inside its own namespace; it can
never stand for another deployment's agent or a bare tenant-level id. Without a
validated deployment, ids remain unverified source claims. The lineage agent routes take
the id as a path parameter, so `/v1/agent-lineage/agents/orch/worker-7/trail` resolves.

## Persisted fold

The engine's fold is checkpointed per tenant to the object store (zstd, through the
storage manager, sha256-checked on hydrate). A tagged JSON codec rebuilds only an
allowlist of engine classes; nothing is unpickled. The index row in
`agent_lineage_fold_checkpoints` records the erasure generation, alias key, projection
version and a per-root branch index (agents and a digest per branch). A cold worker
loads the checkpoint only when all three match, then folds only new facts. A checkpoint
is written after every rebuild and every 100,000 facts or 15 minutes. An erasure
deletes the tenant's checkpoint, because it holds subject references. With
externalization off, no checkpoint is written and every cold start rebuilds.

Large mappings and sets are written in independently checksummed parts. Restore
validates the inventory and offsets before publishing the candidate engine.
The local proof reports its object backend and fails if a restart replays
facts. Shared in-process memory tests a service restart. A separate storage
service is required to demonstrate recovery across process boundaries.

## Action trail

The trail answers what each agent did and what it caused: agent → run → tool calls and
actions → spawned child → the child's runs. Runs are folded in the engine (so the
checkpoint covers them) and persisted in `agent_lineage_runs`, one row per run, with
tool counts, a bounded newest-first action sample, spawned agents and the parent run.
Each parent-run link carries an evidence strength:

| Strength | Evidence |
|---|---|
| `verified` | An explicit `parent_run_id` on a fact whose verification is `deployment_verified`, `attested` or `reconciled`, naming an observed run |
| `inferred` | No explicit reference; the runs share a `trace_id` or `causation_id`, the parent run belongs to the agent's lineage parent (or spawned it), and started no later |
| `unresolved` | A bare claim: an explicit reference without verification, or one naming a run never observed |

A run that names a parent run not yet observed is stored `unresolved`; when that parent
run arrives, every run that named it is resolved again (the fold indexes explicit parent
references, and a checkpoint without that index rebuilds it on load).

A path is as strong as its weakest hop. `GET /v1/agent-lineage/agents/{id}/trail` and
`GET /v1/agent-lineage/principals/{id}/trail` return it (depth 2 by default, at most 6;
20 children per run; 500 nodes per response, disclosed when cut). The walk issues one
query per level, not per run. Agent360's lineage block carries the agent's run count and
five most recent runs.

## Operator aggregates

The Kyber operator overview counts in the database (`COUNT`, `COUNT(DISTINCT)`,
`GROUP BY` over the repositories' JSONB tables) instead of reading at most 10,000 rows
per table. Operator lists are paged with a true `count`, `limit` (at most 500), `offset`
and `has_more`; anomaly and spend-limit groupings run in SQL.

## Fleet and investigations (Kyber)

Every reconcile records the tenant's latest outcome in
`agent_lineage_fleet_status` (mode, as-of, facts read and applied,
restatements, fan-out signals, engine stats, run count, last error and
consecutive failures; a failure keeps the last good figures). Kyber reads it at
`GET /v1/admin/kyber/agent-lineage/fleet`, failing tenants first, then the most
restated. A write failure never changes the reconcile.

An operator opens an investigation on a tenant principal
(`POST .../tenants/{tenant}/principals/{principal}/investigations`). The current
investigation read is frozen into the case (summary, linkage, risk, cluster
count) and each cluster becomes a common-control hypothesis carrying its basis
and the engine's state (`verified` only when the cluster already implies common
control, else `inferred`). A reviewer concludes each one
(`POST .../investigations/{case}/hypotheses/{id}/conclusion`): `dismissed`,
`needs_more_evidence`, or `confirmed_common_control`, which needs at least one
evidence reference and is recorded as `reviewer_asserted`. A conclusion never
changes the projection (`projection_changed: false`): an agent's attribution
class stays what the engine derived, so an inferred relationship can never
silently become verified control. The case closes when every hypothesis has a
conclusion. Cases are stored in `agent_lineage_investigations` and erased with
the principal or any agent they name. The Kyber Agent Lineage page shows the
fleet and the cases.

## Risk360

`fanout.py` turns neutral activity counts into the fan-out signal vocabulary. Only
behavior elevates a principal: authority failure rate, out-of-scope execution and
activity under revoked authority. Size, velocity, depth and tool volume are reported as
context and cannot move the level. Thresholds are uncalibrated heuristics, so signals
carry `score=None`. The six risk relationships (risky agent, risky cluster, delegated by
a risky actor, risky resource, resembling risky behavior, confirmed malicious) are
counted separately. Those the projection cannot support are `null`. Confirmed activity
only comes from an explicit adjudication input. Propagation is recorded per kind and
never becomes a finding about anyone downstream.

## Invariants and where they are enforced

| Invariant | Enforced by | Test |
|---|---|---|
| Human and agent never merge | `_own_links` | `test_a_human_and_an_agent_never_become_the_same_identity` |
| Scale alone never implies fraud | `_triggered` | `test_size_alone_with_no_behavioural_evidence_cannot_trigger` |
| A reported principal is a claim | `_own_links`, projector | `test_a_reported_principal_is_a_claim_until_a_binding_resolves_it` |
| A trace is not a run | `_apply`, projector | `test_a_trace_is_not_a_run` |
| Weak evidence never proves control | `attribution_for`, `_cluster` | `test_only_proof_classes_can_reach_verified` |
| Unknown never becomes zero | `_summary`, panels | `test_unknown_never_becomes_zero` |
| Truncation is disclosed | `Disclosure` | `test_recursion_is_iterative_and_deep_chains_degrade_explicitly` |
| Projection is rebuildable | `compare_rows`, service | `test_incremental_resolve_converges_on_a_full_rebuild` |
| Links retain evidence | `_row` | ground-truth fixture tests |
| No cross-tenant attribution | `ingest`, repositories | `test_tenants_are_isolated_on_read` |
| Corrections restate | `_log_restatement` | `test_a_correction_restates_downstream_rows_and_reversing_it_returns_the_same_state` |

## Operations

The `agent_lineage_reconcile_sweep` worker (materializer role) enqueues one
`agent_lineage.reconcile` job per tenant with execution facts each hour, and requests a
full rebuild at 03:00 UTC so facts arriving with old timestamps are picked up. It is
inert unless the deployment registry flag is on, and re-reads that flag every pass.

Each reconcile also publishes the principal's behavioral signals to `risk_signals`, so
Risk360 assessments read them, and withdraws signals that no longer hold. A failed
publish reports `fanout_signals_published: null` and leaves the projection correct. The
DSR component erases those signals.

## Attestation

A deployment may register `attestation_public_key`, a base64 Ed25519 public key.
Registering or rotating one needs `admin` and a named user, and an agent has one key, so
the trust root is the tenant admin. The agent signs each event with the private key,
which Aether never holds: `AgentTelemetryClient` does this when given
`attestationPrivateKey`, and `attestAgentEvent` is available to other callers.

The signature covers the deployment, agent, event id, type and timestamp, plus a hash of
all properties and lineage context, so it cannot be reused for another event and no
effect or delegation field can be added under it. An event that verifies is recorded
`attested`, and an attested spawn from its parent is a deterministic hop. A missing or
bad signature does not reject the event; it stays `deployment_verified`, which is not
proof. The backend hashes properties with a byte-for-byte twin of the SDK's
`JSON.stringify`-based canonical JSON (ECMAScript number formatting, UTF-16 key order), so
`0.000001` signs and verifies as `0.000001`. An integer whose decimal text differs from
its JavaScript number rendering (for example `9007199254740993`, which JavaScript writes
as `9007199254740992`) cannot be verified, because the signature would not pin the exact
amount Silver keeps; such an event, like any value that does not survive the round trip
the same way in both languages, stays unattested rather than wrongly attested.

## Adjudication and calibration

`PUT /v1/agent-lineage/agents/{id}/adjudication` records a named person's verdict,
`confirmed_malicious` or `cleared`, with evidence. It needs `admin` and a user, not an
API key. Verdicts are the only source of `confirmed_malicious`, and a principal with
none reports `null`, because nobody having decided is not the same as none found. Only
verified links count toward a principal's confirmed total, so a declared link cannot put
a confirmed finding on someone; inferred ones are reported separately.

`GET /v1/admin/kyber/agent-lineage/tenants/{tenant}/calibration` reports precision and
recall for candidate thresholds against adjudicated principals. It changes nothing and
recommends no threshold below 50 labels per class. A person updates `fanout.POLICY`.

## End-to-end proof

`scripts/agent_lineage_e2e_proof.py` sends two fleets through the production path
against a real Postgres: signed SDK events to `/v1/batch` (API-key auth, ingestion
decision, deployment registry and attestation checks), the transactional Bronze +
outbox write, the real outbox relay handing events to the Silver projector, reconcile
into the read model, a checkpoint to S3 and a restart that restores it, and concurrent
HTTP readers while an incremental batch lands. One legitimate fleet and one abusive
fleet run on attested deployments under delegation grants. The abusive fleet's grant
allows one delegation level, it issues denied high-risk actions, and its owner revokes
the grant while it keeps acting. The check is that the larger legitimate fleet carries
no behaviour signal while the abusive one carries every kind: risk follows behaviour,
not size. The broker hop is a direct hand-off; staging runs the larger tiers with the
real broker. Results are in the
[end-to-end proof ledger](../product/productization/agent-lineage-e2e-proof.md).

## Calibration labels

Thresholds are evaluated per label source (`actions/agent_lineage/calibration.py`):

- **Human.** A person's adjudication. The only source of `confirmed_malicious`, and
  the only one that raises risk.
- **Automated.** Proposed after each reconcile for principals whose summaries
  changed, and on demand
  (`POST /v1/admin/kyber/agent-lineage/tenants/{tenant}/calibration/automated-labels`).
  A principal is labelled only with at least 50 observed events and unambiguous
  evidence:
  - Malicious: activity after a revocation, or an out-of-scope execution rate of at
    least 0.2.
  - Benign: no denials, no out-of-scope execution and no revoked activity.

  Shared infrastructure, similar behaviour and repeated tools are never inputs. Labels
  are stored in `agent_lineage_calibration_labels` and never become verdicts. A human
  verdict on the same principal outranks them.
- **Seeded.** A synthetic corpus of 160 labelled principals run through the real
  engine and `fanout_signals`. Behaviour overlaps on purpose: quiet malicious
  principals, and misconfigured benign ones that delegate out of scope. So no
  threshold looks perfect (best F1 is about 0.92).

The calibration report recommends a threshold from the strongest source with at
least 50 labels per class: human, then human plus automated, then seeded.
`label_basis` names the source, and `calibrated` is true only for a human-labelled fit.

## Verified grants for signed-in users

A grant counts as proof when its grantor made it. A signed-in user whose user id is
not their entity id calls `POST /v1/agent-lineage/bindings/self`. The call takes no
entity id: the server resolves the user's own verified sign-in email through identity
resolution and records a `DETERMINISTIC_BINDING` claim in the `aether_user` namespace.
A delegation that user grants naming that entity then verifies. The public
`POST /bindings` route still stores only `TENANT_DECLARED`, which never upgrades a
grant.

## Resumable corrections

A root revocation can restate every row under a principal. Postgres applies a result
with more than 20,000 row changes as a correction:

- **Chunks.** Row changes are sorted into a deterministic order and applied in
  chunks. Each chunk has its own transaction, which re-checks the erasure generation
  and records `correction_applied` on `agent_lineage_tenant_state` (migration
  `20261130`).
- **Resume.** The correction id is a digest of the tenant, the generation and the
  ordered changes, so re-applying the same result resumes from the last chunk.
- **Final transaction.** Nodes, summaries, restatements and runs land last, with the
  correction marked finished.
- **Failure recovery.** If `apply` fails, the service forgets the advanced engine, so
  the next reconcile rebuilds. A rebuild skips rows already persisted with identical
  content, which means even after a process crash only the missing rows are written.

Progress is visible at `GET /v1/admin/kyber/agent-lineage/tenants/{tenant}/correction`.

## Known gaps

- `policy.calibrated` stays `false` until a tenant has 50 human labels per class.
  Seeded and automated labels give a recommended threshold before then, labelled as
  such.
- Verified indirect links need deployments to register keys and sign events. Until they
  do, expect most indirect links to read inferred. This is deliberate: the costly failure
  is a false verified link.
- Memory grows linearly with fleet size. The end-to-end proof's whole process peaked at
  755 MB at 10k, 2.98 GB at 50k and 11.0 GB at 250k agents (about 44 KB per agent).
  The engine itself accounts for about a quarter of that: the proof also runs the API,
  the relay and their caches in the same process, while production reconciles in a
  separate worker. Allocating each agent's evidence sets only on first write cut the
  engine from 9.2 to 7.5 KB per agent (measured on a 20k fixture). Further reduction
  (a compact layout for small sets and rows) is the remaining work before larger
  fleets. The supported fleet is capped at 250k agents per tenant for this release
  (decision 2026-11-26); 500k and 1M follow after staging.
- `resembles_risky_behavior`, `identity_churn` and `coordinated_execution_score` are
  simple heuristics. They are context only and can never raise a principal's level.
- A source ref bound two ways stays a source ref when a fact's deployment has no known
  namespace.
