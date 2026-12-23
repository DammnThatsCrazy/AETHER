---
title: Agent City — Slice L2a Implementation Plan
slug: plans/agent-attribution-l2a-agent-city-plan
section: architecture
visibility: I
audience: [dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Agent City — Slice L2a Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Five made-up companies whose agents a visitor can explore in the real product, with a written answer for each storyline.

**Architecture:** A pure generator writes registered agent events for five tenants. They go through the real projector and fact writer, and the normal readers explain them. The page reads stored facts, never the generator.

**Tech Stack:** Python, FastAPI; React. No new dependency.

**Spec:** [`AGENT_ATTRIBUTION_AND_CHOICE_PROGRAM.md`](AGENT_ATTRIBUTION_AND_CHOICE_PROGRAM.md), "Agent city".

L2 is three independent parts. The Groups and Full settings (L2b) and sealed case files (L2c) get their own plans.

## Global Constraints

- Development only. The page has its own flag, `AGENT_CITY_ENABLED`, off by default. Seeding follows the demo seed policy: never production, and only a loopback database.
- Five companies, 60 agents, 2,000 tasks in week one; week two starts no task. Always labeled synthetic.
- Every company is its own tenant. No read crosses tenants, and switching company means signing in as that company.
- Dates are fixed, so every visit is identical.
- The city advertises a storyline only when the screen that explains it exists.
- No password is stored in the repository.
- Commit to `development` only.

## Decisions for the owner to check

1. **Switching company is a new sign-in.** The product has no company switcher, and a shared view would read across tenants. Cost if wrong: exploring all five takes five sign-ins.
2. **Three storylines open now:** the USD 100 payment, the confident liar and the overreach. The stale price waits for full tracing, the provider update for Agent Weather and the invisible default for Ghost Market. Their data is seeded and tested now.
3. **Fixed dates raise no alerts.** Alerts look back seven days. The overreach is shown in Choice 360 instead.
4. **Choice 360 gains three facts for tracked agents:** the stated reason, the recorded permission, and whether accepted work was reopened. Two storylines cannot be told without them.

## Review Focus

- **An existing tenant with a city id that the seed did not make:** seeding and reset refuse. Task 3.
- **A stopped seed run again:** it completes without duplicates. Task 3.
- **A price claim where two prices were seen, or the option list is not complete:** unproven, never contradicted. Task 2.
- **A moment before the first task, and the last moment:** the page shows zero work, then all of it. Task 5.
- **A normal tenant opening the page:** it says there is nothing here and shows no city data. Task 4.

---

### Task 1: The city and its answer key

**Files:** Create `services/api/governance/demo_seed/agent_city.py`. Test `services/api/tests/demo_seed/test_agent_city.py`.

**Interfaces:** Produces `COMPANIES: tuple[Company, ...]` (`key, name, tenant_id`), `city_events(key) -> list[dict]` in the projector's event shape, `city_grants(key) -> list[dict]`, `STORIES: tuple[Story, ...]` (`key, title, question, answer, company, agent_ref, decision_id, run_id, lens`), and `WEEK_ONE`, `WEEK_TWO`, `END`.

- [x] **Step 1: Write the failing tests:** the counts above; the same output twice; registered event types only; no task starts in week two; every event names its own tenant; the provider update reaches exactly 40 agents; the seller's facts never name the operator's choice.
- [x] **Step 2:** Run. Expected: import error.
- [x] **Step 3:** Implement with `random.Random(seed)`.
- [x] **Step 4:** Run. Expected: pass.
- [x] **Step 5:** Commit: `feat: generate the agent city`

### Task 2: Choice 360 explains three more facts

**Files:** Modify `services/api/intelligence/agent_behavior/read_models.py`, `services/api/intelligence/agent_choice/decisions.py`, and the web `api.ts`, `words.ts`, `choice-360.tsx`. Test `test_choice_decisions.py`, `choice-360.test.tsx`.

**Interfaces:** `decision_detail` adds `stated_reason`, `permission` and `reopened`. `tracked_decision` fills `reason`, adds `permission: {status, reasons, evidence} | null`, and sets `result.held` to `reopened` or `not_recorded`.

- [x] **Step 1: Write the failing tests:** a claim of cheapest with one option in a complete list is `contradicted`; with two options, or an incomplete list, `unproven`; spending after revocation is `outside` with its reason; no value moved gives null; a later reopening gives `held: reopened` and leaves the result; the session reader returns the same fields.
- [x] **Step 2:** Run. Expected: fail.
- [x] **Step 3:** Implement. Reuse `authority_checks`; never judge permission twice.
- [x] **Step 4:** Run with the agent tests. Expected: pass.
- [x] **Step 5:** Commit: `feat: show stated reasons, permission and reopening for tracked decisions`

### Task 3: Seed, check and remove it

**Files:** Create `services/api/governance/demo_seed/agent_city_seeder.py`. Modify `cli.py`, `Makefile`. Test `services/api/tests/demo_seed/test_agent_city_seeder.py`.

**Interfaces:** `AgentCitySeeder(environment).seed(password) -> dict`, `.status() -> dict`, `.reset(confirmation) -> dict`. CLI: `seed-city`, `city-status`, `reset-city --confirm "RESET agent-city"`; the password comes from `AGENT_CITY_PASSWORD`.

- [x] **Step 1: Write the failing tests:** each storyline's answer matches the normal reader; seeding twice adds nothing; a stopped seed completes; a foreign tenant is refused; reset removes only city rows; production and a remote database are refused; each company's viewer can sign in to that company only.
- [x] **Step 2:** Run. Expected: import error.
- [x] **Step 3:** Implement through `AgentExecutionProjector`, `SilverFactWriter` and the existing repositories.
- [x] **Step 4:** Run. Expected: pass. Repeat against a local Postgres.
- [x] **Step 5:** Commit: `feat: seed and remove the agent city`

### Task 4: Read one company

**Files:** Create `services/api/governance/demo_seed/agent_city_routes.py`. Modify `config/settings.py`, `main.py`, `config/route_registry.yaml`. Test `services/api/tests/demo_seed/test_agent_city_routes.py`.

**Interfaces:** `GET /v1/agent-city` returns `{synthetic, company, companies, window, agents, tasks, stories}` from the caller's own facts. A task is `{ref, agent, started_at, ended_at, state}`.

- [x] **Step 1: Write the failing tests:** 400 tasks and 12 agents for a city company; `not_found` for any other tenant; the route is absent with the flag off; three stories in all, each for its own company; no answer from another tenant's facts.
- [x] **Step 2:** Run. Expected: fail.
- [x] **Step 3:** Implement as paged reads of the caller's facts.
- [x] **Step 4:** Run with the route and contract checks. Expected: pass.
- [x] **Step 5:** Commit: `feat: read one agent city company`

### Task 5: Draw it

**Files:** Create `apps/aether-web/src/features/agent-city/` and `apps/aether-web/src/pages/agent-city/`. Modify the router.

- [x] **Step 1: Write the failing tests:** labeled synthetic; the company is named and the others say to sign in; dragging and playing show the same moment; the first and last moments; the counts match the table; a story asks its question before showing its answer and links to Choice 360; nothing for a normal tenant; works by keyboard and stops playing for reduced motion.
- [x] **Step 2:** Run. Expected: fail.
- [x] **Step 3:** Implement: one lane per agent over 14 days, a range control and a play button.
- [x] **Step 4:** Run tests, type check and lint. Expected: pass.
- [x] **Step 5:** Walk through it live against a seeded Postgres, in light and dark and at phone width. Save screenshots.
- [x] **Step 6:** Commit: `feat(web): add the agent city`

### Task 6: Evidence and review

- [ ] Compare every answer with the live product. Update the program and the affected docs. Run `make docs-check` and `make verification-disposition BASE=<base> EXECUTE=1`; report every check that could not run.
- [ ] Review the whole change, fix what matters, push, and stop for the owner.
