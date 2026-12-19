---
title: Production Specification v1.1 — Workstream D Plan (attribution graph and one shared conversion reader)
slug: plans/production-spec-v1-1-workstream-d-plan
section: architecture
visibility: I
audience: [dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Workstream D Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: use
> superpowers:executing-plans to implement this plan task by task.

**Goal:** One attribution reader behind Campaign 360 Influence, the campaign
graph, the Entity Graph campaign overlay and the Access Kit. The same
conversion gives the same credits, money, proof and gaps everywhere.

**Architecture:** `journeys/campaign/attribution_reader.py` holds the reader
and is the only place that composes attribution answers. Its repositories are
injected. The campaign routes, the Access Kit operations and the web app call
it. The joins happen at read time over existing records:
- active runs and credits;
- canonical conversions;
- spend coverage;
- agent-correlation bindings, key index and verdict chain;
- graph edges.

There is no new storage.

**Tech stack:** FastAPI and Python 3.11 (pytest); the Node Access Kit (`node --test`, zod); React and Vite (vitest).

**Spec:** `docs/architecture/plans/PRODUCTION_SPEC_V1_1_WORKSTREAM_D_DESIGN.md`

## Global constraints

- Observation-only (ADR-012): reads never start a run, sync or write.
- Graph ceilings: depth 3, 500 nodes, 1,500 edges and 10 seconds.
- Money is decimal strings plus a currency. Only model credits carry money.
- Every block carries `state` (`available` | `empty` | `unavailable`) and a `reason`.
- The new Access Kit operations are `campaign:read` with `delegated: false`,
  and their routes stay off the delegated OAuth allowlist.
- No `datetime.now()`, `utcnow` or `.replace(tzinfo=` in new code (the temporal gate).
- Raw `payment_id` and `order_id` values, click IDs and secrets never appear in
  output. Use `ref_digest` (sha256 of the tenant plus the value, 16 hex characters).

## Review focus

1. A conversion credited to two campaigns: the explanation shows all its credits, and the campaign view totals only its own.
2. The requested model differs from the active run's model: `unavailable` / `no_run_for_model`, never another model's numbers.
3. A failed repository read in any block: `unavailable`, never zero (T31).
4. A cursor reused after the snapshot or rights changed: rejected (T29, T30).
5. A conversion payment reference that matches an observation from another realm, account or tenant: no join (T28).

## File structure

| File | Responsibility |
| --- | --- |
| `services/api/journeys/campaign/attribution_reader.py` | Reader: `explain_conversion`, `list_conversions`, `coverage`, `campaign_graph`; ROAS rules; states |
| `services/api/journeys/campaign/attribution_proof.py` | Conversion → object key → observation → task chain; proof gaps |
| `services/api/journeys/campaign/attribution_graph.py` | Four-layer bounded walk, limits and cursor digests |
| `services/api/journeys/campaign/routes.py` | Three GET routes plus `view: "attribution_v1"` on the graph route; overview window fix |
| `services/api/journeys/campaign/exploration.py` | `get_overview` passes the window to `campaign_credit_summary` |
| `services/api/middleware/middleware.py` | Capability names for the new routes (kept off the delegated allowlist) |
| `packages/access-kit/src/attribution-reads.mjs` (+ ops, tools, CLI) | `attribution.explain_conversion`, `attribution.campaign_graph`, `attribution.coverage` |
| `apps/aether-web/src/features/campaigns/attribution/*` | Influence drill-down data hooks and panel |
| `apps/aether-web/src/pages/campaigns/campaign-360-page.tsx`, `pages/graph/graph-page.tsx` | Scope fix; flagged drill-down; graph deep link |

---

### Task 1: Overview and Influence scope fix (unflagged)

- **Python.** `get_overview` passes `start_date=after, end_date=before` to
  `campaign_credit_summary`. If that read raises, `credit_state: "unavailable"`
  is set and the credit fields are `None`, not 0.
  - Test `test_overview_credit_summary_uses_the_window` (a fake run repo
    records its kwargs).
  - Test `test_overview_failed_credit_read_is_unavailable_not_zero`.
- **Web.**
  - `OverviewTab`'s attribution query passes `start_date` / `end_date` from
    the page window.
  - `AttributionTab` takes `attributionModel`, `timeStart` and `timeEnd` from
    the page instead of the hard-coded `last_touch`.
  - A failed credit read shows "Unavailable".
  - Vitest: `Influence uses the page model and window`.
- **Commit:** `Campaign 360: one filter governs the overview and Influence`.

### Task 2: Reader core — explain, list and coverage

- **Interfaces produced:**
  - `AttributionReader(run_repo, conversion_repo, spend_source, proof, graph_client=None, clock=...)`
  - `async explain_conversion(tenant_id, campaign_id, conversion_id, *, model=None, window=None) -> dict`
  - `async list_conversions(tenant_id, campaign_id, *, model=None, window=None, limit=50, cursor=None) -> dict`
  - `async coverage(tenant_id, campaign_id, *, model=None, window=None) -> dict`
- **Explain output:** `{state, reason, conversion:{conversion_id, occurred_at, state, money:{gross, net, refund, chargeback, currency, monetary_state}}, run:{attribution_run_id, model_type, model_version, completed_at}, credits:[{credit_id, campaign_id, channel, touchpoint_id, touchpoint_at, weight, gross, net, currency, this_campaign}], campaign_share:{weight, gross, net, currency}, unattributed_weight, proof:{...Task 3}, gaps:[{code, detail}], snapshot}`.
- **Rules:**
  - The conversion must have an active complete run with at least one credit
    for `campaign_id`, else `404 not_attributed_to_campaign`.
  - A model mismatch gives `state: "unavailable"`, reason `no_run_for_model`,
    and no credits or money.
  - Weights plus `unattributed_weight` sum to 1 within 0.001.
  - Gross or net money is the credit's amount; an unpriced credit has a null
    amount and `monetary_state` carried through.
- **Coverage:**
  - `spend:{state, spend:{amount, currency}, coverage:{complete, missing_days, reason}}`
  - `roas:{gross, net, state, reason}`. A ratio needs complete coverage,
    positive spend and one currency (T27: $120 − $20 refund, spend revised
    $30→$32 gives gross 3.75 and net 3.125; a missing day gives null with
    `spend_coverage_incomplete`).
  - `conversions:{attributed, credit_count}`, `proof:{proven, unproven, no_reference}`, `runs:{state}`.
- **List:** conversions with any active credit for the campaign inside the
  window, ordered by `(occurred_at, conversion_id)`. The cursor is bound to
  the window, model and snapshot digest.
- **Tests:** `tests/unit/test_attribution_reader.py`
  - `explain_lists_every_credit_and_marks_this_campaign`
  - `model_mismatch_is_unavailable`
  - `failed_credit_read_is_unavailable`
  - `weights_reconcile_to_one`
  - `t27_refund_and_spend_revision_ratios`
  - `t27_missing_spend_day_suppresses_ratios`
  - `t31_failed_owner_vs_confirmed_zero`
  - `list_is_ordered_and_cursor_rejects_changed_snapshot`
- **Commit:** `Attribution reader: explain, list and coverage`.

### Task 3: Exact agent proof

- **Interface:** `AttributionProof(bindings_repo, key_index_repo, correlation_service)`, with
  `async for_conversion(tenant_id, conversion) -> {state, references:[{kind, ref_digest, provider_family, object_type}], chain:{observations, proven_links, unproven_links, task, gaps}|None, gaps:[...]}`.
- **Object-key rule:**
  - Stripe: the `payment_id` prefix maps through `_STRIPE_TYPES`.
  - Shopify: `order_id` with `conversion_source == "shopify"` → `order`.
  - Gaps: `no_reference`, `unknown_reference_type`, `no_account_binding`,
    `test_realm_binding`, `no_matching_observation`, `unproven_candidates_only`.
  - The key is `engine._object_key` over (family, binding realm, binding
    account, type, ID), looked up with `keys.observations_for(tenant, "object", key)`.
  - The chain comes from `CorrelationService.chain_for_observation`. The task's
    `declared_principal_ref` is reported as `declared`.
- **Tests:** `tests/unit/test_attribution_proof.py`
  - `stripe_payment_joins_through_the_binding`
  - `t28_changing_only_the_action_id_does_not_join`
  - `t28_removing_payment_evidence_withdraws_the_claim`
  - `test_realm_binding_is_a_gap`
  - `other_tenant_observation_never_joins`
  - `declared_principal_is_not_proof`
- **Commit:** `Attribution reader: exact agent proof by account binding`.

### Task 4: Four-layer graph view, limits and cursor

- **Interface:** `async campaign_graph(tenant_id, campaign_id, request: dict, *, rights: tuple[str, ...]) -> dict`.
- **Seeds:** the conversion vertex (virtual), its credited touches and
  campaigns, and the proof chain's `action_record_corr_*` vertices.
- **Walk:** a BFS over `graph_client.get_edges(...)` up to `depth`.
  - Each edge is classified with `classify_edge_type`.
  - The walk keeps the requested layers, inside the time range and in the
    tenant.
  - Excluded or structural edges are shown with `counted: false`.
  - Cycles are handled with a visited set.
  - Device and model vertices are kept out of `actor_counts`.
- **Output:** `{view:"attribution_v1", state, nodes, edges:[{id, source, target, type, layer, counted, evidence, valid_from}], credits, coverage, gaps, layer_counts, actor_counts, as_of, snapshot, truncated, truncation_reason, continuation_token}`.
- **Cursor:** base64url `{o:offset, t, r, f, s}` with digests of the tenant,
  rights, filters and snapshot. A changed `s` → 409
  `ATTRIBUTION_CURSOR_STALE`; changed `t`, `r` or `f` → 403
  `ATTRIBUTION_CURSOR_DENIED`. A resumed page continues the stable
  `(type, id)` ordering, with no skips or repeats.
- **Route:** `CampaignGraphRequest` gains optional `view`, `conversion_id` and
  `model`. Without `view`, the response is unchanged.
- **Tests:** `tests/unit/test_attribution_graph.py`
  - `t26_four_layers_each_one_direction`
  - `correlated_across_sources_not_counted`
  - `t29_cycle_terminates`
  - `t29_depth_and_layer_filter`
  - `t29_truncate_and_resume_is_complete`
  - `t30_cursor_denied_after_rights_change`
  - `cursor_stale_after_credit_change`
  - `legacy_graph_response_unchanged`
- **Commit:** `Campaign graph: opt-in attribution_v1 view`.

### Task 5: Routes and middleware

- **Routes:**
  - `GET /v1/campaigns/{id}/attribution/conversions`
  - `GET /v1/campaigns/{id}/attribution/conversions/{conversion_id}`
  - `GET /v1/campaigns/{id}/attribution/coverage`

  Each takes `start` / `end` (RFC 3339, `[start, end)`), `model`, and `limit`
  / `cursor` for the list. Each requires `campaign:read` and the campaign.
- **Middleware:** capabilities `attribution.conversions.list`,
  `attribution.explain.read` and `attribution.coverage.read`. All are `query`
  and all are absent from `_MCP_OAUTH_READ_ROUTES`.
- **Tests:** extend `tests/unit/test_access_kit_workstream_c_routes.py`'s
  pattern in a new `test_attribution_routes.py`:
  - `routes_are_served_and_named`
  - `not_delegated`
  - `explain_route_returns_reader_output`
- **Commit:** `Attribution routes and capabilities`.

### Task 6: Access Kit reads

- **Operations:**
  - `attribution.explain_conversion`: `{campaign_id, conversion_id, model?, start?, end?}`.
  - `attribution.campaign_graph`: `{campaign_id, conversion_id?, model?, start?, end?, layers?, depth?, max_nodes?, max_edges?, cursor?}`.
  - `attribution.coverage`: `{campaign_id, model?, start?, end?}`.

  Each is `campaign:read` with `delegated: false`. MCP names:
  `attribution_explain_conversion`, `attribution_campaign_graph`,
  `attribution_coverage`. CLI: `aether attribution explain|graph|coverage`.
- **Output:** passed through from the reader routes, minus `tenant_id`, with a
  `deep_link` (`/campaigns/{id}?tab=attribution&conversion=…`).
- **Tests:** `test/attribution-reads.test.mjs`
  - schemas reject unknown keys;
  - hidden from delegated callers;
  - the CLI maps flags;
  - an MCP stdio call returns the same body as the HTTP call.

  Update the enumerating tests and regenerate the catalog.
- **Commit:** `Access Kit: attribution explain, graph and coverage`.

### Task 7: Web drill-down and graph deep link (flag `attribution_graph_v1`)

- Add the flag, default off.
- **Influence tab, flag on:**
  - a conversion list (`list_conversions`) in the page window and model;
  - selecting one opens `ConversionExplanation`: the credit split table
    (this campaign highlighted), money, touches, proof (proven links and
    declared principal labelled), and gaps;
  - "Open in graph" → `/graph?overlay=campaign&campaign=…&conversion=…`.
- **Graph page:** with `overlay=campaign`, the campaign and conversion params,
  and the flag on, it loads the `attribution_v1` view and renders its nodes
  and edges. Edge selection shows evidence, timestamp and source.
- **Vitest:**
  - `flag off keeps today's Influence`
  - `drill-down shows credits, proof and gaps from one response`
  - `graph overlay renders the attribution view`
- **Commit:** `Campaign 360 and graph: attribution drill-down behind a flag`.

### Task 8: Parity, docs and generated surfaces

- **Parity test.** `tests/unit/test_attribution_parity.py` reads one seeded
  conversion through:
  - the reader;
  - each HTTP route;
  - the graph view.

  It asserts equal `credit_id`s, amounts, gap codes, timestamps and
  snapshot. Vitest `attribution parity mapping` feeds the same JSON fixture
  through the web mappers, and the Access Kit test asserts the same fixture
  passes through unchanged (T35).
- **Docs:**
  - `CAMPAIGN_360_API.md` (new routes and the view);
  - `BACKEND-API.md`;
  - the Access Kit README and the target access doc;
  - `PLATFORM-ARCHITECTURE` or `CAMPAIGN_360_ARCHITECTURE` where source-linked.

  Run `make docs-generate-changed` after review, then `make repo-doctor-fix`.
- **Commit:** `Docs: Workstream D attribution reader`.

## Closing checks

- Run `node --test test/*.test.mjs` (Access Kit).
- Run the focused pytest files above plus `-k "campaign or attribution or access_kit or middleware"`.
- Run the web vitest files touched.
- Run `make docs-check`, `python scripts/validate_contracts.py` and
  `python scripts/docs_drift.py --strict`.
- Run the final whole-branch review, then
  `make verification-disposition BASE=origin/development EXECUTE=1`.
