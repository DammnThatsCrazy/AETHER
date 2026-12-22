from __future__ import annotations

import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
NOW = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)


def stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@pytest.fixture(scope="session")
def recorder():
    spec = importlib.util.spec_from_file_location(
        "agent_session_recorder", ROOT / "scripts" / "agent_sessions" / "recorder.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def make_record(recorder, tmp_path, monkeypatch):
    """Build a record with the real recorder, so these tests follow its real output."""
    monkeypatch.delenv("AETHER_SESSION_RECORDING", raising=False)

    def build(steps=("pytest", "ls"), *, session_id="s-1", start=NOW - timedelta(hours=1), end=False) -> dict:
        home, at = tmp_path / f"home-{session_id}-{len(list(tmp_path.iterdir()))}", start
        home.mkdir()

        def send(event, **fields):
            nonlocal at
            at += timedelta(seconds=1)
            recorder.record_hook({"hook_event_name": event, "session_id": session_id, **fields}, home=home, now=at)

        send("SessionStart", source="startup")
        for number, step in enumerate(steps):
            failed = step.startswith("FAIL ")
            command = step.removeprefix("FAIL ")
            call = {"tool_name": "Bash", "tool_use_id": f"t{number}", "tool_input": {"command": command}}
            send("PreToolUse", model="some-model-1", **call)
            if failed:
                send("PostToolUseFailure", error="Exit code 1", duration_ms=5, **call)
            else:
                stdout = "https://github.com/acme/app/pull/12" if command.startswith("gh pr create") else ""
                send("PostToolUse", tool_response={"stdout": stdout}, duration_ms=5, **call)
        if end:
            send("SessionEnd", reason="other")
        return recorder.export_record(recorder.reference(session_id), home=home)

    return build


def encode(record: dict) -> bytes:
    return json.dumps(record).encode()
