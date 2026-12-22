"""The trust check: what Choice 360 says about a decision, beside the raw events it read."""
from __future__ import annotations

import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime.now(timezone.utc)


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / "agent_sessions" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check = load("trust_check")
recorder = load("recorder")


@pytest.fixture
def make_file(tmp_path, monkeypatch):
    """A session file with these events: ``fail pytest``, ``refuse Write``, ``say failed ls,git``, ``open cat``."""
    monkeypatch.delenv("AETHER_SESSION_RECORDING", raising=False)

    def build(name, *steps):
        home, at = tmp_path / name, NOW - timedelta(hours=1)
        home.mkdir()

        def send(event, **fields):
            nonlocal at
            at += timedelta(seconds=1)
            recorder.record_hook({"hook_event_name": event, "session_id": name, **fields}, home=home, now=at)

        send("SessionStart", source="startup")
        for number, step in enumerate(steps):
            what, _, rest = step.partition(" ")
            if what == "say":
                at += timedelta(seconds=1)
                reason, considered = rest.split(" ")
                recorder.report_fork(recorder.reference(name), "switched", reason, considered.split(","), home=home, now=at)
                continue
            call = {"tool_name": "Bash", "tool_use_id": f"t{number}", "tool_input": {"command": rest}}
            send("PreToolUse", **call)
            if what == "fail":
                send("PostToolUseFailure", error="Exit code 1", duration_ms=5, **call)
            elif what == "refuse":
                send("PermissionDenied", **call)
            elif what == "run":
                send("PostToolUse", tool_response={"stdout": ""}, duration_ms=5, **call)
        path = home / "session.json"
        path.write_text(json.dumps(recorder.export_record(recorder.reference(name), home=home)))
        return path

    return build


def run(capsys, *arguments):
    assert check.main([str(argument) for argument in arguments]) == 0
    return capsys.readouterr().out


def refs(text):
    return [line.split("`")[1] for line in text.splitlines() if line.startswith("Decision `")]


def test_each_pair_shows_the_claims_and_every_raw_event_between_them(make_file, capsys):
    text = run(capsys, make_file("one", "fail pytest", "say failed pytest", "run ls"))
    assert len(refs(text)) == 1
    says, raw = text.split("**The raw events**")
    assert "The agent said that it switched" not in raw
    assert "Replaced: Bash: pytest (claimed by the agent)" in says
    assert "The agent said: failed. The record supports this." in says
    for kind in ("tool_started", "tool_failed", "fork_reported", "tool_finished"):
        assert kind in raw
    assert "reason=failed" in raw and "programs=pytest" in raw


def test_hard_cases_come_first(make_file, capsys):
    easy = make_file("easy", *["fail cat", "run ls"] * 4)
    hard = make_file("hard", "run git", "say failed git", "run ls", "refuse rm", "run cat", "fail git", "open cat")
    text = run(capsys, easy, hard)
    first = text.split("## ")[1:4]
    assert "contradicts" in first[0]
    assert any("not permitted" in part for part in first)


def test_it_says_when_there_are_fewer_than_asked_for(make_file, capsys):
    path = make_file("few", "fail cat", "run ls")
    assert "Only 1 decision to check, not 30." in run(capsys, path)
    assert "Only" not in run(capsys, path, "--count", 1)


def test_decisions_already_seen_are_left_out(make_file, capsys, tmp_path):
    path = make_file("seen", "fail cat", "run ls", "fail git", "run ls")
    before = run(capsys, path, "--count", 1)
    seen = tmp_path / "seen.txt"
    seen.write_text(before)                             # an earlier answer can be passed back as it is
    after = run(capsys, path, "--seen", seen)
    assert len(refs(before)) == 1 and len(refs(after)) == 1 and refs(before) != refs(after)


def test_made_up_examples_come_last_and_are_labelled(make_file, capsys):
    real, made = make_file("real", "fail cat", "run ls"), make_file("made", "run git", "say failed git", "run ls")
    text = run(capsys, real, "--examples", made, "--count", 5)
    assert "Only 1 real decision to check, not 5. 1 made-up example follows." in text
    one, two = text.split("## ")[1:][-2:]
    assert "Made-up example" not in one and "Made-up example" in two


def test_a_long_stretch_says_what_it_left_out(make_file, capsys):
    text = run(capsys, make_file("long", *["fail cat"] * 60, "run ls"), "--count", 60)
    assert "events not shown here" in text


def test_a_file_aether_would_refuse_is_refused(tmp_path, capsys):
    path = tmp_path / "bad.json"
    path.write_text("{}")
    assert check.main([str(path)]) == 2
    assert "bad.json" in capsys.readouterr().err


def test_a_pair_holds_every_statement_that_the_page_makes(make_file, capsys):
    text = run(capsys, make_file("one", "fail pytest", "say failed pytest,ls", "run ls"),
               make_file("two", "fail pytest", "say failed pytest", "run ls"))
    named, unnamed = text.split("## ")[1:]
    assert "Bash: pytest was replaced by Bash: ls (claimed by the agent)" in named
    assert "The agent did not say what it switched to" in unnamed and "was replaced by" not in unnamed
    for words in ("Chosen: Bash: ls (recorded as its next call)", "does not show that the agent had a free choice",
                  "Shape: 2 options, 0 repeats, 1 switches, 0 returns", "of 9 things observed",
                  "Not recorded: ", "whether the result held later"):
        assert words in named, words
