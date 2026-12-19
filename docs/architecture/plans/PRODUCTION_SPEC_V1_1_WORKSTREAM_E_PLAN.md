---
title: Production Specification v1.1 — Workstream E Plan
slug: plans/production-spec-v1-1-workstream-e-plan
section: architecture
visibility: I
audience: [dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Workstream E Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One evidence-graded explanation of an agent action across devices,
served the same way by the API, Access Kit, MCP, CLI, web and Aether Mobile.

**Architecture:** A separate client-observation intake sits beside the
server-only model-call facts. A dedicated `ExecutionExplainReader` composes
Execution 360's sources, model-call facts, client observations and the
installation registry; a `DeviceInventoryReader` lists enrolled
installations. Both readers serve every surface.

**Tech stack:** FastAPI and Pydantic (API), Node ESM with zod (Access Kit),
React with vitest (web), Expo React Native (mobile).

**Spec:** `PRODUCTION_SPEC_V1_1_WORKSTREAM_E_DESIGN.md`, the runtime brief and
register cases T05–T18.

## Progress

| # | Task | Register | Status |
|---|------|----------|--------|
| 0 | Design and plan | — | ☑ approved |
| 1 | Client observation intake | T10, T11, T12 | ☑ done |
| 2 | Per-attempt model-call fields | T14, T16 | ☑ done |
| 3 | `executions explain` reader | T08, T09, T14, T16 | ☑ done |
| 4 | `devices list` inventory | T05 | ☑ done |
| 5 | Routes, permissions and audit | — | ☑ done |
| 6 | Access Kit, MCP and CLI | — | ☑ done |
| 7 | Web explain page | — | ☑ done |
| 8 | Aether Mobile: receipt, scoped cache, screens | T05, T06 | ☑ done |
| 9 | Docs, parity fixture and generated sync | — | ☑ done |
| 10 | Whole-branch review, fix pass, disposition, PR | — | ☐ |

Live evidence for T05–T18 stays **Unverified** in the register; nothing here
ticks a register case.

## Global constraints

- `ai_invocation_observed` remains server-credential-only; a public
  credential can never produce it.
- Canonical Pydantic models keep `extra="forbid"`; no prompt, output,
  advertising ID, raw device identifier or secret is stored or returned.
- Evidence grades are exactly: `declared`, `observed`, `confirmed`,
  `unavailable`, `withheld`.
- Compute site is exactly: `device`, `edge`, `cloud`, `unknown`.
- Unknown cost stays `null`; a total over any unknown attempt is `null` with
  `total_state: "partial"`.
- Every read is tenant-scoped and re-checks rights on every call; cursors and
  deep links carry no tenant ID.
- Temporal gate: use `assume_utc`, `SystemClock`, `FixedClock`.
- New test files go under a PR-lane suite root in `config/test_suites.yaml`.

## Review Focus

1. A client report and a server report for the same invocation: the server
   fact wins, the client report keeps its `declared` grade, nothing merges.
2. A retry chain with a missing middle attempt: the explanation shows the gap
   and never re-parents the last attempt to the first.
3. A model alias switched mid-run: each attempt keeps the revision served at
   its own time; a later upgrade never rewrites an earlier attempt.
4. Two phones for one person: `devices list` shows both; evidence is joined by
   exact installation ID only, never by device name or model.
5. Logout then login as another person on a shared tablet: no cached
   projection, continuation or receipt from the first person is readable.

---

### Task 1: Client observation intake (T10–T12)

**Files:**
- Modify: `packages/shared/contracts/event-registry.json` — add
  `ai_invocation_client_observed` (`sdkEmitable: true`, purpose `agent`).
- Modify: `services/api/value/economic/ai_models.py` — add
  `AIInvocationClientObserved` (versioned, `extra="forbid"`, no content).
- Modify: `services/api/ingestion/ingestion/validation.py` — public
  credentials may send only the client type; the server type stays
  server-only.
- Create: `services/api/ingestion/silver/projectors/ai_client_observation_projector.py`
- Test: `services/api/tests/unit/test_ai_client_observation.py`

**Interfaces:**
- Produces: `project_client_observation(event) -> disposition` writing store
  `ai_client_observations`, keyed `(tenant_id, invocation_id)`;
  `client_observations_for(tenant_id, invocation_ids) -> list[dict]`;
  `link_late_parents(tenant_id) -> int`.

- [x] Write failing tests: a publishable key cannot send
  `ai_invocation_observed`; it can send the client type; an identical replay
  is skipped; a changed digest for the same key is quarantined and metered;
  an unknown installation is kept with `installation_state: "unresolved"`;
  a late parent links exactly once on repair.
- [x] Run them and watch them fail.
- [x] Implement the contract, the guard and the projector; the server resolves
  tenant and installation, never the payload.
- [x] Run the tests and the existing ingestion suite; regenerate registries
  with `make repo-doctor-fix`.
- [x] Commit.

### Task 2: Per-attempt model-call fields (T14, T16)

**Files:**
- Modify: `services/api/value/economic/ai_models.py` — optional
  `requested_model`, `compute_site` (served model stays `model` +
  `model_version`),
  `executing_installation_id`, `request_installation_id`,
  `retry_of_invocation_id`, `routing_reason` on `AIInvocationObserved` and
  `AIExecutionFact`; mirrored in `packages/shared/ai-execution.ts`.
- Modify: `services/api/ingestion/silver/projectors/ai_invocation_projector.py`
- Test: `services/api/tests/unit/test_ai_invocation_attempt_fields.py`

- [x] Write failing tests: fields round-trip; omitted fields stay `None`
  (never defaulted to `cloud` or the alias); `compute_site` rejects other
  values; the duplicate digest still covers the new fields.
- [x] Run them and watch them fail.
- [x] Implement.
- [x] Run the tests and the AI economics suite.
- [x] Commit.

### Task 3: `executions explain` reader (T08, T09, T14, T16)

**Files:**
- Create: `services/api/actions/agent/execution_explain.py`
- Test: `services/api/tests/unit/test_execution_explain.py`

**Interfaces:**
- Consumes: Task 1 `client_observations_for`, Task 2 fact fields,
  `RepositoryExecution360Source`, `installation_repo`.
- Produces: `ExecutionExplainReader.explain(tenant_id, action_id, *,
  workflow_run_id) -> dict` with `state`, `reason`, `action`, `agent`
  (`creator`, `owner`, `operator`, `parent` with grades), `request_origin`,
  `attempts[]` (ordered by retry chain: `invocation_id`, `requested_model`,
  `model`, `model_version`, `compute_site`, `executing_installation`,
  `status`, `cost`, `currency`, `grades`), `cost_total`, `total_state`,
  `grant`, `outcome`, `gaps[]`, `snapshot`.

- [x] Write failing tests: the brief's T14 case (local timeout, cloud retry
  at $0.012) gives two attempts, one action, `cost_total: null`,
  `total_state: "partial"`; an alias switch keeps each attempt's served
  version; an undisclosed OS model is `unavailable`, not guessed; a client
  report beside a server fact stays `declared`; a missing middle attempt is
  a gap; clones and concurrent instances are not new agents; another tenant
  is a 404, never an empty explanation; a failed source read is
  `unavailable`.
- [x] Run them and watch them fail.
- [x] Implement.
- [x] Run the tests and the Execution 360 suite.
- [x] Commit.

### Task 4: `devices list` inventory

**Files:**
- Create: `services/api/ingestion/mobile/inventory.py`
- Modify: `services/api/repositories/installation_repo.py` (read helper only,
  if needed)
- Test: `services/api/tests/unit/test_device_inventory.py`

**Interfaces:**
- Produces: `DeviceInventoryReader.list(tenant_id, principal_id, *, start,
  end, cursor, limit) -> dict` with `devices[]` (`installation_id`,
  `platform`, `app_kind`, `environment`, `app_version`, `roles`,
  `registered_at`, `last_evidence_at`, `state`, `gaps`), `coverage`
  (`with_evidence`, `eligible`, `ratio` or `null`), `next_cursor`.

- [x] Write failing tests: two phones for one person both appear; a revoked
  installation is listed as revoked and excluded from `eligible`; evidence
  joins only on exact installation ID; no device name, push token or raw
  identifier is returned; an unknown eligible count gives `ratio: null`.
- [x] Run them and watch them fail.
- [x] Implement.
- [x] Run the tests and the mobile gateway suite.
- [x] Commit.

### Task 5: Routes, permissions and audit

**Files:**
- Create: `services/api/actions/agent/execution_explain_routes.py`
  (`GET /v1/executions/{action_id}/explain?run=`, `GET /v1/devices`)
- Modify: the API router registration and
  `services/api/middleware/middleware.py` route policy
- Test: `services/api/tests/agent/test_execution_explain_routes.py` (owned by
  the agent suite in `config/test_suites.yaml`)

- [x] Write failing tests: both routes need `read` (no `agent:read` permission exists); delegated sessions
  follow the existing read allowlist; reads are audited as reads; 404 for a
  foreign action; 400 for a missing `run`.
- [x] Run them and watch them fail.
- [x] Implement.
- [x] Run the tests and the middleware policy suite.
- [x] Commit.

### Task 6: Access Kit, MCP and CLI

**Files:**
- Create: `packages/access-kit/src/runtime-reads.mjs`,
  `packages/access-kit/src/runtime-read-tools.mjs`
- Modify: `packages/access-kit/src/access-operations.mjs`,
  `packages/access-kit/src/index.mjs`, `packages/access-kit/src/index.d.mts`,
  the CLI command map, `packages/shared/contracts/agent-operation-catalog.json`
- Test: `packages/access-kit/test/runtime-reads.test.mjs`

- [x] Write failing tests: `executions.explain` and `devices.list` call the
  routes, drop tenant IDs and add a deep link; schemas reject unknown keys;
  the MCP tools `execution_explain` and `devices_list` return the same body;
  the CLI maps `aether executions explain ID --run RUN` and
  `aether devices list`.
- [x] Run them and watch them fail.
- [x] Implement.
- [x] Run the full Access Kit suite.
- [x] Commit.

### Task 7: Web explain page

**Files:**
- Create: `apps/aether-web/src/features/executions/execution-explanation.tsx`,
  `apps/aether-web/src/features/executions/use-execution-explain.ts`,
  `apps/aether-web/src/pages/executions/execution-explain-page.tsx`
- Modify: `apps/aether-web/src/lib/api/endpoints.ts`, the app router, a link
  from `apps/aether-web/src/pages/agent360/agent360-page.tsx`
- Test: `apps/aether-web/src/pages/executions/execution-explain-page.test.tsx`

- [x] Write failing tests: attempts render in order with their grades; a
  partial total says so; gaps render; `unavailable` shows a reason, not an
  empty page.
- [x] Run them and watch them fail.
- [x] Implement.
- [x] Run the tests and `tsc`.
- [x] Commit.

### Task 8: Aether Mobile — receipt, scoped cache, screens (T05, T06)

**Files:**
- Create: `apps/aether-mobile/src/registration-receipt.ts`,
  `apps/aether-mobile/src/screens/DevicesScreen.tsx`,
  `apps/aether-mobile/src/screens/ExecutionExplainScreen.tsx`
- Modify: `apps/aether-mobile/src/cache.ts`,
  `apps/aether-mobile/src/continuations.ts`,
  `apps/aether-mobile/src/navigator.ts`, `apps/aether-mobile/src/routes.ts`,
  `apps/aether-mobile/src/screens/AccountScreen.tsx`
- Test: `packages/sdk/mobile-core/src/__tests__/device-session.test.ts` (the app has no test runner; the logic lives in mobile-core)

- [x] Write failing tests: registration stores a receipt and the selector
  uses it; the cache namespace includes tenant, principal and installation;
  logout purges the cache, continuations and receipt; a second user sees
  nothing from the first.
- [x] Run them and watch them fail.
- [x] Implement.
- [x] Run the mobile tests and `tsc`.
- [x] Commit.

### Task 9: Docs, parity fixture and generated sync

**Files:**
- Create: `tests/fixtures/runtime/explain-v1.json` (the T14 scenario),
  `services/api/tests/unit/test_execution_explain_parity.py`
- Modify: `docs/reference/BACKEND-API.md`, `docs/architecture/PLATFORM-ARCHITECTURE.md`,
  `docs/architecture/FRONTEND-ARCHITECTURE.md`, `packages/access-kit/README.md`,
  `apps/aether-mobile/README.md`, the target access doc; new
  `docs/reference/api/EXECUTION_EXPLAIN_API.md`
- Generated: `make repo-doctor-fix`, `make docs-generate-changed`

- [x] One fixture checked by the API, Access Kit, web and mobile tests.
- [x] Update source-linked docs against their sources; refresh only reviewed
  hashes.
- [x] `make docs-check` passes; `python scripts/docs_drift.py --strict` shows
  no new stale doc.
- [x] Commit.

### Task 10: Review and finish

- [ ] One fresh whole-branch review on the most capable model.
- [ ] One fix pass: every Critical and Important finding gets a failing test
  first; minors are ledgered and listed in the PR.
- [ ] `make verification-disposition BASE=origin/development EXECUTE=1`
  passes.
- [ ] Push, open a draft PR into `development`, mark it ready once; one
  `ci / verdict`.
