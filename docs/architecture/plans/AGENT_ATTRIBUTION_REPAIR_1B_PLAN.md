---
title: Repair 1b — Deletion and Silent Caps
slug: plans/agent-attribution-repair-1b-plan
section: architecture
visibility: I
audience: [dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Repair 1b — Deletion and Silent Caps

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Delete everything a delete promises to delete, read past fixed limits, and say so when a result is still partial.

**Architecture:** Each read either pages to the end or returns that it was cut short. No new store. The snapshot delete gets the operator route that the storage policy already claims exists.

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

1. **Snapshot deletion gets a real route,** for a signed-in admin of that tenant. The other choice is to correct the policy so that it promises nothing. Cost if wrong: one more route to maintain.
2. **Permission grants are read to the end, with no upper limit.** Stopping early can wrongly deny an action. Cost if wrong: an agent with many thousands of grants is slow to check, at most once a minute.
3. **The person's agent list stays at 25 but says how many there are.** Loading every agent's history at once would be slow.
4. **Partial sections still feed the risk job.** They do today under the wrong label. Dropping them would hide risk signals.

## Review Focus

- **Code that looks only for `available`:** the daily risk job reads the authority section only under that word, so relabeling alone would silence it. Task 3.
- **A grant added while pages are being read:** none is missed and none is counted twice. Task 2.
- **Grant times written with different offsets:** compared as moments, not as text. Task 2.
- **A legal hold on the tenant's snapshots:** deletion is refused with a reason. Task 1.
- **A cluster member that belongs to another tenant:** never returned. Task 5.

---

### Task 1: Delete every snapshot (R01, R02)

**Files:** Modify `services/api/intelligence/agent_behavior/snapshot_store.py`, `services/api/actions/agent/deployment_routes.py`, the comment in `config/storage_policies.yaml`. Test `services/api/tests/agent/test_agent_behavior_snapshots.py`, `test_deployment_routes.py`.

**Interfaces:** Produces `DELETE /v1/agent/agents/{agent_ref}/behavior/snapshots?before=` on the existing lineage router → `{deleted}`. `delete_by_agent` and `purge_before` keep their signatures.

- [ ] Tests:

```python
async def test_deleting_an_agents_snapshots_leaves_none():        # 250 stored → 250 deleted, 0 left
async def test_the_cutoff_removes_only_older_windows():           # 25 of 250
async def test_more_windows_than_one_read_allows_are_all_deleted():  # 5,001
async def test_another_agent_and_another_tenant_are_untouched():  # control
def test_only_a_signed_in_admin_may_delete(): ...
def test_a_legal_hold_refuses_the_delete(): ...
```

- [ ] Fix: collect every ID first, then delete. The read limit of `windows()` stays for screens.
- [ ] Commit: `fix: delete every stored behavior snapshot`

### Task 2: Read every grant (R03, R04)

**Files:** Modify `services/api/repositories/repos.py` (`DelegationRepository`), `services/api/actions/agent/agent360_provider.py` (its note about the fixed cap). Test `services/api/tests/unit/test_delegation_grant_reads.py` (new).

**Interfaces:** `history_for` and `active_for` keep their signatures.

- [ ] Tests:

```python
async def test_all_201_grants_are_in_the_history(): ...
async def test_the_201st_grant_still_permits_the_action():   # through the delegation engine
async def test_a_grant_repeated_across_pages_appears_once(): ...
async def test_an_offset_start_time_is_compared_as_a_moment():
    # starts_at 10:30+02:00 is active at 09:00Z
async def test_an_unreadable_end_time_is_not_active(): ...
async def test_revoked_and_expired_grants_stay_inactive():   # control
```

- [ ] Fix: page with `find_many(limit=200, offset=…)` until a short page, dropping repeated IDs. Compare times with `coerce_utc_lenient`.
- [ ] Commit: `fix: read every recorded grant before judging an action`

### Task 3: Say when a result is partial (R16, R17)

**Files:** Modify `services/api/intelligence/agent_behavior/read_models.py`, `scheduler.py`, `services/api/actions/agent/behavior_read_model.py`, and the web sections that show these states. Test `test_agent_behavior_read_models.py`, `test_agent_behavior_scheduler.py`, `test_principal_agents_builder.py`.

**Interfaces:** `build_principal_agents` adds `agents_total: int`; `source_truncated` is true when some were not loaded.

- [ ] Tests:

```python
def test_authority_risk_trust_and_value_are_partial_when_facts_were_cut(): ...
def test_complete_facts_stay_available():                        # control
async def test_the_26th_agent_is_counted_and_the_result_is_partial(): ...
async def test_exactly_25_agents_is_complete():                  # control
async def test_more_than_100_grants_are_read_for_a_person(): ...
async def test_a_partial_authority_section_still_reaches_the_risk_job(): ...
```

- [ ] Fix: one shared `partial` label for every section built from facts. The first grant read passes no `offset`, because the packaged check's stand-in accepts none. Search the API and web for other readers that expect only `available`.
- [ ] Commit: `fix: label results built from cut-short reads as partial`

### Task 4: Keep the evidence behind a linked edge (WO-16)

**Files:** Modify `services/api/journeys/campaign/attribution_graph.py:338`. Test `services/api/tests/unit/test_attribution_graph.py`.

The writer stores `evidence_refs`; the reader looks for `evidence_ids`.

- [ ] Tests: an edge written by the real projector keeps its references; an older edge with `evidence_ids` still shows them (control); references are not repeated when both exist.
- [ ] Commit: `fix: show the evidence behind linked graph edges`

### Task 5: Find every cluster member (G05)

**Files:** Modify `services/api/graph/cluster/routes.py`. Test `services/api/tests/graph/test_cluster_membership_reads.py` (new).

**Interfaces:** Responses add `partial: bool`.

- [ ] Tests:

```python
async def test_a_member_past_vertex_5000_is_returned(): ...
async def test_reading_members_makes_one_edge_read_not_one_per_vertex(): ...
async def test_members_linked_in_either_direction_are_returned():   # control
async def test_a_member_of_another_tenant_is_never_returned(): ...
async def test_a_cluster_past_vertex_5000_is_listed(): ...
```

- [ ] Fix: take member IDs from the cluster's own edges in both directions, then load only those, checking the tenant of each. List clusters by vertex type instead of filtering a tenant-wide page. First confirm that both graph backends return incoming edges for a cluster.
- [ ] Commit: `fix: find every cluster member without scanning the tenant`

### Task 6: Evidence

- [ ] Run the packaged checks. Expected: R01 to R04, R16, R17, G05 and the graph probe pass; no check that passed before fails.
- [ ] No stored result changes, because these repairs change reads and deletes only. Confirm this for the risk job by comparing one agent's assessment before and after.
- [ ] Update the program document, run `make docs-check` and `make verification-disposition BASE=<base> EXECUTE=1`, get one fresh review, push.
