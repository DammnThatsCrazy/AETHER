---
title: Production Specification v1.1 — Workstream B Design (Origin Attribution)
slug: plans/production-spec-v1-1-workstream-b-design
section: architecture
visibility: I
audience: [dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Workstream B — Origin Attribution Design

Source: production specification v1.1, pages 21–29 (harness origin), and the
program plan (`PRODUCTION_SPEC_V1_1_PROGRAM.md`, row B). One draft pull request
into `development`, branch `feat/spec-v1-1-workstream-b`.

## Intent

When an agent touches a tenant's application, Aether should be able to say who
started it, which run and model produced the action, how it entered the
application, and what it changed. Each of those facts must carry its own
evidence, and Aether must say "unknown" rather than guess. Today the only
origin signal is a substring name matcher (`protocol_identity.py`) and a
2,000-row activity scan. A false product label or a false human association is
worse than no answer, because design partners will act on it.

## Goals

1. **Versioned name registry.** Replace substring matching with a registry that
   separates provider, product and surface, keeps retired labels, and stamps
   every resolution with the mapping version used.
2. **Per-field evidence states.** Every origin field carries one state:
   `confirmed`, `reported`, `candidate`, `conflicting`, `unknown`, or `withheld`.
   Each field also carries its evidence IDs, reporter, validation method, scope,
   observed time, valid interval and mapping version.
3. **Origin records.** Five versioned record kinds (initiation, run,
   model invocation, application entry, effect) are ingested, verified and
   linked by explicit parent references.
4. **Per-call receipts.** Aether mints an audience-bound receipt for each
   application entry. The receipt has a unique ID and an expiry, and a replayed
   receipt is detected.
5. **`origins explain`** (CLI `aether origins explain REQUEST`, MCP
   `origin_explain`) shows one request's chain hop by hop, with field states
   and explicit gaps.
6. **`origins coverage`** (CLI `aether origins coverage`, MCP
   `origin_coverage`) shows, for a time window, how many requests have each
   hop, broken down by state.
7. **Paged activity projection.** `GET /v1/agent-interface/activity` pages
   through all events with a cursor instead of scanning 2,000 rows. It stays
   admin-only.

## Non-goals

- Harness host adapters and live qualification. No live hosts are available,
  so the program table lists qualification as an outside dependency.
- Origin filters on execution reads. Workstream E owns `executions explain`
  and the execution reads.
- Origin filters on graph reads. Workstream D owns the shared conversion
  reader.
- SDK emitter helpers in the web and mobile SDKs. B defines and accepts the
  wire schema, and documents it. Producers can post it directly.
- Cross-tenant origin sharing. B enforces the release blocker by never
  disclosing across tenants. Bilateral permission and pairwise references
  remain a future feature.
- Conversion credit. B never assigns credit; D does.

## Anti-goals: failures even if the code works

These are the spec's release blockers. Each one gets a named test.

- **False human association.** A user appears on an origin only when an
  initiation record carries a permitted account mapping. A name, an email-like
  string, or a session alone never binds a user.
- **Misassigned child action.** A child task's action is attributed to the
  child through its own scoped reference, never to the parent by timing.
  A child never inherits the parent's model; a child without its own model
  invocation record shows the model as `unknown`.
- **Forged label treated as verified.** A self-reported client name is
  `reported` at most. It becomes `confirmed` only through a server-side
  validation method, such as an MCP OAuth client the server authenticated or
  a verified receipt.
- **Cross-tenant disclosure.** Every read is tenant-scoped. A reference to an
  object in another tenant resolves as `withheld`, never as its contents.
- **Whole-chain promotion.** One authenticated hop never upgrades another.
  Each hop's state is computed from that hop's evidence alone.
- **Week-1 deliverable.** Unknown names, vendor-only labels, conflicting
  identities and shared relays never produce a false product or surface.

## Constraints

- **ADR-012, observation only.** Origin data is evidence and display. It never
  gates or blocks a request.
- **Never join on weak signals alone.** No join on IP address, timing, or a
  shared bearer token alone. This reuses the existing engine rule:
  temporal and infrastructure evidence produce at most `candidate`.
- **Preserve conflicts.** Two records that disagree on a field at the same hop
  make that field `conflicting`, with both values and both evidence IDs shown.
  The resolver never picks a winner.
- **Recompute on change.** A field's state is recomputed whenever receipts,
  aliases, grants or the registry change.
- **Repository rules.** Temporal kernel only (`shared.temporal`). New test
  files are owned by a suite in `config/test_suites.yaml`. Generated contract
  artifacts come from `scripts/generate_platform_contracts.py`. Access Kit
  catalog changes are regenerated, never hand-edited.

## Approaches

1. **Fold into the correlation engine.** Add origin kinds as new source roles
   and new join rules. This reuses the most code, but the engine's verdicts
   are pairwise, while origin needs a parent-to-child chain with per-field
   states. Pairwise verdicts would force chain logic into join rules.
2. **Separate origin module.** Build its own store, its own token and receipt
   handling, and its own resolver. This gives the cleanest model, but it
   duplicates the observation store, the key index and the token rules, and
   could drift from them on exactly the rules that are release blockers.
3. **Hybrid (chosen by the user).** Origin records are stored and indexed as
   correlation observations, reusing the store, the correlation tokens, the
   key index and the join evidence classes. Each record adds an `origin`
   section with its kind and explicit parent references. A small origin
   resolver walks parent references to build the chain and computes each
   field's state from that hop's evidence. Destination joins (application
   entry to effect) use the existing engine rules unchanged.

## Design

### 1. Name registry

**Contract:** `packages/shared/contracts/agent-name-registry.json`.

- `schemaVersion`
- `mappingVersion`: an integer, bumped on every entry change.
- `entries[]`: each entry has
  - `id`
  - `match`, made of a `field` (`client_name` | `user_agent` |
    `oauth_client_id`), a `kind` (`exact` | `token`) and a `value`
  - `provider`
  - `product`, which can be null
  - `surface`, which can be null
  - `relay`: a boolean, true for shared gateways and routers
  - `since`: the mapping version it was added in
  - `retired`: the mapping version it was retired in, or null

**Matching.** Matching runs on normalized input (lowercased, split into tokens
on non-alphanumerics).

- `exact` compares the whole normalized value.
- `token` requires the value's tokens to appear as a contiguous token run.
  So `claude` matches `claude-desktop/1.2` but not `claudette`.
- Raw substring matching is removed.

**Generated outputs.** Following the interaction-vocabulary pattern, the
generator emits:

- a Python module (`services/api/shared/agents/generated_name_registry.py`)
- a TypeScript module (`packages/shared/agent-name-registry.ts`)
- a docs table (`docs/_generated/agent-name-registry-table.md`)

**Resolution** (`resolve_agent_name(signals, mapping_version=None)`) returns
provider, product, surface and relay, each with a field state, plus the
mapping version used.

| Input | Result |
| --- | --- |
| No entry matches | All three fields `unknown`. The raw label is kept as `reported_label`. |
| Vendor-only label (e.g. `anthropic`) | Provider `reported`. Product and surface `unknown`. |
| Relay entry | `relay: true`. Product and surface `unknown`, unless a non-relay signal also resolves. |
| Two signals resolve to different products | Product `conflicting`, with both values. |
| Match on `oauth_client_id` the server authenticated | `confirmed`. |
| Match on `client_name` or `user_agent` alone | `reported`, never `confirmed`. |

**Old labels.** Stored activity keeps the mapping version it was resolved
with. A read resolves with the current version, and also returns
`resolved_at_mapping_version` when that differs. Retired entries stay in the
file, so old versions can be replayed.

`protocol_identity.py` keeps its public function names but delegates to the
registry. `KNOWN_AGENT_CLIENTS` is deleted. The `GRADES` proof levels stay as
the validation-method input.

### 2. Field states

**Shape.** `OriginField` holds:

- `value`
- `state`
- `evidence_ids[]`
- `reporter`
- `validation_method`
- `scope`
- `observed_at`
- `valid_from`
- `valid_to`
- `mapping_version`

**Rules** (pure functions in `actions/origin/states.py`):

| State | When |
| --- | --- |
| `confirmed` | This hop's evidence includes a server-side validation method: a verified Aether receipt, an MCP OAuth client the server authenticated, a cryptographically attested signed request, or a system-of-record object the provider asserted. |
| `reported` | Only the producer's own claim supports the value. |
| `candidate` | The value comes from an engine verdict of `candidate` (temporal or infrastructure evidence). |
| `conflicting` | Two or more evidence items at this hop give different values. |
| `unknown` | No evidence. |
| `withheld` | Evidence exists, but the caller's scope does not allow seeing it. This covers another tenant's object, or user identity for a non-admin caller. |

The value of a `withheld` field is never returned. Whether it exists is shown,
but its contents and evidence IDs are not.

**Recomputation.** States are computed at read time from stored evidence;
nothing about them is stored. A new receipt, alias, grant or registry version
therefore takes effect on the next read. This is how the recompute rule is
met, with no invalidation jobs.

### 3. Origin records

**Ingestion route:** `POST /v1/observability/agent/origins/records`.

- Tenant-scoped; it requires the same permission as correlation observation
  ingestion.
- The body is one versioned record: `origin_schema_version: "1"`, `kind`,
  `record_id`, `occurred_at`, `parent_refs[]`, plus the kind's fields.
- The route validates the record, maps it to a `CorrelationObservation`, and
  stores it through the existing repositories.
- The full record is kept in an `origin` section on the stored document.
- `CorrelationObservation` itself is unchanged; it forbids extra fields. The
  origin section lives in a sibling `OriginRecordRepository` document keyed by
  `observation_id`.
- Re-posting the same `record_id` is idempotent. Re-posting it with a
  different body is rejected with 409.

| Kind | Source role | Fields (from spec p.21–24) |
| --- | --- | --- |
| `initiation` | `agent_runtime` | issuer, producer, application_id, workspace, surface, session, turn, trigger_kind (`human` \| `schedule` \| `event` \| `agent`), effective_at, account_mapping_ref (optional), evidence_ref |
| `run` | `agent_runtime` | root_task, parent_task, child_task, run_id, instance_id, agent, role, grant_ref, valid_from/valid_to, team_interval, cancellation, handoff |
| `model_invocation` | `agent_runtime` | action_id, invocation_id, requested_model, served_model, revision, runtime, failover (list), retries |
| `application_entry` | `tool_bridge` | destination, protocol, authenticated_caller, request_id, span_id, task_ref, capability, status (`accepted` \| `rejected` \| `timed_out` \| `retried`), receipt (optional) |
| `effect` | `system_of_record` | resource_namespace, object_id, revision, operation_id, result, independent_source (bool), entry_ref |

**Parent references.** Each parent reference has:

- a `relation`: `initiated_by` | `child_of` | `invoked_in` | `entered_from` |
  `effect_of`
- a `ref`: a `record_id` in the same tenant

A reference to an unknown record is kept as a dangling reference and shown as
a gap. It is never an error, because records can arrive out of order.

**Attempts.** Each attempt of an application entry is its own record. Retries
reference the earlier attempt with `entered_from`. Attempts are never merged.

**Human binding.** A user is shown only when:

- an initiation record has `trigger_kind: human`;
- it has an `account_mapping_ref`; and
- that ref resolves to an account mapping this tenant has permitted.

Otherwise the user field is `unknown`. If a claimed user is supplied without a
mapping, it is shown as `reported`, and only to admins.

**Task references.** Run records reuse the tenant-bound correlation task token
as the root reference. Each child gets its own scoped reference: an HMAC of
the root token, the child ID and the tenant, so siblings cannot be confused.
Children of a run never share the parent's reference.

### 4. Receipts

`actions/origin/receipts.py` mints and verifies receipts.

**What a receipt carries:**

- `receipt_id`: a ULID
- `tenant_id`
- `audience`: the destination application ID
- `task_ref`
- `request_id`
- `issued_at`
- `expires_at`: the default is 5 minutes
- `sig`: HMAC-SHA256

The MAC uses the existing correlation keyring (`AGENT_CORRELATION_TOKEN_KEYS`:
the first key signs, every key verifies, so rotation already works) with its
own domain string, and binds the tenant the same way correlation tokens do.
With no keys configured, no receipt is minted and no field reaches
`confirmed` through a receipt.

**Verification:**

| Check fails | Field state |
| --- | --- |
| Signature | `reported` |
| Audience | `reported` |
| Tenant | `reported` |
| Expiry | `reported` |
| `receipt_id` seen before on a different request (replay) | `conflicting` |

Receipt IDs are recorded in the existing key index under a `receipt:`
namespace.

**Where receipts come from.** The hosted Aether MCP server mints a receipt
when it accepts a call, and returns it in the response metadata. Wiring the
hosted server is in scope. Other gateways can call a mint endpoint later.

### 5. Resolver and `origins explain`

**Resolver.** `actions/origin/resolver.py`:
`resolve_chain(tenant_id, request_ref, caller_scope) -> OriginChain`.

1. Find the application entry record or records for `request_ref`. The ref
   can be a request ID, an entry `record_id` or a receipt ID.
2. Walk the parent references up to initiation, and down to effects.
3. The walk is bounded at 64 hops, with cycle detection. A cycle is reported
   as a gap.
4. For each hop, build `OriginField`s from that hop's records and evidence
   only.
5. Add effects joined by the existing engine rules (token, shared object or
   signed request). Each joined effect carries its join evidence class.
6. A chain summary gives the weakest state across the hops, plus a list of
   gaps: missing hops, dangling references and withheld hops.

**Route:**
`GET /v1/observability/agent/origins/requests/{request_ref}/explain`.
Its operation is `origins.explain`, with CLI `aether origins explain` and MCP
`origin_explain`. It is read-only and offered to delegated OAuth, because it
does not need `agent_behavior`.

### 6. `origins coverage`

**Route:** `GET /v1/observability/agent/origins/coverage?from=&to=`.

- The window is at most 31 days; the default is 7.
- It returns, for each hop kind, the count of requests by state.
- It also returns counts for:
  - requests with no initiation record
  - requests where the user is unknown
  - children whose model is unknown
  - receipts that were replayed
  - registry labels that are `unknown`, listing the top raw labels, so they
    can be added to the registry
- Counting goes over the origin record repository with keyset paging, and
  never loads everything at once.
- Its operation is `origins.coverage`, with CLI `aether origins coverage` and
  MCP `origin_coverage`.

### 7. Paged activity projection

`GET /v1/agent-interface/activity` gains two parameters:

- `limit`: default 100, maximum 500
- `cursor`: an opaque keyset cursor over (`created_at` desc, `id` desc)

**Response:**

- It returns a page of projected events. Each event has its resolved provider,
  product, surface and relay as `OriginField`s, plus `mapping_version`.
- It also returns `next_cursor`.
- The grouped summary is kept, but it is computed over the page and labelled
  `summary_scope: "page"`.
- `truncated` stays, for compatibility: it is true exactly when
  `next_cursor` is present. The web app's Agent tools section requires it as
  a boolean.
- The Agent tools section (`apps/aether-web`, `agent-tools-section.tsx`)
  changes its note from "newest N audit rows only" to say the totals cover
  this page, and gains a "Load more" control that follows `next_cursor`.

**Repository.** It gets a keyset query: the campaign repository's Workstream A
keyset helper, generalized if it fits. The route stays admin-only.

## Tests that pin the anti-goals

Each anti-goal is a named test in the origin suite:

- `test_name_without_mapping_never_binds_user`
- `test_child_model_never_inherits_parent`
- `test_sibling_children_get_distinct_refs`
- `test_self_reported_label_is_reported_not_confirmed`
- `test_cross_tenant_parent_ref_is_withheld`
- `test_one_confirmed_hop_does_not_promote_chain`
- `test_vendor_only_label_has_no_product`
- `test_relay_label_has_no_product`
- `test_conflicting_signals_preserved`
- `test_replayed_receipt_is_conflicting`
- `test_ip_and_timing_alone_give_candidate_at_most`

## Docs

New authored doc `docs/architecture/ORIGIN-ATTRIBUTION.md`, which is
source-linked. Updated docs:

- `AGENT-DETECTION-RELIABILITY.md`, to describe the registry
- the agent interface API doc, for paging
- the Access Kit tool docs

The registry table is generated.

## Left to the builder

- Module layout under `services/api/actions/origin/`, and the names of private
  helpers.
- Whether the activity keyset reuses the campaign helper or gets a small
  generic one in `BaseRepository`.
- Exact registry seed entries. Start from the current `KNOWN_AGENT_CLIENTS`
  list, split into provider, product and surface, and mark known relays.
- Error codes and response envelope details, following the existing
  correlation routes.

## Calls I made (for review)

- Execution and graph read filters are deferred to E and D, which own those
  reads.
- SDK emitter helpers are deferred; B ships the wire schema and the endpoint.
- Field states are computed on read, never stored, which is how the recompute
  rule is met.
- Origin data lives in a sibling repository instead of widening
  `CorrelationObservation`, which forbids extra fields and is shared by eight
  mappers.
- Receipts expire after 5 minutes and are signed with the existing
  correlation keyring under their own domain string, so key rotation is
  shared and no new secret is needed.
- Permitted account mappings are declared by a tenant admin through
  `PUT /v1/observability/agent/origins/account-mappings/{mapping_ref}`.
  That route is the only way a user can be bound to an origin.
- The activity response keeps `truncated`, now meaning "another page
  exists". The web app reads it as a required boolean, so removing it would
  break the page. The web app gains a "Load more" control.
