---
title: Repair 1c — Money and Counts
slug: plans/agent-attribution-repair-1c-plan
section: architecture
visibility: I
audience: [dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Repair 1c — Money and Counts

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Count each payment, transfer and model call once, in its own currency, whatever order the records arrive in.

**Architecture:** One function decides which reports describe the same action. Fund tracing follows transfers by their own IDs. Model usage is counted at the calls, not at a summary above them.

**Tech Stack:** Python, FastAPI, pytest. No new dependency.

**Spec:** [`AGENT_ATTRIBUTION_AND_CHOICE_PROGRAM.md`](AGENT_ATTRIBUTION_AND_CHOICE_PROGRAM.md), "Open defects" and "Phase 1".

## Global Constraints

- Development only. These are repairs; they add no new screen.
- Each repair ships a test that fails before the fix and a control that passes both before and after.
- Every task follows the same steps: write the tests, see the new ones fail and the controls pass, fix, run the listed suites, commit.
- Missing evidence is `unknown` or `partial`, never zero and never complete.
- A repair closes its check, not its whole work order.
- Never weaken a test. A test that asserted the faulty behavior is changed openly, with the reason in the commit.
- Commit to `development` only. Do not open a pull request into `main`.

## Decisions for the owner to check

1. **The same order ID in two deployments means two actions.** They merge only on a shared transaction reference. Cost if wrong: one purchase reported by two deployments counts twice until such a reference exists.
2. **A daily limit applies to each currency separately.** Aether does not convert, because a limit records no exchange rate. A limit whose currency is not stated gets a note. Cost if wrong: an agent could spend up to the limit in each of several currencies without a warning.
3. **Fund totals named "USD" will hold only USD.** Today every asset is added to them. Other assets appear in their own totals. Cost if wrong: totals on the Kyber fund trace page drop where they were mixing assets.
4. **Usage reported on an agent span is a summary.** It counts only when no model call beneath it reports usage. Where the two differ, the calls win and the difference is noted.

## Review Focus

- **One action whose phases do not all name the deployment:** still one action when only one deployment is possible. Task 1.
- **A path whose currency changes on the way:** no combined total. Task 3.
- **An amount that cannot be read, is negative or is not a number:** `unknown`, never zero. Task 3.
- **Prices looked up by the model name you asked for:** still found after the returned model ID is kept. Task 4.
- **A busy account with more than 200 transfers:** the trace says it is partial. Task 3.

---

### Task 1: Decide what is one action (R05, R06)

**Files:** Modify `services/api/intelligence/agent_behavior/{work_scope,read_models,responsibility}.py`. Test `test_agent_behavior_read_models.py`, `test_value360_agent_activity.py` in `services/api/tests/agent`.

**Interfaces:** Produces `action_keys(facts: Iterable[AgentFact]) -> dict[str, tuple | None]`, from event ID to key. It replaces each direct use of `economic_key` outside `work_scope.py`.

- [ ] Tests:

```python
def test_two_deployments_reusing_an_order_id_are_two_actions(): ...
def test_a_phase_without_a_deployment_joins_the_only_possible_one(): ...
def test_a_phase_without_a_deployment_stays_apart_when_two_are_possible(): ...
def test_the_later_settlement_wins_across_time_formats():   # 00:00:00Z then 00:00:00.200Z → E2
def test_started_authorized_settled_is_one_action():        # control
def test_input_order_changes_nothing(): ...
```

- [ ] Fix: add the deployment to the key; choose the final report with `fact_order`, not text order.
- [ ] Commit: `fix: tell apart actions that reuse an order ID`

### Task 2: One currency per limit (R09)

**Files:** Modify `services/api/actions/delegation/authority_boundary.py`. Test `services/api/tests/agent/test_agent_behavior_authority.py`.

- [ ] Tests:

```python
def test_yen_spent_earlier_does_not_use_up_a_dollar_limit(): ...
def test_earlier_dollars_still_count():                              # control
def test_an_earlier_spend_without_a_currency_is_noted_not_added():   # note "prior_spend_currency_unknown"
def test_a_limit_without_a_stated_currency_is_noted():               # note "limit_currency_not_stated"
def test_currency_codes_match_in_any_letter_case(): ...
```

- [ ] Fix: add only earlier spends in the same currency. When an unknown-currency spend could have broken the limit, the result is `unknown`, not `inside`.
- [ ] Commit: `fix: check a daily limit in one currency`

### Task 3: Follow every transfer (WO-45, WO-46)

**Files:** Modify `services/api/value/flow_trace/{traversal,models,routes}.py`, `apps/kyber-web/src/pages/fraud/flow-trace-page.tsx`. Test `services/api/tests/value/test_flow_trace.py` (new).

**Interfaces:** Nodes add `received_by_asset` and `sent_by_asset` (`dict[str, str]`, exact decimals). Paths fill `path_edges` with transfer IDs in order and add `amounts` (one `{transfer_id, asset_id, amount}` per step). The result adds `partial` and `partial_reasons`.

- [ ] Tests:

```python
async def test_two_transfers_between_the_same_pair_total_30(order):   # both orders
async def test_a_path_lists_its_transfers_in_order(): ...             # A→B→C, both A→B transfers kept
async def test_the_path_really_taken_is_shown_not_a_shortcut(): ...
async def test_assets_are_never_added_together(): ...
async def test_an_unreadable_amount_is_unknown_and_not_zero(): ...
async def test_more_than_200_transfers_is_partial(): ...
async def test_a_cycle_ends_and_does_not_hide_other_paths(): ...
async def test_too_many_paths_stops_and_says_partial(): ...           # limit 500
async def test_one_transfer_downstream():                             # control
```

- [ ] Fix: track visited transfers by ID, use `Decimal`, and build each path from the steps actually followed. The transfer time is when Aether recorded it, so do not claim payment order from it.
- [ ] Check the readers of these totals: risk scoring in `scoring.py`, the risk overlay, `risk360/provider.py`.
- [ ] Commit: `fix: trace every transfer by its own ID and asset`

### Task 4: Count each model call once and keep what came back (WO-66, WO-67)

**Files:** Modify `services/api/intelligence/work_evidence/interfaces/otel_genai.py`, `services/api/intelligence/model_runtime/models.py`, `adapters/openai.py`, `adapters/compatible.py`. Test `services/api/tests/unit/test_work_evidence_interfaces.py`, `services/api/tests/model_runtime/`.

**Interfaces:** `ModelResponse.model` becomes the returned model, or the requested one when none came back. It adds `requested_model: str | None`, `response_id: str | None`, `endpoint: str | None`.

- [ ] Tests:

```python
def test_a_summary_and_its_calls_count_as_30_tokens(): ...
def test_a_summary_alone_is_used(): ...
def test_the_same_call_sent_twice_counts_once():          # same span ID, or same response ID → 10
def test_a_summary_that_disagrees_is_noted(): ...
def test_two_calls_without_a_summary():                   # control: 30
async def test_the_returned_model_and_response_id_are_kept(): ...
async def test_the_requested_model_is_kept_beside_it(): ...
async def test_a_reply_that_names_no_model_uses_the_requested_one(): ...
```

- [ ] Fix, then search every reader of `ModelResponse.model`. Price and limit lookups use `requested_model`.
- [ ] Commit: `fix: count each model call once and keep the returned model`

### Task 5: Recompute and evidence (WO-81)

- [x] List the stored results these repairs change: behavior snapshots, risk assessments, Value 360 activity. Raise their version numbers so old results are not read as new.
- [x] Recompute them on local synthetic data and record before and after. Write the steps for other environments; running them there needs a separate go-ahead.
- [x] Run the packaged checks. Expected: R05, R06, R09, the flow probe and the model probe pass; no check that passed before fails.
- [ ] Update the program document, run `make docs-check` and `make verification-disposition BASE=<base> EXECUTE=1`, get one fresh review, push.
