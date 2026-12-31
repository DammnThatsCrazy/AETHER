"""Schema drift, linked corrections and mapping versions for checkpointed connectors."""
import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

from aether_agentic.feed_sync import connector_status, sync_windows
from aether_agentic.http_reads import RateLimited
from aether_agentic.mcp_feed import MCPFeed
from aether_agentic.schema_drift import compare_plans, mapping_version

START = datetime(2026, 5, 1, tzinfo=timezone.utc)
STOP = START + timedelta(hours=1)
FEED = dict(provider="p", integration_id="p-v1", server_name="s", tool_name="read", category="payment",
            activity="transfer", rows="", id_paths=["/id"], timestamp="/at", metrics={"amount": "/amount", "fee": "/fee"},
            metric_units={"amount": "USD", "fee": "USD"}, optional_metrics=["fee"], subject_alias="me")
SUBJECTS = {"me": {"kind": "agent", "id": "bot"}}


def row(key, amount="1", **extra):
    return {"id": key, "at": START.isoformat(), "amount": amount, **extra}


class Source:
    def __init__(self, tmp_path, *rows):
        self.base, self.path = tmp_path, tmp_path / "state.db"
        self.cases = {"ledger": {"reader": "export", "file": "rows.json", "feed": FEED, "subjects": SUBJECTS}}
        self.write(*rows)

    def write(self, *rows):
        (self.base / "rows.json").write_text(json.dumps(rows))

    def sync(self, accept=True, **kwargs):
        sent = []

        async def collect(name, case, window, batch):
            sent.extend(batch)
            return accept

        status, = asyncio.run(sync_windows(self.path, self.cases, collect, tenant="t", destination=None, base=self.base,
                                           start=START, stop=STOP, hours=1, audit=True, **kwargs))
        return status["state"], sent

    def health(self, **kwargs):
        return connector_status(self.path, self.cases, **kwargs)[0]


def test_optional_metric_is_absent_not_zero():
    feed = MCPFeed(**FEED)
    full, empty = feed.map_page([row("a", fee="0"), row("b", fee=None)], tenant_id="t", subjects=SUBJECTS)
    assert full["metrics"]["fee"] == "0" and "fee" not in empty["metrics"] and "fee" not in empty["metric_units"]
    with pytest.raises(ValueError):
        feed.map_page([{"id": "a", "at": START.isoformat(), "fee": "1"}], tenant_id="t", subjects=SUBJECTS)
    with pytest.raises(ValueError, match="no mapped metric"):
        MCPFeed(**{**FEED, "optional_metrics": ["fee", "amount"]}).map_page(
            [{"id": "a", "at": START.isoformat()}], tenant_id="t", subjects=SUBJECTS)
    for bad in (["other"], ["fee", "fee"], "fee"):
        with pytest.raises(ValueError):
            MCPFeed(**{**FEED, "optional_metrics": bad})


def test_drift_stops_before_submission_until_reviewed(tmp_path):
    source = Source(tmp_path, row("a"), row("b", note="x"))
    assert source.sync()[0] == "current"
    source.write(row("a"), row("b", note="x", added="y"))
    assert source.sync(recheck=True)[0] == "current"
    assert source.health()["new_source_fields"] == 1
    # A string that becomes a number may have changed precision or units.
    source.write(row("a"), row("b", amount=1, note="x"))
    state, sent = source.sync(recheck=True)
    assert state == "schema_drift" and not sent
    assert source.health()["schema_breaks"] == ["/amount"] and source.health()["failures"] == 1
    source.write({"id": "a", "at": START.isoformat(), "total": "1"})
    assert source.sync(recheck=True)[0] == "schema_drift"
    assert source.health(accept_schema="ledger")["schema_breaks"] == []
    with pytest.raises(ValueError):
        source.health(accept_schema="ledger")
    with pytest.raises(ValueError):
        source.health(accept_schema="ledger", pause="ledger")
    body = source.path.read_bytes()
    assert b"bot" not in body and b"note" not in body


def test_corrections_link_revisions_and_replay_identically(tmp_path):
    source = Source(tmp_path, row("a"), row("b"))
    _, (first, other) = source.sync()
    source.write(row("a", amount="2"), row("b"))
    assert source.sync(recheck=True) == ("changed_record", [])
    # A failed submission leaves nothing recorded, so a retry sends the same revision.
    _, attempt = source.sync(accept=False, recheck=True, corrections=True)
    state, (changed, same) = source.sync(recheck=True, corrections=True)
    assert state == "current" and attempt == [changed, same] and same == other
    assert changed["supersedes_record_id"] == first["record_id"] != changed["record_id"]
    assert changed["metrics"]["amount"] == "2"
    assert source.sync(recheck=True, corrections=True) == ("current", [changed, same])
    assert source.sync(recheck=True) == ("current", [changed, same])
    # The original value returns. That is a third statement, not the first one again.
    source.write(row("a"), row("b"))
    _, (restored, _) = source.sync(recheck=True, corrections=True)
    assert restored["supersedes_record_id"] == changed["record_id"]
    assert restored["record_id"] not in {first["record_id"], changed["record_id"]}
    assert source.health()["corrected_records"] == 1


def test_a_half_sent_window_keeps_one_history(tmp_path):
    source = Source(tmp_path, row("a"), row("b"))
    _, (first, _) = source.sync()
    ids = {first["record_id"]}
    # Aether may hold any of these. Each retry with new content is a new statement about the same original.
    for amount in ("2", "3", "2"):
        source.write(row("a", amount=amount), row("b"))
        state, (sent, _) = source.sync(accept=False, recheck=True, corrections=True)
        assert state == "retry" and sent["supersedes_record_id"] == first["record_id"]
        assert sent["record_id"] not in ids
        ids.add(sent["record_id"])
    # The source returns to the recorded value. The unsettled correction must not stand.
    source.write(row("a"), row("b"))
    assert source.sync(recheck=True) == ("changed_record", [])
    _, (back, _) = source.sync(recheck=True, corrections=True)
    assert back["record_id"] not in ids and back["supersedes_record_id"] == first["record_id"]
    assert source.sync(recheck=True) == ("current", [back, source.sync(recheck=True)[1][1]])
    source.write(row("a", amount="9"), row("b"))
    assert source.sync(recheck=True, corrections=True)[1][0]["supersedes_record_id"] == back["record_id"]


def test_a_half_sent_new_record_can_change_or_disappear(tmp_path):
    source = Source(tmp_path, row("a"), row("b"))
    _, (first, other) = source.sync(accept=False)
    assert source.sync(accept=False) == ("retry", [first, other])
    source.write(row("a", amount="2"), row("b"))
    # Without corrections the identity stays, because Aether may never have received the first version.
    assert source.sync(accept=False)[1][0]["record_id"] == first["record_id"]
    source.write(row("a", amount="3"))
    state, (changed, gone) = source.sync(corrections=True)
    assert state == "current" and changed["supersedes_record_id"] == first["record_id"] != changed["record_id"]
    assert gone["stage"] == "removed" and gone["supersedes_record_id"] == other["record_id"]
    assert source.sync(recheck=True) == ("current", [changed])


def test_a_blank_optional_metric_is_not_schema_drift(tmp_path):
    source = Source(tmp_path, row("a", fee=1))
    source.sync()
    source.write(row("a", fee=1), row("b", fee=""))
    state, sent = source.sync(recheck=True)
    assert state == "current" and "fee" not in sent[1]["metrics"]


def test_removed_records_become_tombstones_and_can_return(tmp_path):
    source = Source(tmp_path, row("a"), row("b"))
    _, (_, gone) = source.sync()
    source.write(row("a"))
    assert source.sync(recheck=True) == ("missing_record", [])
    _, (_, tombstone) = source.sync(recheck=True, corrections=True)
    assert tombstone["stage"] == "removed" and tombstone["supersedes_record_id"] == gone["record_id"]
    assert tombstone["metrics"] == {"removed_records": "1"} and tombstone["subject"] == SUBJECTS["me"]
    assert source.sync(recheck=True)[0] == "current"
    source.write(row("a"), row("b"))
    assert source.sync(recheck=True)[0] == "changed_record"
    _, (_, back) = source.sync(recheck=True, corrections=True)
    assert back["supersedes_record_id"] == tombstone["record_id"] and back["metrics"]["amount"] == "1"
    # Without one reviewed subject a removal cannot be attributed.
    source.cases["ledger"]["feed"] = {k: v for k, v in FEED.items() if k != "subject_alias"} | {"subject_path": "/who"}
    source.path = tmp_path / "other.db"
    source.write(row("a", who="me"), row("b", who="me"))
    source.sync()
    source.write(row("a", who="me"))
    assert source.sync(recheck=True, corrections=True) == ("missing_record", [])


def test_rate_limit_and_snapshot_readers_have_distinct_states(tmp_path, monkeypatch):
    source = Source(tmp_path, row("a"))

    async def limited(*_, **__):
        raise RateLimited(60)
        yield

    monkeypatch.setattr("aether_agentic.feed_sync.read_source", limited)
    assert source.sync() == ("rate_limited", [])
    source.cases["ledger"]["reader"] = "position"
    with pytest.raises(ValueError, match="snapshots"):
        source.sync()


def test_old_checkpoints_keep_their_progress(tmp_path):
    import sqlite3
    source = Source(tmp_path, row("a"))
    source.sync()
    with sqlite3.connect(source.path) as db:
        db.execute("DROP TABLE schemas")
        db.execute("DROP TABLE revisions")
    assert source.health()["mapping_version"] == mapping_version(FEED)
    assert source.sync() == ("current", [])


def test_mapping_changes_need_a_new_series():
    old = {"a": {"reader": "rest", "env": "A", "feed": FEED}, "gone": {"reader": "public", "name": "x"}}
    unit = {**FEED, "metric_units": {"amount": "EUR", "fee": "EUR"}}
    result = compare_plans(old, {"a": {**old["a"], "feed": unit}})
    assert result["a"]["state"] == "needs_new_integration_id" and result["a"]["changed"] == ["metric_units"]
    assert result["a"]["suggested_integration_id"] == "p-v2" and result["gone"]["state"] == "removed"
    assert compare_plans(old, {"a": {**old["a"], "feed": {**unit, "integration_id": "p-v2"}}})["a"]["state"] == "new_series"
    assert compare_plans(old, {"a": {**old["a"], "env": "B"}})["a"]["state"] == "read_options_changed"
    assert compare_plans(old, old)["a"]["state"] == "unchanged"
    # Spelling out a default does not change a mapping's meaning.
    assert mapping_version({**FEED, "dimensions": {}}) == mapping_version(FEED) != mapping_version(unit)
