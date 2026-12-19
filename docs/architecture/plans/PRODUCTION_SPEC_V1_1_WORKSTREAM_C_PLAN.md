---
title: Production Specification v1.1 — Workstream C Plan
slug: plans/production-spec-v1-1-workstream-c-plan
section: architecture
visibility: I
audience: [dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Workstream C Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add `access find`, `doctor --strict`, and ads-source, campaign and AI-visibility reads to the Access Kit CLI and MCP, without widening delegated OAuth.

**Architecture:** Each read is one entry in `packages/access-kit/src/access-operations.mjs` calling an existing route and projecting its response in the kit; named MCP tools delegate to that table; the CLI dispatches to the same operation. Server changes are limited to middleware registration and one permission check.

**Tech Stack:** Node 22 ESM, zod v4, `@modelcontextprotocol/sdk`, node:test; FastAPI, pytest.

**Spec:** `docs/architecture/plans/PRODUCTION_SPEC_V1_1_WORKSTREAM_C_DESIGN.md` (and the access brief it cites).

## Global Constraints

- Delegated OAuth carries only `read`; nothing added here may be offered to it unless its server permission is `read` and it is not marked `delegated: false`.
- No read triggers a sync, probe, purchase or disclosure.
- `access_find` returns at most 5 results; `access_operations_list` pages at most 50 per page.
- Strict exits: clean 0, attention 2, error 1.
- Campaign 360 slots offered: `campaign_identity`, `source_classification`, `signal_sources` only.
- Ads account masking: last 4 characters kept (`••••1234`); values of 4 characters or fewer fully masked (`••••`).
- Temporal gate: no `datetime.now()`, `utcnow`, `.replace(tzinfo=`.
- After editing operations: `node scripts/generate-agent-catalog.mjs` (from `packages/access-kit`).

## Review Focus

1. A delegated session listing, finding or invoking a `campaign:read`/`analytics`/`delegated:false` operation must see nothing and be refused by name.
2. `doctor` where one read succeeds and the other is denied must be `error` (exit 1), not `attention`.
3. `doctor` where the two reads report different tenants must be `error`.
4. `ads_sources` must never echo `connector_id`, `name`, `config`, `missing_secrets` or a full account ID.
5. `access_find` with an empty, whitespace or 500-character query must fail validation, not return everything.

---

### Task 1: Permission model and server registration

**Files:**
- Modify: `packages/access-kit/src/access-operations.mjs`, `packages/access-kit/src/access-operation-tools.mjs`
- Modify: `services/api/middleware/middleware.py`, `services/api/journeys/campaign/routes.py`
- Test: `packages/access-kit/test/access-discovery.test.mjs` (new), `services/api/tests/unit/test_access_kit_workstream_c_routes.py` (new)

**Interfaces:**
- Produces: `SERVER_PERMISSIONS = ['read', 'agent:manage', 'agent_behavior', 'campaign:read', 'analytics']`; definition field `delegated?: boolean` (default true); `offeredToCaller(descriptor, env) -> boolean` exported from `access-operations.mjs`; `listOfferedOperations(env) -> descriptor[]`.

- [ ] Write failing tests: `offeredToCaller` false for any op whose permission is not `read` or whose `delegated` is false when `isDelegatedOAuth(env)`; true otherwise. Python: `list_campaigns` without `campaign:read` → 403; the six new routes map to their capabilities in `_ACCESS_KIT_CAPABILITIES`; routes for `campaign:read`/`analytics` capabilities are absent from `_MCP_OAUTH_READ_ROUTES`.
- [ ] Run; expect FAIL.
- [ ] Implement. Middleware capabilities: `GET /v1/campaign-sources/overview` → `ads.sources.read`; `GET /v1/campaigns` → `campaigns.list`; `GET /v1/ai-visibility/overview` → `visibility.overview.read`; `GET /v1/ai-visibility/gaps` → `visibility.gaps.read`. (`campaigns.show` reuses the existing frame route capability.) Exclude a `_NOT_DELEGATED_CAPABILITIES` set from `_MCP_OAUTH_READ_ROUTES`. `list_campaigns` calls `tenant.require_permission("campaign:read")`. Kit: refactor `offeredOperations` and the invoke guard to use `offeredToCaller`.
- [ ] Run; expect PASS. Commit.

### Task 2: Operation list paging and `access find`

**Files:**
- Create: `packages/access-kit/src/access-find.mjs`
- Modify: `access-operation-tools.mjs`, `bin/aether.js`, `src/index.mjs`, `src/index.d.mts`
- Test: `packages/access-kit/test/access-discovery.test.mjs`

**Interfaces:**
- Produces: `accessFindInput = z.object({ query: z.string().trim().min(2).max(200), limit: z.number().int().min(1).max(5).optional() }).strict()`; `findAccessOperations(input, env) -> { query, results: [{ id, score, description, required_server_permission, cli, mcp, input_schema }] }`; MCP `access_find`; CLI `aether access find QUERY... [--json]`; `access_operations_list` input `{ limit?: 1..50, cursor?: string }`, output adds `next_cursor: string|null`.

- [ ] Failing tests: "task chain" ranks `attribution.task_chain` first; "ad spend sources" returns `ads.sources` in top 3 (after Task 4) — write now against `governed.sources` for "source health"; results ≤ 5; delegated callers never see a non-offered op; empty/whitespace/oversized query rejected; list paging returns 50 then the rest with a cursor that is rejected when tampered.
- [ ] Run; FAIL.
- [ ] Implement: tokenise query and each op's id, description, cli and mcp; score = weighted token overlap (id/mcp/cli tokens ×3, description ×1, prefix match counts half); ties by id. Input schema via `z.toJSONSchema(def.input)`. Cursor = base64url of the next index plus a hash of the offered-id list; mismatch → error.
- [ ] PASS. Commit.

### Task 3: `doctor` and `access_diagnose`

**Files:**
- Create: `packages/access-kit/src/access-diagnose.mjs`
- Modify: `bin/aether.js`, `src/access-operation-tools.mjs` (register tool), `src/index.mjs`, `src/index.d.mts`
- Test: `packages/access-kit/test/access-diagnose.test.mjs`

**Interfaces:**
- Produces: `diagnoseAccess(env, { invoke }) -> { outcome: 'clean'|'attention'|'error', checks: [{ operation_id, request_id, generated_at, state, counts }], findings: string[], follow_up: string[] }`; `strictExitCode(outcome) -> 0|1|2`; CLI `aether doctor [--strict] [--json]`; MCP `access_diagnose` (input `{}`).

- [ ] Failing tests (four T33 cases plus Review Focus 2 and 3): clean → `clean`/0; one unhealthy source → `attention`/2 with `governed.connection` in `follow_up`; empty sources → `attention`/2; denied (403) → `error`/1; one read OK + other 401 → `error`; tenant mismatch → `error` with finding `tenant_mismatch`; output never contains source IDs or the tenant ID; CLI writes JSON to stdout and a redacted error to stderr.
- [ ] FAIL.
- [ ] Implement. Findings: `sources_degraded`, `sources_empty`, `sources_not_healthy:N`, `readiness_blocked:N`, `coverage_surfaces:N`, `coverage_stages:N`, `limitations:N`, `tenant_mismatch`, `read_failed:<operation>`. Counts: sources `{sources, not_healthy, blocking_reasons}`, coverage `{surfaces, stages}`.
- [ ] PASS. Commit.

### Task 4: `ads sources`

**Files:**
- Create: `packages/access-kit/src/domain-reads.mjs`
- Modify: `access-operations.mjs`, `bin/aether.js`, new `src/domain-read-tools.mjs`, MCP server registration, `index.*`
- Test: `packages/access-kit/test/domain-reads.test.mjs`

**Interfaces:**
- Produces: op `ads.sources` (`campaign:read`, cli `aether ads sources`, mcp `ads_sources`); `projectAdSources(data) -> { items: [{ family, account, account_masked: true, state, enabled, health_status, last_sync_at, last_success_at, next_sync_at, error_count }], counts, ad_families, degraded }`; `maskAccount(value) -> string|null`.

- [ ] Failing tests: projection drops `connector_id`, `name`, `config`, `missing_secrets`, `health_message`; `maskAccount('1234567890') === '••••7890'`, `maskAccount('12') === '••••'`, `maskAccount(null) === null`; non-ad rows excluded; `source_status.degraded` maps to `degraded`; delegated callers are refused.
- [ ] FAIL → implement → PASS. Commit.

### Task 5: `campaigns list` and `campaigns show`

**Files:**
- Modify: `domain-reads.mjs`, `access-operations.mjs`, `experience360.mjs`, `bin/aether.js`, `domain-read-tools.mjs`, `index.*`
- Test: `packages/access-kit/test/domain-reads.test.mjs`

**Interfaces:**
- Produces: op `campaigns.list` (`campaign:read`; input `{ limit?: 1..200, cursor?: string(≤512), status?: string(≤64), channel?: string(≤64) }`; output `{ campaigns, next_cursor, has_more }`); op `campaigns.show` (`read`, `delegated: false`; input `{ campaign_id, slots?: subset of the three, as_of? }`; calls the frame route with surface `campaign360`); `CAMPAIGN360_OFFERED_SLOTS`.

- [ ] Failing tests: list passes filters and cursor through and returns `next_cursor`; show requests only offered slots by default and rejects `attribution`; show is hidden from delegated discovery and refused by name; the generic `experience360.frame` op still rejects `campaign360`.
- [ ] Audit the three slots in `services/api/journeys/campaign/campaign360_provider.py` for credential, PII or cross-tenant fields; record findings as a ledger ruling; add a Python test pinning the slot payload keys if any field is removed.
- [ ] FAIL → implement → PASS. Commit.

### Task 6: `visibility overview` and `visibility gaps`

**Files:**
- Modify: `domain-reads.mjs`, `access-operations.mjs`, `bin/aether.js`, `domain-read-tools.mjs`, `index.*`
- Test: `packages/access-kit/test/domain-reads.test.mjs`

**Interfaces:**
- Produces: op `visibility.overview` (`analytics`; input `{ set_id?, days?: 1..365 }`; output `{ synthetic_probes: { question_sets, claims, sources_cited, agents }, first_party_referrals, site_checks, gaps, basis }`, each section `{ state, data }` as the server returns it, `tenant_id` dropped); op `visibility.gaps` (`analytics`; input `{ set_id }` required).

- [ ] Failing tests: overview drops `tenant_id`, labels each section's basis, keeps the server's empty/available state; gaps requires `set_id`; a 404 (feature off) surfaces as an error with a hint that AI visibility is not enabled for the workspace; delegated callers refused.
- [ ] FAIL → implement → PASS. Commit.

### Task 7: Catalog, docs and repo gates

**Files:**
- Regenerate: `packages/shared/contracts/agent-operation-catalog.json`, `agent-llms.txt`, `packages/shared/agent-catalog.ts`
- Modify: `packages/access-kit/README.md`, `docs/architecture/target/mcp-api-cli-access-kit.md`, `docs/reference/BACKEND-API.md` (campaign list permission), enumerating tests (`agent-behavior.test.mjs`, `experience360.test.mjs` counts), any `config/` classification the gates require.

- [ ] Regenerate the catalog; update enumerating tests; update docs; `make docs-generate-changed` for reviewed docs; `make repo-doctor-fix && make repo-doctor`.
- [ ] `npm test` (access-kit), focused pytest, `make docs-check`. Commit.

## Final checks

- `cd packages/access-kit && npm test` → all pass.
- `cd services/api && python -m pytest -q -p no:cacheprovider -n auto tests/unit -k "access_kit or middleware or campaign"` → pass.
- `python scripts/docs_drift.py --strict` → 0 stale.
- `make verification-disposition BASE=origin/development EXECUTE=1` → pass except the Docker integration check, which cannot run here.
