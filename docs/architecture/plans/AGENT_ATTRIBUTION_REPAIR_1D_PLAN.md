---
title: Repair 1d — Measurement
slug: plans/agent-attribution-repair-1d-plan
section: architecture
visibility: I
audience: [dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Repair 1d — Measurement

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stop measurements from changing when unrelated records are added or the same records arrive in another order, and reach every agent each day.

**Architecture:** Small fixes inside the existing calculations, plus one saved position for the daily job.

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

1. **Remove `contagion` rather than repair it.** Nothing in the product calls it, and the program says that repairing an unused helper is not a goal. Its two checks (G02, G03) are then withdrawn, so 21 of the 23 checks remain. Cost if wrong: it is rebuilt when a screen needs it.
2. **Belonging to a cluster no longer counts as a human-to-human interaction.** It is a calculated grouping. Human-to-human counts will drop. Cost if wrong: someone comparing with older counts sees a fall that is a correction.
3. **Saved propagation runs are marked out of date, not rewritten.** They stay readable, with a recompute action that already exists.

## Review Focus

- **The job stops halfway through a pass:** the next start continues with the agents it had not reached. Task 4.
- **Two copies of the job running:** neither moves the saved position backward. Task 4.
- **An agent removed while it is the saved position:** the job continues from its place instead of restarting. Task 4.
- **An exposure that ends before the window starts, or has no time:** it does not count, or stays unknown. Task 1.
- **Screens that filter the graph to human-to-human:** cluster links must still be reachable. Task 3.

---

### Task 1: Make spread measurements stable (R11, R12, R13)

**Files:** Modify `services/api/intelligence/propagation/engine.py`, `contracts.py`, `runs.py`. Test `services/api/tests/propagation/`.

**Interfaces:** `ALGORITHM_VERSION` becomes `1.1.0`. A saved run from an older version adds the stale reason `algorithm_changed`.

- [x] Tests:

```python
def test_an_unrelated_exposure_leaves_the_radius_unknown():   # None before and after
def test_an_exposure_after_the_window_is_not_in_the_baseline():
    # 24 hours later with a one-hour window → exposed == 0
def test_an_exposure_exactly_at_the_window_edge_counts(): ...
def test_the_earliest_exposure_is_chosen_across_time_offsets():
    # 01:10+01:00 is before 00:20Z
def test_input_order_changes_nothing(): ...
def test_a_related_exposure_still_gives_a_radius():           # control
async def test_a_run_saved_by_the_old_version_is_out_of_date(): ...
```

- [x] Fix: exposure is known for an episode only when an exposure starts from one of its adopters or reaches one. The baseline uses the same time window as the adopters. Sort exposures by parsed time.
- [x] Commit: `fix: keep spread measurements stable`

### Task 2: Remove the unused contagion helper (G02, G03)

**Files:** Modify `services/api/intelligence/agent_behavior/population.py`, `services/api/tests/agent/test_agent_behavior_advanced.py`, and docs that name it.

- [x] Search again for callers, including names built at run time. Stop and report if there is one.
- [x] Remove the function and its test. Leave the separate social and risk features that also use the word.
- [x] Commit: `chore: remove the unused contagion helper`

### Task 3: Stop counting cluster membership as contact (G04)

**Files:** Modify `services/api/shared/graph/relationship_layers.py`. Test `services/api/tests/graph/`.

- [x] Tests: a cluster link is not in the human-to-human count; a real human-to-human link still is (control); the cluster page and a person's own graph still show the link.
- [x] Fix: classify `MEMBER_OF_CLUSTER` as `EXCLUDED`. Check every reader of the layer, including campaign attribution and agent routes.
- [x] Commit: `fix: stop counting cluster membership as human contact`

### Task 4: Reach every agent after a restart (WO-88)

**Files:** Modify `services/api/intelligence/agent_behavior/scheduler.py`, `services/api/repositories/repos.py`, `config/storage_policies.yaml`; add a migration if the repository needs a table. Test `test_agent_behavior_scheduler.py`.

**Interfaces:** Produces `BehaviorRotationRepository.position() -> tuple[str, str] | None` and `advance(expected, new) -> bool`. `PassReport` adds `agents_total` and `agents_not_reached`.

- [x] Tests:

```python
async def test_a_restart_continues_after_the_last_finished_agent(): ...
async def test_2001_agents_are_all_reached_in_five_passes_with_a_restart_each_time(): ...
async def test_a_pass_that_stops_halfway_repeats_none_and_skips_none(): ...
async def test_a_second_job_cannot_move_the_position_back(): ...
async def test_a_removed_agent_does_not_restart_the_rotation(): ...
async def test_the_report_says_how_many_agents_were_not_reached(): ...
async def test_one_failing_agent_does_not_stop_the_position(): ...
def test_tenants_still_take_turns():      # control
```

- [x] Fix: save the position after each agent finishes, only if it is still the one that was read. Order agents the same way every time, so a removed one still has a place. Four passes of 500 reach 2,000 agents a day; above that, the report says who was missed. Raising the size is a separate choice.
- [x] Commit: `fix: continue the daily behavior job after a restart`

### Task 5: Recompute and evidence (WO-81)

- [x] On local synthetic data, recompute saved propagation runs and graph counts, and record before and after. Write the steps for other environments; running them there needs a separate go-ahead.
- [x] Run the packaged checks. Expected: R11 to R13, G04 and the capacity model pass; G02 and G03 are recorded as withdrawn; no check that passed before fails.
- [ ] Update the program document, run `make docs-check` and `make verification-disposition BASE=<base> EXECUTE=1`, get one fresh review, push.
