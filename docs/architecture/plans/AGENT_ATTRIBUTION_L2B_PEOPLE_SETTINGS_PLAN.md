---
title: People Settings — Slice L2b Implementation Plan
slug: plans/agent-attribution-l2b-people-settings-plan
section: architecture
visibility: I
audience: [dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# People Settings — Slice L2b Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Choice 360 shows people at one of three settings, Groups only, Work only or Full, under a ceiling that the tenant's admin sets.

**Architecture:** One module, `intelligence/agent_choice/people.py`, holds the rule: it reads the tenant's ceiling, settles the setting for this request and answers what may be shown about the person. The API and the product frame both call it before anything is joined or counted. Groups come from existing populations, consent from existing receipts, the log from the existing audit ledger.

**Tech Stack:** Python, FastAPI; React. No new dependency.

**Spec:** [`AGENT_ATTRIBUTION_AND_CHOICE_PROGRAM.md`](AGENT_ATTRIBUTION_AND_CHOICE_PROGRAM.md), "People: one dial, three settings".

## Global Constraints

- Development only, behind `CHOICE360_ENABLED`.
- "Groups under 5 people are hidden, and an admin can raise that floor but not lower it."
- Work only is the default. A viewer can go lower than the ceiling, never higher.
- "Full" needs all three: the tenant admin allows it, the person has consented, and each use is logged. If the use cannot be logged, nothing is shown.
- "The setting is applied on the server before anything is joined or counted."
- A rule that cannot be read refuses; it never falls back to a wider one.
- Commit to `development` only.

## Decisions for the owner to check

1. **A group is a segment or cohort** in the tenant's populations. Risk, anomaly and similar kinds are never named. Only the largest group that a person is in is shown, because several together could point at one person.
2. **"No group" and "group too small" read the same**, so the answer does not reveal that a small group exists.
3. **Full needs two consents, `agent` and `analytics`**, because it puts a person's own activity beside an agent's work.
4. **Full shows a journey only when that person's own grant to this agent is cited** by the decision and was active then. An agent naming a person is not enough.
5. **The journey is short and has no content:** event kinds and times, from one day before the decision to one day after, at most 50.
6. **A frame for a connected agent never gets Full.** It follows the ceiling downward only.

## Review Focus

- The ceiling is lowered while a page is open: the next read obeys it, and the page says so instead of failing.
- A person withdraws consent: the next Full read shows no journey and does not say why.
- A segment holding agents or people who left: only active people count toward five.
- A viewer who may not read identities asks for Full: the person stays withheld and nothing of the journey is read or counted.
- An agent names somebody who never gave it a grant: no journey.

### Task 1: The rule and the admin's setting

**Files:** Create `services/api/intelligence/agent_choice/people.py`; modify `routes.py`, `config/storage_policies.yaml`; test `services/api/tests/agent/test_choice_people.py`.

**Interfaces — Produces:** `PEOPLE = ("groups", "work_only", "full")`; `PeopleRules(ceiling: str, group_floor: int)`; `async people_rules(tenant_id) -> PeopleRules`; `settle(asked: Optional[str], rules) -> str` (raises `AboveCeiling`); `async person_group(tenant_id, person_ref, floor) -> dict`; `GET` and `PUT /v1/choice360/people` with `{ceiling, group_floor}`.

- [x] **Step 1: Write the failing tests:** defaults are Work only and 5; the default setting is the lower of Work only and the ceiling; asking above the ceiling is refused; a floor of 4 is refused, 6 is kept; only `consent:manage` may change the rule and each change is in the audit log; another tenant's rule is untouched; a group of 4 is hidden and of 5 is named; agents, people who left and other tenants' rows do not count; a risk group is never named; only the largest group is named.
- [x] **Step 2:** Run. Expected: fail.
- [x] **Step 3:** Implement.
- [x] **Step 4:** Run. Expected: pass. Commit: `feat: let an admin set how far Choice 360 shows people`

### Task 2: Apply it to a decision

**Files:** Modify `routes.py`, `decisions.py`, `choice360_provider.py`, `intelligence/agent_behavior/read_models.py`; test `test_choice_people.py`, `test_choice_decisions.py`, `tests/unit/test_choice360_provider.py`.

**Interfaces — Consumes:** Task 1. **Produces:** `?people=`; the answer gains `people`, `people_ceiling`, `group: {state, name} | null` and `journey: {state, events, truncated} | null`; `decision_detail` gains `own_grant: bool`.

- [x] **Step 1: Write the failing tests:** at Groups the person is `withheld`, the group is named and the evidence count leaves the person out; at Work only nothing changes; Full without the ceiling is `403 people_above_ceiling`; a decision from an imported session takes no setting; Full without consent gives `not_shared`, with either consent missing or withdrawn; Full without the person's own cited grant gives `not_linked`; Full logs before it reads, and a log that fails shows nothing; the journey has kinds and times only, stays in the window and says when it is cut; a viewer who may not read people never triggers a journey read; the frame withholds the person at a Groups ceiling and never carries a journey.
- [x] **Step 2:** Run. Expected: fail.
- [x] **Step 3:** Implement.
- [x] **Step 4:** Run with the agent suites. Expected: pass. Commit: `feat: show people in Choice 360 at three settings`

### Task 3: The screen

**Files:** Modify `apps/aether-web/src/features/choice-360/`; create `apps/aether-web/src/pages/settings/people-in-choice-section.tsx`; modify `agents-section.tsx`.

- [x] **Step 1: Write the failing tests:** the choice lists only settings up to the ceiling; Full says that each use is logged before it is chosen; Groups names the group or says none is large enough; the journey is a table of times and kinds with words for `not_shared` and `not_linked`; a lowered ceiling returns the page to the allowed setting and says so; an admin can change the ceiling and the floor, and a floor under 5 cannot be sent; a person without the permission sees the rule and no controls.
- [x] **Step 2:** Run. Expected: fail.
- [x] **Step 3:** Implement.
- [x] **Step 4:** Run tests and type check. Expected: pass. Commit: `feat(web): choose how people appear in Choice 360`

### Task 4: People in the agent city

**Files:** Modify `services/api/governance/demo_seed/agent_city.py`, `agent_city_seeder.py`; test `services/api/tests/demo_seed/`.

- [x] **Step 1: Write the failing tests:** Harborlight's payment was for a made-up person who granted the agent its permission, belongs to a group of 8, has both consents and a short activity record, and whose company allows Full; a group of 3 exists and is never named; seeding twice adds nothing; reset removes all of it and nothing else.
- [x] **Step 2:** Run. Expected: fail.
- [x] **Step 3:** Implement.
- [x] **Step 4:** Run, then walk through all three settings live on Postgres, light, dark and phone. Commit: `feat: put people in the agent city`

### Task 5: Evidence and review

- [x] Update the docs and the program. Run `make docs-check` and the full verification.
- [x] Review the whole change once, fix what matters, push.
