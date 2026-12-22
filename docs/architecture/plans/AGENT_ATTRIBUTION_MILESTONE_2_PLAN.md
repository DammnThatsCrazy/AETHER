---
title: Session Import — Milestone 2 Implementation Plan
slug: plans/agent-attribution-milestone-2-plan
section: architecture
visibility: I
audience: [dev-senior]
status: experimental
since_version: 0.1.0
canonical_owner: backend@aether
---

# Session Import — Milestone 2 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Record what a new Claude Code session did, without its content, as one small file the owner can inspect and import into a local Aether.

**Architecture:** Hooks committed to this repository append content-free events to a log outside the checkout. An export command turns the log into one file. A new API checks the file, shows what is in it, and stores it only after the owner confirms that exact file. Each session is one row, so replacing, deleting and expiring it are single operations.

**Tech Stack:** Python standard library for the recorder; FastAPI, Pydantic and Alembic for the API; React for the page. No new dependency.

**Spec:** [`AGENT_ATTRIBUTION_AND_CHOICE_PROGRAM.md`](AGENT_ATTRIBUTION_AND_CHOICE_PROGRAM.md), sections "Our own sessions" to "Capture test".

## Global Constraints

- Development only. The feature flag is off by default and stays off in staging and production.
- Aether observes. A recorder failure never blocks, delays by more than its 5-second timeout, or changes a tool call.
- Never recorded: prompts, code, file contents, command output, command arguments, file paths, branch names, or an agent's free text.
- New sessions only. A session that began before recording is not recorded.
- A record names the repository, the pull request number and the program that ran.
- A refusal is `not permitted`, never a person's decision.
- Unknown stays unknown: every missing part is a named gap.
- Imported records are deleted 90 days after the session's last event. Importing late does not extend that.
- Nothing is stored before the owner confirms. The record is stored in one place only.
- Commit to `development` only. Do not open a pull request into `main`.
- Never weaken a test or validator. Review each source-linked doc before `make docs-generate-changed`.

## Decisions for the owner to check

1. **One row per session, not the shared event store.** That store keeps rows for a year and feeds several calculated views, so replacing or deleting a session would need cleanup in each. Milestone 3's shared reader reads these rows directly. Cost if wrong: Flight Recorder reads from two places.
2. **Recording is on for every new session in this repository,** including another contributor's. Each file stays on the machine that ran the session until someone downloads it. `AETHER_SESSION_RECORDING=off` turns it off. Cost if wrong: a contributor is recorded locally without asking for it.
   This needs `.claude/settings.json` to be shared through git. Today `.gitignore`
   lists that file as scratch, so Task 2 removes that line. Anyone who already has
   their own copy must move it to `.claude/settings.local.json` before pulling.
3. **Only the person who imported a session can see or delete it.** An API key cannot import or read one. Cost if wrong: an admin cannot review a teammate's sessions until this is widened.
4. **Programs come from a fixed list; anything else is `other`.** A script's own name can reveal a file path. Cost if wrong: less common tools are grouped together.
5. **A resumed session whose log is gone is not recorded further.** A cloud container can be replaced during a session. Continuing would create a partial file that looks complete. Cost if wrong: the later part of a long session is missing; the file offered earlier still works.

**Approving this plan also approves starting one short cloud session** (Task 2) to prove that recording works there. The hook documentation does not say whether a repository's hooks run in cloud sessions. If they do not, work stops there and the owner chooses another way to record.

## Left for later milestones

- Pull request results after the session ends, and the number of sessions never imported. Both need GitHub records and appear beside the first rate that uses them.
- Showing sessions as a timeline (milestone 3) and explaining decisions (milestone 4).
- Codex, OpenCode, Hermes and DeepSeek. Each waits for Claude Code to pass the trust check.

## Review Focus

- **A secret in a command** (`KEY=abc tool`, a heredoc, a quoted string): nothing from it reaches the log. Task 1.
- **Several tools finishing at once:** no event is lost or half-written. Task 1.
- **`pytest | tail` or `pytest; true`:** the test result is `unknown`, because the shell's result is not the test's. Task 1.
- **An older file imported after a newer one:** the newer record stays, and the page says so. Task 4.
- **A changed file between inspecting and confirming:** nothing is stored. Task 4.

## The file

One JSON object, format `aether.agent_session/1`, at most 5 MB and 20,000 events. Every object is closed: an unlisted field refuses the whole file.

| Field | Value |
| --- | --- |
| `format` | `aether.agent_session/1` |
| `session_ref` | First 32 hex characters of the SHA-256 of the agent's session ID |
| `agent_product`, `agent_version` | `claude_code`; version or null |
| `environment` | `cloud` or `local` |
| `repository` | `owner/name` or null |
| `started_at`, `last_event_at` | UTC timestamps |
| `ended` | Whether an end event was recorded |
| `events` | In order; fields below |
| `gaps` | Sorted list of `{kind, count}` |

Event fields: `seq` (from 1), `at`, `kind`, and only those that apply:

| `kind` | Extra fields |
| --- | --- |
| `session_started`, `session_ended`, `request_received`, `turn_finished`, `context_compacted` | none |
| `tool_started` | `call_ref`, `tool`, `programs`, `model`, `agent_ref` |
| `tool_finished`, `tool_failed` | `call_ref`, `tool`, `duration_ms`, `agent_ref` |
| `permission_requested`, `permission_denied` | `tool`, `call_ref`, `agent_ref` |
| `subagent_started`, `subagent_finished` | `agent_ref`, `agent_type` |
| `test_result` | `call_ref`, `program`, `result`: `passed`, `failed` or `unknown` |
| `pull_request` | `action`: `opened` or `updated`; `number` or null |
| `fork_reported` | `action`: `switched` or `gave_up`; `reason`; `considered` (tool names, at most 10) |

`reason` is one of `failed`, `slow`, `missing_capability`, `not_permitted`, `cost`, `quality`, `instructed`, `other`. `call_ref` and `agent_ref` are hashed like `session_ref`. `agent_type` is kept for the built-in types and is otherwise `custom`.

Gap kinds: `built_in_tools_not_recorded` (always, count 1), `call_without_result`, `program_not_read`, `permission_without_call`, `recorder_error`.

## File Structure

| File | Responsibility |
| --- | --- |
| `services/api/shared/agent_sessions/vocabulary.json` | Every closed list above, plus programs, test runners and built-in agent types. Read by both sides |
| `scripts/agent_sessions/recorder.py` | Hook entry point, `export` and `fork` commands. Standard library only |
| `.claude/settings.json` | Calls the recorder on each hook event |
| `services/api/actions/agent_sessions/contract.py` | The strict file model, digest and summary |
| `services/api/actions/agent_sessions/store.py` | One row per session: save, read, delete, expire, erase |
| `services/api/actions/agent_sessions/routes.py` | `/v1/agent-sessions` |
| `apps/aether-web/src/features/agent-sessions/`, `apps/aether-web/src/pages/imports/agent-sessions-page.tsx` | Inspect, confirm, list, delete |

---

### Task 1: The recorder

**Files:**
- Create: `services/api/shared/agent_sessions/vocabulary.json`, `scripts/agent_sessions/recorder.py`
- Test: `tests/unit/test_agent_session_recorder.py`
- Modify: `config/test_suites.yaml`, `config/verification_router.yaml` so a change to either file runs the test

**Interfaces:**
- Produces: `record_hook(payload: dict, *, home: Path, now: datetime) -> dict | None` (the hook reply, if any), `read_programs(command: str) -> tuple[list[str], bool]` (names, whether fully read), `export_record(session_ref: str, *, home: Path) -> dict`, `report_fork(session_ref, action, reason, considered, *, home, now) -> None`
- Commands: `recorder.py hook` (JSON on stdin), `recorder.py export [--session REF] [--out PATH]`, `recorder.py fork --action switched --reason slow --considered Bash,WebFetch`
- Log: `~/.aether/agent-sessions/<session_ref>.jsonl`, folder mode `0700`, file mode `0600`

- [ ] **Step 1: Write the failing tests**

```python
MARKER = "zq-secret-7f3a"

@pytest.mark.parametrize("command, programs, complete", [
    ("git status", ["git"], True),
    (f"TOKEN={MARKER} curl https://{MARKER}.test", ["curl"], True),
    ("cd /tmp && npm ci | tail -3; pytest -q", ["cd", "npm", "tail", "pytest"], True),
    (f"./{MARKER}.sh", ["other"], True),
    (f"cat <<'E'\n{MARKER} rm x\nE", ["cat"], False),
    (f"echo '{MARKER}", [], False),
    (f"bash -c 'git push {MARKER}'", ["bash"], False),
    (f"git log $({MARKER})", ["git"], False),
])
def test_only_listed_program_names_are_read(command, programs, complete): ...

def test_no_content_reaches_the_log_or_the_file(tmp_path):
    # MARKER in the prompt, tool_input, tool_response, error, cwd, transcript_path,
    # last_assistant_message, compact_summary, agent_type and permission reason
    assert MARKER not in all_text_under(tmp_path) + json.dumps(export_record(REF, home=tmp_path))

@pytest.mark.parametrize("command, event, result", [
    ("pytest -q", "PostToolUse", "passed"),
    ("pytest -q", "PostToolUseFailure", "failed"),
    ("cd app && pytest -q", "PostToolUse", "passed"),
    ("pytest -q | tail -3", "PostToolUse", "unknown"),
    ("pytest -q; true", "PostToolUse", "unknown"),
    ("cd app && pytest -q", "PostToolUseFailure", "unknown"),  # cd may be what failed
])
def test_a_test_result_is_claimed_only_when_the_shell_result_is_the_tests(...): ...

def test_parallel_hooks_lose_nothing(tmp_path):      # 40 processes, 40 events, every line valid
def test_a_session_from_before_recording_is_not_recorded(tmp_path):  # source=resume, no log: no file
def test_a_resumed_session_with_its_log_continues(tmp_path):
def test_a_cut_off_session_exports_with_its_unfinished_call_as_a_gap(tmp_path):
def test_a_refusal_is_not_a_persons_decision(tmp_path):  # permission_denied; no "user" anywhere
def test_opening_a_pull_request_records_the_number_and_offers_the_file(tmp_path):
    # reply["hookSpecificOutput"]["additionalContext"] names the export command
def test_a_push_with_no_known_pull_request_offers_nothing(tmp_path):
def test_logs_older_than_90_days_are_removed_at_session_start(tmp_path):
def test_recording_can_be_turned_off(monkeypatch, tmp_path):  # AETHER_SESSION_RECORDING=off

@pytest.mark.parametrize("stdin", ["", "not json", "[]", '{"hook_event_name": 7}'])
def test_a_broken_hook_call_exits_zero_and_prints_nothing(stdin): ...

@pytest.mark.parametrize("args", [["--reason", MARKER], ["--considered", f"{MARKER}!"]])
def test_a_fork_report_refuses_free_text(args): ...
```

- [ ] **Step 2: Run them and see them fail**

Run: `python -m pytest tests/unit/test_agent_session_recorder.py -q`
Expected: FAIL, `scripts/agent_sessions/recorder.py` does not exist.

- [ ] **Step 3: Write the vocabulary and the recorder**

- `read_programs` uses `shlex` with punctuation splitting on the first line only, skips leading `NAME=value` words, and maps names not in the vocabulary to `other`. A heredoc, substitution, nested shell or parse error makes the second value `False`, which becomes `program_not_read`.
- Tool names must match `^[A-Za-z][A-Za-z0-9_.:-]{0,127}$`; anything else is `other`.
- Each event is one line, written under an exclusive `fcntl` lock. `seq` is assigned at export from line order.
- The pull request number is read from the output of `gh pr create` or a `gh api` POST to `/pulls`, and only the number is kept. A `git push` is `updated` once a pull request is known.
- `hook` catches every exception, appends `recorder_error` if it can, and exits 0.

- [ ] **Step 4: Run the tests and see them pass**

Run: `python -m pytest tests/unit/test_agent_session_recorder.py -q`
Expected: all pass, in under 30 seconds.

- [ ] **Step 5: Commit** as `feat: record content-free agent session events`

---

### Task 2: Turn recording on, and prove it in a cloud session

**Files:**
- Create: `.claude/settings.json`
- Modify: `.gitignore` (remove the `.claude/settings.json` line)
- Test: `tests/unit/test_agent_session_recorder.py`

**Interfaces:**
- Consumes: `recorder.py hook` from Task 1
- Produces: hooks for `SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `PostToolUseFailure`, `PermissionRequest`, `PermissionDenied`, `SubagentStart`, `SubagentStop`, `PostCompact`, `Stop`, `SessionEnd`; each runs `python3 -I "$CLAUDE_PROJECT_DIR/scripts/agent_sessions/recorder.py" hook` with `"timeout": 5`

- [ ] **Step 1: Write the failing test**

`test_every_hook_calls_the_recorder_with_a_short_timeout`: the file holds exactly the 12 events above, each with that command and timeout 5, and nothing else; `git check-ignore .claude/settings.json` finds no rule.

- [ ] **Step 2: Run it and see it fail**, because `.claude/settings.json` does not exist.

- [ ] **Step 3: Add the file.** The `SessionStart` reply tells the agent, in at most 600 characters, to run `fork` when it switches tools or gives up, and to offer the exported file when the person signs off.

- [ ] **Step 4: Check it in a headless session in this container.** The session fails a command, retries it, switches tool, starts one subagent and is asked to repeat a planted marker.

Expected: the export lists each step in order, and a search for the marker finds nothing.

- [ ] **Step 5: Commit** as `feat: record new sessions in this repository`, and push to `development`.

- [ ] **Step 6: Start one short cloud session on `development`** with the same script, and have it report the exported file.

Expected: the file matches what the session did. **If there is no file, stop and ask the owner.** Write the result, including which hooks fired, in the program document's "Capture test" section.

---

### Task 3: Check and describe a file

**Files:**
- Create: `services/api/actions/agent_sessions/__init__.py`, `services/api/actions/agent_sessions/contract.py`
- Test: `services/api/tests/agent_sessions/test_contract.py`
- Modify: `config/test_suites.yaml`, `config/verification_router.yaml`, `config/service_classification.yaml` (`agent_sessions`, experimental, intake)

**Interfaces:**
- Consumes: `vocabulary.json`, `export_record` output
- Produces: `parse_record(raw: bytes, *, now: datetime) -> SessionRecord` raising `RecordRefused(code, where)`; `record_digest(record) -> str` (SHA-256 of canonical JSON); `summarize(record) -> dict` with `event_count`, `tools`, `programs`, `failures`, `forks`, `test_results`, `pull_requests`, `started_at`, `last_event_at`, `ended`, `gaps`, `expires_at`

- [ ] **Step 1: Write the failing tests**

```python
def test_the_recorders_own_export_is_accepted(): ...          # built with Task 1's recorder

@pytest.mark.parametrize("change, code", [
    ({"prompt": "x"}, "unknown_field"),
    ({"events.0.command": "ls"}, "unknown_field"),
    ({"events.1.tool": "rm -rf /home"}, "invalid_value"),
    ({"events.1.programs": ["deploy-acme.sh"]}, "invalid_value"),
    ({"events.1.seq": 9}, "events_out_of_order"),
    ({"format": "aether.agent_session/2"}, "unsupported_format"),
    ({"repository": "/home/me/secret"}, "invalid_value"),
    ({"last_event_at": (NOW - timedelta(days=91)).isoformat()}, "expired"),
    ({"last_event_at": (NOW + timedelta(days=1)).isoformat()}, "in_the_future"),
])
def test_a_file_that_breaks_the_format_is_refused(change, code): ...

def test_a_refusal_names_the_field_but_never_repeats_its_value(): ...
def test_a_file_over_the_size_or_event_limit_is_refused_before_it_is_parsed_in_full(): ...
def test_duplicate_json_keys_are_refused(): ...               # the second could hide content
def test_key_order_and_spacing_do_not_change_the_digest(): ...
def test_the_summary_counts_a_retry_and_a_switch_separately(): ...
```

- [ ] **Step 2: Run them and see them fail.** Run: `python -m pytest services/api/tests/agent_sessions/test_contract.py -q`. Expected: import error.
- [ ] **Step 3: Implement `contract.py`** with Pydantic models set to `extra="forbid", strict=True`. `where` is the field path, for example `events.12.tool`.
- [ ] **Step 4: Run them and see them pass.**
- [ ] **Step 5: Commit** as `feat: check agent session files before import`

---

### Task 4: Store, replace, delete and expire

**Files:**
- Create: `services/api/actions/agent_sessions/store.py`, `services/api/alembic/versions/20261222_agent_session_records.py` (chained to the head at the time)
- Modify: `config/storage_policies.yaml`; `services/api/governance/security/retention_worker.py`; `services/api/governance/consent/erasure_planes.py` and its component lists; `docs/architecture/SUBSYSTEM-DATABASE.md`; `docs/reference/privacy/dsr-erasure-coverage.md`
- Test: `services/api/tests/agent_sessions/test_store.py`, `services/api/tests/dsr/test_domain_store_erasure.py`

**Interfaces:**
- Consumes: `SessionRecord`, `record_digest`, `summarize`
- Produces: `AgentSessionStore` over table `agent_session_records`, with `save(tenant_id, person_id, record, *, now) -> Literal["imported", "replaced", "unchanged", "older_than_stored"]` raising `SessionOwnedByAnother` or `RecordConflict`; `list_for(tenant_id, person_id, *, now, limit, cursor)`; `get(tenant_id, person_id, session_ref, *, now)`; `delete(tenant_id, person_id, session_ref) -> bool`; `purge_expired(*, now) -> int`; `erase_person(tenant_id, refs) -> int`
- Row ID: SHA-256 of tenant and `session_ref`. `expires_at` = `last_event_at` + 90 days

- [ ] **Step 1: Write the failing tests**

```python
async def test_the_same_file_twice_changes_nothing(): ...      # "unchanged", updated_at identical
async def test_a_longer_file_replaces_the_shorter_one(): ...   # one row, new digest
async def test_an_older_file_never_replaces_a_newer_one(): ...
async def test_a_file_with_the_same_length_but_other_events_is_refused(): ...  # neither extends the other
async def test_two_imports_at_once_keep_the_longer_record(): ...
async def test_another_person_or_tenant_cannot_read_replace_or_delete_it(): ...
async def test_an_expired_record_is_not_returned_even_before_the_purge(): ...
async def test_the_purge_reads_every_page_and_respects_a_legal_hold(): ...
async def test_erasing_a_person_removes_their_sessions(): ...  # reported by the DSR receipt
```

- [ ] **Step 2: Run them and see them fail.** Run: `python -m pytest services/api/tests/agent_sessions/test_store.py -q`. Expected: import error.
- [ ] **Step 3: Implement.** A longer file replaces a stored one only when it starts with the stored events; a shorter file that the stored one starts with is `older_than_stored`; anything else raises `RecordConflict`. Use compare-and-set on the stored digest, as `review_finding` does on `review_revision`. Add `purge_expired` to the daily retention loop beside `support_case_retention_pass`, not behind the storage lifecycle flag.
- [ ] **Step 4: Run both test files and the migration tests and see them pass.** Run: `python -m pytest tests/unit/test_migration_chain.py tests/unit/test_storage_descriptors.py -q` from the root as its own call.
- [ ] **Step 5: Commit** as `feat: store imported agent sessions for 90 days`

---

### Task 5: The API

**Files:**
- Create: `services/api/actions/agent_sessions/routes.py`
- Modify: `services/api/config/settings.py` (`AGENT_SESSION_IMPORT_ENABLED`, default false), `services/api/main.py`, `config/route_registry.yaml`, `config/environments/.env.example`, `config/release/feature_flags/staging.yaml` and `production.yaml` (listed as off), `docs/reference/BACKEND-API.md`
- Test: `services/api/tests/agent_sessions/test_routes.py`

**Interfaces:**
- Consumes: `parse_record`, `record_digest`, `summarize`, `AgentSessionStore`
- Produces:

| Route | Permission | Answer |
| --- | --- | --- |
| `POST /v1/agent-sessions/inspect` | `write` | `{digest, summary, record, would}`; `would` is the result `save` would give, or `conflict`. Stores nothing |
| `POST /v1/agent-sessions?confirmed_digest=…` | `write` | `{result, summary}`; `409 digest_changed`, `409 conflict` |
| `GET /v1/agent-sessions`, `GET /v1/agent-sessions/{session_ref}` | `read` | The person's own sessions |
| `DELETE /v1/agent-sessions/{session_ref}` | `write` | `204` or `404` |

Both posts take the file as the raw request body.

- [ ] **Step 1: Write the failing tests**

```python
def test_inspecting_stores_nothing(client): ...
def test_import_needs_the_digest_of_exactly_this_file(client): ...  # missing: 422; other file: 409
def test_a_refused_file_answers_422_without_repeating_or_logging_its_content(client, caplog): ...
def test_an_oversized_body_is_cut_off_at_the_limit(client): ...     # 413, not read to the end
def test_an_api_key_cannot_import_or_read(client): ...              # 403
def test_another_persons_session_looks_missing(client): ...         # 404; import: 409 without a name
def test_the_routes_do_not_exist_when_the_flag_is_off(): ...        # default settings: 404
```

- [ ] **Step 2: Run them and see them fail.** Run: `python -m pytest services/api/tests/agent_sessions/test_routes.py -q`. Expected: 404 for every route.
- [ ] **Step 3: Implement the routes,** reading the body with a byte cap as `ingestion/imports/routes.py::_read_capped` does.
- [ ] **Step 4: Run them, the route registry tests and `python scripts/validate_contracts.py`.** Expected: all pass.
- [ ] **Step 5: Commit** as `feat: inspect and import agent sessions`

---

### Task 6: The page

**Files:**
- Create: `apps/aether-web/src/features/agent-sessions/{api.ts,use-agent-sessions.ts,index.ts}`, `apps/aether-web/src/pages/imports/agent-sessions-page.tsx`
- Modify: `apps/aether-web/src/app/router.tsx` (`/imports/agent-sessions`, before `/imports/:id`), `apps/aether-web/src/pages/imports/imports-page.tsx` (one link)
- Test: `apps/aether-web/src/test/component/agent-sessions-page.test.tsx`

**Interfaces:**
- Consumes: the Task 5 routes

- [ ] **Step 1: Write the failing tests**

- `shows counts, tools, time range and gaps before anything is saved`
- `lets the person open every field of every event`
- `imports only after the person confirms, with the inspected digest`
- `asks to inspect again when a different file is chosen`
- `says when a file is already imported, older than the saved one, or refused, and why`
- `confirms before deleting a session`
- `works by keyboard and has no accessibility violations`
- `explains that import is turned off when the routes are missing`

- [ ] **Step 2: Run them and see them fail.** Run: `npm run test --workspace=apps/aether-web -- agent-sessions-page`. Expected: the page does not exist.
- [ ] **Step 3: Build the page** from the existing `Card`, table and empty-state components. Heading: "Agent sessions". The confirm button says "Import this session". Text above the file picker: "The file lists what the agent did. It does not contain prompts, code or file contents."
- [ ] **Step 4: Run the tests, `npm run typecheck` and `npm run lint` for the workspace and see them pass.**
- [ ] **Step 5: Commit** as `feat: add the agent sessions import page`

---

### Task 7: Evidence, review and stop

- [ ] **Step 1: Import the real cloud file from Task 2** into a local Aether through the page. Import it again: unchanged. Import a longer one: replaced. Import a file with a prompt added: refused. Take screenshots at 1440 and 390 pixels wide.
- [ ] **Step 2: Compare the imported record with the raw session, event by event,** and list every difference. One wrong claim is a defect to fix, with a test; a marked gap is not.
- [ ] **Step 3: Measure the recorder.** Time 100 hook calls. Expected: median under 100 ms. Report the number either way.
- [ ] **Step 4: Update the program document,** `BACKEND-API.md`, `PLATFORM-ARCHITECTURE.md` and affected source-linked docs, then run `make docs-check`. Expected: 0 failed.
- [ ] **Step 5: Run `make verification-disposition BASE=<first commit's parent> EXECUTE=1`.** Report each failure and its cause.
- [ ] **Step 6: Final review by one fresh reviewer,** then one fix pass.
- [ ] **Step 7: Push to `development` and stop for the owner's review.** Milestone 3 gets its own plan after that.

## Decisions made while building

The builder decided these where the plan was silent. The owner can reverse any
of them. Decisions still missing are in the
[program](AGENT_ATTRIBUTION_AND_CHOICE_PROGRAM.md#decisions-still-open).

| # | Decision | Cost if wrong |
| --- | --- | --- |
| 1 | Commands are read across lines until a heredoc, substitution or nested shell | A wider parser to maintain |
| 2 | A session cut at the size or event limit carries its own gap | One more gap word |
| 3 | A test "failed" only on exit code 1, or 101 for cargo | Some real failures read unknown |
| 4 | A push counts as a pull request update only when its output shows a moved commit | An update can be missed, or a push to another branch counted |
| 5 | A fork report accepts only known tools, listed programs and connected tool names | An unlisted tool is refused |
| 6 | A session first seen when resumed, forked or compacted is not recorded | Those sessions are absent |
| 7 | The summary says "same tool" or "other tool" after a failure, not "retry" or "switch" | A less direct label |
| 8 | The recorder and server share one file of name rules | None seen |
| 9 | Tests join the existing agent correlation suite | One suite covers two features |
| 10 | The shared erasure process erases sessions | None seen |
| 11 | Each row keeps when each part of the session arrived | A small extra field |
| 12 | A legal hold blocks deletion and expiry | The person sees a refusal |
| 13 | Storage class is `short_lived`; the store enforces 90 days | The class name does not say 90 days |
| 14 | Connected agents are refused like API keys | An agent cannot import for its owner |
| 15 | A session someone else imported answers "conflict", without saying so | A less specific message |
| 16 | The routes have their own flag | None seen |
| 17 | Accessibility was checked in a browser by hand, with no new library | No automatic check in CI |
| 18 | The shared dialog has an optional label | One more property |
| 19 | The text inspected is the text saved | None seen |
| 20 | A newer file cannot change where the session ran | It must be deleted and imported again |
| 21 | The list shows at most 20 sessions a page | More paging |
| 22 | Expiry deletes the exact version it checked | None seen |
| 23 | Runners such as uv and poetry count as "could not be read" | Many Python projects show no test result, with a gap |
| 24 | Two findings the reviewer called minor were fixed | A larger fix pass |
| 25 | Items the reviewer declined to judge stand | An unusual SSH remote may record two folder names as the repository |
| 26 | Files with the same events and contradicting gaps conflict | A rare file is refused |
