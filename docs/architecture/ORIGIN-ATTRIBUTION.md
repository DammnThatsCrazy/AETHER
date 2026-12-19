---
title: Origin Attribution — Who Started a Request, and How Sure We Are
slug: architecture/origin-attribution
section: architecture
visibility: I
audience: [architect, dev-senior]
status: experimental
since_version: 0.1.0
source_files: [services/api/actions/origin/, services/api/shared/integration_contracts/origin.py, services/api/shared/agents/name_registry.py, services/api/shared/agents/field_states.py, packages/shared/contracts/agent-name-registry.json]
related: [architecture/agent-detection-reliability, plans/production-spec-v1-1-workstream-b-design]
canonical_owner: platform@aether
estimated_read_minutes: 8
toc_depth: 3
source_hashes:
  "packages/shared/contracts/agent-name-registry.json": "sha256:b1ef5bf10276ec1539dab9fbde8e404919e43f213b8feaf4e9e90bb0d949f4aa"
  "services/api/actions/origin/": "sha256:228e363adfb1e65e3b3af430d56d58a1cc0936820f0e03d99d6ce26f25d9821c"
  "services/api/shared/agents/field_states.py": "sha256:9c718f8b0b40a9bc8906cbc85e956ca6bcde7f8e0ee4b771d134cf0814d8749d"
  "services/api/shared/agents/name_registry.py": "sha256:a81dfcdf4d964909d7f556ec539b5a950482f2643915f69c278a5435024e09eb"
  "services/api/shared/integration_contracts/origin.py": "sha256:9519df2f2ec29e5052b12d4486ad1ec75a0978bb49b85878f2523581846d5343"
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
the user confirmed.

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
names the provider and never a product. Relays (OpenRouter, LiteLLM) are
reported as the relay, not as the model behind it. A self-reported label is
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
| `model_invocation` | Requested and served model, revision, runtime, failover, retries | `invoked_in` |
| `application_entry` | Destination, protocol, `request_id`, status, authenticated caller, receipt | `entered_from` |
| `effect` | Resource namespace, object, result, revision; whether an independent source reported it | `effect_of` |

`POST /v1/observability/agent/origins/records` (write) stores the full record
in `agent_origin_records` and the observation in the agent correlation store,
with its keys indexed (`origin_record`, `origin_parent`, `origin_request`,
`origin_receipt_entry`, `origin_receipt_effect`). The same record ID with the
same body is idempotent; a different body is `409` and never overwrites. An
invalid record is `422`.

### Receipts

Every allowed Access Kit call returns `X-Aether-Origin-Receipt`
(`actions/origin/receipts.py`): `aor1.<payload>.<mac>`, an HMAC under the agent
correlation keyring (`AGENT_CORRELATION_TOKEN_KEYS`) with domain
`aether-origin-receipt:v1`, bound to the tenant, audience `aether-api`, request
ID and task reference. It lives 300 seconds by default and at most 900. An
`application_entry` that presents a valid receipt for its own request gets a
`confirmed` caller. A receipt for another tenant, another request, another
audience, or one that has expired or been forged is `reported` at best. The
first use is recorded; a second entry presenting the same receipt is
`conflicting`.

### Child references

A run's `child_ref` (`och_` + 22 characters, domain `aether-origin-child:v1`)
is minted from the parent run. The run's `child_task` is `confirmed` only when
the reference verifies.

### Account mappings

An admin declares which issuer account maps to which person
(`PUT /v1/observability/agent/origins/account-mappings/{mapping_ref}`,
`GET .../account-mappings`). The user on a `human` initiation is `confirmed`
only through a mapping whose issuer matches. A `claimed_user` alone is
`reported` to admins and `withheld` from everyone else.

## 4. Reading a chain

`GET /v1/observability/agent/origins/requests/{request_ref}/explain` (read)
accepts a request ID, an entry record ID or a receipt ID, and walks parent
references at most 64 hops (`actions/origin/resolver.py`). It returns `hops`,
`effects`, `summary` (`weakest_state`, `hop_kinds_present`,
`hop_kinds_missing`) and `gaps` (`dangling_ref`, `cycle`, `hop_limit`). No
match in this workspace is `404`. The run's model comes only from its own
`invoked_in` invocations. An effect's result is `confirmed` only when it is
linked and an independent source reported it; a candidate correlation verdict
makes it `candidate`.

Records may arrive out of order. A missing parent is a `dangling_ref` gap, and
the next read after the parent arrives links it.

`GET /v1/observability/agent/origins/coverage?from=&to=` (read) reports, for a
window of at most 31 days (default 7), per-hop state counts plus
`no_initiation`, `user_unknown`, `child_model_unknown`, `receipts_replayed` and
`unknown_labels` (`actions/origin/coverage.py`). It resolves at most 5,000
entries and says `sampled: true` beyond that.

Every read is tenant-scoped. The routes mount only when agent correlation is
enabled.

## 5. Access Kit

The CLI and MCP get two reads: `aether origins explain REQUEST_REF` /
`origin_explain` and `aether origins coverage [--from] [--to]` /
`origin_coverage`, with capabilities `origins.explain.read` and
`origins.coverage.read`. Both are offered to delegated OAuth sessions. Posting
records and declaring account mappings are not offered through the kit.
