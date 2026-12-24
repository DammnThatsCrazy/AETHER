"""The agent session file: only the listed fields and words get in."""
from __future__ import annotations

import copy
import json
from datetime import timedelta

import pytest

from actions.agent_sessions.contract import RecordRefused, parse_record, record_digest, summarize

from .conftest import NOW, encode, stamp

MARKER = "zq-secret-7f3a"


def changed(record: dict, change: dict) -> dict:
    record = copy.deepcopy(record)
    for path, value in change.items():
        *parents, last = path.split(".")
        target = record
        for part in parents:
            target = target[int(part)] if isinstance(target, list) else target[part]
        target[last] = value
    return record


def refusal(raw: bytes) -> RecordRefused:
    with pytest.raises(RecordRefused) as caught:
        parse_record(raw, now=NOW)
    return caught.value


def test_the_recorders_own_export_is_accepted(make_record):
    record = make_record(["pytest -q", "FAIL pytest -q", "gh pr create", "cat <<'E'\nx\nE"], end=True)
    parsed = parse_record(encode(record), now=NOW)
    assert parsed.as_dict() == record


@pytest.mark.parametrize("change, code", [
    ({"prompt": "x"}, "unknown_field"),
    ({"events.0.command": "ls"}, "unknown_field"),
    ({"events.1.error": "x"}, "unknown_field"),
    ({"events.0.tool": "Bash"}, "unknown_field"),
    ({"events.1.tool": "rm -rf /home"}, "invalid_value"),
    ({"events.1.programs": ["deploy-acme.sh"]}, "invalid_value"),
    ({"events.1.call_ref": "toolu_01"}, "invalid_value"),
    ({"events.1.call_ref": None}, "invalid_value"),
    ({"events.1.model": "free text here"}, "invalid_value"),
    ({"events.2.duration_ms": -1}, "invalid_value"),
    ({"events.2.duration_ms": "5"}, "invalid_value"),
    ({"events.2.duration_ms": True}, "invalid_value"),
    ({"events.1.kind": "prompt"}, "invalid_value"),
    ({"events.1.seq": 9}, "events_out_of_order"),
    ({"events": []}, "invalid_value"),
    ({"gaps": []}, "invalid_value"),
    ({"gaps.0.kind": "because I said so"}, "invalid_value"),
    ({"format": "aether.agent_session/2"}, "unsupported_format"),
    ({"agent_product": "some_agent"}, "invalid_value"),
    ({"repository": "/home/me/secret"}, "invalid_value"),
    ({"ended": True}, "invalid_value"),
    ({"started_at": stamp(NOW - timedelta(days=2))}, "invalid_value"),
    ({"started_at": "yesterday"}, "invalid_value"),
    ({"last_event_at": stamp(NOW - timedelta(minutes=1))}, "invalid_value"),
    ({"last_event_at": stamp(NOW - timedelta(days=91))}, "expired"),
    ({"last_event_at": stamp(NOW + timedelta(days=1))}, "in_the_future"),
])
def test_a_file_that_breaks_the_format_is_refused(make_record, change, code):
    assert refusal(encode(changed(make_record(), change))).code == code


@pytest.mark.parametrize("raw", [b"", b"\xff\xfe", b"not json", b"[]", b"null", b"[" * 100_000, b'{"a": NaN}'])
def test_something_that_is_not_a_record_is_refused(raw):
    assert refusal(raw).code in ("not_json", "unsupported_format")


def test_a_missing_field_is_refused(make_record):
    record = make_record()
    del record["events"][1]["tool"]
    caught = refusal(encode(record))
    assert (caught.code, caught.where) == ("missing_field", "events.1.tool")


def test_a_refusal_names_the_field_but_never_repeats_its_value(make_record):
    caught = refusal(encode(changed(make_record(), {"events.1.tool": f"{MARKER} !"})))
    assert (caught.code, caught.where) == ("invalid_value", "events.1.tool")
    assert MARKER not in str(caught) + repr(caught) + repr(caught.__cause__) + repr(caught.__context__)
    # A made-up field name can hold content too.
    caught = refusal(encode(changed(make_record(), {f"{MARKER} text": 1})))
    assert caught.code == "unknown_field" and MARKER not in str(caught) + repr(caught.__context__)


def test_a_file_over_the_size_or_event_limit_is_refused_before_it_is_parsed_in_full(make_record):
    assert refusal(b"{" + b" " * 5_242_880).code == "too_large"
    record = make_record()
    record["events"] = [{"nonsense": 1}] * 20_001
    assert refusal(encode(record)).code == "too_many_events"


def test_duplicate_json_keys_are_refused(make_record):
    raw = encode(make_record()).replace(b'"kind": "tool_started"', b'"tool": "x y", "kind": "tool_started"', 1)
    assert refusal(raw).code == "duplicate_key"


def test_key_order_and_spacing_do_not_change_the_digest(make_record):
    record = make_record()
    first = parse_record(encode(record), now=NOW)
    second = parse_record(json.dumps(dict(reversed(record.items())), indent=4).encode(), now=NOW)
    other = parse_record(encode(changed(record, {"events.2.duration_ms": 6})), now=NOW)
    assert record_digest(first) == record_digest(second) != record_digest(other)


def test_the_summary_describes_what_happened(make_record):
    record = make_record(["FAIL pytest", "pytest", "git push", "gh pr create"], end=True)
    summary = summarize(parse_record(encode(record), now=NOW))
    assert summary["event_count"] == len(record["events"])
    assert summary["tools"] == [{"name": "Bash", "count": 4}]
    assert summary["programs"] == [
        {"name": "pytest", "count": 2}, {"name": "gh", "count": 1}, {"name": "git", "count": 1}]
    assert summary["failures"] == 1
    assert summary["test_results"] == {"failed": 1, "passed": 1, "unknown": 0}
    assert summary["pull_requests"] == [12]
    assert summary["models"] == ["some-model-1"]
    assert summary["expires_at"] == stamp(NOW - timedelta(hours=1) + timedelta(days=90, seconds=len({
        event["at"] for event in record["events"]})))
    assert summary["gaps"] == record["gaps"] and summary["ended"] is True


def test_the_summary_counts_a_retry_and_a_switch_separately(make_record):
    record = make_record(["FAIL curl x", "curl x", "FAIL curl x", "wget x", "ls"])
    summary = summarize(parse_record(encode(record), now=NOW))
    assert summary["after_failure"] == {"same_tool": 1, "other_tool": 1}
    assert summary["forks"] == {"gave_up": 0, "switched": 0}


def test_an_older_file_with_a_connected_tool_name_still_imports(make_record):
    record = make_record(["ls"])
    for event in record["events"]:
        if "tool" in event:
            event["tool"] = "mcp__client-acme__lookup"
    assert parse_record(encode(record), now=NOW).events[1].tool == "mcp__client-acme__lookup"


def test_a_fork_that_considered_an_unlisted_tool_imports(make_record):
    record = make_record(["ls"])
    last = record["events"][-1]
    record["events"].append({"seq": last["seq"] + 1, "at": last["at"], "kind": "fork_reported", "action": "switched",
                             "reason": "slow", "considered": ["Bash", "other"]})
    assert parse_record(encode(record), now=NOW).events[-1].considered == ["Bash", "other"]


def test_the_digests_of_instruction_files_are_accepted_and_nothing_else_about_them(make_record):
    record = make_record()
    old = {key: value for key, value in record.items() if key != "instructions"}
    assert parse_record(encode(old), now=NOW).as_dict() == old
    assert summarize(parse_record(encode(old), now=NOW))["instructions"] is None
    known = [{"name": "CLAUDE.md", "digest": "a" * 32}, {"name": "AGENTS.md", "digest": None}]
    parsed = parse_record(encode({**old, "instructions": known}), now=NOW)
    assert (parsed.as_dict()["instructions"], summarize(parsed)["instructions"]) == (known, known)
    for wrong in ([{"name": f"{MARKER}.md", "digest": "a" * 32}], [{"name": "CLAUDE.md", "digest": MARKER}], [known[0], known[0]],
                  [{**known[0], "text": MARKER}], [{"name": "CLAUDE.md"}], None):
        assert MARKER not in str(refusal(encode({**old, "instructions": wrong})))
