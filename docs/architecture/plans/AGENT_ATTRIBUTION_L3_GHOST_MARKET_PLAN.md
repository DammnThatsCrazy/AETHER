---
title: Ghost Market — Slice L3 Implementation Plan
slug: plans/agent-attribution-l3-ghost-market-plan
section: architecture
visibility: I
audience: [dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Ghost Market — Slice L3 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show, for a workspace's own tracked agents, every option that an agent could see and did not end up using, beside the one that it used and with the recorded reason.

**Architecture:** One new reader takes the workspace's stored agent facts, newest first, and turns them into decisions with the projection that already exists. `intelligence/agent_choice/ghosts.py` sorts each decision's options with the same helper that Choice 360 uses, so the two screens cannot disagree. Nothing is stored. The screen is the `ghosts` view of `/explore`.

**Tech Stack:** Python, FastAPI; React. No new dependency.

**Spec:** [`AGENT_ATTRIBUTION_AND_CHOICE_PROGRAM.md`](AGENT_ATTRIBUTION_AND_CHOICE_PROGRAM.md), "Ghost Market rules".

## Global Constraints

- Development only, behind `CHOICE360_ENABLED`. Reads only.
- "A ghost is an option the record shows the agent could see and did not end up using. There are three kinds: passed over, blocked by a rule (including a forced default), and tried but failed. An option that was never offered is not a ghost."
- "A task that no visible option completed appears as marked empty ground, grouped by the missing capability where one was recorded and `reason unknown` where it was not."
- "Our own sessions appear beside it, never merged, with their gaps counted."
- "An option known only from such a claim is marked `claimed` in Ghost Market, never counted as evidence that the agent could see it." Reports "are never used as a rate across all choices".
- The seller of an option finds `not observed`, never another company's decision.
- No person and no money appears. The first page answers within 2 seconds on the agent city; otherwise a rebuildable summary store is needed.
- Commit to `development` only.

## Decisions for the owner to check

1. **Default window: the 30 days up to the newest recorded fact**, not up to today, so a workspace that went quiet still shows its last work. The screen names the window.
2. **At most 20,000 facts are read.** Past that the answer says that older work was not read, and an option that was not found is `unknown`, not `not observed`.
3. **An agent's own words for a reason are never shown**, only a known category or "another reason", as in Choice 360. A rule is named by its policy ID and codes when they look like codes.
4. **An option that was chosen and then left for another counts as tried**, also when nothing says how it ended.
5. **A task without a recorded end counts as empty ground, apart from the failed ones**, with the words that it may still be running.
6. **Agent City offers "The invisible default" twice:** to Meridian, whose record shows the rule, and to Copperline, whose own record cannot show it.

## Review Focus

- A decision with several runs of the same option, or two options that both succeeded: neither is a ghost.
- A block that names no option: it covers every option that was not used.
- A decision that began before the window with late facts inside it: it is not listed as new or as undecided.
- Option names that are very long, or many hundreds of options: the page stays usable and says what it leaves out.
- An imported session with lost steps: its gaps are counted and it is never added to the workspace's numbers.

---

### Task 1: The reader

**Files:** Create `services/api/intelligence/agent_choice/ghosts.py`; modify `intelligence/agent_choice/decisions.py`, `intelligence/agent_behavior/decisions.py`, `actions/agent/behavior_read_model.py`; test `services/api/tests/unit/test_choice360_ghosts.py`.

**Interfaces — Produces:**

- `load_tenant_facts(tenant_id, start, end, *, analytics=None) -> TenantFacts(facts, start, end, truncated)`
- `tracked_options(envelope, named, switches) -> TrackedOptions(picks, runs, results, options)`, used by `tracked_decision` and by the lens
- `market(facts, start, end, *, option=None, kind=None, agent=None, limit=50, truncated=False) -> dict`
- `session_ghosts(runs) -> dict`

- [ ] **Step 1: Write the failing tests:** each kind of ghost with its reason; two options that succeeded make no ghost; a block without a name; chosen then left; undecided; the filter's three answers; empty ground by reason and state; a text reason is not repeated; no person or amount in the answer; the window's default, edges and cut; claimed session ghosts counted apart.
- [ ] **Step 2:** Run. Expected: fail.
- [ ] **Step 3:** Implement. `project_decisions` works out the objectives once for all decisions, not once for each.
- [ ] **Step 4:** Run with `test_choice360_provider.py`, `tests/agent` and `tests/agent_sessions`. Expected: pass. Commit: `feat: find the options that agents did not use`

### Task 2: The routes and the lens

**Files:** Create `services/api/intelligence/agent_choice/ghost_routes.py`; modify `main.py`, `packages/shared/contracts/lens-registry.json` and its generated twins, `governance/demo_seed/agent_city.py`, `agent_city_routes.py`; tests as in Task 1, `test_projection_engine_lens.py`, `tests/demo_seed`.

**Interfaces — Produces:** `GET /v1/choice360/ghosts?option=&kind=&agent=&from=&to=&limit=` (`agent:manage`) and `GET /v1/choice360/ghosts/sessions` (a signed-in person's own); lens `ghost_market`; a story's `ghosts: {option}` in place of `decision`.

- [ ] **Step 1: Write the failing tests:** permissions, tenant isolation, switched off, a wrong window, the city's Meridian and Copperline answers.
- [ ] **Step 2:** Run. Expected: fail.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: pass; the city answers within 2 seconds from Postgres. Commit: `feat: serve Ghost Market`

### Task 3: The screen

**Files:** Create `apps/aether-web/src/features/ghost-market/`; modify `pages/explore/explore-page.tsx`, `features/agent-city/`.

- [ ] **Step 1: Write the failing tests:** used and dropped options in one table with solid and hollow bars; the ghost list beside the winner with a link to Choice 360; empty ground; the filter's three answers; what was not read; own sessions apart, with gaps; loading, failure and no permission; the two city stories.
- [ ] **Step 2:** Run. Expected: fail.
- [ ] **Step 3:** Implement: light, dark, phone, keyboard.
- [ ] **Step 4:** Run with the whole web suite and `npx tsc --noEmit -p .`. Expected: pass. Commit: `feat: draw Ghost Market`

### Task 4: Evidence

- [ ] Walk the city as Meridian and as Copperline in a browser; screenshots at desktop and phone width, light and dark.
- [ ] Docs: `BACKEND-API.md`, `PLATFORM-ARCHITECTURE.md`, `FRONTEND-ARCHITECTURE.md`, `DEMO-DATA.md`, the program's status; `make docs-check`.
- [ ] One fresh review, one round of fixes, full verification.
