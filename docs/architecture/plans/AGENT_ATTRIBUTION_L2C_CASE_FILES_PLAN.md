---
title: Sealed Case Files — Slice L2c Implementation Plan
slug: plans/agent-attribution-l2c-case-files-plan
section: architecture
visibility: I
audience: [dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Sealed Case Files — Slice L2c Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Keep one explained agent decision as a sealed file that shows later whether it was changed, and let an admin show it to one named outside person for a limited time.

**Architecture:** `intelligence/agent_choice/case_files.py` stores the explained decision as it was, with a digest of its content. The same digest is written to the audit ledger, so changing the file alone shows. The person is never in the sealed content: it holds only a salted commitment to who they were, so the person can be hidden or erased later and the seal still checks. A release names one email address. The outside person opens it signed in to Aether with that verified address, never from a public link.

**Tech Stack:** Python, FastAPI; React. No new dependency.

**Spec:** [`AGENT_ATTRIBUTION_AND_CHOICE_PROGRAM.md`](AGENT_ATTRIBUTION_AND_CHOICE_PROGRAM.md), "Sealed case files".

## Global Constraints

- Development only, behind `CHOICE360_ENABLED`.
- "One decision exported with its timeline, evidence, gaps and access scope, plus a content digest that reveals tampering."
- "Later erasure must be able to mark or revoke a file."
- "A file stays inside the tenant unless an admin releases it to a named outside person, with an expiry date, people hidden by default and every opening logged."
- "The outside person opens it through Aether, because a downloaded copy could not be recalled." There is no download.
- What-ifs never enter a case file.
- An opening that cannot be logged shows nothing.
- Commit to `development` only.

## Decisions for the owner to check

1. **Only a tracked agent's decision can be sealed.** A decision from an imported session can be read only by the person who imported it, and a file would share it with the workspace.
2. **The outside person needs an Aether account** with the named, verified address. Aether sends no email: the admin passes the address of the page on. A public link with a code was rejected, because a link travels.
3. **Sealing needs `agent:manage` and `write`; releasing, withdrawing and deleting need `admin`.** All need a signed-in person.
4. **A release lasts 14 days unless the admin chooses otherwise, 90 at most.** It can be withdrawn at any time.
5. **The person is shown only if the admin asks for it in that release, and the workspace's ceiling still allows it at each opening.** Groups and what the person did are never in a file.
6. **Erasing the person ends every release of the file** and removes who they were. The file itself stays, marked, with no person in it.
7. **A file whose seal does not check is not shown to an outside person.** Inside the workspace it is shown with a warning.
8. **The seal shows that a file changed since it was sealed. It does not show that the agent's report was true**, and the page says so.

## Review Focus

- The audit entry of a file is missing or unreadable: the file says that its seal could not be checked, never that it is intact.
- The outside person's address is changed, unverified or belongs to a suspended account: not found, the same answer as for a wrong address.
- A release is withdrawn or expires while the page is open: the next opening shows nothing.
- An admin lowers the people ceiling after a release that shows the person: the next opening hides them.
- A person is erased while a file about them is being sealed: no file with that person is left behind.

### Task 1: Seal and check

**Files:** Create `services/api/intelligence/agent_choice/case_files.py`; modify `routes.py`, `config/storage_policies.yaml`; test `services/api/tests/unit/test_choice360_case_files.py`.

**Interfaces — Produces:** `POST /v1/choice360/case-files` `{agent, decision, run?}` (201); `GET /v1/choice360/case-files` (newest 50); `GET` and `DELETE /v1/choice360/case-files/{file_ref}`. A file answers `{file_ref, sealed_at, digest, seal: intact|changed|unchecked, content: {schema, sealed_at, scope, decision}, person: {state, ref}, releases}`. `seal_of(row) -> Literal["intact", "changed", "unchecked"]`.

- [x] **Step 1: Write the failing tests:** a file holds the decision's timeline, evidence, gaps and scope and says who may read it; it never holds the person, only a commitment; changing the content, the digest or both is `changed`; a missing audit entry is `unchecked`; the person is shown only where the ceiling and the reader's role allow it; an ambiguous, unknown or session decision cannot be sealed; each permission is needed; another workspace gets `404`; sealing that cannot be logged keeps no file; the file stays the same when the decision changes later.
- [x] **Step 2:** Run. Expected: fail.
- [x] **Step 3:** Implement.
- [x] **Step 4:** Run. Expected: pass. Commit: `feat: seal one agent decision as a case file`

### Task 2: Release it to one person

**Files:** Modify `case_files.py`, `routes.py`, `config/storage_policies.yaml`; test the same file.

**Interfaces — Consumes:** Task 1. **Produces:** `POST /v1/choice360/case-files/{file_ref}/releases` `{email, days = 14, show_person = false}`; `DELETE …/releases/{release_ref}`; `GET /v1/choice360/shared/{release_ref}`. A release answers `{release_ref, email, show_person, released_at, expires_at, state: open|expired|withdrawn, openings, last_opened_at}`.

- [x] **Step 1: Write the failing tests:** only an admin releases; the named person of another workspace opens it and the opening is in the owner's audit log; anybody else, an unverified address, an API key and a connected agent get the same refusal and are told nothing; expired, withdrawn and unsealed files are not shown; people are hidden unless asked for and allowed at that moment; an opening that cannot be logged shows nothing; the answer names neither the owner's admins nor other releases; more than 20 open releases of one file are refused; deleting the file ends every release.
- [x] **Step 2:** Run. Expected: fail.
- [x] **Step 3:** Implement.
- [x] **Step 4:** Run. Expected: pass. Commit: `feat: let an admin show a case file to one named person`

### Task 3: Erasure

**Files:** Modify `governance/consent/erasure_planes.py`, `erasure_jobs.py`, `governance/dsr_propagation/models.py`; test `services/api/tests/unit/test_choice360_case_files.py`.

**Interfaces — Consumes:** Tasks 1 and 2. **Produces:** the `agent_case_files` component; `erase_subject(tenant_id, refs) -> int`.

- [x] **Step 1: Write the failing tests:** erasing the person removes who they were, marks the file and ends its releases, and the seal still checks; (corrected after review: the sealer and releaser are named only in the security audit log, which an erasure does not change) a release to the erased address is removed; another workspace and another person's files are untouched; a legal hold skips the component; running twice changes nothing more; a file sealed during the erasure keeps no person.
- [x] **Step 2:** Run. Expected: fail.
- [x] **Step 3:** Implement.
- [x] **Step 4:** Run with `tests/dsr`. Expected: pass. Commit: `feat: erase a person from case files`

### Task 4: The screens

**Files:** Create `apps/aether-web/src/features/case-files/`, `src/pages/case-files/`; modify `features/choice-360/choice-360.tsx`, `app/router.tsx`, the route matrix and the feature surface manifest.

**Interfaces — Consumes:** Tasks 1 and 2. **Produces:** `/case-files`, `/case-files/:fileRef` and `/shared-case/:releaseRef`; "Seal a case file" in Choice 360 for a person who may.

- [x] **Step 1: Write the failing tests:** the button appears only for a tracked decision and a person who may seal; the file says whether its seal checks, in words, and what the seal does not show; an admin can release, copy the address of the page, see openings and withdraw; the shared page shows no control, no name of the owner's people and says until when it can be read; each refusal reads the same; deleting asks first.
- [x] **Step 2:** Run. Expected: fail.
- [x] **Step 3:** Implement.
- [x] **Step 4:** Run tests and type check. Then walk through it live on Postgres with two workspaces, light, dark and phone, and change one stored file by hand to see it caught. Commit: `feat(web): show, release and open case files`

### Task 5: Evidence and review

- [x] Update the docs and the program. Run `make docs-check` and the full verification.
- [x] Review the whole change once, fix what matters, push.
