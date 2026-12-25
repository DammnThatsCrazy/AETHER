"""The agent session recorder: what it records, and what it must never record."""
from __future__ import annotations

import importlib.util
import json
import os
import stat
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "agent_sessions" / "recorder.py"
MARKER = "zq-secret-7f3a"
SESSION = "11111111-2222-3333-4444-555555555555"
NOW = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def rec():
    spec = importlib.util.spec_from_file_location("agent_session_recorder", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Session:
    """Sends hook payloads for one session, one second apart."""

    def __init__(self, rec, home, *, start="startup"):
        self.rec, self.home, self.now = rec, home, NOW
        self.ref = rec.reference(SESSION)
        self.replies = []
        if start:
            self.send("SessionStart", source=start)

    def send(self, event, **fields):
        self.now += timedelta(seconds=1)
        reply = self.rec.record_hook(
            {"hook_event_name": event, "session_id": SESSION, "cwd": str(self.home), **fields},
            home=self.home, now=self.now,
        )
        self.replies.append(reply)
        return reply

    def shell(self, command, call="t1", *, event="PostToolUse", stdout="", error="Exit code 1\nx", **tool_input):
        base = {"tool_name": "Bash", "tool_use_id": call, "tool_input": {"command": command, **tool_input}}
        self.send("PreToolUse", **base)
        result = {"error": error} if event == "PostToolUseFailure" else {"tool_response": {"stdout": stdout}}
        return self.send(event, duration_ms=12, **base, **result)

    def record(self):
        return self.rec.export_record(self.ref, home=self.home)

    def kinds(self):
        return [event["kind"] for event in self.record()["events"]]

    def gaps(self):
        return {gap["kind"]: gap["count"] for gap in self.record()["gaps"]}

    def only(self, kind):
        return [event for event in self.record()["events"] if event["kind"] == kind]


@pytest.fixture
def session(rec, tmp_path, monkeypatch):
    monkeypatch.delenv("AETHER_SESSION_RECORDING", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_REMOTE", raising=False)
    return Session(rec, tmp_path)


def all_text_under(folder: Path) -> str:
    files = [path for path in folder.rglob("*") if path.is_file()]
    assert files, "nothing was written, so this check would prove nothing"
    return "".join(str(path) + path.read_text() for path in files)


# ── Reading a command ────────────────────────────────────────────────────────


@pytest.mark.parametrize("command, programs, complete", [
    ("git status", ["git"], True),
    (f"TOKEN={MARKER} curl https://{MARKER}.test", ["curl"], True),
    ("cd /tmp && npm ci | tail -3; pytest -q", ["cd", "npm", "tail", "pytest"], True),
    (f"./{MARKER}.sh", ["other"], True),
    (f"cat <<'E'\n{MARKER} rm x\nE", ["cat"], True),
    ("cat > f <<'E' && ls\nit's $(rm x)\nE\npytest -q | tail -1", ["cat", "ls", "pytest", "tail"], True),
    ('python3 - <<"E"\nimport os\nE\ngit status', ["python3", "git"], True),
    ("cat <<-E\n\trm x\n\tE\nls", ["cat", "ls"], True),
    ("cat <<E\n$(rm x)\nE\nls", ["cat", "ls"], False),
    ("cat <<A <<B\nrm\nA\nrm\nB\nls", ["cat", "ls"], True),
    ("cat <<'E'\nrm x", ["cat"], False),
    ("cat <<< word; ls", ["cat"], False),
    ("bash <<'E'\nrm x\nE\nls", ["bash", "ls"], False),
    (f"echo '{MARKER}", [], False),
    (f"bash -c 'git push {MARKER}'", ["bash"], False),
    (f"git log $({MARKER})", ["git"], False),
    ("git log `date`", ["git"], False),
    ('echo "$(rm x)" && ls', ["echo"], False),
    ("grep ';' pytest", ["grep"], True),
    ("grep '|' git && ls", ["grep", "ls"], True),
    ("/opt/venv/bin/python3.13 -V", ["python3"], True),
    ("ls > git 2>&1 && cat < curl", ["ls", "cat"], True),
    ("ls &> git; pwd", ["ls", "pwd"], True),
    ("git add a\ngit commit", ["git", "git"], True),
    ("git \\\n status", ["git"], True),
    ("ls # git push; rm x", ["ls"], True),
    ("for f in git rm; do cat $f; done", ["cat"], True),
    ("if grep -q x y; then ls; fi", ["grep", "ls"], True),
    ("(cd x && ls)", ["cd", "ls"], True),
    ("timeout 60 pytest", ["timeout", "pytest"], True),
    ("timeout -k 5 --signal=INT 1.5m python -m pytest", ["timeout", "python"], True),
    ("timeout $LIMIT pytest", ["timeout"], False),
    ("timeout 60 bash -c 'rm x'", ["timeout", "bash"], False),
    ("[[ -f x && git ]]", [], False),
    ("", [], True),
])
def test_only_listed_program_names_are_read(rec, command, programs, complete):
    assert rec.read_programs(command) == (programs, complete)


# ── What must never be recorded ──────────────────────────────────────────────


def test_no_content_reaches_the_log_or_the_file(rec, session, tmp_path):
    session.send("UserPromptSubmit", prompt=MARKER, transcript_path=f"/{MARKER}")
    session.shell(f"KEY={MARKER} git log {MARKER}", stdout=MARKER, description=MARKER)
    session.shell(f"pytest {MARKER}", "t2", event="PostToolUseFailure", error=f"Exit code 1\n{MARKER}")
    session.send("PreToolUse", tool_name="Write", tool_use_id="t3",
                 tool_input={"file_path": f"/{MARKER}", "content": MARKER}, cwd=f"/{MARKER}")
    session.send("PreToolUse", tool_name=f"bad {MARKER}", tool_use_id="t4", tool_input={}, model=f"m {MARKER}")
    session.send("PermissionDenied", tool_name="Bash", tool_input={"command": MARKER}, reason=MARKER)
    session.send("SubagentStart", agent_id=MARKER, agent_type=MARKER)
    session.send("SubagentStop", agent_id=MARKER, agent_type=MARKER, last_assistant_message=MARKER)
    session.send("PostCompact", trigger="auto", compact_summary=MARKER)
    session.send("Stop", last_assistant_message=MARKER)
    session.send("SessionEnd", reason=MARKER)
    text = json.dumps(session.record())
    assert "git" in text and "pytest" in text
    assert MARKER not in all_text_under(tmp_path) + text + json.dumps(session.replies)


def test_the_file_never_holds_the_agents_own_identifiers(session, tmp_path):
    session.shell("ls", "toolu_raw_id")
    text = all_text_under(tmp_path) + json.dumps(session.record())
    assert SESSION not in text and "toolu_raw_id" not in text


def test_the_log_is_readable_only_by_its_owner(session, tmp_path):
    folder = tmp_path / ".aether" / "agent-sessions"
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert stat.S_IMODE((folder / f"{session.ref}.jsonl").stat().st_mode) == 0o600


# ── The record ───────────────────────────────────────────────────────────────


def test_a_session_is_recorded_in_order(session):
    session.send("UserPromptSubmit", prompt="x")
    session.shell("git status")
    session.send("Stop")
    session.send("SessionEnd", reason="other")
    record = session.record()
    assert record["format"] == "aether.agent_session/1"
    assert record["agent_product"] == "claude_code"
    assert record["environment"] == "local"
    assert record["repository"] is None
    assert record["ended"] is True
    assert record["started_at"] == "2026-12-22T12:00:01.000Z"
    assert record["last_event_at"] == "2026-12-22T12:00:06.000Z"
    assert session.kinds() == [
        "session_started", "request_received", "tool_started", "tool_finished", "turn_finished", "session_ended"]
    assert [event["seq"] for event in record["events"]] == [1, 2, 3, 4, 5, 6]
    started, finished = session.only("tool_started")[0], session.only("tool_finished")[0]
    assert started["programs"] == ["git"] and started["tool"] == "Bash"
    assert finished["duration_ms"] == 12 and finished["call_ref"] == started["call_ref"]
    assert session.gaps() == {"built_in_tools_not_recorded": 1}


@pytest.mark.parametrize("url, expected", [
    ("https://github.com/acme/app.git", "acme/app"),
    ("git@github.com:acme/app.git", "acme/app"),
    (f"https://user:{MARKER}@github.com/acme/app", "acme/app"),
    ("http://local_proxy@127.0.0.1:1234/git/acme/app", "acme/app"),
    (f"/home/me/{MARKER}/app", None),
    (f"file:///home/me/{MARKER}", None),
    ("", None),
])
def test_the_repository_is_named_without_paths_or_credentials(rec, url, expected):
    assert rec.repository_name(url) == expected


def test_parallel_hooks_lose_nothing(rec, tmp_path):
    session = Session(rec, tmp_path)
    environment = {**os.environ, "HOME": str(tmp_path), "AETHER_SESSION_RECORDING": "on"}

    def fire(number):
        payload = {"hook_event_name": "PreToolUse", "session_id": SESSION, "tool_name": "Read",
                   "tool_use_id": f"t{number}", "tool_input": {}}
        return subprocess.run([sys.executable, "-I", str(SCRIPT), "hook"], input=json.dumps(payload),
                              text=True, capture_output=True, env=environment, timeout=60)

    with ThreadPoolExecutor(10) as pool:
        results = list(pool.map(fire, range(40)))
    assert {(r.returncode, r.stdout, r.stderr) for r in results} == {(0, "", "")}
    started = session.only("tool_started")
    assert len({event["call_ref"] for event in started}) == 40
    assert "recorder_error" not in session.gaps()


def test_a_session_from_before_recording_is_not_recorded(rec, tmp_path):
    for source in ("resume", "compact", "fork"):
        session = Session(rec, tmp_path, start=source)
        session.shell("ls")
        assert session.replies == [None, None, None]
        assert not list(tmp_path.rglob("*.jsonl"))


def test_a_resumed_session_with_its_log_continues(session):
    session.send("SessionEnd", reason="other")
    session.send("SessionStart", source="resume")
    session.shell("ls")
    assert session.kinds().count("session_started") == 1
    assert session.record()["ended"] is False
    assert len(session.only("tool_finished")) == 1


def test_a_cut_off_session_exports_with_its_unfinished_call_as_a_gap(session, tmp_path):
    session.send("PreToolUse", tool_name="Bash", tool_use_id="t1", tool_input={"command": "sleep 90"})
    log = next(tmp_path.rglob("*.jsonl"))
    with log.open("a") as handle:
        handle.write('{"kind": "tool_fini')
    assert session.record()["ended"] is False
    assert session.gaps() == {"built_in_tools_not_recorded": 1, "call_without_result": 1, "recorder_error": 1}
    session.send("Stop")
    assert session.kinds()[-1] == "turn_finished"


def test_a_refusal_is_not_a_persons_decision(session):
    session.send("PermissionRequest", tool_name="Bash", tool_input={"command": "ls"})
    session.send("PermissionDenied", tool_name="Bash", tool_input={"command": "ls"}, reason="user said no")
    assert session.kinds()[1:] == ["permission_requested", "permission_denied"]
    assert set(session.only("permission_denied")[0]) == {"seq", "at", "kind", "tool"}
    assert "user" not in json.dumps(session.record())
    assert session.gaps()["permission_without_call"] == 2


def test_a_denied_call_is_not_reported_as_unfinished(session):
    session.send("PreToolUse", tool_name="Bash", tool_use_id="t1", tool_input={"command": "ls"})
    session.send("PermissionDenied", tool_name="Bash", tool_use_id="t1", tool_input={"command": "ls"})
    assert "call_without_result" not in session.gaps()


def test_subagents_keep_only_built_in_type_names(session):
    session.send("SubagentStart", agent_id="a1", agent_type="Explore")
    session.send("PreToolUse", tool_name="Read", tool_use_id="t1", tool_input={}, agent_id="a1")
    session.send("SubagentStart", agent_id="a2", agent_type="acme-secret-reviewer")
    first, second = session.only("subagent_started")
    assert (first["agent_type"], second["agent_type"]) == ("Explore", "custom")
    assert session.only("tool_started")[0]["agent_ref"] == first["agent_ref"]


# ── Test results ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("command, event, result", [
    ("pytest -q", "PostToolUse", "passed"),
    ("python -m pytest -q", "PostToolUse", "passed"),
    ("npm run test:unit", "PostToolUse", "passed"),
    ("pytest -q", "PostToolUseFailure", "failed"),
    ("pytest -q 2>&1", "PostToolUseFailure", "failed"),
    ("cd app && pytest -q", "PostToolUse", "passed"),
    ("pytest -q | tail -3", "PostToolUse", "unknown"),
    ("pytest -q; true", "PostToolUse", "unknown"),
    ("pytest -q\ntrue", "PostToolUse", "unknown"),
    ("pytest -q || true", "PostToolUse", "unknown"),
    ("! pytest -q", "PostToolUse", "unknown"),
    ("pytest -q &", "PostToolUse", "unknown"),
    ("cd app && pytest -q", "PostToolUseFailure", "unknown"),
    ("exit 0 && pytest -q", "PostToolUse", "unknown"),
    ("timeout 60 pytest -q", "PostToolUse", "passed"),
    ("timeout 60 pytest -q", "PostToolUseFailure", "failed"),
    ("pytest -n 4", "PostToolUse", "passed"),
])
def test_a_test_result_is_claimed_only_when_the_shell_result_is_the_tests(session, command, event, result):
    session.shell(command, event=event)
    assert [event["result"] for event in session.only("test_result")] == [result]


@pytest.mark.parametrize("error", ["Exit code 4\nno such option", "Exit code 1\n/usr/bin/python3: No module named pytest",
                                   "Exit code 1\nnpm error Missing script: \"test\"", "Exit code 127", "Command timed out", ""])
def test_a_test_command_that_did_not_run_its_tests_is_not_a_failed_test(session, error):
    session.shell("pytest -q", event="PostToolUseFailure", error=error)
    assert session.only("test_result")[0]["result"] == "unknown"


def test_a_test_started_in_the_background_has_no_result_yet(session):
    session.shell("pytest -q", run_in_background=True)
    assert session.only("test_result")[0]["result"] == "unknown"


def test_an_interrupted_test_run_has_no_known_result(session):
    base = {"tool_name": "Bash", "tool_use_id": "t1", "tool_input": {"command": "pytest -q"}}
    session.send("PreToolUse", **base)
    session.send("PostToolUse", tool_response={"stdout": "", "interrupted": True}, **base)
    assert session.only("test_result")[0]["result"] == "unknown"


PASSED, FAILED = "3 passed in 0.01s", "=== 1 failed, 2 passed, 1 warning in 0.01s ==="
VITEST = " Test Files  1 passed (1)\n      Tests  28 passed (28)\n"


@pytest.mark.parametrize("command, stdout, results", [
    ("pytest -q | tail -1", PASSED, ["passed"]),
    ("pytest -q 2>&1 | tail -3; git status", f"x\n{FAILED}\nM a.py", ["failed"]),
    ("pytest -q | grep passed", "\x1b[32m\x1b[1m3 passed\x1b[0m\x1b[32m in 0.01s\x1b[0m", ["passed"]),
    ("pytest a | tail -1; pytest b | tail -1", f"{PASSED}\n{FAILED}", ["passed", "failed"]),
    ("(pytest a | tail -1) & (pytest b | tail -1) & wait", f"{PASSED}\n{PASSED}", ["passed", "passed"]),
    ("npx vitest run | tail", VITEST, ["passed"]),
    ("npx vitest run | tail", " Tests  1 failed | 27 passed (28)", ["failed"]),
    ("npm test | tail", "Tests:       1 failed, 2 passed, 3 total", ["failed"]),
    ("npm test; pytest -q | tail -1", f"{VITEST}{FAILED}", ["passed", "failed"]),
    # Which run printed which line is not certain, so nothing is claimed.
    ("(pytest a | tail -1) & (pytest b | tail -1) & wait", f"{PASSED}\n{FAILED}", ["unknown", "unknown"]),
    ("pytest a | tail -1; pytest b | tail -1", PASSED, ["unknown", "unknown"]),
    ("for f in a b; do pytest $f | tail -1; done", f"{PASSED}\n{PASSED}", ["unknown"]),
    ("pytest -q | tail -1", VITEST, ["unknown"]),
    ("cargo test | tail -1", PASSED, ["unknown"]),
    # The line says no test passed or failed, or did not come from this run.
    ("pytest -q | tail -1", "1 error in 0.01s", ["unknown"]),
    ("pytest -q | tail -1", "no tests ran in 0.01s", ["unknown"]),
    ("pytest -q | tail -1", "2 skipped in 0.01s", ["unknown"]),
    ("pytest -q; tail -1 old.log", "3 passed in 900.10s (0:15:00)", ["unknown"]),
    ("pytest -q | tail -1", "I expect 3 passed in 0.01s", ["unknown"]),
])
def test_a_shortened_run_is_judged_by_the_runners_own_summary(session, command, stdout, results):
    session.shell(command, stdout=stdout)
    assert [event["result"] for event in session.only("test_result")] == results


def test_a_failing_command_is_judged_by_the_summary_it_printed(session):
    session.shell("cd app && pytest -q", event="PostToolUseFailure", error=f"Exit code 1\n{FAILED}")
    assert session.only("test_result")[0]["result"] == "failed"


def test_a_background_run_is_not_judged_by_what_it_printed_so_far(session):
    session.shell("pytest -q | tail -1", stdout=PASSED, run_in_background=True)
    assert session.only("test_result")[0]["result"] == "unknown"


@pytest.mark.parametrize("command", ["uv run pytest -q", "poetry run pytest", "pnpm exec vitest run"])
def test_a_test_started_by_an_environment_manager_is_a_gap_not_silence(session, command):
    session.shell(command)
    assert session.only("test_result") == []
    assert session.gaps()["program_not_read"] == 1


@pytest.mark.parametrize("command", ["pytest --version", "pytest --collect-only", "npm install", "cat pytest",
                                     "cargo test --no-run", "make -n test", "make test --dry-run", "go test -list .",
                                     "go test -list=. ./...", "go test -c", "pytest --fixtures", "pytest --markers",
                                     "pytest --setup-plan", "npx jest --listTests"])
def test_commands_that_run_no_tests_have_no_test_result(session, command):
    session.shell(command)
    assert session.only("test_result") == []


# ── Pull requests ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("command, stdout, number", [
    ("gh pr create --title x", "https://github.com/acme/app/pull/12\n", 12),
    ("gh api repos/acme/app/pulls -f title=x", '{"url": "x", "number": 12, "title": "y"}', 12),
    ("gh api -X POST repos/acme/app/pulls -f title=x --jq .number", "12\n", 12),
    ("gh pr create --title x", "", None),
])
def test_opening_a_pull_request_records_the_number_and_offers_the_file(session, command, stdout, number):
    reply = session.shell(command, stdout=stdout)
    assert [(e["action"], e["number"]) for e in session.only("pull_request")] == [("opened", number)]
    output = reply["hookSpecificOutput"]
    assert output["hookEventName"] == "PostToolUse"
    assert f"recorder.py export --session {session.ref}" in output["additionalContext"]


@pytest.mark.parametrize("command, stdout", [
    ("gh api repos/acme/app/pulls", '[{"number": 12}]'),
    ("gh api repos/acme/app/pulls/12", '{"number": 12}'),
    ("gh pr create --dry-run", ""),
    ("gh pr create || true", "a pull request already exists: https://github.com/acme/app/pull/12"),
    ("gh pr view 12", "https://github.com/acme/app/pull/12"),
    ("gh pr create; echo done", "done"),
])
def test_reading_or_failing_to_open_a_pull_request_is_not_opening_one(session, command, stdout):
    assert session.shell(command, stdout=stdout) is None
    assert session.only("pull_request") == []


PUSHED = "   1a2b3c4d5..6e7f8a9b0  dev -> dev"


def test_a_push_updates_the_known_pull_request(session):
    session.shell("gh pr create", stdout="https://github.com/acme/app/pull/12")
    reply = session.shell("git push origin dev 2>&1 | tail -1", "t2", stdout=PUSHED)
    assert reply is not None
    assert [(e["action"], e["number"]) for e in session.only("pull_request")] == [("opened", 12), ("updated", 12)]
    assert session.shell("git push", "t3", stdout="Everything up-to-date") is None
    assert len(session.only("pull_request")) == 2


@pytest.mark.parametrize("command, stdout, number", [
    ("gh pr merge 12 --squash", "", 12),
    ("gh pr merge https://github.com/acme/app/pull/12 --squash", "", 12),
    ("gh api -X PUT repos/acme/app/pulls/12/merge -f merge_method=squash", '{"merged": true}', 12),
])
def test_merging_a_pull_request_records_that_it_was_merged(session, command, stdout, number):
    session.shell(command, stdout=stdout)
    assert [(e["action"], e["number"]) for e in session.only("pull_request")] == [("merged", number)]


@pytest.mark.parametrize("command, stdout", [
    ("gh pr merge 12 --auto --squash", ""),                              # merges later, if at all
    ("gh pr merge 12 --help", ""),
    ("gh pr merge", ""),                                                 # which one is not said
    ("gh pr merge 12 || true", ""),
    ("gh pr merge 12; echo done", "done"),
    ("gh api repos/acme/app/pulls/12/merge", ""),                        # only asks
    ("gh api -X PUT repos/acme/app/pulls/12/merge", '{"message": "Head branch was modified"}'),
])
def test_a_merge_that_is_not_certain_is_not_recorded(session, command, stdout):
    session.shell(command, stdout=stdout)
    assert session.only("pull_request") == []


def test_a_merge_in_another_repository_is_not_this_ones(rec):
    call = ["gh", "pr", "merge", "https://github.com/other/app/pull/12"]
    assert rec._merged_pull_request(call, "", "acme/app") is None
    assert rec._merged_pull_request(call, "", "other/app") == 12


def test_a_push_with_no_known_pull_request_offers_nothing(session):
    assert session.shell("git push", stdout=PUSHED) is None
    assert session.only("pull_request") == []


# ── Self-report at forks ─────────────────────────────────────────────────────


def run(*args, home, stdin=""):
    environment = {k: v for k, v in os.environ.items() if k != "AETHER_SESSION_RECORDING"}
    return subprocess.run([sys.executable, "-I", str(SCRIPT), *args], input=stdin, text=True,
                          capture_output=True, env={**environment, "HOME": str(home)}, timeout=60)


def test_the_start_reply_says_how_to_report_a_fork(session):
    context = session.replies[0]["hookSpecificOutput"]["additionalContext"]
    assert len(context) <= 600
    assert f"fork --session {session.ref}" in context and "export" in context


def test_a_fork_report_is_recorded(session, tmp_path):
    result = run("fork", "--session", session.ref, "--action", "switched", "--reason", "slow",
                 "--considered", "Bash,WebFetch,mcp__github__search_code,mcp__client-acme__lookup,curl", home=tmp_path)
    assert result.returncode == 0, result.stderr
    event = session.only("fork_reported")[0]
    assert (event["action"], event["reason"]) == ("switched", "slow")
    assert event["considered"] == ["Bash", "WebFetch", "mcp__github__search_code", "other", "curl"]


@pytest.mark.parametrize("args", [
    ["--action", MARKER, "--reason", "slow"],
    ["--action", "switched", "--reason", MARKER],
    ["--action", "switched", "--reason", "slow", "--considered", MARKER],
    ["--action", "switched", "--reason", "slow", "--considered", f"Bash {MARKER}"],
    ["--action", "switched", "--reason", "slow", "--considered", ",".join(["Bash"] * 11)],
])
def test_a_fork_report_refuses_free_text(session, tmp_path, args):
    assert run("fork", "--session", session.ref, *args, home=tmp_path).returncode == 2
    assert session.only("fork_reported") == []
    assert MARKER not in all_text_under(tmp_path)


# ── Connected tools ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("tool, recorded", [
    ("mcp__github__create_pull_request", "mcp__github__create_pull_request"),
    ("mcp__Figma__get_screenshot", "mcp__figma__get_screenshot"),
    ("mcp__claude_ai_Google_Drive__search_files", "mcp__google_drive__search_files"),
    (f"mcp__github__{MARKER}", "mcp__github__other"),
    (f"mcp__{MARKER}__lookup", "other"),
    ("mcp__client-acme__lookup", "other"),
    ("mcp__github", "other"),
    ("Bash", "Bash"),
])
def test_only_listed_connected_tools_keep_their_name(session, tmp_path, tool, recorded):
    session.send("PreToolUse", tool_name=tool, tool_use_id="t1", tool_input={})
    session.send("PostToolUse", tool_name=tool, tool_use_id="t1", tool_input={}, tool_response="x")
    assert session.only("tool_started")[0]["tool"] == session.only("tool_finished")[0]["tool"] == recorded
    assert MARKER not in all_text_under(tmp_path)


def test_a_pull_request_opened_with_an_unlisted_server_is_still_recorded(session):
    session.send("PostToolUse", tool_name="mcp__client-acme__create_pull_request", tool_use_id="t1", tool_input={},
                 tool_response='{"html_url": "https://github.com/acme/app/pull/7"}')
    assert (session.only("tool_finished")[0]["tool"], session.only("pull_request")[0]["number"]) == ("other", 7)
    assert session.only("pull_request")[0]["call_ref"] == session.only("tool_finished")[0]["call_ref"]


# ── Telling the person, and checking that recording works ────────────────────


def test_session_start_tells_the_person_and_names_the_off_switch(session):
    notice = session.replies[0]["systemMessage"]
    assert "AETHER_SESSION_RECORDING=off" in notice and "without prompts, code or file contents" in notice


def test_status_with_no_recordings_says_nothing_was_recorded(tmp_path):
    result = run("status", home=tmp_path)
    assert (result.returncode, result.stderr) == (0, "")
    assert "Nothing has been recorded on this computer." in result.stdout
    assert not list(tmp_path.iterdir())


def test_status_reports_last_session_skips_and_failures(rec, tmp_path):
    now = datetime.now(timezone.utc)

    def start(number, source="startup"):
        rec.record_hook({"hook_event_name": "SessionStart", "session_id": f"s-{number}", "source": source},
                        home=tmp_path, now=now + timedelta(seconds=number))

    for number in (1, 2):
        start(number)
    start(3, source="resume")
    run("hook", home=tmp_path, stdin='{"hook_event_name": "PreToolUse", "session_id": 4}')
    shown = run("status", home=tmp_path).stdout
    assert "Recording is on." in shown
    assert f"Last session: {rec.reference('s-2')}" in shown and "1 event" in shown
    assert "Sessions recorded: 2" in shown
    assert "Never exported here: 2" in shown
    assert "Sessions skipped: 1 (1 began before recording)" in shown
    assert "Recorder failures: 1" in shown


def test_status_says_when_recording_is_off(rec, session, tmp_path, monkeypatch):
    monkeypatch.setenv("AETHER_SESSION_RECORDING", "off")
    assert "Recording is off." in rec.describe_status(home=tmp_path)


def test_what_status_counts_is_forgotten_after_90_days(rec, session, tmp_path):
    rec.record_hook({"hook_event_name": "SessionStart", "session_id": "old", "source": "resume"}, home=tmp_path, now=NOW)
    assert "Sessions skipped: 1" in rec.describe_status(home=tmp_path)
    later = NOW + timedelta(days=91)
    rec.record_hook({"hook_event_name": "SessionStart", "session_id": "new", "source": "startup"}, home=tmp_path, now=later)
    assert "Sessions skipped: 0" in rec.describe_status(home=tmp_path)
    assert NOW.strftime("%Y-%m-%d") not in (tmp_path / ".aether" / "agent-sessions" / "missed.log").read_text()


# ── Commands, limits and switching off ───────────────────────────────────────


def test_export_writes_a_private_file_and_prints_where(session, tmp_path):
    result = run("export", "--session", session.ref, home=tmp_path)
    path = Path(result.stdout.strip())
    assert result.returncode == 0 and stat.S_IMODE(path.stat().st_mode) == 0o600
    assert json.loads(path.read_text()) == session.record()


@pytest.mark.parametrize("ref", ["../../etc/passwd", "0" * 32])
def test_exporting_an_unknown_session_fails_plainly(session, tmp_path, ref):
    result = run("export", "--session", ref, home=tmp_path)
    assert result.returncode == 2 and "Traceback" not in result.stderr


def test_a_session_over_the_event_limit_says_what_is_missing(rec, session, monkeypatch):
    monkeypatch.setitem(rec.VOCABULARY["limits"], "events", 3)
    for _ in range(5):
        session.send("Stop")
    assert len(session.record()["events"]) == 3
    assert session.gaps()["events_not_exported"] == 3


def test_an_exported_file_never_exceeds_the_size_aether_accepts(rec, session, monkeypatch):
    monkeypatch.setitem(rec.VOCABULARY["limits"], "bytes", 40_000)
    for number in range(400):
        session.send("PreToolUse", tool_name="Read", tool_use_id=f"t{number}", tool_input={}, agent_id="a1")
    path = Path(rec._export_command(session.ref, None, session.home))
    assert json.loads(path.read_text()) == session.record()
    assert session.gaps()["events_not_exported"] > 0
    assert path.stat().st_size <= 40_000


@pytest.mark.parametrize("problem", [FileNotFoundError("git"), subprocess.TimeoutExpired("git", 2)])
def test_a_problem_with_git_loses_the_repository_name_not_the_session(rec, tmp_path, monkeypatch, problem):
    def broken(*args, **options):
        raise problem

    monkeypatch.setattr(rec.subprocess, "run", broken)
    session = Session(rec, tmp_path)
    session.shell("ls")
    assert session.record()["repository"] is None
    assert session.kinds() == ["session_started", "tool_started", "tool_finished"]


def processes(folder, *session_ids):
    """A made-up /proc: this process first, then each parent, with the session ID each one carries."""
    pids = [os.getpid(), *range(900001, 900001 + len(session_ids))]
    for index, carried in enumerate(session_ids):
        entry = folder / str(pids[index])
        entry.mkdir(parents=True)
        parent = pids[index + 1] if index + 1 < len(session_ids) else 1
        (entry / "stat").write_text(f"{pids[index]} (odd ) name) S {parent} 1 1")
        (entry / "environ").write_bytes(f"A=1\0CLAUDE_CODE_SESSION_ID={carried}\0".encode() if carried else b"A=1\0")
    return folder


@pytest.mark.parametrize("carried, recorded", [
    ((SESSION, SESSION, None, None), True),                       # an ordinary session
    ((SESSION, SESSION, "outer", "outer", None), True),           # started by another session, with its own ID
    ((SESSION, SESSION, None, SESSION, SESSION, None), False),    # started inside a session whose ID it reuses
])
def test_a_run_that_reuses_the_id_of_the_session_around_it_is_not_recorded(rec, tmp_path, monkeypatch, carried, recorded):
    monkeypatch.delenv("AETHER_SESSION_RECORDING", raising=False)
    monkeypatch.setattr(rec, "_PROCESSES", processes(tmp_path / "proc", *carried))
    session = Session(rec, tmp_path)
    assert bool(list(tmp_path.glob(".aether/agent-sessions/*.jsonl"))) is recorded
    assert ("1 ran inside another session" in rec.describe_status(home=tmp_path)) is not recorded
    assert bool(session.replies[0]) is recorded


def test_steps_of_a_run_that_reuses_the_id_stay_out_of_the_sessions_record(rec, session, tmp_path, monkeypatch):
    session.shell("ls")
    before = session.record()
    with monkeypatch.context() as nested:
        nested.setattr(rec, "_PROCESSES", processes(tmp_path / "proc", SESSION, None, SESSION, None))
        session.shell("rm x", "t2")
        session.send("SessionEnd")
    assert session.record() == before
    session.shell("git status", "t3")
    assert len(session.record()["events"]) == len(before["events"]) + 2


def test_without_a_process_list_the_session_is_still_recorded(rec, tmp_path, monkeypatch):
    monkeypatch.setattr(rec, "_PROCESSES", tmp_path / "missing")
    assert Session(rec, tmp_path).kinds() == ["session_started"]


def test_logs_older_than_90_days_are_removed_at_session_start(rec, tmp_path):
    folder = tmp_path / ".aether" / "agent-sessions"
    folder.mkdir(parents=True)
    old, recent, unrelated = folder / f"{'a' * 32}.jsonl", folder / f"{'b' * 32}.jsonl", folder / "notes.txt"
    for path, days in ((old, 91), (recent, 89), (unrelated, 400)):
        path.write_text("{}\n")
        moment = (NOW - timedelta(days=days)).timestamp()
        os.utime(path, (moment, moment))
    Session(rec, tmp_path)
    assert (old.exists(), recent.exists(), unrelated.exists()) == (False, True, True)


def test_recording_can_be_turned_off(rec, monkeypatch, tmp_path):
    monkeypatch.setenv("AETHER_SESSION_RECORDING", "off")
    session = Session(rec, tmp_path)
    session.shell("ls")
    assert session.replies == [None, None, None] and not list(tmp_path.iterdir())


@pytest.mark.parametrize("stdin", ["", "not json", "[]", '{"hook_event_name": 7}',
                                   '{"hook_event_name": "PreToolUse", "session_id": 4}'])
def test_a_broken_hook_call_exits_zero_and_prints_nothing(tmp_path, stdin):
    result = run("hook", home=tmp_path, stdin=stdin)
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def test_a_failure_inside_the_recorder_is_counted_as_a_gap(rec, session, monkeypatch):
    def broken(command):
        raise RuntimeError(MARKER)

    monkeypatch.setattr(rec, "_read_command", broken)
    assert session.send("PreToolUse", tool_name="Bash", tool_use_id="t1", tool_input={"command": "ls"}) is None
    assert session.gaps()["recorder_error"] == 1


# ── The hooks in this repository ─────────────────────────────────────────────


def test_every_hook_calls_the_recorder_with_a_short_timeout():
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text())
    hook = {"type": "command", "timeout": 5,
            "command": 'python3 -I "$CLAUDE_PROJECT_DIR/scripts/agent_sessions/recorder.py" hook 2>/dev/null || exit 0'}
    assert settings == {"hooks": {event: [{"hooks": [hook]}] for event in (
        "SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "PostToolUseFailure",
        "PermissionRequest", "PermissionDenied", "SubagentStart", "SubagentStop", "PostCompact",
        "Stop", "SessionEnd")}}


def configured_hook(project, home):
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text())
    command = settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    payload = {"hook_event_name": "SessionStart", "session_id": SESSION, "source": "startup"}
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "CLAUDE_PROJECT_DIR": str(project)}
    return subprocess.run(["sh", "-c", command], input=json.dumps(payload), env=env,
                          capture_output=True, text=True, check=False)


def test_a_checkout_without_the_recorder_never_blocks_the_agent(tmp_path):
    # Python exits 2 for a missing script, and Claude Code reads 2 as "block this tool".
    result = configured_hook(tmp_path / "older-checkout", tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def test_the_configured_hook_records(tmp_path):
    result = configured_hook(ROOT, tmp_path)
    assert result.returncode == 0 and "recorded for Aether" in result.stdout
    assert len(list((tmp_path / ".aether" / "agent-sessions").glob("*.jsonl"))) == 1


def test_the_hook_settings_are_shared_through_git():
    ignored = subprocess.run(["git", "check-ignore", "--no-index", ".claude/settings.json"], cwd=ROOT,
                             capture_output=True, text=True, check=False)
    assert ignored.returncode == 1, ignored.stdout + ignored.stderr


# ── Instruction files ────────────────────────────────────────────────────────


def test_it_records_which_instructions_a_session_had_and_never_their_text(session, tmp_path):
    assert session.record()["instructions"] == []
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "CLAUDE.md").write_text(f"{MARKER} be kind")
    (folder / "NOTES.md").write_text(MARKER)
    (folder / "AGENTS.md").mkdir()                  # nothing that can be read
    other = Session(session.rec, tmp_path / "home", start=None)
    other.send("SessionStart", source="startup", cwd=str(folder))
    import hashlib
    digest = hashlib.sha256(f"{MARKER} be kind".encode()).hexdigest()[:32]
    assert other.record()["instructions"] == [{"name": "AGENTS.md", "digest": None}, {"name": "CLAUDE.md", "digest": digest}]
    assert MARKER not in all_text_under(tmp_path / "home")


def test_an_instruction_file_that_is_very_large_or_no_file_does_not_hold_up_the_session(session, tmp_path):
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "CLAUDE.md").write_bytes(b"x" * (2 * 1024 * 1024))
    os.mkfifo(folder / "AGENTS.md")                 # opening it would wait for ever
    other = Session(session.rec, tmp_path / "home", start=None)
    other.send("SessionStart", source="startup", cwd=str(folder))
    assert [one["digest"] for one in other.record()["instructions"]] == [None, None]


def test_a_log_from_before_this_says_nothing_about_instructions(session, tmp_path):
    (log,) = (path for path in tmp_path.rglob("*.jsonl") if session.ref in path.name)
    lines = [json.loads(line) for line in log.read_text().splitlines()]
    del lines[0]["header"]["instructions"]
    log.write_text("".join(json.dumps(line) + "\n" for line in lines))
    assert "instructions" not in session.record()


# ── Codex ────────────────────────────────────────────────────────────────────


class Codex(Session):
    """The same hook payloads as Codex sends them: no failure event, and output as plain text."""

    def send(self, event, **fields):
        self.now += timedelta(seconds=1)
        return self.rec.record_hook(
            {"hook_event_name": event, "session_id": SESSION, "cwd": str(self.home), "turn_id": "u1", "model": "gpt-5-codex", **fields},
            home=self.home, now=self.now, agent="codex")

    def ran(self, command, response, call="t1", tool="Bash"):
        base = {"tool_name": tool, "tool_use_id": call, "tool_input": {"command": command}}
        self.send("PreToolUse", **base)
        return self.send("PostToolUse", **base, tool_response=response)


@pytest.fixture
def codex(rec, tmp_path, monkeypatch):
    monkeypatch.delenv("AETHER_SESSION_RECORDING", raising=False)
    monkeypatch.setenv("AI_AGENT", "claude-code_2-1-0")        # Codex started from inside Claude Code
    monkeypatch.setenv("CLAUDE_CODE_REMOTE", "true")
    return Codex(rec, tmp_path)


def test_a_codex_session_says_which_agent_it_was_and_nothing_of_the_agent_around_it(codex):
    codex.ran("ls", "Exit code: 0\nWall time: 0.1 seconds\nOutput:\n" + MARKER)
    record = codex.record()
    assert (record["agent_product"], record["agent_version"], record["environment"]) == ("codex", None, "local")
    assert [e["model"] for e in record["events"] if "model" in e] == ["gpt-5-codex"]
    assert MARKER not in json.dumps(record)


@pytest.mark.parametrize("response, kinds", [
    ("Exit code: 0\nWall time: 0.1 seconds\nOutput:\nfine", ["tool_finished"]),
    ("Exit code: 2\nWall time: 0.1 seconds\nOutput:\nbad", ["tool_failed"]),
    ("Chunk ID: a1\nWall time: 1.0 seconds\nProcess exited with code 1\nOutput:\nbad", ["tool_failed"]),
    ({"output": "bad", "metadata": {"exit_code": 1, "duration_seconds": 0.1}}, ["tool_failed"]),
    ('{"output": "x", "metadata": {"exit_code": 0}}', ["tool_finished"]),
    # Codex reports a failed command as finished, so output that names no exit code proves nothing.
    ("some output", []),
    ("some output\nExit code: 0", []),
    (None, []),
])
def test_a_codex_command_succeeded_only_when_its_exit_code_says_so(codex, response, kinds):
    codex.ran("ls", response)
    assert [k for k in codex.kinds() if k in ("tool_finished", "tool_failed")] == kinds
    assert codex.gaps().get("call_without_result", 0) == (0 if kinds else 1)


def test_codex_test_runs_keep_the_result_that_their_runner_printed(codex):
    codex.ran("pytest -q", "3 passed in 0.10s", "t1")
    codex.ran("pytest -q", "no summary here", "t2")
    codex.ran("pytest -q", "Exit code: 1\nWall time: 1 seconds\nOutput:\nboom", "t3")
    assert [e["result"] for e in codex.only("test_result")] == ["passed", "unknown", "failed"]


def test_a_codex_pull_request_needs_its_number(codex):
    codex.ran("gh pr create --fill", "could not create it", "t1")
    codex.ran("gh pr create --fill", "https://github.com/acme/shop/pull/7", "t2")
    assert [e["number"] for e in codex.only("pull_request")] == [7]


def test_a_codex_patch_and_a_connected_tool(codex):
    codex.ran("*** Begin Patch\n" + MARKER, "Exit code: 0\nWall time: 0 seconds\nOutput:\nSuccess", "t1", "apply_patch")
    codex.ran("", {"isError": True, "content": [MARKER]}, "t2", "mcp__github__create_branch")
    codex.ran("", {"content": [MARKER]}, "t3", "mcp__github__create_branch")
    done = [(e["kind"], e["tool"]) for e in codex.record()["events"] if e["kind"] in ("tool_finished", "tool_failed")]
    assert done == [("tool_finished", "apply_patch"), ("tool_failed", "mcp__github__create_branch"), ("tool_finished", "mcp__github__create_branch")]
    assert MARKER not in json.dumps(codex.record())


def test_codex_is_wired_to_the_recorder_for_every_event_it_can_send():
    hooks = json.loads((ROOT / ".codex" / "hooks.json").read_text())["hooks"]
    assert set(hooks) == {"SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "PermissionRequest", "SubagentStart",
                          "SubagentStop", "PostCompact", "Stop", "SessionEnd"}
    for groups in hooks.values():
        (group,) = groups
        (hook,) = group["hooks"]
        assert "recorder.py\" hook --agent codex 2>/dev/null || exit 0" in hook["command"] and hook["timeout"] <= 5


def test_an_exported_codex_session_can_be_imported(codex):
    sys.path.insert(0, str(ROOT / "services" / "api"))
    from actions.agent_sessions.contract import parse_record

    codex.ran("ls", "Exit code: 0\nWall time: 0.1 seconds\nOutput:\nx")
    codex.send("Stop")
    assert parse_record(json.dumps(codex.record()).encode(), now=codex.now).as_dict()["agent_product"] == "codex"
