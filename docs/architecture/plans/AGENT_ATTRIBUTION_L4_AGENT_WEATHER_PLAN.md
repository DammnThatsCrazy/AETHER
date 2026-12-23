---
title: Agent Weather — Slice L4 Implementation Plan
slug: plans/agent-attribution-l4-agent-weather-plan
section: architecture
visibility: I
audience: [dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Agent Weather — Slice L4 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show, for a workspace's own tracked agents, when a new version of a provider, a model or a rule arrived, which tasks met it and how those tasks ended, beside the tasks that did not meet it.

**Architecture:** `intelligence/agent_choice/weather.py` reads the facts that Ghost Market's reader already returns and groups them by task. A dependency is a provider (tool), a model or a rule that a fact names, with the version that the fact records. Nothing is stored. The screen is the `weather` view of `/explore`.

**Tech Stack:** Python, FastAPI; React. No new dependency.

**Spec:** [`AGENT_ATTRIBUTION_AND_CHOICE_PROGRAM.md`](AGENT_ATTRIBUTION_AND_CHOICE_PROGRAM.md), "Agent Weather rules".

## Global Constraints

- Development only, behind `CHOICE360_ENABLED`. Reads only.
- "It says `exposed`, never `caused by`."
- "Exposed tasks are shown beside tasks that were not exposed, with the number whose dependencies are unknown."
- "It can list which tasks and agents depend on something today; it does not predict whether or when that will change."
- No person and no money appears. An agent's own free text is never repeated.
- Our own sessions stand beside it, never merged, with their gaps counted.
- Commit to `development` only.

## Decisions for the owner to check

1. **A change is the first recorded use of a version in the period shown.** When no earlier version is on record, the screen says so and does not claim that something changed.
2. **Four ends:** finished after a problem ("recovered"), finished without one, failed, and no recorded end. Any problem counts, for exposed and other tasks alike, and each exposed task says whether the problem was with this. A task without an end is called "stalled" only when a day or more has passed since its last recorded step, counted to the moment that is asked about; until then it is "still open".
3. **The comparison is over the same time:** tasks that were active between the first use of the version and the first use of the next one. Exposed tasks outside that time are listed and counted, but not compared.
4. **A task is "unknown" when it used the same provider without a recorded version, names no provider, model or rule at all, or began before what was read.**
5. **A model is its own version**, because its ID is all that is recorded.
6. **Only the Claude Code version and models are compared for own sessions**, by sessions and by calls that failed.
7. **Agent City shows Meridian its own eight agents**, not all forty. No company can see the other thirty-two.

## Review Focus

- Two agents that use one task ID: they are two tasks.
- A task that used both the old version and the new one: it is exposed once.
- A version seen again after a newer one (a roll-back): the order of versions stays true to the record.
- Facts out of order or at the same moment: the first use does not depend on the order in which they arrived.
- A provider with hundreds of versions, or thousands of exposed tasks: the page stays usable and says what it leaves out.

---

### Task 1: The reader

**Files:** Create `services/api/intelligence/agent_choice/weather.py`; test `services/api/tests/unit/test_choice360_weather.py`.

**Interfaces — Consumes:** `load_tenant_facts(...) -> TenantFacts`. **Produces:**

- `weather(facts, start, end, *, front=None, truncated=False) -> dict` with `front: Optional[tuple[str, str, Optional[str]]]` (kind, name, version)
- `session_weather(rows) -> dict`

- [x] **Step 1: Write the failing tests:** first use and the version before it; recovered, finished, failed, stalled and still open; exposed once; not exposed and unknown over the same time; a roll-back; what depends on what now and which agents are behind; an unknown front; own sessions.
- [x] **Step 2:** Run. Expected: fail.
- [x] **Step 3:** Implement.
- [x] **Step 4:** Run. Expected: pass. Commit: `feat: group agents' tasks by what they depend on`

### Task 2: The routes and the lens

**Files:** Create `services/api/intelligence/agent_choice/weather_routes.py`; modify `main.py`, `packages/shared/contracts/lens-registry.json` and its generated twins, `governance/demo_seed/agent_city.py`, `agent_city_routes.py`; tests as in L3.

**Interfaces — Produces:** `GET /v1/choice360/weather?from=&to=&kind=&name=&version=` (`agent:manage`) and `GET /v1/choice360/weather/sessions` (a signed-in person's own); lens `agent_weather`; a story's `weather: {kind, name, version}`.

- [x] **Step 1: Write the failing tests:** permissions, tenant isolation, switched off, the city's answer for all five companies (three recovered, three finished, two stalled in each).
- [x] **Step 2:** Run. Expected: fail.
- [x] **Step 3:** Implement.
- [x] **Step 4:** Run. Expected: pass, within 2 seconds from Postgres. Commit: `feat: serve Agent Weather`

### Task 3: The screen

**Files:** Create `apps/aether-web/src/features/agent-weather/`; modify `pages/explore/explore-page.tsx`, `features/agent-city/`.

- [x] **Step 1: Write the failing tests:** the list of changes; one change drawn as a line that crosses the tasks that met it, with the same in a table; exposed beside not exposed and unknown; no word of cause; what depends on what now; own sessions apart; loading, failure, nothing recorded and no permission; the city story.
- [x] **Step 2:** Run. Expected: fail.
- [x] **Step 3:** Implement: light, dark, phone, keyboard.
- [x] **Step 4:** Run with the whole web suite and `npx tsc --noEmit -p .`. Expected: pass. Commit: `feat: draw Agent Weather`

### Task 4: Evidence

- [x] Walk the city as Meridian in a browser; screenshots at desktop and phone width, light and dark.
- [x] Docs as in L3; `make docs-check`.
- [ ] One fresh review, one round of fixes, full verification.
