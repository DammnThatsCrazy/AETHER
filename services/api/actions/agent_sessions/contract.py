"""The agent session file format, ``aether.agent_session/1``.

The file is written by ``scripts/agent_sessions/recorder.py`` on the machine that
ran the session. Aether does not trust it: every object is closed and every value
is a number, a timestamp, a hash, a fixed word or a name with a strict shape.
Anything else refuses the whole file, so prompts, code, file contents, paths,
branch names and command arguments have no field to travel in.

A refusal names the field, never its value: a refused file may hold content.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal, Optional, Union

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError

from shared.temporal.instant import assume_utc

VOCABULARY = json.loads(
    (Path(__file__).resolve().parents[2] / "shared" / "agent_sessions" / "vocabulary.json").read_text(encoding="utf-8")
)
FORMAT = VOCABULARY["format"]
MAX_BYTES: int = VOCABULARY["limits"]["bytes"]
MAX_EVENTS: int = VOCABULARY["limits"]["events"]
RETENTION = timedelta(days=VOCABULARY["limits"]["retention_days"])
CLOCK_TOLERANCE = timedelta(minutes=5)


class RecordRefused(ValueError):
    """The file cannot be imported. ``where`` is a field path, never a value."""

    def __init__(self, code: str, where: str = "") -> None:
        super().__init__(f"{code} at {where}" if where else code)
        self.code, self.where = code, where


# ── Field types ──────────────────────────────────────────────────────────────


def _check(accepts) -> AfterValidator:
    def validate(value: str) -> str:
        if not accepts(value):
            raise ValueError("not an accepted value")
        return value

    return AfterValidator(validate)


def _shaped(name: str) -> AfterValidator:
    return _check(re.compile(VOCABULARY["patterns"][name]).fullmatch)


def _one_of(*lists: str) -> AfterValidator:
    return _check(frozenset(word for name in lists for word in VOCABULARY[name]).__contains__)


def parse_time(value: str) -> datetime:
    return assume_utc(datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%fZ"))


def _is_time(value: str) -> bool:
    if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", value, re.ASCII):
        return False
    parse_time(value)
    return True


_PROGRAMS = frozenset(VOCABULARY["programs"])
_OPTIONS = frozenset(VOCABULARY["tools"]) | _PROGRAMS
_MCP_TOOL = re.compile(VOCABULARY["patterns"]["mcp_tool"])

Time = Annotated[str, _check(_is_time)]
Reference = Annotated[str, _shaped("reference")]
Tool = Annotated[str, _shaped("tool")]
Program = Annotated[str, _check(lambda word: word == "other" or word in _PROGRAMS)]
Considered = Annotated[str, _check(lambda word: word == "other" or word in _OPTIONS or bool(_MCP_TOOL.fullmatch(word)))]
AgentType = Annotated[str, _check(lambda word: word == "custom" or word in VOCABULARY["agent_types"])]
Version = Annotated[str, _check(re.compile(r"\d{1,6}\.\d{1,6}\.\d{1,6}", re.ASCII).fullmatch)]


class _Closed(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class _Event(_Closed):
    seq: int
    at: Time


# Optional references default to None but do not accept an explicit null, so an
# absent field and a null one cannot both mean "not recorded".
class _Marker(_Event):
    kind: Literal["session_started", "session_ended", "request_received", "turn_finished", "context_compacted"]


class _ToolStarted(_Event):
    kind: Literal["tool_started"]
    tool: Tool
    call_ref: Reference = None  # type: ignore[assignment]
    agent_ref: Reference = None  # type: ignore[assignment]
    model: Annotated[str, _shaped("model")] = None  # type: ignore[assignment]
    programs: Annotated[list[Program], Field(max_length=VOCABULARY["limits"]["programs"])] = None  # type: ignore[assignment]


class _ToolEnded(_Event):
    kind: Literal["tool_finished", "tool_failed"]
    tool: Tool
    call_ref: Reference = None  # type: ignore[assignment]
    agent_ref: Reference = None  # type: ignore[assignment]
    duration_ms: Annotated[int, Field(ge=0, le=10**10)] = None  # type: ignore[assignment]


class _Permission(_Event):
    kind: Literal["permission_requested", "permission_denied"]
    tool: Tool
    call_ref: Reference = None  # type: ignore[assignment]
    agent_ref: Reference = None  # type: ignore[assignment]


class _Subagent(_Event):
    kind: Literal["subagent_started", "subagent_finished"]
    agent_type: AgentType
    agent_ref: Reference = None  # type: ignore[assignment]


class _TestResult(_Event):
    kind: Literal["test_result"]
    program: Annotated[str, _one_of("test_programs")]
    result: Annotated[str, _one_of("test_results")]
    call_ref: Reference = None  # type: ignore[assignment]


class _PullRequest(_Event):
    kind: Literal["pull_request"]
    action: Annotated[str, _one_of("pull_request_actions")]
    number: Optional[Annotated[int, Field(ge=1, le=10**9)]]
    call_ref: Reference = None  # type: ignore[assignment]


class _Fork(_Event):
    kind: Literal["fork_reported"]
    action: Annotated[str, _one_of("fork_actions")]
    reason: Annotated[str, _one_of("fork_reasons")]
    considered: Annotated[list[Considered], Field(max_length=VOCABULARY["limits"]["considered"])]


Event = Annotated[
    Union[_Marker, _ToolStarted, _ToolEnded, _Permission, _Subagent, _TestResult, _PullRequest, _Fork],
    Field(discriminator="kind"),
]


class _Gap(_Closed):
    kind: Annotated[str, _one_of("gap_kinds")]
    count: Annotated[int, Field(ge=1, le=10**9)]


class _Instruction(_Closed):
    """An instruction file by a digest of its text. None: it was there and could not be read."""

    name: Annotated[str, _one_of("instruction_files")]
    digest: Optional[Reference]


def _once(found: list[_Instruction]) -> list[_Instruction]:
    if len({one.name for one in found}) != len(found):
        raise ValueError("a file is listed twice")
    return found


class SessionRecord(_Closed):
    format: str
    session_ref: Reference
    agent_product: Annotated[str, _one_of("agent_products")]
    agent_version: Optional[Version]
    environment: Annotated[str, _one_of("environments")]
    repository: Optional[Annotated[str, _shaped("repository")]]
    #: Files from before this was recorded do not have it.
    instructions: Annotated[list[_Instruction], AfterValidator(_once)] = []
    started_at: Time
    last_event_at: Time
    ended: bool
    events: Annotated[list[Event], Field(min_length=1)]
    gaps: list[_Gap]

    def as_dict(self) -> dict[str, Any]:
        """Exactly the fields the file held."""
        return self.model_dump(exclude_unset=True)

    @property
    def expires_at(self) -> datetime:
        return parse_time(self.last_event_at) + RETENTION


# ── Reading a file ───────────────────────────────────────────────────────────


def _load(raw: bytes) -> dict:
    def unique(pairs: list[tuple[str, Any]]) -> dict:
        found = dict(pairs)
        if len(found) != len(pairs):
            raise RecordRefused("duplicate_key")   # the hidden one could hold content
        return found

    def refuse_constant(_: str) -> None:
        raise ValueError("not a JSON number")

    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=refuse_constant)
    except RecordRefused:
        raise
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        raise RecordRefused("not_json")
    return data


def _refusal(error: ValidationError) -> RecordRefused:
    first = error.errors(include_url=False, include_context=False, include_input=False)[0]
    path = [str(part) for part in first["loc"]]
    if path[:1] == ["events"] and len(path) > 2:
        del path[2]             # the event kind pydantic adds to the path
    code = {"extra_forbidden": "unknown_field", "missing": "missing_field"}.get(first["type"], "invalid_value")
    if code == "unknown_field" and not re.fullmatch(r"[a-z_]{1,30}", path[-1]):
        path.pop()              # an unlisted field's name can hold content too
    return RecordRefused(code, ".".join(path))


def parse_record(raw: bytes, *, now: datetime) -> SessionRecord:
    """The checked record, or ``RecordRefused``."""
    if len(raw) > MAX_BYTES:
        raise RecordRefused("too_large")
    data = _load(raw)
    if data.get("format") != FORMAT:
        raise RecordRefused("unsupported_format", "format")
    if isinstance(data.get("events"), list) and len(data["events"]) > MAX_EVENTS:
        raise RecordRefused("too_many_events", "events")
    refused = None
    try:
        record = SessionRecord.model_validate(data)
    except ValidationError as error:
        refused = _refusal(error)
    if refused:                 # raised here so the original error, which holds values, is not attached
        raise refused
    _check_consistency(record, now)
    return record


def _check_consistency(record: SessionRecord, now: datetime) -> None:
    for index, event in enumerate(record.events):
        if event.seq != index + 1:
            raise RecordRefused("events_out_of_order", f"events.{index}.seq")
    last = parse_time(record.last_event_at)
    if last > now + CLOCK_TOLERANCE:
        raise RecordRefused("in_the_future", "last_event_at")
    if record.expires_at <= now:
        raise RecordRefused("expired", "last_event_at")
    kinds = [gap.kind for gap in record.gaps]
    checks = {
        "events.0.kind": record.events[0].kind == "session_started",
        "started_at": record.started_at == record.events[0].at,
        "last_event_at": record.last_event_at == max(event.at for event in record.events),
        "ended": record.ended == (record.events[-1].kind == "session_ended"),
        # Built-in tools are never recorded, so a file without this gap claims too much.
        "gaps": kinds == sorted(set(kinds)) and "built_in_tools_not_recorded" in kinds,
    }
    for where, holds in checks.items():
        if not holds:
            raise RecordRefused("invalid_value", where)


# ── Describing a record ──────────────────────────────────────────────────────


def record_digest(record: SessionRecord) -> str:
    canonical = json.dumps(record.as_dict(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _ranked(names: Counter) -> list[dict[str, Any]]:
    return [{"name": name, "count": count} for name, count in sorted(names.items(), key=lambda i: (-i[1], i[0]))]


def _after_failure(events: list[Any]) -> dict[str, int]:
    """What each agent used next after a failed call.

    Only the tool and the programs are known, so this says "same tool", never
    "same attempt": the arguments that would prove a retry are not recorded.
    """
    counts = {"same_tool": 0, "other_tool": 0}
    started: dict[Any, tuple] = {}
    failed: dict[Any, tuple] = {}
    for event in events:
        if event.kind == "tool_started":
            used = (event.tool, tuple(event.programs or ()))
            started[event.call_ref] = used
            before = failed.pop(event.agent_ref, None)
            if before is not None:
                counts["same_tool" if before == used else "other_tool"] += 1
        elif event.kind == "tool_failed" and event.call_ref in started:
            failed[event.agent_ref] = started[event.call_ref]
        elif event.kind == "tool_finished":
            failed.pop(event.agent_ref, None)
    return counts


def summarize(record: SessionRecord) -> dict[str, Any]:
    """Counts a person can check before importing. Adds nothing the file does not hold."""
    events = record.events
    starts = [event for event in events if event.kind == "tool_started"]

    def count(kind: str, field: str, words: list[str]) -> dict[str, int]:
        found = Counter(getattr(event, field) for event in events if event.kind == kind)
        return {word: found[word] for word in words}

    return {
        "session_ref": record.session_ref,
        "agent_product": record.agent_product,
        "agent_version": record.agent_version,
        "environment": record.environment,
        "repository": record.repository,
        "instructions": [one.model_dump() for one in record.instructions] if "instructions" in record.model_fields_set else None,
        "started_at": record.started_at,
        "last_event_at": record.last_event_at,
        "ended": record.ended,
        "event_count": len(events),
        "tools": _ranked(Counter(event.tool for event in starts)),
        "programs": _ranked(Counter(name for event in starts for name in event.programs or ())),
        "models": sorted({event.model for event in starts if event.model}),
        "failures": sum(event.kind == "tool_failed" for event in events),
        "after_failure": _after_failure(events),
        "permission_denied": sum(event.kind == "permission_denied" for event in events),
        "forks": count("fork_reported", "action", VOCABULARY["fork_actions"]),
        "test_results": count("test_result", "result", VOCABULARY["test_results"]),
        "pull_requests": sorted({event.number for event in events if event.kind == "pull_request" and event.number}),
        "gaps": [gap.model_dump() for gap in record.gaps],
        "expires_at": record.expires_at.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
    }
