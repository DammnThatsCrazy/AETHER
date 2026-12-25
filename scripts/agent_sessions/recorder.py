#!/usr/bin/env python3
"""Record what an agent session did, without its content.

Claude Code calls ``recorder.py hook`` on each hook event, and Codex calls
``recorder.py hook --agent codex``. The recorder writes one content-free line per event to ``~/.aether/agent-sessions``. ``export``
turns that log into the file a person can inspect and import into Aether,
``fork`` records why the agent switched tools or gave up, and ``status`` shows
whether recording works.

Prompts, code, file contents, command output, command arguments, file paths,
branch names and free text are read in memory at most, and never written. Of the
instruction files a session began with, only a digest is kept. Every
value written is a number, a hash, a fixed word from ``vocabulary.json``, a
tool or model name, or the repository's name. The name of a connected tool is
kept only when ``vocabulary.json`` lists it, because a private one can name a
client.

Standard library only: this runs on every tool call, on any machine.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, NamedTuple, Optional

ROOT = Path(__file__).resolve().parents[2]
VOCABULARY = json.loads(
    (ROOT / "services" / "api" / "shared" / "agent_sessions" / "vocabulary.json").read_text(encoding="utf-8")
)
PROGRAMS = frozenset(VOCABULARY["programs"])
CONNECTED_TOOLS = VOCABULARY["connected_tools"]
COMMAND = "python3 scripts/agent_sessions/recorder.py"

_REFERENCE, _TOOL, _MCP_TOOL, _MODEL, _REPOSITORY_NAME = (
    re.compile(VOCABULARY["patterns"][name]) for name in ("reference", "tool", "mcp_tool", "model", "repository"))
_VERSION = re.compile(r"claude-code_(\d+)-(\d+)-(\d+)")
_REPOSITORY = re.compile(r"(?:https?://|ssh://|git@)[^/:]+(?::\d+)?[/:](?:.*/)?([A-Za-z0-9._-]+/[A-Za-z0-9._-]+?)(?:\.git)?/?")


# ── Reading a shell command ──────────────────────────────────────────────────


class _Command(NamedTuple):
    calls: list[list[str]]      # the words of each program run, in order
    joins: list[str]            # the operators between and after them
    complete: bool              # False when part of the command could not be read
    negated: bool


_DROPPED = {"for", "done", "fi", "}"}                  # words that start no program
_PREFIXES = {"if", "then", "else", "elif", "while", "until", "do", "{", "!"}
_UNREADABLE = {"[[", "case", "select", "function"}     # their contents are not commands
_WRAPPERS = {"env", "eval", "exec", "nice", "nohup", "sudo", "time", "xargs"}  # run another program
_SHELLS = {"bash", "sh", "zsh"}
# Tools that run another program only after one of these words.
_RUNNERS = {**dict.fromkeys(("hatch", "pdm", "pipenv", "pipx", "poetry", "uv"), {"run"}),
            **dict.fromkeys(("bun", "npm", "pnpm", "yarn"), {"exec", "dlx", "x"})}


_HERE_DOCUMENT = re.compile(r"""<<(-?)[ \t]*(?:'([^'\n]+)'|"([^"$`\\\n]+)"|([A-Za-z0-9_]+))""")


def _skip_documents(command: str, index: int, documents: list[re.Match]) -> tuple[int, bool]:
    """Pass over the text given to commands as input. Returns where it ends, and whether it ran nothing."""
    plain = True
    for document in documents:
        end = document[2] or document[3] or document[4]
        while True:
            if index >= len(command):
                return index, False
            line, _, _ = command[index:].partition("\n")
            index += len(line) + 1
            if (line.lstrip("\t") if document[1] else line) == end:
                break
            # Without quotes around its end word, the shell runs commands inside the text.
            plain = plain and not (document[4] and ("$(" in line or "`" in line))
    return index, plain


def _tokens(command: str) -> tuple[list[tuple[str, str]], bool]:
    """Split into words and operators. Stops at anything it cannot read safely."""
    found: list[tuple[str, str]] = []
    word: Optional[str] = None
    skip_next = False            # the next word is a redirect target
    documents: list[re.Match] = []   # input text that starts on the next line
    complete = True
    index, size = 0, len(command)

    def close() -> None:
        nonlocal word, skip_next
        if word is not None:
            if not skip_next:
                found.append(("word", word))
            word, skip_next = None, False

    while index < size:
        char, following = command[index], command[index + 1:index + 2]
        if char == "\\":
            if following != "\n":
                word = (word or "") + following
            index += 2
        elif char == "'":
            end = command.find("'", index + 1)
            if end < 0:
                return [], False
            word = (word or "") + command[index + 1:end]
            index = end + 1
        elif char == '"':
            index += 1
            word = word or ""
            while index < size and command[index] != '"':
                if command[index] == "`" or command[index:index + 2] == "$(":
                    close()
                    return found, False
                if command[index] == "\\":
                    index += 1
                word += command[index:index + 1]
                index += 1
            if index >= size:
                return [], False
            index += 1
        elif document := _HERE_DOCUMENT.match(command, index):
            if word is not None and word.isdigit():
                word = None
            close()
            documents.append(document)
            index = document.end()
        elif char == "`" or command[index:index + 2] in ("$(", "<(", ">(", "<<"):
            close()
            return found, False
        elif char in "<>" or (char == "&" and following == ">"):
            if word is not None and word.isdigit():
                word = None
            close()
            while index < size and command[index] in "<>&|":
                index += 1
            skip_next = True
        elif char in ";&|()\n":
            close()
            operator = char
            if following == char and char in "&|;":
                operator += char
            elif command[index:index + 2] == "|&":
                operator = "|&"
            found.append(("operator", operator))
            index += len(operator)
            if char == "\n" and documents:
                index, plain = _skip_documents(command, index, documents)
                complete = complete and plain
                documents = []
        elif char == "#" and word is None:
            end = command.find("\n", index)
            index = size if end < 0 else end
        elif char.isspace():
            close()
            index += 1
        else:
            word = (word or "") + char
            index += 1
    close()
    return found, complete and not documents


def _after_timeout(call: list[str]) -> Optional[list[str]]:
    """The command ``timeout`` runs, or None when it cannot be told."""
    index = 1
    while index < len(call) and call[index].startswith("-"):
        index += 2 if call[index] in ("-k", "-s", "--kill-after", "--signal") else 1
    return call[index + 1:] or None if index < len(call) and re.fullmatch(r"[\d.]+[smhd]?", call[index]) else None


def _read_command(command: str) -> _Command:
    tokens, complete = _tokens(command.strip())
    calls: list[list[str]] = []
    joins: list[str] = []
    negated = False
    current: list[str] = []
    for kind, text in [*tokens, ("end", "")]:
        if kind == "word":
            current.append(text)
            continue
        while current and (current[0] in _PREFIXES or re.match(r"[A-Za-z_][A-Za-z0-9_]*\+?=", current[0])):
            negated = negated or current[0] == "!"
            current.pop(0)
        if current and current[0] in _UNREADABLE:
            return _Command(calls, joins, False, negated)
        while current and _program(current[0]) == "timeout":
            calls.append(current)
            current = _after_timeout(current) or []
            complete = complete and bool(current)
        if current and current[0] not in _DROPPED:
            calls.append(current)
            name = _program(current[0])
            reads_commands = any(re.fullmatch(r"-\w*c\w*", w) for w in current[1:]) or _HERE_DOCUMENT.search(command)
            if name in _WRAPPERS or (name in _SHELLS and reads_commands) \
                    or _RUNNERS.get(current[0].rsplit("/", 1)[-1], set()) & set(current[1:]):
                complete = False
        current = []
        if kind == "operator":
            joins.append(text)
    return _Command(calls, joins, complete, negated)


def _program(word: str) -> str:
    name = word.rsplit("/", 1)[-1]
    if re.fullmatch(r"python3\.\d+", name):
        name = "python3"
    return name if name in PROGRAMS else "other"


def read_programs(command: str) -> tuple[list[str], bool]:
    """The programs a command runs, and whether all of it could be read."""
    read = _read_command(command)
    limit = VOCABULARY["limits"]["programs"]
    return [_program(call[0]) for call in read.calls[:limit]], read.complete and len(read.calls) <= limit


# Options that make a runner list, compile or describe tests instead of running them.
_NO_RUN = {"--version", "--help", "-h", "--collect-only", "--co", "--list", "--listTests", "--fixtures",
           "--fixtures-per-test", "--markers", "--setup-only", "--setup-plan", "--no-run", "--dry-run", "--showConfig"}
_NO_RUN_FOR = {"go": {"-c", "-list", "--list", "-n"}, "make": {"-n", "--just-print", "--recon", "-q", "--question"}}


def _test_program(call: list[str]) -> Optional[str]:
    """The test runner this call starts, or None when it runs no tests."""
    name, rest = _program(call[0]), call[1:]
    if (_NO_RUN | _NO_RUN_FOR.get(name, set())) & {word.split("=", 1)[0] for word in rest}:
        return None
    if name in ("python", "python3") and "-m" in rest:
        rest = rest[rest.index("-m") + 1:]
        name, rest = (rest[0], rest[1:]) if rest else ("", [])
        return name if name in ("pytest", "unittest") else None
    if name == "npx":
        rest = [word for word in rest if not word.startswith("-")]
        name, rest = (rest[0], rest[1:]) if rest else ("", [])
        if name in ("jest", "mocha", "vitest"):
            return name
    if name in ("jest", "mocha", "pytest", "vitest"):
        return name
    if name in ("bun", "cargo", "go", "make", "npm", "playwright", "pnpm", "yarn"):
        words = [word for word in rest if not word.startswith("-")]
        if words[:1] == ["run"] and name in ("bun", "npm", "pnpm", "yarn"):
            words = words[1:]
        if words and (words[0] == "test" or (words[0].startswith("test:") and name in ("bun", "npm", "pnpm", "yarn"))):
            return name
    return None


# The line each test runner ends with. It is read to learn the result, never kept.
_SUMMARIES = {
    "pytest": re.compile(r"(?:=+ )?(?P<counts>\d+ [a-z]+(?:, \d+ [a-z]+)*) in (?P<seconds>\d+(?:\.\d+)?)s(?: \([\d:]+\))?(?: =+)?"),
    "vitest": re.compile(r"\s*Tests\s+(?P<counts>\d+ [a-z]+(?: \| \d+ [a-z]+)*) \(\d+\)"),
    "jest": re.compile(r"Tests:\s+(?P<counts>\d+ [a-z]+(?:, \d+ [a-z]+)*), \d+ total"),
}
_RUNS_A_SCRIPT = {"bun", "make", "npm", "pnpm", "yarn"}      # may start any of those runners


def _summaries(output: str, seconds: Optional[float]) -> list[tuple[str, str]]:
    """The runner and result of each summary line, in the order printed."""
    found = []
    for line in re.sub(r"\x1b\[[\d;]*m", "", output).splitlines():
        for runner, pattern in _SUMMARIES.items():
            match = pattern.fullmatch(line.rstrip())
            if not match:
                continue
            took = match.groupdict().get("seconds")
            if took and (seconds is None or float(took) > seconds + 1):
                continue         # longer than the command itself: an earlier run's line
            counts = re.findall(r"[1-9]\d* (failed|passed)\b", match["counts"])
            found.append((runner, "failed" if "failed" in counts else "passed" if counts else "unknown"))
    return found


def _printed_results(read: _Command, programs: list[str], payload: dict, output: str) -> list[str]:
    """Each run's result from the summary it printed, or ``unknown`` unless every run and line pair up."""
    unknown = ["unknown"] * len(programs)
    duration = payload.get("duration_ms")
    # Codex reports no duration, so an earlier run's line cannot be told by its length.
    found = _summaries(output, duration / 1000 if isinstance(duration, (int, float)) else
                       float("inf") if payload.get("turn_id") else None)
    if not read.complete or len(found) != len(programs):
        return unknown
    if "&" in read.joins and len({result for _, result in found}) > 1:
        return unknown           # runs at the same time finish in any order
    if "&" in read.joins:
        order = {runner: index for index, runner in enumerate(programs)}
        found.sort(key=lambda line: order.get(line[0], len(order)))
    pairs = zip(programs, found)
    if not all(program == runner or program in _RUNS_A_SCRIPT for program, (runner, _) in pairs):
        return unknown
    return [result for _, result in found]


def _test_results(read: _Command, programs: list[str], payload: dict, succeeded: bool, output: str) -> list[str]:
    """One result for each test run, from the shell's result or else the runner's own summary."""
    response = payload.get("tool_response")
    in_background = _dict(payload.get("tool_input")).get("run_in_background") or _dict(response).get("backgroundTaskId")
    if in_background or payload.get("is_interrupt") or _dict(response).get("interrupted"):
        return ["unknown"] * len(programs)
    result = _shell_result(read, payload, succeeded)
    return [result] * len(programs) if result != "unknown" else _printed_results(read, programs, payload, output)


def _shell_result(read: _Command, payload: dict, succeeded: bool) -> str:
    """The tests' own result, or ``unknown`` when the shell's result is not theirs."""
    left_early = any(call[0] in ("exit", "return") for call in read.calls)
    if left_early or not read.complete or read.negated:
        return "unknown"
    if succeeded:
        return "passed" if set(read.joins) <= {"&&"} else "unknown"
    # Only exit code 1 (101 for cargo) means tests ran and failed. Other codes
    # mean the runner could not start, was misused, or was stopped.
    codes = ("1", "101") if any(_program(call[0]) == "cargo" for call in read.calls) else ("1",)
    error = str(payload.get("error") or "")
    if re.search(r"No module named '?(pytest|unittest)\b|Missing script", error):
        return "unknown"
    match = re.match(r"\s*(?:Error: )?Exit code (\d+)\b", error)
    return "failed" if match and match[1] in codes and not read.joins else "unknown"


# ── Pull requests ────────────────────────────────────────────────────────────


def _opens_pull_request(call: list[str]) -> bool:
    if _program(call[0]) != "gh":
        return False
    if call[1:3] == ["pr", "create"]:
        return not {"--dry-run", "--web", "-w", "--help"} & set(call)
    return (call[1:2] == ["api"] and any(re.fullmatch(r"/?repos/[^/]+/[^/]+/pulls", word) for word in call)
            and _method(call) == "POST")


def _method(call: list[str]) -> str:
    method = "POST" if any(re.match(r"-[fF]|--(raw-)?field|--input", word) for word in call) else "GET"
    for index, word in enumerate(call):
        if word in ("-X", "--method") and index + 1 < len(call):
            method = call[index + 1]
        elif re.match(r"-X\w|--method=", word):
            method = re.sub(r"-X|--method=", "", word)
    return method.upper()


def _merged_pull_request(call: list[str], output: str, repository: Optional[str]) -> Optional[int]:
    """The number of the pull request this call merged, or None where that is not certain."""
    if _program(call[0]) != "gh":
        return None
    if call[1:3] == ["pr", "merge"]:
        if {"--auto", "--disable-auto", "--help", "-h"} & set(call) or len(call) < 4:
            return None
        return _pull_request_number(call[3], repository)
    path = next((match for word in call if (match := re.fullmatch(r"/?repos/([^/]+/[^/]+)/pulls/(\d{1,9})/merge", word))), None)
    if call[1:2] != ["api"] or path is None or _method(call) != "PUT" or not re.search(r'"merged"\s*:\s*true\b', output):
        return None
    return int(path[2]) if repository is None or path[1].lower() == repository.lower() else None


def _pull_request_number(text: str, repository: Optional[str]) -> Optional[int]:
    link = re.search(r"([A-Za-z0-9._-]+/[A-Za-z0-9._-]+)/pulls?/(\d{1,9})\b", text)
    if link:
        same = repository is None or link[1].lower() == repository.lower()
        return int(link[2]) if same else None
    number = re.search(r'"number"\s*:\s*(\d{1,9})\b', text) or re.fullmatch(r"\s*(\d{1,9})\s*", text)
    return int(number[1]) if number else None


def _pull_request(read: _Command, output: str, log: "_Log") -> Optional[dict]:
    if any(_opens_pull_request(call) for call in read.calls):
        if "already exists" in output:
            return None
        number = _pull_request_number(output, log.repository)
        certain = read.complete and not read.negated and set(read.joins) <= {"&&"}
        return {"action": "opened", "number": number} if number is not None or certain else None
    if read.complete and not read.negated and set(read.joins) <= {"&&"}:
        for call in read.calls:
            if (number := _merged_pull_request(call, output, log.repository)) is not None:
                return {"action": "merged", "number": number}
    pushes = any(_program(call[0]) == "git" and "push" in call for call in read.calls)
    if pushes and "rejected" not in output and re.search(r"[0-9a-f]{7,}\.\.\.?[0-9a-f]{7,}\s+\S+\s+->", output):
        known = [event for event in log.events if event["kind"] == "pull_request"]
        if known:
            return {"action": "updated", "number": known[-1]["number"]}
    return None


# ── The log ──────────────────────────────────────────────────────────────────


def reference(identifier: str) -> str:
    return hashlib.sha256(identifier.encode("utf-8")).hexdigest()[:32]


def _folder(home: Path) -> Path:
    return home / ".aether" / "agent-sessions"


def _stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _is_off() -> bool:
    return os.environ.get("AETHER_SESSION_RECORDING", "").lower() == "off"


def _open_folder(home: Path) -> Path:
    folder = _folder(home)
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    folder.chmod(0o700)
    return folder


def _append(path: Path, line: dict) -> None:
    data = (json.dumps(line, separators=(",", ":")) + "\n").encode("utf-8")
    flags = os.O_RDWR | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    handle = os.open(path, flags, 0o600)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX)
        size = os.fstat(handle).st_size
        if size and os.pread(handle, 1, size - 1) != b"\n":
            data = b"\n" + data      # a killed process left half a line
        os.write(handle, data)
    finally:
        os.close(handle)


class _Log:
    """One session's log: a header line, then one line per event."""

    def __init__(self, session_ref: str, home: Path) -> None:
        self.path = _folder(home) / f"{session_ref}.jsonl"
        self._lines: Optional[list[dict]] = None
        self.damaged = 0

    def exists(self) -> bool:
        return self.path.is_file()

    def append(self, line: dict) -> None:
        _append(self.path, line)
        self._lines = None

    def lines(self) -> list[dict]:
        if self._lines is None:
            self._lines, self.damaged = self.read(self.path)
        return self._lines

    @staticmethod
    def read(path: Path) -> tuple[list[dict], int]:
        """The lines of a log, and how many could not be read."""
        lines, damaged = [], 0
        for raw in path.read_bytes().splitlines():
            try:
                line = json.loads(raw)
            except ValueError:
                line = None
            if isinstance(line, dict):
                lines.append(line)
            else:
                damaged += 1
        return lines, damaged

    @property
    def header(self) -> dict:
        return next((line["header"] for line in self.lines() if "header" in line), {})

    @property
    def repository(self) -> Optional[str]:
        return self.header.get("repository")

    @property
    def events(self) -> list[dict]:
        return [line for line in self.lines() if line.get("kind") in VOCABULARY["event_kinds"]]


# ── What was not recorded ────────────────────────────────────────────────────

_MISSED = {"before_recording": "began before recording", "inside_another": "ran inside another session"}


def _missed_log(home: Path) -> Path:
    return _folder(home) / "missed.log"


def _note_missed(why: str, home: Path, now: datetime) -> None:
    """Count a session that was skipped, or a hook call that failed. Names neither."""
    _open_folder(home)
    _append(_missed_log(home), {"at": _stamp(now), "why": why})


def _missed(home: Path) -> list[dict]:
    return _Log.read(_missed_log(home))[0] if _missed_log(home).is_file() else []


def _forget_missed_before(oldest: datetime, home: Path) -> None:
    if not any(str(line.get("at")) < _stamp(oldest) for line in _missed(home)):
        return
    with open(_missed_log(home), "r+", encoding="utf-8") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        kept = [line for line in _missed(home) if str(line.get("at")) >= _stamp(oldest)]
        file.truncate(0)
        file.writelines(json.dumps(line, separators=(",", ":")) + "\n" for line in kept)


def repository_name(url: str) -> Optional[str]:
    """``owner/name`` from a remote address, or None for a local path."""
    match = _REPOSITORY.fullmatch(url.strip())
    return match[1] if match and _REPOSITORY_NAME.fullmatch(match[1]) else None


_MAX_INSTRUCTIONS = 1024 * 1024


def _repository(cwd: Any) -> Optional[str]:
    if not isinstance(cwd, str) or not os.path.isdir(cwd):
        return None
    try:
        result = subprocess.run(["git", "-C", cwd, "config", "--get", "remote.origin.url"],
                                capture_output=True, text=True, timeout=2, check=False)
    except (OSError, subprocess.SubprocessError):
        return None              # the session still counts without its repository's name
    return repository_name(result.stdout)


_PROCESSES = Path("/proc")       # Linux only; elsewhere every run is taken at its word


def _instructions(cwd: Any) -> list[dict]:
    """The instruction files of the project folder, each with a digest of its text. The text is not kept."""
    found = []
    for name in VOCABULARY["instruction_files"] if isinstance(cwd, str) else ():
        path, digest = Path(cwd) / name, None
        try:
            if not path.exists():
                continue
            if path.is_file() and path.stat().st_size <= _MAX_INSTRUCTIONS:     # opening a pipe would wait for ever
                digest = hashlib.sha256(path.read_bytes()).hexdigest()[:32]
        except (OSError, ValueError):
            pass
        found.append({"name": name, "digest": digest})
    return found


def _reuses_an_outer_session_id(session_id: str) -> bool:
    """Whether this agent was started inside another session and took over its ID.

    An agent passes its session ID to what it starts, but does not carry it
    itself. So the ID ends at the agent that called this hook. Meeting it again
    further up means the ID belongs to a session around this one.
    """
    process, passed_agent = os.getpid(), False
    try:
        while process > 1:
            entry = _PROCESSES / str(process)
            carries = f"CLAUDE_CODE_SESSION_ID={session_id}".encode() in (entry / "environ").read_bytes().split(b"\0")
            if carries and passed_agent:
                return True
            passed_agent = passed_agent or not carries
            process = int((entry / "stat").read_text(errors="replace").rpartition(")")[2].split()[1])
    except (OSError, ValueError, IndexError):
        pass                     # another user's process, or no process list
    return False


def _open_log(log: _Log, payload: dict, home: Path, now: datetime, agent: str) -> None:
    folder = _open_folder(home)
    oldest = now - timedelta(days=VOCABULARY["limits"]["retention_days"])
    for path in folder.iterdir():
        if (path.suffix in (".json", ".jsonl") and _REFERENCE.fullmatch(path.stem)
                and path.stat().st_mtime < oldest.timestamp()):
            path.unlink(missing_ok=True)
    _forget_missed_before(oldest, home)
    if log.exists():
        return
    # These two are Claude Code's own. Codex started inside it sees them too, but they are not about Codex.
    claude = agent == "claude_code"
    version = _VERSION.match(os.environ.get("AI_AGENT", "")) if claude else None
    log.append({"header": {
        "agent_product": agent,
        "agent_version": ".".join(version.groups()) if version else None,
        "environment": "cloud" if claude and os.environ.get("CLAUDE_CODE_REMOTE") == "true" else "local",
        "repository": _repository(payload.get("cwd")),
        "instructions": _instructions(payload.get("cwd")),
    }})
    log.append({"kind": "session_started", "at": _stamp(now)})


# ── Hook events ──────────────────────────────────────────────────────────────

_SIMPLE = {"UserPromptSubmit": "request_received", "Stop": "turn_finished",
           "PostCompact": "context_compacted", "SessionEnd": "session_ended"}
_TOOL_KINDS = {"PreToolUse": "tool_started", "PostToolUse": "tool_finished", "PostToolUseFailure": "tool_failed",
               "PermissionRequest": "permission_requested", "PermissionDenied": "permission_denied"}
_SUBAGENT = {"SubagentStart": "subagent_started", "SubagentStop": "subagent_finished"}


def recorded_tool(name: Any) -> str:
    """The name to record for a tool: a connected one keeps its name only when it is listed."""
    if not isinstance(name, str) or not _TOOL.fullmatch(name):
        return "other"
    if not name.startswith("mcp__"):
        return name
    server, _, tool = name.removeprefix("mcp__").partition("__")
    server = server.lower().removeprefix("claude_ai_").replace("-", "_")
    if server not in CONNECTED_TOOLS or not tool:
        return "other"
    return f"mcp__{server}__{tool if tool in CONNECTED_TOOLS[server] else 'other'}"


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _add_reference(event: dict, field: str, value: Any) -> None:
    if isinstance(value, str) and value:
        event[field] = reference(value)


def _output(payload: dict) -> str:
    response = payload.get("tool_response")
    if isinstance(response, dict) and "stdout" in response:
        return f"{response.get('stdout') or ''}\n{response.get('stderr') or ''}"
    return response if isinstance(response, str) else json.dumps(response)


_EXIT_CODE = re.compile(r"(?:Chunk ID: [^\n]*\n)?(?:Wall time: [^\n]*\n)?(?:Exit code: |Process exited with code )(-?\d+)\s*(?:\n|$)")


def _from_codex(payload: dict) -> dict:
    """Codex's payload in Claude Code's shape.

    Codex sends PostToolUse for a failed command too, so the call succeeded only when its
    answer says so. ``unproven`` marks one that does not say.
    """
    if payload.get("hook_event_name") != "PostToolUse":
        return payload
    response = payload.get("tool_response")
    if str(payload.get("tool_name")).startswith("mcp__"):
        failed: Optional[bool] = bool(_dict(response).get("isError"))
        output = json.dumps(response)
    else:
        output = response if isinstance(response, str) else ""
        try:
            answer = _dict(json.loads(response)) if isinstance(response, str) else _dict(response)
        except ValueError:
            answer = {}
        code = _dict(answer.get("metadata")).get("exit_code")
        if isinstance(code, int):
            output = str(answer.get("output") or "")
        elif match := _EXIT_CODE.match(output):
            code = int(match[1])
        failed = code != 0 if isinstance(code, int) else None
        if failed:
            output = f"Exit code {code}\n{output}"
    if failed is None:
        return {**payload, "tool_response": output, "unproven": True}
    return {**payload, "tool_response": output, **({"hook_event_name": "PostToolUseFailure", "error": output} if failed else {})}


def _events(payload: dict, log: _Log) -> list[dict]:
    """The content-free events one hook call stands for."""
    hook = payload["hook_event_name"]
    if hook in _SIMPLE:
        return [{"kind": _SIMPLE[hook]}]
    if hook in _SUBAGENT:
        event: dict[str, Any] = {"kind": _SUBAGENT[hook]}
        _add_reference(event, "agent_ref", payload.get("agent_id"))
        kind = payload.get("agent_type")
        event["agent_type"] = kind if kind in VOCABULARY["agent_types"] else "custom"
        return [event]
    if hook not in _TOOL_KINDS:
        return []

    tool = payload.get("tool_name")
    event = {"kind": _TOOL_KINDS[hook], "tool": recorded_tool(tool)}
    _add_reference(event, "call_ref", payload.get("tool_use_id"))
    _add_reference(event, "agent_ref", payload.get("agent_id"))
    duration = payload.get("duration_ms")
    if hook.startswith("PostToolUse") and isinstance(duration, (int, float)) and duration >= 0:
        event["duration_ms"] = int(duration)
    events = [event]

    command = _dict(payload.get("tool_input")).get("command") if tool == "Bash" else None
    read = _read_command(command) if isinstance(command, str) else None
    if hook == "PreToolUse":
        model = payload.get("model")
        model = _dict(model).get("id", model)
        if isinstance(model, str) and _MODEL.fullmatch(model):
            event["model"] = model
        if read is not None:
            event["programs"], complete = read_programs(command)
            if not complete:
                event["unread"] = True
    elif read is not None and hook.startswith("PostToolUse"):
        succeeded = hook == "PostToolUse"
        output = _output(payload) if succeeded else str(payload.get("error") or "")
        runs = [program for program in map(_test_program, read.calls) if program]
        results = (_printed_results(read, runs, payload, output) if payload.get("unproven")
                   else _test_results(read, runs, payload, succeeded, output))
        for program, result in zip(runs, results):
            events.append({"kind": "test_result", "program": program, "result": result})
        opened = _pull_request(read, _output(payload), log) if succeeded else None
        if opened and not (payload.get("unproven") and opened["number"] is None):
            events.append({"kind": "pull_request", **opened})
    elif hook == "PostToolUse" and str(tool).startswith("mcp__") and str(tool).endswith("create_pull_request"):
        # JSON inside JSON escapes its quotes; undo that before looking for the number.
        output = _output(payload).replace("\\", "")
        events.append({"kind": "pull_request", "action": "opened",
                       "number": _pull_request_number(output, log.repository)})
    for extra in events[1:]:
        if "call_ref" in event:
            extra["call_ref"] = event["call_ref"]
    return events[1:] if payload.get("unproven") else events


def _reply(hook: str, text: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": hook, "additionalContext": text}}


NOTICE = (
    "This session's steps are recorded for Aether on this computer, without prompts, code or file contents. "
    "Nothing is sent unless you import the file. To turn this off, set AETHER_SESSION_RECORDING=off."
)


def record_hook(payload: dict, *, home: Path, now: datetime, agent: str = "claude_code") -> Optional[dict]:
    """Record one hook call. Returns the reply for the agent, if there is one."""
    if _is_off():
        return None
    if agent == "codex":
        payload = _from_codex(payload)
    elif _reuses_an_outer_session_id(payload["session_id"]):
        if payload["hook_event_name"] == "SessionStart":
            _note_missed("inside_another", home, now)
        return None              # its steps are not the outer session's own
    session_ref = reference(payload["session_id"])
    log = _Log(session_ref, home)
    hook = payload["hook_event_name"]
    if hook == "SessionStart":
        # A session that began before recording would look complete but not be.
        if not log.exists() and payload.get("source") not in ("startup", "clear"):
            _note_missed("before_recording", home, now)
            return None
        _open_log(log, payload, home, now, agent)
        return {"systemMessage": NOTICE, **_reply(hook, (
            "This session's steps are recorded for Aether, without prompts, code or file contents. When you switch "
            f"tools or give up on one, run `{COMMAND} fork --session {session_ref} --action switched|gave_up "
            f"--reason {'|'.join(VOCABULARY['fork_reasons'])} --considered ToolA,ToolB`, naming "
            "the tool you leave and the one you switch to. When the person signs off, "
            f"offer them the file from `{COMMAND} export --session {session_ref}`."
        ))}
    if not log.exists():
        return None
    try:
        events = _events(payload, log)
    except Exception:  # noqa: BLE001 - a recorder fault must be a gap, never a blocked call
        log.append({"kind": "recorder_error"})
        return None
    for event in events:
        log.append({"kind": event.pop("kind"), "at": _stamp(now), **event})
    if events and "action" in events[-1]:
        return _reply(hook, (
            "A pull request was opened, updated or merged. Offer the person this session's record for Aether: run "
            f"`{COMMAND} export --session {session_ref}` and give them the file it names."
        ))
    return None


def report_fork(session_ref: str, action: str, reason: str, considered: list[str], *, home: Path,
                now: datetime) -> None:
    """Record why the agent switched tools or gave up. Refuses free text."""
    known = set(VOCABULARY["tools"]) | PROGRAMS
    if action not in VOCABULARY["fork_actions"] or reason not in VOCABULARY["fork_reasons"]:
        raise ValueError("action and reason must come from the fixed lists")
    if len(considered) > VOCABULARY["limits"]["considered"]:
        raise ValueError(f"name at most {VOCABULARY['limits']['considered']} tools")
    if not all(name in known or _MCP_TOOL.fullmatch(name) for name in considered):
        raise ValueError("considered takes tool or program names only")
    considered = [name if name in known else recorded_tool(name) for name in considered]
    _existing(session_ref, home).append({"kind": "fork_reported", "at": _stamp(now), "action": action,
                                         "reason": reason, "considered": considered})


# ── Export ───────────────────────────────────────────────────────────────────


def _existing(session_ref: str, home: Path) -> _Log:
    if not _REFERENCE.fullmatch(session_ref) or not _Log(session_ref, home).exists():
        raise ValueError("no recorded session has that reference")
    return _Log(session_ref, home)


def export_record(session_ref: str, *, home: Path) -> dict:
    """The session's record in the ``aether.agent_session/1`` format."""
    log = _existing(session_ref, home)
    limits = VOCABULARY["limits"]
    events: list[dict] = []
    unread, size = 0, 0
    for line in log.events:
        event = {"seq": len(events) + 1, **{key: value for key, value in line.items() if key != "unread"}}
        size += len(json.dumps(event)) + 2
        if len(events) >= limits["events"] or size > limits["bytes"] - 4096:
            break
        unread += bool(line.get("unread"))
        events.append(event)
    if not events:
        raise ValueError("that session has no recorded events")

    answered = {event.get("call_ref") for event in events
                if event["kind"] in ("tool_finished", "tool_failed", "permission_denied")}
    gaps = {
        "built_in_tools_not_recorded": 1,
        "call_without_result": sum(
            event["kind"] == "tool_started" and event.get("call_ref") not in answered for event in events),
        "events_not_exported": len(log.events) - len(events),
        "permission_without_call": sum(
            event["kind"].startswith("permission_") and "call_ref" not in event for event in events),
        "program_not_read": unread,
        "recorder_error": log.damaged + sum(line.get("kind") == "recorder_error" for line in log.lines()),
    }
    return {
        "format": VOCABULARY["format"],
        "session_ref": session_ref,
        "agent_product": log.header.get("agent_product", "claude_code"),
        "agent_version": log.header.get("agent_version"),
        "environment": log.header.get("environment", "local"),
        "repository": log.repository,
        **({"instructions": log.header["instructions"]} if "instructions" in log.header else {}),
        "started_at": events[0]["at"],
        "last_event_at": max(event["at"] for event in events),
        "ended": events[-1]["kind"] == "session_ended",
        "events": events,
        "gaps": [{"kind": kind, "count": count} for kind, count in sorted(gaps.items()) if count],
    }


def _export_command(session_ref: Optional[str], out: Optional[str], home: Path) -> str:
    if session_ref is None:
        logs = sorted(_folder(home).glob("*.jsonl")) if _folder(home).is_dir() else []
        if len(logs) != 1:
            raise ValueError("name the session with --session; recorded: " + (", ".join(p.stem for p in logs) or "none"))
        session_ref = logs[0].stem
    record = export_record(session_ref, home=home)
    path = Path(out) if out else _folder(home) / f"{session_ref}.json"
    handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(handle, "w", encoding="utf-8") as file:
        json.dump(record, file)  # no indentation: export_record measured these bytes
    return str(path)


def _count(number: int, one: str) -> str:
    return f"{number} {one}{'' if number == 1 else 's'}"


def describe_status(*, home: Path) -> str:
    """Whether recording works on this computer, in plain text. Writes nothing."""
    lines = ["Recording is off. AETHER_SESSION_RECORDING is set to off." if _is_off() else "Recording is on."]
    paths = [path for path in _folder(home).glob("*.jsonl") if _REFERENCE.fullmatch(path.stem)]
    logs = [log for log in (_Log(path.stem, home) for path in paths) if log.events]
    missed = _missed(home)
    if not logs and not missed:
        return "\n".join([*lines, "Nothing has been recorded on this computer."])
    if logs:
        last = max(logs, key=lambda log: log.events[-1]["at"])
        lines.append(f"Last session: {last.path.stem}, last step at {last.events[-1]['at']}, "
                     f"{_count(len(last.events), 'event')}.")
    skipped = {why: sum(line.get("why") == why for line in missed) for why in _MISSED}
    reasons = ", ".join(f"{count} {_MISSED[why]}" for why, count in skipped.items() if count)
    failures = sum(line.get("why") == "failed" for line in missed) + sum(
        log.damaged + sum(line.get("kind") == "recorder_error" for line in log.lines()) for log in logs)
    return "\n".join([
        *lines,
        f"Sessions recorded: {len(logs)}",
        f"Never exported here: {sum(not log.path.with_suffix('.json').exists() for log in logs)}",
        f"Sessions skipped: {sum(skipped.values())}" + (f" ({reasons})" if reasons else ""),
        f"Recorder failures: {failures}",
        f"These counts cover the last {VOCABULARY['limits']['retention_days']} days.",
    ])


def _hook_command(home: Path, agent: str) -> None:
    """Never blocks, fails or speaks up: the agent's work comes first."""
    try:
        reply = record_hook(json.load(sys.stdin), home=home, now=datetime.now(timezone.utc), agent=agent)
        if reply:
            print(json.dumps(reply))
    except Exception:  # noqa: BLE001
        try:
            if not _is_off():
                _note_missed("failed", home, datetime.now(timezone.utc))
        except Exception:  # noqa: BLE001
            pass


def main(arguments: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Record what an agent session did, without its content.")
    commands = parser.add_subparsers(dest="command", required=True)
    hook = commands.add_parser("hook", help="record one hook event from stdin")
    hook.add_argument("--agent", choices=VOCABULARY["agent_products"], default="claude_code")
    export = commands.add_parser("export", help="write a session's record to a file")
    export.add_argument("--session")
    export.add_argument("--out")
    fork = commands.add_parser("fork", help="record why you switched tools or gave up")
    fork.add_argument("--session", required=True)
    fork.add_argument("--action", required=True, choices=VOCABULARY["fork_actions"])
    fork.add_argument("--reason", required=True, choices=VOCABULARY["fork_reasons"])
    fork.add_argument("--considered", default="", help="tool names separated by commas")
    commands.add_parser("status", help="show whether recording works on this computer")
    options = parser.parse_args(arguments)
    home = Path.home()
    if options.command == "hook":
        _hook_command(home, options.agent)
        return 0
    try:
        if options.command == "export":
            print(_export_command(options.session, options.out, home))
        elif options.command == "status":
            print(describe_status(home=home))
        else:
            considered = [name for name in options.considered.split(",") if name]
            report_fork(options.session, options.action, options.reason, considered, home=home,
                        now=datetime.now(timezone.utc))
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
