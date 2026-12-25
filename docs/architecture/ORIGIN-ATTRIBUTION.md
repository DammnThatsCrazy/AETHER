---
title: Origin Attribution — Who Started a Request, and How Sure We Are
slug: architecture/origin-attribution
section: architecture
visibility: I
audience: [architect, dev-senior]
status: experimental
since_version: 0.1.0
source_files: [services/api/actions/origin/, services/api/shared/integration_contracts/origin.py, services/api/shared/agents/name_registry.py, services/api/shared/agents/field_states.py, packages/sdk/server/src/origin.ts, packages/sdk/python/aether_agentic/origin.py, packages/shared/contracts/agent-name-registry.json]
related: [architecture/agent-detection-reliability, plans/production-spec-v1-1-workstream-b-design]
canonical_owner: platform@aether
estimated_read_minutes: 8
toc_depth: 3
source_hashes:
  "packages/sdk/python/aether_agentic/origin.py": "sha256:2e8f344a19c48514ef7b6823c385acd397e1f68f2d2cdaf83138885f29fedc50"
  "packages/sdk/server/src/origin.ts": "sha256:530d65f6a3d57ff04d07a644c611cee9677461fb3fe6ec20eee7eb08973e6853"
  "packages/shared/contracts/agent-name-registry.json": "sha256:b1ef5bf10276ec1539dab9fbde8e404919e43f213b8feaf4e9e90bb0d949f4aa"
  "services/api/actions/origin/": "sha256:5e50e9c7b6bdce9b514baa07c01e3328959ef48388d810180fc2868c8538a89f"
  "services/api/shared/agents/field_states.py": "sha256:9c718f8b0b40a9bc8906cbc85e956ca6bcde7f8e0ee4b771d134cf0814d8749d"
  "services/api/shared/agents/name_registry.py": "sha256:0e30914d074f871fededb0200331417b3d98123fbebf66cf5568e8767f4f552d"
  "services/api/shared/integration_contracts/origin.py": "sha256:d3586b2e68464a1dcc1084acb0f008e10bb1d6c85ee564665b92e0eb3536f66e"
---

# Origin Attribution

Origin attribution answers one question about a request that reached an
application: who started it, how it ran, which model produced it, how it
entered the application, and what it changed. Every answer carries its own
evidence state. Origin data is observation only (ADR-012): it never gates a
request.

Design: `docs/architecture/plans/PRODUCTION_SPEC_V1_1_WORKSTREAM_B_DESIGN.md`.

## 1. Evidence states

Each field is graded on its own, from its own hop's evidence, at read time
(`shared/agents/field_states.py`). The states are exactly:

| State | Meaning |
|---|---|
| `confirmed` | Verified by Aether or by an authenticated, server-side source |
| `reported` | Stated by a producer, not verified |
| `candidate` | Linked by a join rule, but not proven |
| `conflicting` | Sources disagree, or a receipt was replayed |
| `unknown` | Nothing says |
| `withheld` | Known, but the caller may not see it |

A chain's `summary.weakest_state` is the weakest state of any graded field.
One strong field never upgrades a neighbour: a confirmed caller does not make
the user confirmed. A request has one true user and one true caller, so when
two records at the same hop disagree on either, every copy of that field is
`conflicting` and lists all the values.

## 2. The agent name registry

`packages/shared/contracts/agent-name-registry.json` (`mappingVersion` 1) maps
client labels to provider, product, surface and relay. It is a generated
platform contract: `scripts/generate_platform_contracts.py` writes the Python
(`shared/agents/generated_name_registry.py`) and TypeScript
(`packages/shared/agent-name-registry.ts`) twins and
`docs/_generated/agent-name-registry-table.md`.

`resolve_agent_name` (`shared/agents/name_registry.py`) splits a label into
lowercase alphanumeric tokens and matches whole token runs; the longest match
wins. `Claude-Desktop/1.2 (mac)` and `claude desktop` resolve to the same entry,
and `claudette` matches nothing. A bare vendor label (`anthropic`, `openai`)
names the provider and never a product. A relay (OpenRouter, LiteLLM) anywhere
in a label sets `relay` and leaves product and surface unknown, so
`OpenRouter Claude` never reports Claude as the product. Entries tied for the
longest match that disagree are all kept, so `Anthropic ChatGPT bridge` gives a
`conflicting` provider instead of whichever entry is listed first. A self-reported label is
`reported`; an OAuth client the server authenticated is `confirmed`. Every
result names the `mapping_version` it was resolved under.

Protocol identity verdicts (`journeys/traffic/protocol_identity.py`) and agent
activity rows carry the same provider, product, surface, relay, reported label,
mapping version and per-field states.

## 3. Origin records

A producer posts five record kinds (`shared/integration_contracts/origin.py`),
each linked to its parent by explicit `parent_refs`:

| Kind | Hop | Parent relation |
|---|---|---|
| `initiation` | Who or what started it: issuer, producer, `trigger_kind` (`human`, `schedule`, `event`, `agent`), optional account mapping or `claimed_user` | none |
| `run` | Root, parent and child task; agent and role; an optional signed `child_ref` | `initiated_by`, `child_of` |
| `model_invocation` | Requested and served model, revision, runtime, failover, retries, and what the provider's answer said: provider, wire protocol, endpoint, response ID, end reason | `invoked_in` |
| `application_entry` | Destination, protocol, `request_id`, status, authenticated caller, receipt | `entered_from` |
| `effect` | Resource namespace, object, result, revision; whether an independent source reported it | `effect_of` |

`POST /v1/observability/agent/origins/records` (write) stores the full record
in `agent_origin_records` and the observation in the agent correlation store,
with its keys indexed (`origin_record`, `origin_parent`, `origin_request`,
`origin_receipt_entry`, `origin_receipt_effect`). The same record ID with the
same body is idempotent; a different body is `409` and never overwrites. An
invalid record is `422`.

### Reporters

`OriginReporter` in the Node server SDK (`packages/sdk/server/src/origin.ts`) and
in the Python SDK (`packages/sdk/python/aether_agentic/origin.py`) makes these
records from ordinary code: `start`, `child` or `join`, `model`, `call`, `effect`.
Both build the records in `tests/fixtures/origin/reporter-v1.json`, and
`services/api/tests/agent_correlation/origin/test_sdk_reporter.py` posts them
through the route and fails when a record field is missing from either.

- A record ID is a digest of the installation's `namespace`, the run and the
  step, so equal local IDs on two devices or two siblings stay two records, and
  a redelivery stays one.
- `call` records every try with its request ID, whether it was `accepted`,
  `rejected` or got no answer (`timed_out`), and the receipt when one came back.
- What cannot be sent waits in order (optionally in a file); `health()` says what
  was `sent`, is `waiting`, was `refused`, or was `dropped`.
- An entry names the model answer that asked for it only when the caller passes
  it. Without that the chain lists `model_invocation` as missing.
- A reporter never claims an independent source or a named person.

A source that uses no reporter and posts nothing is shown as `silent` or
`stopped` by the coverage read (section 4).

### Receipts

Every allowed Access Kit call returns `X-Aether-Origin-Receipt`
(`actions/origin/receipts.py`): `aor1.<payload>.<mac>`, an HMAC under the agent
correlation keyring (`AGENT_CORRELATION_TOKEN_KEYS`) with domain
`aether-origin-receipt:v1`, bound to the tenant, audience `aether-api`, request
ID, task reference and a keyed fingerprint of the principal the server
authenticated (never the principal itself). It lives 300 seconds by default and
at most 900. An `application_entry` that presents a valid receipt for its own
request gets a `confirmed` caller only when its `authenticated_caller` is the
principal the receipt was minted for; a different caller is `conflicting`, and
a receipt minted without a principal confirms no caller. A receipt for another
tenant or audience, or one that has expired or been forged, is `reported` at
best. A genuine receipt presented on a different request is a replay: the use
is recorded and the caller is `conflicting` (counted as `receipts_replayed`).
An ingest that fails part-way is finished by redelivering the same record.
The Access Kit passes the receipt on as `interaction.origin_receipt` in every
CLI, MCP and Node result, so a producer using the supported clients can attach
it to its application-entry record.

### Child references

A run's `child_ref` (`och_` + 22 characters, domain `aether-origin-child:v1`)
is minted from the parent run. The run's `child_task` is `confirmed` only when
the reference verifies.

### Account mappings

An admin declares which issuer account maps to which person
(`PUT /v1/observability/agent/origins/account-mappings/{mapping_ref}`,
`GET .../account-mappings`) and can revoke one (`DELETE .../{mapping_ref}`,
audited); revoking it stops every initiation that named it from binding a
person on the next read. The user on a `human` initiation is `confirmed` only
through a mapping whose issuer and `external_subject` both match the
initiation's own; the mapping ref alone binds nobody. A person bound this way,
or named only by a `claimed_user` (`reported`), is shown to admins and
`withheld` from everyone else. Erasing a person erases their mappings and
every origin record bound to them through one (the stored row carries
`account_mapping_ref` at the top level for this).

## 4. Reading a chain

`GET /v1/observability/agent/origins/requests/{request_ref}/explain` (read)
accepts a request ID (which may contain `/`), an entry record ID or a receipt
ID, and walks parent references at most 64 hops (`actions/origin/resolver.py`). It returns `hops`,
`effects`, `summary` (`weakest_state`, `hop_kinds_present`,
`hop_kinds_missing`) and `gaps` (`dangling_ref`, `cycle`, `hop_limit`, and
`read_budget` or `candidates_truncated` when the walk's 2,000-read budget or a
key lookup's 200-candidate cap cut it short). A later attempt or effect found
on the way down brings its own parents too, under the same limits. No match in this workspace is
`404`. The run's model comes only from its own
`invoked_in` invocations. An effect's result is `confirmed` only when it is
linked and an independent source reported it; a candidate correlation verdict
makes it `candidate`.

Records may arrive out of order. A missing parent is a `dangling_ref` gap, and
the next read after the parent arrives links it.

`GET /v1/observability/agent/origins/coverage?from=&to=` (read) reports, for a
window of at most 31 days (default 7), per-hop state counts plus
`no_initiation`, `user_unknown`, `child_model_unknown`, `receipts_replayed`,
`chains_truncated` and `unknown_labels` (`actions/origin/coverage.py`). A chain
the resolver cut short counts under `chains_truncated`: the hops it never
reached are `unresolved`, not `missing`, and it adds nothing to
`no_initiation` or `user_unknown`. It resolves at most 5,000 entries and spends
at most 250,000 store reads, and says `sampled: true` beyond either.

`reporting` sets those records beside two independent counts for the same window:
the agent tasks Aether received, and `provider_outcomes`, what payment, shop and
other systems of record sent. It counts `attempts`, `unique_requests` and
`active_runs` apart. Its `state` is `reporting`, `quiet` (nothing
happened), `outcomes_only` (providers recorded something, but nothing says whether an
agent took part), `silent` (agents worked and no origin record arrived), `stopped`
(work more than a day after the last record) or `unknown` (the work could not be
read, or not every origin record was: `records_complete` is false when the newest
50,000 records did not reach the start of the window). The counts only stand side
by side; nothing is matched to a request. Every state that needs attention carries a
`next_step`.

The correlation repair worker makes the same check once an hour for every
workspace with a registered agent and reports how many are `silent`, `stopped` or
`unknown` (`agent_origin_workspaces_not_reporting`), so the alert
`AgentOriginReportsStopped` does not depend on somebody opening this page.

Every read is tenant-scoped. The routes mount only when agent correlation is
enabled.

## 5. Access Kit

The CLI and MCP get two reads: `aether origins explain REQUEST_REF` /
`origin_explain` and `aether origins coverage [--from] [--to]` /
`origin_coverage`, with capabilities `origins.explain.read` and
`origins.coverage.read`. Both are offered to delegated OAuth sessions. Posting
records and declaring account mappings are not offered through the kit.
