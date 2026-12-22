---
title: Runbook — Identity Repair
slug: runbooks/identity-repair
section: operations
visibility: I
audience: [ops, dev-senior]
status: stable
since_version: 0.1.0
canonical_owner: platform@aether
estimated_read_minutes: 8
toc_depth: 2
source_files: [services/api/identity/identity/resolver.py, services/api/identity/identity/redirects.py, services/api/identity/identity/graph_reconciliation.py, services/api/identity/identity/reconciliation_routes.py]
source_hashes:
  "services/api/identity/identity/graph_reconciliation.py": "sha256:5a3635cc5fd3efc2abf2f1c55687dfc4e4e396cd4af7671f3531598dd9d7a29a"
  "services/api/identity/identity/reconciliation_routes.py": "sha256:3fee3e01149f08645f47338505621c3c2f890d2f51ea02ae9388c8505371259c"
  "services/api/identity/identity/redirects.py": "sha256:1944d336dd223513fe98d4b145856fa03a19ff1f2b3475e1dc95f7f597d72ae0"
  "services/api/identity/identity/resolver.py": "sha256:4ec630b91582975fac5baee13ed94a1f68d5fa684083649b11d2fa673236f122"
---

# Runbook — Identity Repair

Repair identity when entities were merged that should not have been, a survivor
redirect is wrong, or the identity repository and graph backend have drifted.
Merge/split/recompute are **tenant-scoped operator actions** (`write`
permission); the cross-tenant reconciliation trigger is **Kyber-operator-gated**
(`require_kyber_operator`). Nothing here crosses a tenant boundary except the
operator reconciliation surface, which is fail-closed.

## Model recap

Identity links entities with non-revoked `SAME_AS` edges. A merge records a
survivor canonical entity and tombstones the merged subject
(`merged_into_entity_id`); reads redirect through the survivor chain via
`resolve_entity_redirect` (bounded by `max_hops=10`, with a visited-set cycle
guard). A split unwinds an incorrect merge, revoking the specific `SAME_AS`
edges rather than deleting vertices (a vertex may be shared). With tenant
surfaces on, a merge (automatic or operator) also folds the source entity's
tenant surfaces into the survivor's `identity_entity_surfaces` row: observed
activity (`tenant_surface_ids`) into activity and identity-gate reservations
(`reserved_surface_ids`) into reservations. Population predicates read only
activity. The merged entity's row is marked `merged_into` the survivor, so a
resolution that picked it before the merge does not join the fragment.
Restoring the pre-merge entity (`restore_pre_merge_entity`) clears that mark,
so the repaired identity is not rejected as merged. A
`join_lease` on a row is the identity gate holding that entity during a
resolution; it is released when the merge commits and expires after 30
seconds, so it never needs manual clearing.

SDK observations are processed by the durable `identity-worker` after the
validated event is published (V1) or relayed from the transactional outbox
(V2). It registers a source identity before resolution. Event signal rows and
first-seen provisional IDs are stable across retries, and ambiguous events stay
assigned to a source-local provisional profile until policy authorizes a link.
Profile timelines resolve activity through identity observations and merge
lineage; Bronze source events are not rewritten.

## Symptoms → actions

### An accepted SDK event is absent from a profile timeline
Check the `identity-worker` readiness and queue/DLQ status, then verify that
the event reached `SDK_EVENTS_VALIDATED`. For V2, also check the
`event_outbox` row and relay status. Confirm identity continuity is enabled and
inspect the tenant-scoped source identity plus signal observation for the event
ID. A retry with the same tenant/event ID should not create another provisional
entity. A candidate or blocked decision should remain on its source-local
profile until review or stronger evidence changes the ownership assignment.

### Two people were merged into one entity
Use the **fragment-aware split**. Always preview first — it is non-mutating:

1. **Preview.** `POST /v1/identity/split/preview` with the `fragments`
   (`alias_ids`, `observation_ids`, `signal_groups`) and a `mode`. The preview
   returns the impact (aliases/observations/edges to move or revoke, journeys
   and dimensions affected, risk notes) and, if the split is not allowed, a
   `rejection_reason` — it never mutates.
2. **Execute.** `POST /v1/identity/split/execute` with the same fragments +
   `mode`:
   - `create_new_entity` — mint a fresh canonical entity for the fragments.
   - `restore_pre_merge_entity` — restore the entity from a prior merge; requires
     `source_merge_event_id`.
   - `move_to_existing_entity` — attach fragments to another active same-tenant
     entity; requires `target_entity_id`.
   The execute path writes a split event with the fragment payload and
   selectively revokes/rewrites edges; it is audited.

**Blocked with `campaign_only_sameness_blocked`.** The sameness rested only on
campaign-class signals, which the merge policy excludes from identity. This is a
guard, not a bug — the split is refused because the merge should not have been
identity-linked on that basis; fix the upstream signal, don't force the split.

### Identified users never merge with their anonymous profile
Check the resolution audit for the identify event. When identity resolution,
auto-merge, and server-authoritative identity-link consent are enabled, the
expected decision is `merge` / `deterministic` with
`authenticated_user_binding`. These rollout flags default off; when auto-merge
is off, manual review must also be enabled for a review candidate to be
recorded. Otherwise the route returns a blocked decision. If enabled and the
event still does not merge:

- `conflict` of type `conflicting_user_binding` — the anonymous id already
  belongs to a profile with a **different** `user_id` (shared device, account
  switch). This is a guard: review the conflict; do not force a merge.
- If distinct tenant/app-scoped `user_id` values arrive through a shared
  fingerprint, device, browser, session, or anonymous signal, the resolver
  creates a separate profile and leaves that weak shared signal unlinked. Do
  not manually attach the shared device or fingerprint to either profile.
- `candidate` without the binding code — the event carried no `user_id`, or a
  candidate was reached only through a session/email/device match; that
  evidence is probabilistic and needs review by design.
- `blocked` with `insufficient_evidence` on a first sighting — no longer
  produced by the resolver (a first sighting is `create`). If seen, the event's
  own signals were unusable (fingerprint-only, or consent-gated signals only
  with no stitching consent in `context.consent`).

Resolver matches follow merge tombstones, so an alias left on a merged fragment
resolves to the survivor rather than reopening the merged entity.

### An identifier no longer links after the tenant changed its data boundaries
The tenant may have raised that identifier's data category to `electric` or
`vault` (`GET /v1/policy/fences`). The resolver then drops that category's
identifiers before linking, exactly as it drops a suppressed identifier. The
event resolves on its other signals or creates a new entity, and
`identity_blocked_total` rises. This is the tenant's choice working, not a
fault. Existing links are not undone. Only the tenant can lower the fence again
(`DELETE /v1/policy/fences/{category}`), and never below the category floor.
A `blocked` decision with `blocked_reason: fence_unavailable` means the fence
store could not be read. The resolver refused to link rather than guess. Fix the
store and replay the events.

### The same person stays two entities across two of the tenant's surfaces
With `FEATURE_TENANT_SURFACES` on, the decision carries the reason code
`cross_surface_restricted`. Its evidence row's `tenant_surface` block names the
surfaces, the `policy_version` and the `dropped_entity_ids`. This is the
tenant's pair policy working, not a fault. The tenant allows the pair for
`identity_link` (`/v1/tenant-surfaces` allowances), and later events can then
link. Existing entities are not merged retroactively. Use the normal merge
review if they should be one person. A rise in
`identity_cross_surface_restricted_total` after a registry change usually means
a surface was split or a pair allowance was revoked.

### Wallet aliases from different chains do not resolve consistently

Wallet signal hashes are chain-scoped using the event's `vm` and `chainId`.
Events without chain context retain the legacy EVM namespace. The change does
not rewrite previously stored wallet alias hashes. Before enabling new
non-EVM wallet identity for tenants with historical wallet events, reconcile
those aliases against retained source events and use an audited reprocess or
operator split if prior case-folding or cross-chain collisions affected entity
ownership. Do not manually edit wallet hashes or attach wallets based on address
text alone.

### A wallet remains observed after a user signs an ownership challenge

Confirm identity resolution is enabled and the server returned a challenge for
the same tenant, anonymous subject, wallet address, and chain namespace that
the caller submits at verification. The challenge expires after five minutes
and can be consumed once. Current identity-link consent is evaluated again at
verification, so a withdrawn or unavailable receipt prevents evidence issuance.
EVM proofs must be EIP-191 `personal_sign`; Solana proofs must be a standard
Base64 Ed25519 signature over the exact message bytes. Client verification
booleans are ignored, and Sui transaction execution evidence is not a wallet
ownership proof.

If verification returned `verified`, inspect the tenant-scoped challenge and
evidence status, then the corresponding identity replay job. A wallet replay
requires its chain namespace and exact consented anonymous subject. An active
wallet-address suppression or a contradictory deterministic identifier can
prevent a merge or leave a candidate for review. Never edit a verified alias
manually; resolve the consent, suppression or conflict condition and start a
new challenge when needed.

An `internal_error` in the replay result is retryable after the underlying
resolver or repository fault is fixed. Revoking evidence never runs that proof
through the affirmative replay path: the verified alias is removed when no
unexpired active proof remains, while another active proof preserves it. A new
fresh proof may establish a new verified alias; a revoked observed alias or
suppression still blocks linking. Evidence revocation does not undo an earlier
merge; use the fragment-aware split workflow above when the merge must be
reversed. If alias cleanup fails, the revoke request reports failure and is
safe to retry after repository access recovers. Replay claims have a renewable
lease, so a later retry can reclaim work left `in_progress` by a crashed
worker. Issuance, retry, revocation and alias cleanup serialize by tenant and
identifier. When evidence expires, the same live-proof check retires its
verified alias only if no other unexpired active proof still supports it.

### A merged entity's profile/reads resolve to the wrong survivor
Check the redirect chain. `resolve_entity_redirect(repo, tenant_id, entity_id)`
follows `merged_into_entity_id` to the surviving canonical id; reads return the
additive `resolved_entity_id` + `redirected` fields (`redirect_fields`). A wrong
survivor means the merge itself was wrong — split it (above); do not hand-edit
`merged_into_entity_id`. A redirect that stops early (hit `max_hops`) or a cycle
indicates a corrupted chain — escalate with the entity id.

### Repository and graph disagree (edges present in one, missing/revoked in the other)
Run reconciliation. It diffs the repo's non-revoked `SAME_AS` edges against the
graph backend and classifies drift as `missing_in_graph` (repo has it, graph does
not) or `missing_in_repo` (graph has it, repo revoked/lacks it).

- **Tenant view:** `GET /v1/identity/reconciliation` (`read` permission) returns
  the latest persisted run, or `?refresh=true` runs a fresh, tenant-scoped check.
  The summary is `{tenant_id, checked, in_sync, drift, drift_count, computed_at}`.
- **Operator trigger:** `POST /v1/admin/kyber/identity/reconciliation`
  (`require_kyber_operator`) reconciles an arbitrary tenant, optionally bounded to
  `entity_ids`. A non-zero `drift_count` emits a drift event and persists the run.

Reconciliation reports drift; it does not silently rewrite the graph. Investigate
each drift entry — `missing_in_graph` after a merge usually means a best-effort
graph mirror failed and a recompute will re-assert it; `missing_in_repo` means the
graph carries an edge the repo revoked (re-run after confirming the revoke was
intended).

After review, a Kyber operator may call
`POST /v1/admin/kyber/identity/reconciliation/repair`. The operation is
fail-closed and defaults to `dry_run: true`; provide a stable `request_id` for
idempotent retries plus an operator reason. The identity repository is the
authoritative source: an apply run mirrors active repository edges that are
missing from the graph and soft-revokes graph-only edges. The durable repair
record captures actor, intent, and per-edge outcomes. Tenant sessions cannot
invoke this cross-tenant repair surface.

### After a merge/split, downstream (journeys, attribution, profile) looks stale
Recompute. `POST /v1/identity/recompute` (`write`) re-runs resolution for the
entity; merge/split/suppression also enqueue recompute/invalidate/reattribute work
with the triggering event id as the correlation id. Confirm via the entity's
`GET /v1/identity/entities/{id}/audit` history.

## Health check

`GET /v1/identity/health` returns tenant-scoped safe counts (subjects by status,
open conflicts, recent merges/splits, tombstone integrity, last drift). Use it as
the first read when triaging — a spike in conflicts or a stale last-drift stamp
points at where to look.

## Escalation

If reconciliation reports drift that a recompute does not clear, or a split
preview and execute disagree, capture the reconciliation run, the relevant
merge/split events, and the entity ids, and escalate to `platform@aether`. Never
hand-edit `SAME_AS` edges, `merged_into_entity_id`, or graph vertices directly.
