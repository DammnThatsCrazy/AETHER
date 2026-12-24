---
title: Parallel Worlds — Slice L5 Implementation Plan
slug: plans/agent-attribution-l5-parallel-worlds-plan
section: architecture
visibility: I
audience: [dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Parallel Worlds — Slice L5 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show, for a workspace's own tracked agents, which past decisions would have been open to another option had one rule differed, and stop there; give an estimate of the choice only where it has beaten a simple baseline on held-back decisions.

**Architecture:** `intelligence/agent_choice/worlds.py` replays each decision that Ghost Market's reader returns, with one change to its recorded rules. `estimates.py` tests a simple predictor on the newest part of the same decisions. `world_routes.py` serves both and keeps saved recipes in one table. The screen is the `worlds` view of `/explore`.

**Tech Stack:** Python, FastAPI; React. No new dependency.

**Spec:** [`AGENT_ATTRIBUTION_AND_CHOICE_PROGRAM.md`](AGENT_ATTRIBUTION_AND_CHOICE_PROGRAM.md), "Parallel Worlds is staged" and "Rule replay rules".

## Global Constraints

- Development only, behind `CHOICE360_ENABLED`. Changing a rule here never changes a real rule.
- "It stops at the fork. It shows which options the changed rule leaves open and says the choice between them is unknown. It never names a likely pick or a result."
- "Each decision is replayed on its own."
- "A decision whose rule, price or options were not recorded is `not replayable`, and that number is always shown."
- "Saving keeps the recipe, not the result."
- "What-ifs never enter a case file or leave the tenant."
- Every answer carries `causal_claim: counterfactual_estimate`.
- No person appears. An agent's own free text is never repeated.
- Commit to `development` only.

## Decisions for the owner to check

1. **The four changes.** `rule`: a named rule had not been there. `permission`: one option had been allowed, or refused, everywhere. `limit`: no purchase above an amount in one currency, or, for a refusal that names a spending limit, that limit had been this amount. `option`: one option had not been there.
2. **A refusal without a rule's name** makes a decision not replayable for `rule`, because it could be the same rule.
3. **Only recorded prices count for a limit.** The latest price recorded in that decision for that option, in that currency. An open option without one makes the decision not replayable. A decision that records no spending at all is counted apart, as not about spending.
4. **"Contestable" means:** the change opens an option that was closed, or closes the one that was used while others stay open. An option list that the agent did not declare complete is still replayed, and marked.
5. **Imported coding sessions are not replayed.** Their files hold no rules and no full list of options. The screen says so.
6. **A saved recipe holds no user ID,** and anyone who can see the decisions can open or delete it. At most 200 per workspace. An erasure deletes a recipe whose option or agent is the erased person's ID.
7. **The estimate:** for each agent, how often it chose one option over another when both were open, falling back to the whole workspace. The baseline picks the option that the workspace chose most. Both learn on the older 70 percent of decisions and are scored on the rest. Unlocked only with at least 30 scored decisions and when it beats the baseline by a one-sided sign test at 5 percent. It then gives shares over all contestable decisions together, never a pick for one, and always with both scores.

## Review Focus

- A decision stopped by two rules: removing one opens nothing.
- A refusal of the whole decision (no option named) under the removed rule, and under another rule.
- A decision in which the agent switched, or used the option before the refusal was recorded.
- A limit in another currency, an amount that is not a number, and a price corrected during the decision.
- A saved recipe whose evidence is gone, or whose option is no longer on record.

---

### Task 1: The replay

**Files:** Create `services/api/intelligence/agent_choice/worlds.py`; test `services/api/tests/unit/test_choice360_worlds.py`.

**Interfaces — Consumes:** `TenantFacts`, `project_decisions`, `decision_parts`, `tracked_options`, `ghosts._read`'s record of a decision. **Produces:**

- `Change` (frozen dataclass): `kind: "rule"|"permission"|"limit"|"option"`, `rule`, `version`, `option`, `allowed`, `amount: Decimal`, `currency`.
- `replay(facts, start, end, change, *, agent=None, limit=50, truncated=False, earlier=frozenset()) -> dict` with `counts {decisions, unchanged, contestable, narrowed, closed, not_replayable, not_about_spending}`, `not_replayable {options_not_recorded, rule_not_recorded, price_not_recorded}`, `opened [{option, decisions}]`, `decisions[]` (each `decision_ref, agent, run, at, state, used, open_before, open_after, opened, shut, list_complete`), `evidence {facts, digest}`.
- `choices(facts, ...)`: the rules, refused options and currencies on record that a change can name.

- [x] **Step 1: Write the failing tests:** each of the four changes; the counts add up to the decisions; two rules; a whole-decision refusal; no options; an unnamed rule; prices missing, corrected or in another currency; the used option shut; nothing left open; order of facts does not matter; no field names a pick or a result.
- [x] **Step 2:** Run. Expected: fail.
- [x] **Step 3:** Implement.
- [x] **Step 4:** Run. Expected: pass. Commit: `feat: replay past decisions with one rule changed`

### Task 2: Estimates

**Files:** Create `services/api/intelligence/agent_choice/estimates.py`; test `services/api/tests/unit/test_choice360_estimates.py`.

**Interfaces — Consumes:** the decisions of Task 1. **Produces:** `estimate(past, contested) -> dict` with `state: "locked"|"unlocked"`, `reason: "too_few"|"not_better"|None`, `scored`, `needed`, `score`, `baseline`, `shares [{option, share}]` (only when unlocked).

- [x] **Step 1: Write the failing tests:** locked with too few; locked when the agents choose at random; locked when it only ties; unlocked when agents have steady habits that differ from the workspace's; only decisions with two open options and a known choice are scored; nothing newer than a scored decision is learned from; the same facts give the same answer.
- [x] **Step 2:** Run. Expected: fail.
- [x] **Step 3:** Implement.
- [x] **Step 4:** Run. Expected: pass. Commit: `feat: estimate a choice only where that beats a baseline`

### Task 3: Routes, recipes and erasure

**Files:** Create `services/api/intelligence/agent_choice/world_routes.py`; modify `main.py`, `packages/shared/contracts/lens-registry.json` (and its generated twins), `governance/consent/erasure_planes.py`, `erasure_jobs.py`, `governance/dsr_propagation/models.py`, `governance/demo_seed/agent_city*.py`; tests `tests/unit/test_choice360_worlds.py`, `tests/demo_seed/`, `tests/dsr/`.

**Interfaces — Produces:** `GET /v1/choice360/worlds/choices`; `GET /v1/choice360/worlds?change=…&rule&version&option&allowed&amount&currency&agent&from&to&limit`; `GET|POST /v1/choice360/worlds/recipes`; `GET|DELETE /v1/choice360/worlds/recipes/{ref}`. A saved recipe answers with `evidence_changed: true|false`.

- [x] **Step 1: Write the failing tests:** permissions, tenant isolation, switched off, wrong or incomplete changes (422), the city's invisible default (twelve decisions open to Copperline), save, open after new facts, delete, the limit on recipes, erasure.
- [x] **Step 2:** Run. Expected: fail.
- [x] **Step 3:** Implement.
- [x] **Step 4:** Run. Expected: pass, within 2 seconds from Postgres. Commit: `feat: serve Parallel Worlds`

### Task 4: The screen

**Files:** Create `apps/aether-web/src/features/parallel-worlds/`; modify `pages/explore/explore-page.tsx`, `features/ghost-market/` (a blocked option links to its rule here), `features/agent-city/`.

- [x] **Step 1: Write the failing tests:** choosing each change; the fork drawn with what was used solid and what the change opens hollow, with the same in a table; the words "the choice between them is unknown"; not replayable always shown; nothing opened; the estimate locked and unlocked with both scores; save, open with changed evidence, delete; loading, failure, empty and no permission.
- [x] **Step 2:** Run. Expected: fail.
- [x] **Step 3:** Implement: light, dark, phone, keyboard.
- [x] **Step 4:** Run with the whole web suite and `npx tsc --noEmit -p .`. Expected: pass. Commit: `feat: draw Parallel Worlds`

### Task 5: Evidence

- [x] Walk the city as Meridian in a browser; screenshots at desktop and phone width, light and dark.
- [x] Docs as in L4; `make docs-check`.
- [ ] One fresh review, one round of fixes, full verification.
