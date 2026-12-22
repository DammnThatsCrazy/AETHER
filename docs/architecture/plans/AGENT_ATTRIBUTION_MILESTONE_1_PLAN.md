---
title: Whose Work Is It — Milestone 1 Implementation Plan
slug: plans/agent-attribution-milestone-1-plan
section: architecture
visibility: I
audience: [dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Whose Work Is It — Milestone 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the broken baseline tests trustworthy, then stop Aether from showing one person another person's agent work.

**Architecture:** One new pure rule decides whether a registered task belongs to one person, using recorded grants. The shared timeline builder applies it before it reads any task detail, so every consumer inherits it. The other four repairs apply the same idea, evidence joins through this grant and this task, to narrow requests, responsibility, influence and permission reports.

**Tech Stack:** Python, FastAPI, Pydantic, pytest. No new dependency, no migration, no web change.

**Spec:** [`AGENT_ATTRIBUTION_AND_CHOICE_PROGRAM.md`](AGENT_ATTRIBUTION_AND_CHOICE_PROGRAM.md), Phase 0 and PR 1a.

## Global Constraints

- Development only. No staging, production, live payment or mobile action.
- Aether observes. No repair may block, authorize or change an agent's action.
- A task that cannot be tied to one person appears on no personal timeline. The count of such tasks never includes tasks known to belong to someone else.
- Unknown stays unknown: a missing value is never turned into `inside`, zero or a guess.
- Never skip, quarantine or weaken a test or validator to get green. Never hand-edit `docs/_generated/`.
- Review each source-linked doc before running `make docs-generate-changed` on it.
- Commit to `development` only. Do not open a pull request into `main`.
- Test commands use the API test environment. Run independent files in parallel.

## What counts as proof (reviewed by the owner, 22 December 2026)

A registered task carries `declared_principal_ref`, the person the agent *says*
it worked for. Nothing checks it. This plan ties a task to a person in two ways
only:

1. **Cited grant.** The task cites a grant that this person made to this agent
   and that was active when the task was issued. This needs a new optional
   `delegation_id` when a task is registered.
2. **Only one person it could be.** The task cites no grant, exactly one person
   had an active grant to this agent at that time, the lineage record for that
   person is `verified`, and the task does not name anyone else.

A cited grant may have been recorded by someone other than the person. The owner
decided on 22 December 2026 to show such a task and label it, so every row on a
personal timeline carries `principal_basis`: `cited_grant_made_by_person`,
`cited_grant_recorded_by_another` or `only_person_with_a_grant`.

A task whose declared person is someone else with a grant to the agent is that
person's: it is neither shown nor counted. A declared name that matches nobody's
grant, such as an email, is unassigned.

The grant must also have been recorded by the time the task was issued, so nobody
can claim earlier work by writing an earlier start date. When another agent made
a grant, the person behind it is unknown, so rule 2 does not apply. Records linked
to a task the person is not shown are left out too.

Everything else is unassigned. Existing tasks of agents shared by several people
cite no grant, so they leave personal timelines and are counted instead. They
remain on the agent's own timeline.

## Review Focus

- **Someone grants themselves access to another person's agent:** they must not collect its work. Task 2.
- **A grant ends or is revoked while a task runs:** the time the task was issued decides. Task 2.
- **More than 200 grants, or grants that cannot be read:** the owner is unknown, never the one person who happened to be read. Task 3.
- **Tasks registered before `delegation_id` existed:** they still load, and follow rule 2. Task 3.
- **A gap or error message that names a hidden task:** withheld tasks appear only as a number. Task 3.

## File Structure

| File | Responsibility |
| --- | --- |
| `services/api/actions/agent_attribution/principal_tie.py` (new) | The proof rule. Pure, no reads |
| `services/api/actions/agent_attribution/timeline.py`, `reads.py` | Apply the rule before detail is read; load grants |
| `services/api/actions/agent_correlation/{routes,service,mcp_server}.py` | Accept and store `delegation_id` |
| `services/api/shared/intelligence_projections/frame_runtime.py` | Authorize the timeline slot on its own |
| `services/api/intelligence/agent_behavior/{responsibility,dynamics,read_models}.py` | Task-scoped parents; subject-scoped influence |
| `services/api/actions/delegation/authority_boundary.py` | Keep the cited grant; report missing evidence |
| `config/test_suites.yaml`, `scripts/validate_test_file_ownership.py` | Make the baseline suites visible to CI |

---

### Task 1: A baseline that fails when it should

**Files:**
- Modify: `tests/chaos/test_certification_readiness.py`, `tests/unit/test_staging_identity_runtime_flags.py`, `tests/integration/test_backend_e2e.py`
- Modify: `config/test_suites.yaml`, `config/unowned_test_files.txt`, `scripts/validate_test_file_ownership.py`
- Test: `tests/unit/test_validate_test_file_ownership.py`

**Interfaces:** Produces the CI suite id `root-baseline-contracts`.

- [ ] **Step 1: Confirm the starting point.** Run the three files. Expected: 3 failed, 4 errors.
- [ ] **Step 2: Derivatives scope is eight.** In `test_certification_readiness.py` set `total`, `first_release` and `by_state["credential_waiting"]` to `32` and `by_domain["derivatives"]` to `8`. Name Kalshi, Bybit and Coinbase futures in the comment. Leave the `credential_waiting` assertions as they are.
- [ ] **Step 3: Staging flags.** The manifest now carries flags beyond identity, so equality is the wrong claim. A subset check against the same file could never fail, so name the flags in the test. Replace the first test and delete `_manifest_identity_block`:

```python
REQUIRED_IDENTITY_FLAGS = frozenset({...})  # the 40 flags _manifest_identity_block() returns today, by name

def test_every_required_identity_flag_is_in_the_task_environment():
    assert REQUIRED_IDENTITY_FLAGS <= set(_manifest_task_environment())

def test_task_environment_has_no_duplicates():
    flags = _manifest_task_environment()
    assert len(flags) == len(set(flags))
```

- [ ] **Step 4: Prove it can fail.** Remove `IDENTITY_SPLIT_ENABLED` from the YAML, see the first test fail, restore it.
- [ ] **Step 5: Campaign isolation.** `journeys.campaign.routes._repo` no longer exists. Remove the obsolete `setup` fixture and rewrite the isolation test against the current repository:

```python
repo = CampaignRegistryRepository()
created = await repo.create("tenant-A", "Test", channel="email")
assert await repo.get_by_id("tenant-A", created["campaign_id"]) is not None
assert await repo.get_by_id("tenant-B", created["campaign_id"]) is None
```

- [ ] **Step 6: Put the files in PR CI.** Add suite `root-baseline-contracts` (lane `pr`, `environments` including `ci`, `skip_policy: never`, `release_class: pr_gate`) whose runner names the three files. Remove `test_staging_identity_runtime_flags.py` from the unowned list.
- [ ] **Step 7: Close the blind spot.** The ownership validator never looks in `tests/integration` or `tests/chaos`, which is why these failures were invisible. Write `test_integration_and_chaos_roots_are_checked` asserting both are in `TEST_ROOTS`, see it fail, then add them. Record the files that are unowned today in the baseline list; this is the only time it may grow, and the commit message says so.
- [ ] **Step 8: Verify.** The three files pass; `python scripts/validate_test_file_ownership.py` and `python scripts/validate_ci_runtime_budgets.py --check-registry` exit 0.
- [ ] **Step 9: Commit** `test: make the attribution baseline trustworthy and visible to CI`.

### Task 2: The rule for whose task it is

**Files:**
- Create: `services/api/actions/agent_attribution/principal_tie.py`
- Test: `services/api/tests/unit/test_principal_tie.py`

**Interfaces:**
- Consumes: `grant_active_at(grant, at) -> Optional[bool]` from `actions.delegation.authority_boundary`.
- Produces: `task_tie(task: dict, principal_entity_id: str, grants: Optional[list[dict]], *, verified: bool) -> Literal["mine", "someone_elses", "unassigned"]`. `grants` holds only grants made to this agent, and is `None` when they are unreadable or incomplete.

- [ ] **Step 1: Write the failing tests.** Grants are `A→agent` (`g-a`) and `B→agent` (`g-b`). Each line is one parametrized case, asked for person A:

| Case | Expected |
| --- | --- |
| Cites `g-a`, active at issue | `mine` |
| Cites `g-b`, active at issue | `someone_elses` |
| Cites `g-a` but declares B | `unassigned` |
| Cites `g-a`, which ended or was revoked before issue | `unassigned` |
| Cites `g-a`, revoked after issue | `mine` |
| Cites a grant that is not in the list | `unassigned` |
| Cites nothing, both grants active, declares A | `unassigned` |
| Cites nothing, both grants active, declares B | `someone_elses` |
| Cites nothing, only `g-a` active, verified, declares nobody | `mine` |
| Same, but `verified=False` | `unassigned` |
| Cites `g-b`, which ended before issue | `someone_elses` |
| Cites nothing, only `g-b` active | `someone_elses` |
| `grants=None`, declares A | `unassigned` |
| `issued_at` missing or unparseable | `unassigned` |

- [ ] **Step 2: Run them.** Expected: import error.
- [ ] **Step 3: Implement `task_tie`.** Only `grant_active_at(...) is True` counts as active. Anything that points to another person, even unproven, returns `someone_elses`: it is hidden and not counted, so the count cannot reveal their activity. The one exception is a task that cites this person's own grant but names someone else, which is a conflict and is counted.
- [ ] **Step 4: Run them.** Expected: all pass.
- [ ] **Step 5: Commit** `feat: decide whose agent task it is from recorded grants`.

### Task 3: Personal timelines show only that person's work

**Files:**
- Modify: `services/api/actions/agent_attribution/timeline.py`, `services/api/actions/agent_attribution/reads.py`
- Modify: `services/api/actions/agent_correlation/{routes,service,mcp_server}.py`
- Test: `services/api/tests/unit/test_agent_attribution_timeline.py`, `services/api/tests/agent_correlation/test_mappers_and_routes.py`

**Interfaces:**
- Consumes: `task_tie` from Task 2.
- Produces: `TimelineReads.grants_for_agent(tenant_id: str, agent_refs: set[str]) -> Optional[list[dict]]`; `AgentTimeline.unassigned_tasks: int`; gap `{"kind": "tasks_not_tied_to_one_person", "agent_entity_id": str, "count": int}`; `register_task(..., delegation_id: Optional[str] = None)`.

- [ ] **Step 1: Write the failing tests:**

```python
def test_two_people_sharing_an_agent_each_see_only_their_own_tasks():
    # 100 tasks cite A's grant, 100 cite B's, 3 cite nothing
    assert refs(timeline_for("A")) == a_tasks and refs(timeline_for("B")) == b_tasks
    assert timeline_for("A")["unassigned_tasks"] == timeline_for("B")["unassigned_tasks"] == 3

def test_another_persons_tasks_never_change_my_timeline():
    assert timeline_for("A", extra=b_tasks) == timeline_for("A")

def test_withheld_tasks_are_never_read_or_named():
    assert reads.chains_requested == a_tasks
    assert not any(ref in json.dumps(result) for ref in b_tasks | unassigned)

def test_the_agent_timeline_still_shows_every_task():
    assert len(refs(agent_timeline())) == 203
```

  Raise `max_tasks` in this fixture so the cap is not what is being tested. Add adapter cases for `grants_for_agent`: tenant scoping, 200 or more rows returns `None`, a read error returns `None`.
- [ ] **Step 2: Run them.** Expected: the first three fail, the agent one passes.
- [ ] **Step 3: Load grants.** `grants_for_agent` reads `DelegationRepository.history_for` for the canonical agent and each bound ref. That read stops at 200, so a full page means incomplete: return `None`.
- [ ] **Step 4: Apply the rule** in `build_agent_timeline`, only when `principal_entity_id` is set, before `chain_for_task` is called. Drop `someone_elses`; add `unassigned` to the count and emit one gap per agent. `verified` is `attribution_class == "verified"`.
- [ ] **Step 5: Accept the grant.** Add optional `delegation_id` (max 256) to `RegisterTaskRequest`, `CorrelationService.register_task` and the `aether_register_task` tool, and store it on the task. Do not validate it at registration: it is checked on every read, so a later revocation still applies. Test that it round-trips and that a request without it still succeeds.
- [ ] **Step 6: Update the existing fixtures.** `FakeReads` gains one verified grant from `PERSON`; its made-up `"direct"` class becomes `"verified"`. No existing assertion may be loosened.
- [ ] **Step 7: Check the consumers.** Run the Profile 360, Agent 360, suspicious-activity finding and seeded certified-chain tests. The seeded person holds a grant to both agents, so their timeline must not change. If the seeded lineage is not `verified`, stop and report it; do not relax the rule.
- [ ] **Step 8: Regenerate** contracts and docs the registration change touches: `make docs-generate`, then `python scripts/validate_contracts.py`.
- [ ] **Step 9: Commit** `fix: keep one person's agent tasks off another person's timeline`.

### Task 4: A narrow request gets the same timeline

**Files:**
- Modify: `services/api/shared/intelligence_projections/frame_runtime.py` (the `agent_behavior_slot` block and the authorization it issues)
- Test: `services/api/tests/unit/test_experience360_authority_gates.py`

**Interfaces:** Consumes the existing policy method `evaluate_agent_behavior_read`. The permission stays `agent:manage`.

- [ ] **Step 1: Write the failing tests** for Agent 360: `requestedSlotIds=["actor_attribution"]` returns the same timeline rows as the full frame; a caller without `agent:manage` gets `suppressed`; the narrow frame contains no behavior content.
- [ ] **Step 2: Run them.** Expected: the first fails, the others pass.
- [ ] **Step 3: Implement.** For `("agent360", "agent")` both `agent_behavior` and `actor_attribution` can trigger the policy check. Issue one authorization per readable slot, each with its own `sourceSlotId`. The timeline accepts either; behavior sections accept only `agent_behavior`.
- [ ] **Step 4: Run** this file and `test_experience360_frames_http_contract.py`. Expected: pass.
- [ ] **Step 5: Commit** `fix: authorize the agent timeline slot on its own`.

### Task 5: Instructions and influence stay with the task (G01, R15)

**Files:**
- Modify: `services/api/intelligence/agent_behavior/{responsibility,dynamics,read_models}.py`
- Test: `services/api/tests/agent/test_agent_behavior_authority.py`

**Interfaces:** Produces `influence_graph(facts, inferred=(), *, subject: Optional[str] = None)`. `decompose` keeps its signature.

- [ ] **Step 1: Write the failing tests:**

```python
def test_each_task_names_its_own_parent_in_any_order():
    # P1 delegates t1 to w, P2 delegates t2 to w
    for facts in permutations(FACTS):
        assert source(action_t1, facts) == "P1" and source(action_t2, facts) == "P2"

def test_a_later_assignment_does_not_change_an_earlier_action(): ...   # value stays "P1"
def test_two_possible_parents_are_unknown(): ...                       # basis == "unknown"
def test_an_unrelated_branch_does_not_change_influence():
    assert influence(facts + unrelated_branch, "a") == influence(facts, "a")
```

- [ ] **Step 2: Run them.** Expected: fail.
- [ ] **Step 3: Parents.** Replace `_spawn_parents` with a lookup per action: spawns and delegations into this agent, at or before the action, that `WorkLinks.linked` joins to it. One distinct parent is `observed`. With no linked handoff, use the only parent on record for the agent up to that time, provided no handoff names a different task. Otherwise return `unknown("several possible parents")`. Walk up the chain by applying the same rule to each handoff.
- [ ] **Step 4: Influence.** With `subject` set, keep edges into the subject or its descendants, plus the chain of parents above it. A parent's other children are excluded. `agent360_behavior` passes `subject=agent_ref`.
- [ ] **Step 5: Run** `services/api/tests/agent`. Expected: pass, with the existing role tests unchanged.
- [ ] **Step 6: Commit** `fix: scope instruction source and influence to the task and agent`.

### Task 6: Permission reports use the cited grant (R08, R10)

**Files:**
- Modify: `services/api/actions/delegation/authority_boundary.py`, `services/api/intelligence/agent_behavior/read_models.py`
- Test: `services/api/tests/agent/test_agent_behavior_authority.py`

**Interfaces:** Produces `ObservedAction.grant_ref: Optional[str] = None`, filled from `AgentFact.delegation_id`.

- [ ] **Step 1: Write the failing tests:**

| Case | Status | Reason |
| --- | --- | --- |
| Cites `g1` (max 10), amount 25, another person's `g2` allows 100 | `outside`, grant `g1` | `max_transaction_exceeded` |
| Cites a grant that is not recorded | `unknown` | `cited_grant_not_found` |
| Merchant allowlist, no merchant reported | `unknown` | `merchant_not_reported` |
| Resource, protocol, asset or amount limit, value missing | `unknown` | `<field>_not_reported` |
| Missing merchant and amount over the limit | `outside` | both reasons |
| No such limit on the grant, value missing | `inside` | none |

- [ ] **Step 2: Run them.** Expected: all but the last fail.
- [ ] **Step 3: Implement.** A cited grant is the only one considered. A broken limit is `outside`, otherwise a missing value for a limit is `unknown`. Across several uncited grants prefer `inside`, then `unknown`, then `outside`.
- [ ] **Step 4: Run** `services/api/tests/agent` and the Risk 360 tests. `unknown` must raise no risk signal; add that assertion for `signals_from_authority_checks`.
- [ ] **Step 5: Commit** `fix: report permission against the cited grant and name missing evidence`.

### Task 7: Evidence for the first review stop

**Files:**
- Modify: docs that name the changed files as `source_files`, after review: `docs/reference/BACKEND-API.md`, `docs/architecture/agent-behavior/02-work-order-status.md`, `docs/architecture/PLATFORM-ARCHITECTURE.md`
- Modify: the status table in `AGENT_ATTRIBUTION_AND_CHOICE_PROGRAM.md`

- [ ] **Step 1: Rerun the original checks** from the master package against the finished code. G01, R08, R10, R15 and the timeline and narrow-slot probes pass; the other open checks still fail, as expected.
- [ ] **Step 2: Run** `services/api/tests/agent`, `services/api/tests/agent_correlation`, `tests/unit/experience360` and the baseline suite in parallel.
- [ ] **Step 3: Review and refresh docs** with `make docs-generate-changed DOCS_CHANGED="..."`, then `make docs-check`.
- [ ] **Step 4: Run** `make verification-disposition BASE=<commit before Task 1> EXECUTE=1` and report any failure exactly.
- [ ] **Step 5: Show the owner** the same two-person example before and after: each person's timeline, the number left out, and the agent's own page. The web app does not show this timeline yet, so this is a readable page made from real API responses, not a product screen.
- [ ] **Step 6: Commit, push to `development`, and stop** for review.

## Known limits after this milestone

- A person whose agent has more than 200 tasks may still get a partial timeline, marked `truncated`. Reading by person instead of by agent is the wider part of WO-60.
- An agent can cite the wrong grant, as it can today in behavior facts. The grant must exist, be made to that agent and be active, but Aether cannot prove which person asked.
- WO-21, WO-60, WO-75, WO-84 and WO-87 stay open for their wider acceptance.

## Decisions made while building

The builder decided these where the plan was silent. The owner can reverse any
of them.

| # | Decision | Cost if wrong |
| --- | --- | --- |
| 1 | The repaired baseline tests are also in the router that picks pull request checks | One short suite runs on more pull requests than needed |
| 2 | All 40 identity flags in use are required, some not strictly identity | Removing one on purpose needs a test edit |
| 3 | Backend changes also select four suites that hosted checks had missed | Backend pull requests run about four more suites |
| 4 | A cited grant counts even when someone else recorded it | Whoever can write grants could place a task on a person's timeline |
| 5 | A grant with an unreadable time proves nothing | Such tasks are counted, not shown |
| 6 | A named person counts as someone else only when they have a grant to that agent; an unknown name is unassigned | The count can include a task of a person with no recorded grant |
| 7 | A personal timeline drops weak links to other tasks | A rare candidate row shows only on the agent's page |
| 8 | Behavior and lineage need an authorization issued for the behavior slot | A caller using another slot name loses those sections; none was found |
| 9 | A handoff is matched by parent run, then by task | A link known only across runs reads as unknown |
| 10 | A different task name does not break a link with one parent on record | A root could come from an unrelated earlier handoff |
| 11 | Influence keeps what the agent acted on and drops its helpers' other parents | An edge to a shared helper's other parent is missing |
| 12 | A later phase of an action uses the grant its other phases cite | A phase is judged against a grant its own record does not name |
| 13 | A daily limit or approval threshold counts as an amount limit; `*` means no resource limit | More or fewer actions read unknown |
| 14 | A grant from the person's own agent makes the owner of an uncited task unknown | Work passed down by a personal orchestrator is counted, not shown |
| 15 | A cited grant must have been recorded by the time of the task | A task citing a late grant is counted, not shown |
| 16 | Shared agent risk data, chain reads by task ID and access to any person's timeline stay under the existing access rules | Someone with read access can still open another person's task by its ID |
| 17 | Old findings hide task records on every read; nothing is rewritten | The stored copy still holds them, and a reviewer loses some of the person's own evidence |
| 18 | An unreadable limit reads unknown; a clearly broken limit still reads outside | Badly recorded grants give more unknown results |
