---
title: Production Specification v1.1 — Workstream A Implementation Plan
slug: plans/production-spec-v1-1-workstream-a-plan
section: architecture
visibility: I
audience: [dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Workstream A — Defect Repairs Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans
> to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Repair the twelve defects the v1.1 briefs identified so spend,
campaign, identity, mobile and Access Kit reads can be trusted.

**Architecture:** Targeted fixes inside existing modules, each pinned by a
regression test that fails first. No new stores, routes or migrations.

**Tech Stack:** Python 3 / FastAPI / pytest (services/api); TypeScript /
vitest (web SDK, mobile-core); Node ESM / node:test (Access Kit).

**Spec:** `docs/architecture/plans/PRODUCTION_SPEC_V1_1_PROGRAM.md`, section
"Workstream A".

## Global Constraints

- Observation-only (ADR-012): no fix may add a write to a provider or an action.
- Campaign-day spend idempotency keys must stay byte-identical to today's.
- Meta Graph API default version: `v26.0`, overridable by config `api_version`.
- Never assume `USD` as a provider's billing currency.
- Delegated MCP OAuth carries only `read`; never advertise a tool that needs more.

## Review Focus

1. A connector that fails on page 3 after writing pages 1–2 must keep its old
   cursor (Task 3 test `test_partial_failure_keeps_cursor`).
2. Campaign pages with equal `created_at` values must neither skip nor repeat
   a row (Task 5 test `test_equal_timestamps_page_without_gaps`).
3. A cursor reused with different filters must be refused, not silently
   re-filtered (Task 5 test `test_cursor_bound_to_filters`).
4. A client named `OpenAI ChatGPT` must still resolve to ChatGPT while a bare
   `openai-agents` must not (Task 7 tests).
5. A revoked installation must never be selected even when it is the only one
   (Task 9 test `rejects revoked sole installation`).

---

### Task 1: Spend writer — metrics call and dimension grain

**Files:**
- Modify: `services/api/journeys/measurement/connectors/writer.py`
- Test: `services/api/tests/measurement/test_spend_writer_grain.py` (create)

**Interfaces:**
- Produces: `spend_idempotency_key(tenant_id: str, m: ExternalCampaignMetric) -> str`
  (module-level, used by the writer when no `make_idem_key_fn` is passed).

- [ ] **Step 1: Write failing tests**
  - `test_metrics_use_labels_and_write_succeeds`: real `shared.logger.logger.metrics`
    collector, mocked registry and spend repo; `write_metrics` returns
    `spend_records_written == 2` and raises nothing.
  - `test_two_ads_same_day_get_distinct_keys`: two metrics differing only in
    `ad_id` → two upserts with different `idempotency_key`, each row carrying
    its `ad_id` and `source_timezone`.
  - `test_campaign_day_key_unchanged`: metric with no sub-dimensions → key equals
    `sha256(f"{tenant}:{platform}:{account}:{campaign}:{period_start.isoformat()}")`.
- [ ] **Step 2:** Run `cd services/api && python -m pytest -q tests/measurement/test_spend_writer_grain.py` — expect FAIL.
- [ ] **Step 3:** Change `tags=` to `labels=`. Add `spend_idempotency_key`: the
  legacy string, then `:ag=…`, `:as=…`, `:ad=…`, `:pl=…`, `:kw=…`, `:tz=…`
  appended only for non-empty `ad_group_id`, `ad_set_id`, `ad_id`, `placement`,
  `keyword`, and `source_timezone != "UTC"`. Pass `ad_group_id`, `ad_set_id`,
  `ad_id`, `source_timezone` into the upsert row.
- [ ] **Step 4:** Re-run — expect PASS.
- [ ] **Step 5:** Commit `fix(spend): metrics labels and ad-level idempotency grain`.

### Task 2: Google Ads and Meta Ads adapters

**Files:**
- Modify: `services/api/journeys/measurement/connectors/google_ads.py`,
  `services/api/journeys/measurement/connectors/meta_ads.py`
- Test: `services/api/tests/measurement/test_google_meta_adapters.py` (create)

- [ ] **Step 1: Write failing tests** (fake client / fake `_fetch_*` rows):
  - `test_google_query_includes_paused_history`: the GAQL string has no
    `campaign.status = 'ENABLED'` and selects `customer.currency_code`,
    `customer.time_zone`.
  - `test_google_micros_exact_decimal`: `cost_micros=1234567` → `spend == Decimal("1.234567")`.
  - `test_google_currency_and_timezone_from_account`: row currency `EUR`,
    timezone `Europe/Berlin` reach the metric.
  - `test_meta_default_version_and_override`: URL contains `/v26.0/`; config
    `api_version="v25.0"` → `/v25.0/`.
  - `test_meta_requests_account_currency`: `fields` includes `account_currency`.
  - `test_row_without_currency_is_rejected`: a row missing currency produces an
    error and is not written.
- [ ] **Step 2:** Run the file — expect FAIL.
- [ ] **Step 3:** Implement: drop the status filter; select and map
  `customer.currency_code`/`customer.time_zone`; `Decimal(int(micros)) / Decimal(1_000_000)`;
  Meta `api_version = config.get("api_version", "v26.0")`, add `account_currency`
  to fields and map it; skip-with-error any row whose currency is missing.
- [ ] **Step 4:** Re-run — PASS.
- [ ] **Step 5:** Commit `fix(ads): Google history, currency, decimals; Meta v26.0 and currency`.

### Task 3: Cursor commits only on success (all seven adapters)

**Files:**
- Modify: `services/api/journeys/measurement/connectors/base.py` and the seven
  adapters (`google_ads`, `meta_ads`, `tiktok_ads`, `linkedin_ads`,
  `microsoft_ads`, `reddit_ads`, `x_ads`).
- Test: extend `services/api/tests/measurement/test_ad_connectors_no_runtime_seed.py`

**Interfaces:**
- Produces: `BaseConnector.committed_cursor(self, errors: list[str], advanced: dict) -> dict`
  returning `dict(self._cursor_state)` when `errors` is non-empty, else `advanced`.

- [ ] **Step 1:** Parametrized `test_failed_sync_keeps_cursor` over the seven
  adapters with `cursor_state={"last_sync_date": "2026-01-01"}` and no
  credentials → `result.cursor_state == {"last_sync_date": "2026-01-01"}`;
  plus `test_partial_failure_keeps_cursor` (Google, writer returns one error).
- [ ] **Step 2:** Run — FAIL.
- [ ] **Step 3:** Add the helper; each adapter's `SyncResult(cursor_state=…)`
  goes through it.
- [ ] **Step 4:** Run — PASS. **Step 5:** Commit `fix(ads): never advance a cursor after a failed sync`.

### Task 4: Campaign graph stops asserting H2H

**Files:**
- Modify: `services/api/journeys/campaign/exploration.py` (edge at ~line 519)
- Test: `services/api/tests/unit/test_campaign_graph_anchor_layers.py` (create)

- [ ] **Step 1:** `test_observed_entity_edges_carry_no_interaction_layer`: fake
  touchpoint repo with two profiles; every `CAMPAIGN_OBSERVED_ENTITY` edge has
  `layer is None`, `structural is True`, no `weight`. And
  `test_layer_filter_excludes_structural_edges`: request
  `filters={"relationship_layers": ["A2A"]}` → no edges.
- [ ] **Step 2:** FAIL. **Step 3:** Emit `layer: None, structural: True`; drop
  `weight`; skip structural edges when `relationship_layers` is given.
- [ ] **Step 4:** PASS. **Step 5:** Commit `fix(campaign-graph): no fabricated H2H layer`.

### Task 5: Campaign list keyset pagination

**Files:**
- Modify: `services/api/journeys/campaign/repository.py` (`list_campaigns`),
  `services/api/journeys/campaign/routes.py` (list route ~line 181)
- Test: `services/api/tests/unit/test_campaign_list_pagination.py` (create; reuse
  the `_local_registry` fixture pattern from `test_campaign_registry_reader.py`)

**Interfaces:**
- Produces: `list_campaigns(..., after: Optional[tuple[str, str]] = None, order: Literal["asc","desc"] = "desc")`;
  `asc` + `after` orders by `(created_at, campaign_id)` ascending and returns rows strictly after.
- Cursor: urlsafe-base64 JSON `{"c": created_at, "i": campaign_id, "f": sha256(tenant|status|channel)[:16]}`.

- [ ] **Step 1: Tests**
  - `test_pages_cover_more_than_500_campaigns`: 520 campaigns, `limit=50`,
    follow `next_cursor` → 520 unique IDs in creation order.
  - `test_equal_timestamps_page_without_gaps`: 5 rows with one `created_at`,
    `limit=2` → all 5 once.
  - `test_cursor_bound_to_filters`: cursor from `channel=email` reused with
    `channel=sms` → HTTP 400 `invalid_cursor`.
- [ ] **Step 2:** FAIL. **Step 3:** Implement repository keyset (local store and
  SQL `(created_at, campaign_id) > ($n, $m)`), route reads `limit + 1`, encodes
  the cursor, rejects a mismatched filter hash; a legacy ISO cursor is accepted
  as `(iso, "")`.
- [ ] **Step 4:** PASS. **Step 5:** Commit `fix(campaigns): stable keyset pagination bound to filters`.

### Task 6: Web tracker click IDs

**Files:** Modify `packages/sdk/web/src/tracking/traffic-source-tracker.ts`;
Test `packages/sdk/web/test/traffic-source-tracker.test.ts`.

- [ ] **Step 1:** Test: URL with `gbraid=g1&wbraid=w1` → both captured in the
  tracker's click IDs. **Step 2:** `cd packages/sdk/web && npx vitest run test/traffic-source-tracker.test.ts` — FAIL.
- [ ] **Step 3:** Add `'gbraid', 'wbraid'` to `CLICK_ID_PARAMS`. **Step 4:** PASS.
- [ ] **Step 5:** Commit `fix(web-sdk): capture gbraid and wbraid`.

### Task 7: Vendor-only client names

**Files:** Modify `services/api/journeys/traffic/protocol_identity.py`
(`KNOWN_AGENT_CLIENTS`, `_known`); Test `services/api/tests/unit/test_agent_protocol_identity.py`.

- [ ] **Step 1: Tests** (`_known` via `evaluate_agent_protocol` MCP clientInfo):
  `openai-agents` → provider `openai`, product `None`; `anthropic-sdk` →
  `anthropic`, `None`; `OpenAI ChatGPT` → `openai`, `chatgpt`; `Claude Desktop`
  → `anthropic`, `claude` (unchanged).
- [ ] **Step 2:** FAIL. **Step 3:** Change the `anthropic` and `openai` rows to
  product `None`; `_known` returns `(provider, None)` for them.
- [ ] **Step 4:** PASS, plus the full file. **Step 5:** Commit `fix(identity): vendor labels never imply a product`.

### Task 8: Access Kit delegated discovery

**Files:** Modify `packages/access-kit/src/access-operations.mjs` (add
`'agent_behavior'` to `SERVER_PERMISSIONS`; set it on the seven
`communications.*` definitions), `packages/access-kit/bin/aether-mcp.js`
(register communication tools only without `AETHER_MCP_OAUTH_TOKEN`),
`packages/access-kit/src/access-operation-tools.mjs` (delegated
`access_list_operations` / `access_invoke_read` offer only `read` operations).
Test: `packages/access-kit/test/agent-communication.test.mjs`.

- [ ] **Step 1:** Replace the test at line 106 with
  `the read-only delegated OAuth MCP caller is not offered communication reads`
  (none of `COMMUNICATION_TOOL_NAMES` registered) and add: generic invoke of
  `communications.observations` under delegated OAuth fails locally with
  `ACCESS_KIT_CAPABILITY_UNAVAILABLE`; API-key server still registers all seven.
- [ ] **Step 2:** `cd packages/access-kit && node --test test/agent-communication.test.mjs` — FAIL.
- [ ] **Step 3:** Implement. Regenerate the catalog with the package's generator
  script and commit the result.
- [ ] **Step 4:** `npm test` in `packages/access-kit` — PASS.
- [ ] **Step 5:** Commit `fix(access-kit): do not offer agent_behavior reads to delegated OAuth`.

### Task 9: Mobile exact installation selection

**Files:** Create `packages/sdk/mobile-core/src/installation-select.ts`, export
from `src/index.ts`; modify `apps/aether-mobile/src/continuations.ts`,
`apps/kyber-mobile/src/operatorContinuations.ts`.
Test: `packages/sdk/mobile-core/src/__tests__/installation-select.test.ts`.

**Interfaces:**
- Produces: `selectOwnInstallation(installations: MobileInstallation[], expect: { appKind: InstallationAppKind; bundleId?: string; environment: string; receipt?: { id: string; principalId: string; tenantId?: string | null; platform: InstallationPlatform } | null }): MobileInstallation | null`
- Produces: `INSTALLATION_RECEIPT_KEY = 'aether.installation_receipt'` (secure-store key the apps read; JSON of `receipt`).

- [ ] **Step 1: Tests:** receipt picks its exact ID even when listed second;
  receipt with mismatched principal → `null`; no receipt and two active
  installations of the kind → `null`; no receipt and exactly one → that one;
  `rejects revoked sole installation`; other `app_kind` never chosen.
- [ ] **Step 2:** `cd packages/sdk/mobile-core && npx vitest run src/__tests__/installation-select.test.ts` — FAIL.
- [ ] **Step 3:** Implement; apps read the receipt from `secureStore.get(INSTALLATION_RECEIPT_KEY)` and call the selector with `config.appKind` / `config.environment`.
- [ ] **Step 4:** PASS; `npm run typecheck` in both apps.
- [ ] **Step 5:** Commit `fix(mobile): select the device's own installation, fail closed`.

### Task 10: Docs, generated artifacts, verification, PR

- [ ] Review source-linked docs reported stale by `python scripts/docs_drift.py --strict`; update and run `make docs-generate-changed DOCS_CHANGED="…"`.
- [ ] `make repo-doctor-fix && make repo-doctor`.
- [ ] `make verification-disposition BASE=origin/development EXECUTE=1`; report any environmental failures exactly.
- [ ] Push `fix/spec-v1-1-workstream-a`, open a draft PR into `development`, subscribe to its activity.
