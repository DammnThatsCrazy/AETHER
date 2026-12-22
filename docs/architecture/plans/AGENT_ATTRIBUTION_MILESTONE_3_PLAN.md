---
title: Flight Recorder — Milestone 3 Implementation Plan
slug: plans/agent-attribution-milestone-3-plan
section: architecture
visibility: I
audience: [dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Flight Recorder — Milestone 3 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show one imported coding session on a time ruler, in order, with every missing part drawn as missing.

**Architecture:** One pure reader turns a stored session row into a run: marks, attempts, decisions and gaps. One read-only route serves it to the person who imported the session. A new graph view draws it. Choice 360 (milestone 4) uses the same reader.

**Tech Stack:** Python, FastAPI and Pydantic; React and SVG. No new dependency.

**Spec:** [`AGENT_ATTRIBUTION_AND_CHOICE_PROGRAM.md`](AGENT_ATTRIBUTION_AND_CHOICE_PROGRAM.md), section "The behavior lenses and Choice 360".

## Global Constraints

- Development only. Uses the session import flag, which is off by default.
- The lens reads. It adds no write path, no stored ledger and nothing to the graph.
- Only the person who imported a session can open it. An API key or connected agent cannot.
- Unknown stays unknown. A missing part is a named gap, never an empty space.
- A refusal is `not permitted`, never a person's decision.
- An option known only from the agent's own report is marked `claimed`.
- Every view has an equivalent table and works by keyboard. Desktop first; a phone may show the table alone.
- Customers see the name "Flight Recorder". The screen-reader label says what it does.
- Commit to `development` only. Do not open a pull request into `main`.

## Decisions for the owner to check

1. **It opens inside the graph page, but sessions are not graph nodes.** The address is `/explore?view=flight&session=…`. Writing sessions into the graph would add a write path, which the design forbids. Cost if wrong: a person cannot reach a session by clicking a node.
2. **A decision is a fork, not every tool call.** It is a reported switch or giving up, a failed call, or a denied permission, with what the same agent did next. Cost if wrong: a choice that went smoothly is on the ruler but cannot be opened as a decision.
3. **Acceptance and reopening are shown as `not recorded`.** A session file ends before anyone accepts the work. Adding pull request results needs GitHub records and comes later. Cost if wrong: the ruler's right-hand end stays empty until then.
4. **D1, connected tool names:** record names from a known list and turn the rest into `other`. Saved sessions keep the names they already have. Cost if wrong: less detail about uncommon tools.
5. **D2, telling contributors:** a notice in the contributor guide and at session start, with the off switch.
6. **D3, importing again:** allowed after your own delete, blocked after an erasure request. Blocking keeps one hashed session ID with no other detail.
7. **D4, limits and leavers:** 500 saved sessions per person; a leaver's sessions are deleted when their access ends.
8. **C3 and C4:** every run says "Reported by this person's file, not verified", and a `status` command shows whether recording works.

C2 (naming a mission in the file) and C5 (the operator agent's own record) wait until an operator agent runs. Neither changes this screen.

## Left for later

- Explaining a decision, fingerprints and alerts: milestone 4.
- Pull request results after the session ends, and the count of sessions never imported.
- Runs from other sources, such as the agent city.

## Review Focus

- **A session with 20,000 events:** the page opens in under two seconds and stays usable. Tasks 2 and 4.
- **Two helper agents working at once:** each has its own lane, and one's next step is never read as the other's. Task 2.
- **A computer clock that moved backwards:** file order wins, and the affected stretch is marked. Task 2.
- **Then and now, for a time before the first import:** it says that Aether knew nothing yet. Task 2.
- **The session is deleted or expires while the page is open:** the page says so and stops showing it. Task 4.

## The run

`read_run` returns one JSON object. `basis` is `observed` or `claimed`.

| Field | Value |
| --- | --- |
| `session_ref`, `repository`, `agent_product`, `environment` | From the record |
| `started_at`, `last_event_at`, `ended` | From the events shown |
| `lanes` | `[{lane, label}]`: `main`, then one per helper agent in order of appearance |
| `marks` | `[{seq, at, lane, kind, basis, call_ref, label, end_seq, state}]` in file order |
| `attempts` | One per call: `{call_ref, lane, tool, programs, start_seq, end_seq, state, duration_ms}`; `state` is `finished`, `failed`, `not_permitted` or `no_result` |
| `decisions` | `[{decision_ref, seq, lane, trigger, next_seq}]`; `trigger` is `switched`, `gave_up`, `failed` or `not_permitted` |
| `gaps` | `[{kind, count, from_seq, to_seq}]`; both positions are null when unknown |
| `knowledge` | `{as_of, arrivals, known_events, total_events}` |

`decision_ref` is `<session_ref>-<seq>`. A later file only adds events at the end, so it never changes.

## File Structure

| File | Responsibility |
| --- | --- |
| `services/api/intelligence/agent_choice/runs.py` | `read_run`: pure, no storage |
| `services/api/actions/agent_sessions/{store,routes,contract}.py` | Run route, limits, erasure block |
| `services/api/shared/agent_sessions/vocabulary.json` | Known connected tools |
| `scripts/agent_sessions/recorder.py` | Known tool names, notice, `status` |
| `packages/shared/contracts/lens-registry.json` | The `flight_recorder` lens |
| `apps/aether-web/src/features/flight-recorder/` | Data hook, ruler, table |
| `apps/aether-web/src/pages/explore/explore-page.tsx` | `view=flight` |

---

### Task 1: Settle what recording keeps

**Files:** Modify `vocabulary.json`, `recorder.py`, `contract.py`, `store.py`, `services/api/governance/consent/erasure_planes.py`, `CONTRIBUTING.md`. Test `tests/unit/test_agent_session_recorder.py`, `services/api/tests/agent_sessions/`.

**Interfaces:**
- Produces: `recorder.py status`, `AgentSessionStore.delete_for_person(tenant_id, person_id) -> int`, exceptions `ImportBlocked` and `TooManySessions`, refusal codes `import_blocked` (409) and `too_many_sessions` (409).

- [ ] **Step 1: Write the failing tests**

```python
def test_an_unlisted_connected_tool_is_recorded_as_other():
    assert recorded_tool("mcp__client-acme__lookup") == "other"
def test_a_listed_connected_tool_keeps_its_name(): ...
def test_an_older_file_with_a_connected_tool_name_still_imports(): ...
def test_session_start_tells_the_person_and_names_the_off_switch():
    assert "AETHER_SESSION_RECORDING=off" in reply["systemMessage"]
def test_status_reports_last_session_skips_and_failures(): ...
def test_status_with_no_recordings_says_nothing_was_recorded(): ...
async def test_a_person_can_import_again_after_their_own_delete(): ...
async def test_an_erased_session_cannot_be_imported_again():        # ImportBlocked
async def test_the_erasure_block_holds_no_person_or_repository():   # row keys == {"id", "tenant_id", "created_at"}
async def test_the_501st_session_is_refused_and_replacing_one_is_not(): ...
async def test_ending_access_deletes_only_that_persons_sessions(): ...
async def test_a_legal_hold_keeps_a_leavers_sessions(): ...
```

- [ ] **Step 2:** Run both suites. Expected: the new tests fail, the rest pass.
- [ ] **Step 3:** Implement. This repository names no tool servers of its own, so the known list starts with widely used public ones (GitHub, Figma, Slack, Google Drive, Playwright), matched on the server name; the tool part becomes `other` unless listed too. `status` prints text and exits 0. Call `delete_for_person` where a member's access is ended.
- [ ] **Step 4:** Run both suites. Expected: all pass; median hook time stays under 100 ms.
- [ ] **Step 5:** Commit: `feat: settle what session recording keeps and for how long`

### Task 2: Read one session as a run

**Files:** Create `services/api/intelligence/agent_choice/{__init__,runs}.py`. Test `services/api/tests/agent_sessions/test_runs.py`.

**Interfaces:**
- Consumes: a stored row's `record` and `arrivals` (`{at, events}`).
- Produces: `read_run(row: dict, *, as_of: datetime | None = None) -> dict`, in the shape above.

- [ ] **Step 1: Write the failing tests**

```python
def test_marks_keep_file_order_and_name_their_lane(): ...
def test_a_failed_call_is_a_decision_with_the_same_agents_next_call():
    assert run["decisions"][0] == {"decision_ref": f"{REF}-4", "seq": 4, "lane": "main",
                                   "trigger": "failed", "next_seq": 7}   # 5 and 6 are a helper's
def test_a_failed_call_then_a_reported_switch_is_one_decision(): ...
def test_a_refusal_is_not_permitted_and_names_no_person(): ...
def test_a_call_without_a_result_ends_as_no_result_with_a_positioned_gap(): ...
def test_a_stored_gap_without_a_place_has_null_positions(): ...
def test_acceptance_and_reopening_are_always_named_gaps():
    assert {"acceptance_not_recorded", "reopening_not_recorded"} <= {g["kind"] for g in run["gaps"]}
def test_an_earlier_moment_shows_only_events_that_had_arrived(): ...
def test_a_moment_before_the_first_import_knows_nothing():
    assert run["marks"] == [] and run["knowledge"]["known_events"] == 0
def test_a_clock_that_moves_back_keeps_file_order_and_is_marked():   # gap kind "clock_moved_back"
def test_twenty_thousand_events_read_in_under_one_second(): ...
def test_a_longer_file_keeps_every_earlier_decision_ref(): ...
```

- [ ] **Step 2:** Run. Expected: import error.
- [ ] **Step 3:** Implement in one pass over the events, with per-lane state. For an earlier moment, use the last arrival at or before it and keep that many events. The gaps known then were not kept, so add the gap `gaps_at_that_time_not_kept`.
- [ ] **Step 4:** Run. Expected: pass.
- [ ] **Step 5:** Commit: `feat: read an imported session as one ordered run`

### Task 3: Serve the run and register the lens

**Files:** Modify `services/api/actions/agent_sessions/routes.py`, `packages/shared/contracts/lens-registry.json`, `services/api/tests/unit/test_projection_engine_lens.py`. Generated files change through `scripts/generate_platform_contracts.py`. Test `services/api/tests/agent_sessions/test_routes.py`.

**Interfaces:**
- Consumes: `read_run`, `AgentSessionStore.get`.
- Produces: `GET /v1/agent-sessions/{session_ref}/run?as_of=` → `{run, trust: "reported_not_verified"}`; lens `flight_recorder`.

- [ ] **Step 1: Write the failing tests**

```python
def test_the_importer_reads_their_run(): ...
@pytest.mark.parametrize("caller", ["another_person", "another_tenant"])
def test_anyone_else_gets_not_found(caller): ...
@pytest.mark.parametrize("caller", ["api_key", "connected_agent"])
def test_a_key_or_agent_is_refused(caller): ...            # 403 person_required
def test_an_unreadable_moment_is_refused(): ...            # 422
def test_an_expired_session_is_not_found(): ...
def test_reading_a_run_writes_nothing(): ...
```

The lens test changes from 32 to 33 and asserts `flight_recorder`: kind `overlay`, base `standard`, domain `execution`, subjects `agent` and `episode`, modes `window` and `as_of`.

- [ ] **Step 2:** Run. Expected: 404s and a count mismatch.
- [ ] **Step 3:** Implement, then regenerate the contracts.
- [ ] **Step 4:** Run the suites and `python scripts/validate_contracts.py`. Expected: pass.
- [ ] **Step 5:** Commit: `feat: serve a session run and register the Flight Recorder lens`

### Task 4: Draw it

**Files:** Create `apps/aether-web/src/features/flight-recorder/{index.ts,api.ts,use-run.ts,time-ruler.tsx,run-table.tsx,flight-recorder.tsx}` with tests beside them. Modify `explore-page.tsx`, `apps/aether-web/src/pages/imports/agent-sessions-page.tsx`.

**Interfaces:**
- Consumes: the run route.
- Produces: `<FlightRecorder sessionRef onOpenDecision={(decisionRef: string) => void} />`; an "Open" action on each saved session.

- [ ] **Step 1: Write the failing tests**

```ts
it('draws marks at their time and lanes in order')
it('draws a gap with a place as a break, and lists a gap without one beside the ruler')
it('shows the same facts in the table as on the ruler')
it('moves between marks with the arrow keys and opens a decision with Enter')
it('marks what only the agent reported as claimed')
it('says the run is reported and not verified')
it('groups crowded marks with an exact count and shows each one when zoomed in')
it('replays an earlier moment and says how many events were known then')
it('says the session is no longer available when it is deleted')
it('asks for a session when the address names none')
```

- [ ] **Step 2:** Run `npx vitest run src/features/flight-recorder` in `apps/aether-web`. Expected: fail.
- [ ] **Step 3:** Implement as SVG with thin lines, exact times from `formatInstant`, and theme tokens for color. State is never shown by color alone. At most 400 drawn marks at a time; the table is paged like the session page's. Until milestone 4, opening a decision selects it in the table.
- [ ] **Step 4:** Run the tests, type check and lint. Expected: pass.
- [ ] **Step 5:** Walk through it in a real browser with a long, a short and a cut-off session: keyboard only, at 200% zoom, in light and dark. Save screenshots for the review.
- [ ] **Step 6:** Commit: `feat(web): add Flight Recorder to the graph page`

### Task 5: Evidence and third review stop

- [ ] Compare ten decisions on screen with the raw session file. Every difference is a bug.
- [ ] Update the program document with what was built and what is still missing.
- [ ] Run `make docs-check` and `make verification-disposition BASE=<base> EXECUTE=1`; report every check that could not run.
- [ ] Get one fresh review of the whole change, fix what matters, push, and stop for the owner.
