---
title: Rewind, Echoes, Leaderboard, Effort and Instructions — Slice L6 Implementation Plan
slug: plans/agent-attribution-l6-held-work-plan
section: architecture
visibility: I
audience: [dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Rewind, Echoes, Leaderboard, Effort and Instructions — Slice L6 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Say what became of agents' work after it was accepted: which agent's work held, what it cost people, where work that was taken back could have gone another way, which decisions look the same, and which instructions the runs had.

**Architecture:** `intelligence/agent_choice/held.py` turns the facts of a workspace into pieces of work with what people did afterwards. `leaderboard.py` ranks and counts from those. `rewind.py` reads the decisions of one piece of work, and finds others of the same shape. `held_routes.py` serves them. An instruction is one more kind of dependency in `weather.py`, so its versions, runs and before-and-after come from Agent Weather. The recorder adds a digest of the instruction files.

**Tech Stack:** Python, FastAPI; React. No new dependency and no new table.

**Spec:** [`AGENT_ATTRIBUTION_AND_CHOICE_PROGRAM.md`](AGENT_ATTRIBUTION_AND_CHOICE_PROGRAM.md), "What L6 adds" and the rules on missing evidence and ranking.

## Global Constraints

- Development only, behind `CHOICE360_ENABLED`. Everything is read; nothing is stored.
- Rewind "marks the earliest point where another allowed option was visible. It does not claim that option would have worked."
- The leaderboard "ranks by the share of accepted work not reopened, rejected or reversed within seven days, adjusted for the kind of task. An agent needs 20 finished pieces of work with full follow-up; below that it is `not ranked`. Agents whose ranges overlap share a rank. Sample sizes and sessions that were not imported are always shown."
- "The agent leaderboard ranks a tenant's own agents, for that tenant only, and never ranks people."
- The effort meter "measures the work, never a person's speed": no name, no time taken.
- Instructions are named "by version and digest, without storing the text. A change after an edit is shown as an association, not a cause."
- Missing evidence is `unknown`. A rate without its denominator is withheld.
- Commit to `development` only.

## Decisions for the owner to check

1. **Work held** when it was accepted and no `rejected`, `reopened`, `reversed`, `refunded` or `charged_back` is recorded within seven days after its first acceptance. A partial refund counts. Work whose seven days are not over at the end of the period is left out and counted.
2. **The kind of task** is the `taskType` or `objectiveType` that the agent reports. Without one the kind is `not recorded`, which is its own kind.
3. **The adjustment** compares an agent with what the other agents' shares for the same kinds of task would give, and moves its share by that difference in odds, so that it always stays between none and all. The range is a 95 percent Wilson range, moved the same way. Ranges that overlap in a chain all share a rank.
4. **Our own sessions cannot be ranked.** No session file records whether work was accepted. The page says how many there are and that sessions which were not imported cannot be counted.
5. **Effort counts five things per kind of work:** reviews, rejections, reopenings, corrections by a person, and work asked for again (a new run of the same task after it was taken back). In own sessions it counts only further requests, and says that their reason is not recorded.
6. **An echo** has the same recorded options, the same ones refused, the same path (used, failed, switched) and the same end of that path. A decision without recorded options has no echoes.
7. **Rewind stays inside one task.** It does not walk into the work of another agent.
8. **The recorder adds a digest** (SHA-256) of `CLAUDE.md` and `AGENTS.md` in the project folder at the start of a session. The text never leaves the computer. Older files stay valid and show no instructions.
9. **Agent City gets an eighth story** at Copperline: two agents with enough work to be compared. A city that is already there must be reset to show it.

## Review Focus

- Work accepted twice, rejected and then accepted, or reopened exactly seven days later.
- An outcome that arrives without a run, or for a task that two runs share.
- One kind of task that only one agent does; an agent with 20 pieces that all held.
- A reopened task whose decisions recorded no options, or whose first decision was before what was read.
- A session started in a folder without instruction files, or with one that cannot be read.

---

### Task 1: Pieces of work and the ranking

**Files:** Create `services/api/intelligence/agent_choice/held.py`, `leaderboard.py`; test `services/api/tests/unit/test_choice360_leaderboard.py`.

**Interfaces — Consumes:** `weather.tasks_of(facts, named)` (today `_tasks`), `TenantFacts`. **Produces:**

- `Work` (dataclass): `agent, run, task, kind, end ("finished"|"failed"|None), accepted_at, taken_back [{outcome, at}], reviews, corrections, asked_again`.
- `works(facts, start, end, earlier=frozenset()) -> list[Work]`.
- `board(works, end) -> dict`: `agents [{agent, state: "ranked"|"not_ranked", rank, share, low, high, held, followed_up, accepted, not_over, rejected, no_verdict}]`, `needed: 20`, `days: 7`, `kinds_recorded`.
- `effort(works) -> dict`: `kinds [{kind, works, reviews, rejected, reopened, corrected, asked_again}]`.

- [x] **Step 1: Write the failing tests:** every line of Review Focus on work; 19 and 20 pieces; overlap in a chain shares a rank and the next rank skips; an agent with only hard kinds is not put below one with easy kinds for that reason alone; counts add up; order of facts does not matter; no person or duration in any answer.
- [x] **Step 2:** Run. Expected: fail.
- [x] **Step 3:** Implement.
- [x] **Step 4:** Run. Expected: pass. Commit: `feat: rank agents by accepted work that held`

### Task 2: Rewind and echoes

**Files:** Create `services/api/intelligence/agent_choice/rewind.py`; test `services/api/tests/unit/test_choice360_rewind.py`.

**Interfaces — Consumes:** `ghosts.read_decision`, `held.works`. **Produces:**

- `rewind(facts, agent, run, decision_ref, ...) -> dict`: `state: "observed"|"not_taken_back"|"unknown"`, `ended {outcome, at}`, `forks [{decision_ref, at, used, others, refused, list_complete, options_recorded}]` newest first, `earliest: decision_ref|None`, `not_known_before: bool`.
- `echoes(facts, agent, run, decision_ref, limit=20) -> dict`: `state`, `shape {options, refused, path}`, `found [{decision_ref, agent, run, at, held}]`, `total`, `held`, `taken_back`, `no_verdict`.

- [x] **Step 1: Write the failing tests:** Harborlight's payment; several decisions in a task; the earliest one with a refused option only; options not recorded; a decision that began before what was read; echoes across agents; the decision itself is not its own echo; no answer says that an option would have worked.
- [x] **Step 2:** Run. Expected: fail.
- [x] **Step 3:** Implement.
- [x] **Step 4:** Run. Expected: pass. Commit: `feat: walk back from work that was taken back`

### Task 3: Instructions

**Files:** Modify `services/api/intelligence/agent_choice/weather.py`, `weather_routes.py`, `actions/agent_sessions/contract.py`, `scripts/agent_sessions/recorder.py`; tests `tests/unit/test_choice360_weather.py`, `tests/agent_sessions/test_contract.py`, `tests/unit/test_agent_session_recorder*.py`.

**Interfaces — Produces:** weather kind `instruction` (a tracked agent reports `instructionRef` with `instructionVersion` or `instructionDigest`); session record `instructions: [{name, digest}]`, optional; `session_weather` lists them.

- [x] **Step 1: Write the failing tests:** versions by version and by digest; two instructions in one run; older session files stay valid; a file name outside the two is refused; the recorder records digests, never text; a missing or unreadable file.
- [x] **Step 2:** Run. Expected: fail.
- [x] **Step 3:** Implement.
- [x] **Step 4:** Run. Expected: pass. Commit: `feat: link instruction versions to the runs that had them`

### Task 4: Routes and the city

**Files:** Create `services/api/intelligence/agent_choice/held_routes.py`; modify `main.py`, `packages/shared/contracts/lens-registry.json` and twins, `governance/demo_seed/agent_city*.py`; tests `tests/unit/test_choice360_held_routes.py`, `tests/demo_seed/`.

**Interfaces — Produces:** `GET /v1/choice360/leaderboard?from&to` (board, effort, window); `GET /v1/choice360/rewind?agent&decision&run`; `GET /v1/choice360/echoes?agent&decision&run&limit`; `GET /v1/choice360/leaderboard/sessions`. Each needs `agent:manage`, the last a signed-in person.

- [x] **Step 1: Write the failing tests:** permissions, isolation, switched off, unknown decision (404), an ambiguous one, facts not readable (503), the city's two agents ranked apart and the payment rewound.
- [x] **Step 2:** Run. Expected: fail.
- [x] **Step 3:** Implement.
- [x] **Step 4:** Run. Expected: pass, within 2 seconds from Postgres. Commit: `feat: serve held work, rewind and echoes`

### Task 5: The screens

**Files:** Create `apps/aether-web/src/features/agent-leaderboard/`, `apps/aether-web/src/features/choice-360/afterwards.tsx`; modify `pages/explore/explore-page.tsx`, `pages/choice360/`, `features/agent-weather/`, `features/agent-city/`, the agent sessions page.

- [x] **Step 1: Write the failing tests:** ranked and not ranked with sample sizes; ranges drawn with a table; a shared rank; the effort table; rewind with the earliest fork marked and the words that nobody knows whether it would have worked; echoes; instructions in Agent Weather with "after", never "because"; loading, failure, empty and no permission.
- [x] **Step 2:** Run. Expected: fail.
- [x] **Step 3:** Implement: light, dark, phone, keyboard.
- [x] **Step 4:** Run with `npx tsc --noEmit -p .`. Expected: pass. Commit: `feat: draw held work, rewind and echoes`

### Task 6: Evidence

- [x] Walk the city in a browser; screenshots at desktop and phone width, light and dark.
- [x] Docs as in L5; `make docs-check`.
- [ ] One fresh review, one round of fixes, full verification.
