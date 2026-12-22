---
title: Choice 360 — Milestone 4 Implementation Plan
slug: plans/agent-attribution-milestone-4-plan
section: architecture
visibility: I
audience: [dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Choice 360 — Milestone 4 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Explain one agent decision: who asked, what was available and allowed, what was chosen, tried and replaced, and what is not known.

**Architecture:** One decision contract with two readers: imported sessions (through milestone 3's `read_run`) and tracked agents (through the existing decision envelope). Choice 360 becomes the 19th product surface over that contract. Web, API and connected agents all receive the same answer.

**Tech Stack:** Python, FastAPI and Pydantic; React. No new dependency.

**Spec:** [`AGENT_ATTRIBUTION_AND_CHOICE_PROGRAM.md`](AGENT_ATTRIBUTION_AND_CHOICE_PROGRAM.md), section "The behavior lenses and Choice 360".

**Starts after:** the owner has reviewed milestone 3. Its interface names are used here and must be checked first.

## Global Constraints

- Development only. The surface has its own flag, off by default.
- It reads. No stored decision ledger, no write path from the surface.
- The name `decision_records` belongs to Aether's own recommendations and is not reused.
- Availability, permission, recommendation, selection, attempt, replacement and fulfillment are separate facts. One is never used to fill in another.
- A forced default is never a choice. A retry is never a substitution. A refusal is `not permitted`.
- An agent's stated reason is its claim, marked supported, contradicted or unproven.
- "Work only" is the only people setting in this milestone, and the server applies it.
- Fingerprints are never computed for a person.
- Alerts report what happened and never block anything. Inside Aether only.
- Aether web only, desktop first; every view has an equivalent table and works by keyboard.
- Commit to `development` only. Do not open a pull request into `main`.

## Decisions for the owner to check

1. **Connected agents can read decisions of tracked agents, but never your imported sessions.** Milestone 2 made those visible only to the person who imported them, and this keeps that promise. Cost if wrong: your own coding agent cannot ask Aether why an earlier session switched tools.
2. **"Accepted work was reopened" covers work-evidence cases only.** Coding sessions do not record acceptance. Cost if wrong: no such alert for coding work yet.
3. **A coding session never proves that an agent chose freely.** Its file does not list every tool the agent could see, so availability is always partial and these decisions never enter a selection rate.
4. **Only two stated reasons can be checked from a session file:** `failed` and `not_permitted`. The rest, such as `slow` or `cost`, stay unproven. Cost if wrong: many reasons read "unproven".
5. **The trust check comes after this milestone.** You compare 30 decisions with the raw record. One wrong claim fails, and L2 does not start.

## Left for later

- The Groups and Full people settings, sealed case files and the agent city (L2).
- Ghost Market, Agent Weather and Parallel Worlds (L3 to L5).
- Money on this screen, until repair 1c has landed. Email and phone alerts.

## Review Focus

- **Two helpers active when the agent reports a switch:** the report does not say which one switched, so the reason is unproven. Task 1.
- **A decision ID reused by two runs:** the page asks which run and never merges them. Task 2.
- **A viewer who may see the agent but not the person who asked:** the person is withheld and marked as withheld, not unknown. Task 3.
- **The same switch reported again when a longer file is imported:** it counts once toward the alert. Task 5.
- **A link to a decision whose session was deleted or expired:** the page says it is no longer available. Task 4.

## The decision

| Field | Value |
| --- | --- |
| `decision_ref`, `source` | `source` is `session` or `tracked_agent` |
| `asked_by` | Chain of `{kind, ref, state}`; `state` is `known`, `withheld` or `unknown` |
| `facts` | Exactly `available, permitted, recommended, selected, attempted, replaced, fulfilled`, each `{state, options, evidence}`; `state` is `observed`, `claimed`, `partial`, `not_recorded` or `unknown` |
| `options` | One per option: name, how it is known, and its result |
| `reason` | `{category, verdict, evidence}` or null; `verdict` is `supported`, `contradicted` or `unproven` |
| `result` | `{state, tests, pull_request}`; whether it held is `not_recorded` for sessions |
| `gaps`, `evidence_count` | `{present, expected}` |
| `fingerprint` | `{version, options, retries, switches, reversals}` |

## File Structure

| File | Responsibility |
| --- | --- |
| `services/api/intelligence/agent_choice/decisions.py` | Contract, both readers, reason check, fingerprint |
| `services/api/intelligence/agent_choice/choice360_provider.py` | The product surface |
| `services/api/intelligence/agent_choice/routes.py` | `/v1/choice360/decisions` |
| `services/api/intelligence/agent_choice/alerts.py` | The three signals |
| `docs/reference/source-of-truth/AETHER_360_BACKEND_SINGLE_SOURCE_OF_TRUTH.md` | Section 11.19 |
| `packages/shared/contracts/intelligence-projection-registry.json` | Projection and surface entries |
| `packages/access-kit/src/experience360-catalog.mjs` | Catalog for connected agents |
| `apps/aether-web/src/features/choice360/`, `apps/aether-web/src/pages/choice360/` | Panel and page |

---

### Task 1: Explain a session decision

**Files:** Create `decisions.py`. Test `services/api/tests/agent_sessions/test_decisions.py`.

**Interfaces:**
- Consumes: `read_run(row, *, as_of=None) -> dict`.
- Produces: `session_decision(run: dict, decision_ref: str) -> dict | None`, `fingerprint(decision: dict) -> dict`.

- [ ] **Step 1: Write the failing tests**

```python
def test_what_was_available_is_partial_and_never_complete(): ...
def test_a_considered_tool_that_was_never_tried_is_claimed_and_not_attempted(): ...
def test_trying_the_same_tool_again_is_a_retry_not_a_replacement(): ...
def test_a_different_tool_after_a_failure_without_a_report_is_the_next_attempt_not_a_switch(): ...
def test_a_reported_switch_names_what_replaced_it(): ...
def test_a_denied_call_is_not_permitted_and_names_no_person(): ...
@pytest.mark.parametrize("reason, before, verdict", [
    ("failed", "failed", "supported"), ("failed", "finished", "contradicted"),
    ("not_permitted", "not_permitted", "supported"), ("not_permitted", "finished", "contradicted"),
    ("slow", "finished", "unproven"), ("cost", "failed", "unproven"),
])
def test_a_stated_reason_is_checked_against_the_record(reason, before, verdict): ...
def test_a_reason_is_unproven_when_two_agents_were_active(): ...
def test_whether_the_work_held_is_not_recorded(): ...
def test_the_same_shape_gives_the_same_fingerprint_and_names_change_nothing(): ...
```

`before` is the state of the reporting agent's last call.

- [ ] **Step 2:** Run. Expected: import error.
- [ ] **Step 3:** Implement as pure functions.
- [ ] **Step 4:** Run. Expected: pass.
- [ ] **Step 5:** Commit: `feat: explain one session decision without filling gaps`

### Task 2: Explain a tracked agent's decision the same way

**Files:** Modify `decisions.py`. Test `services/api/tests/agent/test_choice_decisions.py`.

**Interfaces:**
- Consumes: `decision_detail(facts, decision_id, *, grants, agent_ref, run_id, deployment_id)` in `agent_behavior/read_models.py`.
- Produces: `tracked_decision(detail: dict) -> dict`. An ambiguous detail returns `{state: "ambiguous", candidates}`.

- [ ] **Step 1: Write the failing tests**

```python
def test_both_readers_return_the_same_fields():
    assert set(tracked) == set(from_session)
def test_a_reused_decision_id_lists_the_runs_and_explains_none(): ...
def test_an_option_the_policy_blocked_is_available_and_not_permitted(): ...
def test_one_eligible_option_is_not_called_a_free_choice(): ...
def test_another_persons_task_leaves_the_decision_unchanged(): ...
def test_unknown_eligibility_stays_unknown(): ...
```

- [ ] **Step 2:** Run. Expected: fail.
- [ ] **Step 3:** Implement as a mapping. Do not recompute anything the envelope already decided.
- [ ] **Step 4:** Run with `services/api/tests/agent`. Expected: pass.
- [ ] **Step 5:** Commit: `feat: explain tracked and session decisions in one shape`

### Task 3: Make it the 19th surface

**Files:** Modify the source-of-truth document, the projection registry, `services/api/dependencies/projection_plane.py`, `scripts/lib/intelligence_projection_validation.py`, `tests/unit/test_product_360_surface_catalog.py`, `services/api/tests/unit/test_projection_plane_boot_wiring.py`, the Access Kit catalog, and the docs that say 18. Create `choice360_provider.py`, `routes.py`. Test `services/api/tests/unit/test_choice360_provider.py`.

**Interfaces:**
- Produces: surface and projection `choice360`, subject kind `decision`; `GET /v1/choice360/decisions/{decision_ref}?agent=&run=&as_of=`.

Section 11.19 lists these slots: `request`, `available`, `permitted`, `recommended`, `selected`, `attempted`, `replaced`, `fulfilled`, `evidence_trace`.

- [ ] **Step 1: Write the failing tests:** both counts become 19, and:

```python
def test_a_person_reads_a_decision_from_their_own_session(): ...
def test_another_person_gets_not_found_for_it(): ...
def test_a_connected_agent_reads_a_tracked_decision_and_never_a_session(): ...
def test_asked_by_is_withheld_without_permission_to_see_that_person(): ...
def test_work_only_is_applied_before_anything_is_counted(): ...
def test_with_the_flag_off_the_route_and_the_surface_are_absent(): ...
def test_no_response_uses_the_name_decision_records(): ...
```

- [ ] **Step 2:** Run. Expected: fail.
- [ ] **Step 3:** Write section 11.19, then the registry entries, then update the recorded document digest. Regenerate; never edit a generated file. Follow `workflow360` for every place a surface is registered.
- [ ] **Step 4:** Run the listed tests, the Access Kit tests, `python scripts/validate_contracts.py` and `make docs-check`. Expected: pass.
- [ ] **Step 5:** Commit: `feat: add Choice 360 as the 19th product surface`

### Task 4: Draw it

**Files:** Create the web feature and page. Modify `flight-recorder.tsx`, `explore-page.tsx`, `apps/aether-web/src/app/router.tsx`.

**Interfaces:**
- Produces: `<Choice360 decisionRef />`, used by the side panel and by `/choice360/:decisionRef`.

- [ ] **Step 1: Write the failing tests**

```ts
it('opens on the whole timeline with nothing singled out')
it('shows the options table one step away')
it('slides out beside Flight Recorder and returns focus when closed')
it('shows the same decision on its own page')
it('shows each of the seven facts, including those not recorded')
it('labels a claimed option and an unproven reason in words')
it('shows withheld and unknown differently')
it('asks which run when a decision ID was reused')
it('compares what was known then with what is known now')
it('says a decision is no longer available when its session is gone')
```

- [ ] **Step 2:** Run. Expected: fail.
- [ ] **Step 3:** Implement with the milestone 3 ruler. The fingerprint is a small SVG with a text label.
- [ ] **Step 4:** Run tests, type check and lint. Expected: pass.
- [ ] **Step 5:** Walk through it by keyboard, at 200% zoom, in light and dark. Save screenshots.
- [ ] **Step 6:** Commit: `feat(web): add Choice 360`

### Task 5: Three live alerts

**Files:** Create `alerts.py`. Test `services/api/tests/agent/test_choice_alerts.py`.

**Interfaces:**
- Consumes: the existing in-app notification service, `check_action` results, work-evidence case events, `fork_reported` events.
- Produces: `choice_alerts(...) -> list[dict]` with `{kind, dedupe_key, evidence, unknown}`; kinds `work_reopened`, `outside_permission`, `repeated_switch`.

- [ ] **Step 1: Write the failing tests**

```python
def test_reopening_an_accepted_case_alerts_once(): ...
def test_only_outside_alerts_and_unknown_does_not(): ...
def test_the_third_same_switch_in_seven_days_alerts(): ...
def test_two_switches_or_three_over_eight_days_do_not(): ...
def test_importing_a_longer_file_does_not_count_a_switch_twice(): ...
def test_a_session_alert_reaches_only_its_importer(): ...
def test_every_alert_links_to_evidence_and_says_what_is_unknown(): ...
def test_nothing_leaves_aether():            # no email, phone or webhook
def test_a_failed_alert_does_not_fail_the_import(): ...
```

- [ ] **Step 2:** Run. Expected: fail.
- [ ] **Step 3:** Implement. The same switch means the same pair of tools, by the same person's sessions. When the first tool of the pair is unclear, it is not counted.
- [ ] **Step 4:** Run. Expected: pass.
- [ ] **Step 5:** Commit: `feat: add three in-app alerts about agent choices`

### Task 6: Trust check and fourth review stop

**Files:** Create `scripts/agent_sessions/trust_check.py`. Test `tests/unit/test_agent_choice_trust_check.py`.

- [ ] Write a failing test, then a command that prints 30 decisions as pairs: what Choice 360 says, and the raw events it came from. It takes hard cases first (contradicted, claimed, refused, two helpers, cut off), says so when there are fewer than 30, and accepts a list of decisions already seen.
- [ ] Check the pairs yourself first and fix what is wrong.
- [ ] Update the program document. Run `make docs-check` and `make verification-disposition BASE=<base> EXECUTE=1`; report every check that could not run.
- [ ] Get one fresh review of the whole change, fix what matters, push, and give the owner the 30 decisions. Stop there.
