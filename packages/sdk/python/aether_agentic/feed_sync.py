"""Durable, local progress for bounded history reads. No raw reports or credentials on disk."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import stat
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from aether_agentic.feed_workflows import SNAPSHOT_READERS, instant, read_source
from aether_agentic.http_reads import RateLimited
from aether_agentic.mcp_feed import MCPFeed
from aether_agentic.schema_drift import compare, mapping_version, merge, probe
from aether_agentic.settings import settings
from aether_agentic.venue_reads import ADDRESSES


COLLECTOR_HEALTH_PATH = "/v1/observability/mcp/collector-health"


def validate_receipt(receipt: dict, tenant: str) -> str:
    """Only a confirmed insert or an acknowledged duplicate can advance a window."""
    count = receipt.get("graph_mutations_queued")
    if (receipt.get("tenant_id") != tenant or type(count) is not int or count not in (0, 1)
            or not re.fullmatch(r"[a-f0-9]{32}", receipt.get("observation_id", ""))):
        raise ValueError("invalid ingestion receipt")
    return "queued" if count else "duplicates"


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _open_checkpoint(path: Path, binding: str, plan: str) -> sqlite3.Connection:
    # Refuse a symlink, a shared file, or an existing unrelated database.
    if path.is_symlink():
        raise ValueError("choose a private checkpoint file")
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        info = path.stat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or (os.name == "posix" and info.st_mode & 0o077)):
            raise ValueError("checkpoint file must be private")
    else:
        os.close(fd)
    db = sqlite3.connect(path.absolute(), timeout=0)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN IMMEDIATE")
        tables = db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        if not tables:
            db.execute("CREATE TABLE scope (binding TEXT NOT NULL)")
            db.execute("INSERT INTO scope VALUES (?)", (binding,))
            db.execute("CREATE TABLE progress (source TEXT PRIMARY KEY, through_time TEXT NOT NULL)")
        elif db.execute("SELECT binding FROM scope").fetchall() != [(binding,)]:
            raise ValueError("checkpoint does not match this destination, start time or plan")
        db.execute("CREATE TABLE IF NOT EXISTS plan (digest TEXT NOT NULL)")
        if not db.execute("SELECT 1 FROM plan").fetchone():
            db.execute("INSERT INTO plan VALUES (?)", (plan,))
        db.execute("""CREATE TABLE IF NOT EXISTS observations (
            source TEXT, event TEXT, at TEXT, fingerprint TEXT, PRIMARY KEY(source,event))""")
        db.execute("CREATE INDEX IF NOT EXISTS by_time ON observations(source,at)")
        db.execute("""CREATE TABLE IF NOT EXISTS health (
            source TEXT PRIMARY KEY, state TEXT, checked TEXT, target TEXT, failures INTEGER,
            rows INTEGER, late INTEGER, empty_windows INTEGER)""")
        db.execute("CREATE TABLE IF NOT EXISTS paused (source TEXT PRIMARY KEY)")
        _extend(db)
        db.commit()
        return db
    except BaseException:
        db.close()
        raise


def _extend(db: sqlite3.Connection) -> None:
    """Tables added after the first checkpoint format. Older files keep their progress."""
    # Field names already in the plan, type names and digests. No values.
    db.execute("""CREATE TABLE IF NOT EXISTS schemas (
        source TEXT PRIMARY KEY, baseline TEXT NOT NULL, new_fields INTEGER NOT NULL, breaking TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS revisions (
        source TEXT, event TEXT, number INTEGER, submitted TEXT, previous TEXT, PRIMARY KEY(source,event))""")
    # Written before a window is sent. Aether may hold these even when the window failed.
    db.execute("""CREATE TABLE IF NOT EXISTS attempts (
        source TEXT, event TEXT, number INTEGER, submitted TEXT, previous TEXT, at TEXT, fingerprint TEXT,
        PRIMARY KEY(source,event))""")


def connector_status(path: Path, cases: dict, *, pause=None, resume=None, accept_schema=None):
    """Inspect a local checkpoint, manage a source between windows, or accept a reviewed schema."""
    if not path.is_file() or path.is_symlink() or path.stat().st_nlink != 1 or (
        os.name == "posix" and path.stat().st_mode & 0o077
    ):
        raise ValueError("expected a private checkpoint")
    chosen = [name for name in (pause, resume, accept_schema) if name]
    if len(chosen) > 1 or any(name not in cases for name in chosen):
        raise ValueError("select one source")
    with closing(sqlite3.connect(path, timeout=5)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        if db.execute("SELECT digest FROM plan").fetchone()[0] != _digest(cases):
            raise ValueError("checkpoint does not match this plan")
        _extend(db)
        if accept_schema:
            # The next audited read records a new baseline. Nothing already collected changes.
            if not db.execute("DELETE FROM schemas WHERE source=?", (_digest(accept_schema),)).rowcount:
                raise ValueError("unknown source")
            db.commit()
        if pause or resume:
            key = _digest(pause or resume)
            if not db.execute("SELECT 1 FROM health WHERE source=?", (key,)).fetchone():
                raise ValueError("unknown source")
            db.execute("INSERT OR IGNORE INTO paused VALUES (?)" if pause else
                       "DELETE FROM paused WHERE source=?", (key,))
            db.commit()
        result = []
        for name in cases:
            key = _digest(name)
            row = db.execute("""SELECT state, checked, target, failures, rows, late, empty_windows,
                                progress.through_time AS through FROM health
                                LEFT JOIN progress USING (source) WHERE health.source=?""", (key,)).fetchone()
            if not row:
                raise ValueError("source missing in checkpoint")
            shape = db.execute("SELECT new_fields, breaking FROM schemas WHERE source=?", (key,)).fetchone()
            corrected = db.execute("SELECT count(*) FROM revisions WHERE source=?", (key,)).fetchone()[0]
            feed = cases[name].get("feed")
            result.append(dict(row) | {"source": name, "corrected_records": corrected,
                "new_source_fields": shape["new_fields"] if shape else 0,
                "schema_breaks": json.loads(shape["breaking"]) if shape else [],
                "mapping_version": mapping_version(feed) if feed else None,
                "paused": bool(db.execute("SELECT 1 FROM paused WHERE source=?", (key,)).fetchone()),
                "seconds_since_check": int((datetime.now(timezone.utc)-instant(row["checked"])).total_seconds())})
        return result


def collector_health(path: Path, cases: dict, *, tenant: str, expected_every: int = 86400) -> dict:
    """The local checkpoint state as a report for ``COLLECTOR_HEALTH_PATH``.

    It names feeds, never the sources of this plan, and holds no rows, record IDs
    or field names. Aether shows the collector as silent when nothing new arrives
    for ``expected_every`` seconds.
    """
    streams = []
    for item in connector_status(path, cases):
        feed = cases[item["source"]].get("feed")
        if not feed:
            continue  # A public source without a mapping has no feed at Aether.
        streams.append({name: feed[name] for name in ("integration_id", "provider", "server_name", "tool_name")} | {
            "state": item["state"], "checked_at": item["checked"], "through": item["through"],
            "target": item["target"], "paused": item["paused"], "failures": item["failures"], "late": item["late"],
            "corrected_records": item["corrected_records"], "new_source_fields": item["new_source_fields"],
            "schema_breaks": len(item["schema_breaks"]), "mapping_version": item["mapping_version"]})
    if not streams:
        raise ValueError("no mapped source to report")
    return {"tenant_id": tenant, "expected_every_seconds": expected_every, "streams": streams}


def _health(db, source, state, target, count=0, late=0):
    failures = int(state not in {"ok", "empty", "current"})
    db.execute("""INSERT INTO health VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(source) DO UPDATE SET
        state=excluded.state, checked=excluded.checked, target=excluded.target,
        failures=CASE WHEN excluded.failures=0 THEN 0 ELSE failures+1 END, rows=excluded.rows,
        late=late+excluded.late, empty_windows=empty_windows+excluded.empty_windows""",
        (source, state, datetime.now(timezone.utc).isoformat(), target.isoformat(),
         failures, count, late, int(state == "empty")))


def _next_number(db, source, event) -> int:
    """Count revisions that were accepted and any that may have been."""
    return 1 + max(db.execute(f"SELECT coalesce(max(number), 0) FROM {table} WHERE source=? AND event=?",
                              (source, event)).fetchone()[0] for table in ("revisions", "attempts"))


def _revise(db, source, event, row, fingerprint) -> dict:
    """Submit a changed record under a new identity that names the one it replaces.

    After a half-sent window two revisions can name the same record. Readers use the last one received.
    """
    sent = _attempt(db, source, event)
    if sent and sent[0] == fingerprint and sent[2]:
        return {**row, "record_id": sent[1], "supersedes_record_id": sent[2]}
    submitted, = db.execute("SELECT submitted FROM revisions WHERE source=? AND event=?",
                            (source, event)).fetchone() or (event,)
    return {**row, "record_id": _digest([event, _next_number(db, source, event), fingerprint]),
            "supersedes_record_id": submitted}


def _attempt(db, source, event):
    return db.execute("SELECT fingerprint, submitted, previous FROM attempts WHERE source=? AND event=?",
                      (source, event)).fetchone()


def _announce(db, source, batch, events) -> bool:
    """Note every new statement before it is sent, so a retry knows what Aether may already hold."""
    changed = False
    for row, (event, seen) in zip(batch, events.items()):
        fingerprint = seen[1] if seen else "removed"
        recorded = db.execute("SELECT fingerprint FROM observations WHERE source=? AND event=?", (source, event)).fetchone()
        sent = _attempt(db, source, event)
        if sent and sent[:2] == (fingerprint, row["record_id"]) or not sent and recorded == (fingerprint,):
            continue
        previous = row.get("supersedes_record_id")
        db.execute("INSERT OR REPLACE INTO attempts VALUES (?,?,?,?,?,?,?)", (
            source, event, _next_number(db, source, event) if previous else 0, row["record_id"], previous,
            instant(row["observed_at"]).isoformat(), fingerprint))
        changed = True
    return changed


def _tombstone(case: dict, tenant: str, event: str, at: str) -> dict:
    """State that a source no longer returns a record. It says nothing about the reason."""
    feed = MCPFeed(**case["feed"])
    row = {"tenant_id": tenant, "provider": feed.provider, "integration_id": feed.integration_id,
           "server_name": feed.server_name, "tool_name": feed.tool_name, "category": feed.category,
           "activity": feed.activity, "record_id": event, "observed_at": at, "dimensions": dict(feed.dimensions),
           "public_sample": feed.public_sample, "metrics": {"removed_records": "1"},
           "metric_units": {"removed_records": "count"}, "stage": "removed",
           "channel": {"mcp": "mcp", "chain": "rpc", "export": "import", "fixture": "import", "sql": "import"}.get(
               case["reader"], "rest")}
    if not feed.public_sample:
        if feed.subject_alias is None:
            raise ValueError("a correction needs one reviewed subject")
        row["subject"] = dict(case["subjects"][feed.subject_alias])
    return row


async def _audit(db, source, case, tenant, base, window, through, corrections=False):
    """Read first so incomplete or changed windows never reach the submit callback.

    Returns the state, the rows to submit, the late count and each source record's fingerprint.
    """
    rows, events = [], {}
    left, right = window

    def failed(state):
        return state, [], 0, {}

    baseline = db.execute("SELECT baseline, new_fields FROM schemas WHERE source=?", (source,)).fetchone()
    known = json.loads(baseline[0]) if baseline else None
    state = None
    with probe(MCPFeed(**case["feed"])) as watcher:
        try:
            async for row in read_source(case, tenant_id=tenant, base=base, window=window):
                event = row["record_id"]
                if event in events:
                    state = "duplicate_identity"
                elif len(events) >= 10000:
                    state = "window_limit"
                elif not left <= instant(row["observed_at"]) < right:
                    state = "outside_window"
                if state:
                    break
                events[event] = (instant(row["observed_at"]).isoformat(), _digest(row))
                rows.append(row)
        except RateLimited:
            state = "rate_limited"
        except Exception:
            state = "read_failed"
        current = watcher.result()
    change = compare(known, current) if known else {"breaking": [], "added": 0}
    if change["breaking"]:
        db.execute("UPDATE schemas SET breaking=? WHERE source=?", (json.dumps(change["breaking"]), source))
        return failed("schema_drift")
    if state:
        return failed(state)
    if current["types"]:
        db.execute("INSERT OR REPLACE INTO schemas VALUES (?,?,?,'[]')", (
            source, json.dumps(merge(known, current) if known else current), (baseline[1] if baseline else 0) + change["added"]))
    expected = case.get("expected_counts")
    if expected is not None:
        key = left.isoformat() + "/" + right.isoformat()
        if not isinstance(expected, dict) or type(expected.get(key)) is not int or expected[key] != len(events):
            return failed("count_mismatch")
    if not events and case.get("require_nonempty"):
        return failed("unexpected_empty")
    existing = dict(db.execute("SELECT event, at FROM observations WHERE source=? AND at>=? AND at<?",
                               (source, left.isoformat(), right.isoformat())).fetchall())
    if corrections:
        existing = dict(db.execute("SELECT event, at FROM attempts WHERE source=? AND at>=? AND at<?",
                                   (source, left.isoformat(), right.isoformat())).fetchall()) | existing
    missing = [event for event in existing if event not in events]
    if missing and not corrections:
        return failed("missing_record")
    late, submit = 0, []
    for row in rows:
        event = row["record_id"]
        at, fingerprint = events[event]
        old = db.execute("SELECT fingerprint FROM observations WHERE source=? AND event=?", (source, event)).fetchone()
        revised = db.execute("SELECT number, submitted FROM revisions WHERE source=? AND event=?",
                             (source, event)).fetchone()
        sent = _attempt(db, source, event)
        # A new record that was never recorded keeps its identity unless corrections are allowed.
        unsettled = sent and (sent[2] or corrections and sent[0] != fingerprint)
        if old and old[0] != fingerprint or not old and revised or unsettled:
            if not corrections:
                return failed("changed_record")
            submit.append(_revise(db, source, event, row, fingerprint))
        else:
            # Replays keep the identity that was accepted last, corrected or not.
            submit.append({**row, "record_id": revised[1], "supersedes_record_id": _previous(db, source, event)}
                          if revised else row)
        if not old and instant(at) < through:
            late += 1
    for event in missing:
        try:
            row = _tombstone(case, tenant, event, existing[event])
        except (KeyError, ValueError):
            return failed("missing_record")
        submit.append(_revise(db, source, event, row, "removed"))
        events[event] = None
    return "ok" if submit else "empty", submit, late, events


def _previous(db, source, event) -> str:
    """The identity that the current revision replaced, so a replay is byte-identical."""
    return db.execute("SELECT previous FROM revisions WHERE source=? AND event=?", (source, event)).fetchone()[0]


def _record(db, source, batch, events) -> None:
    """Remember what was accepted, after the whole window was accepted."""
    for row, (event, seen) in zip(batch, events.items()):
        if row["record_id"] != event and row.get("supersedes_record_id"):
            sent = db.execute("SELECT number, submitted, previous FROM attempts WHERE source=? AND event=?",
                              (source, event)).fetchone()
            if sent:
                db.execute("INSERT OR REPLACE INTO revisions VALUES (?,?,?,?,?)", (source, event, *sent))
        db.execute("DELETE FROM attempts WHERE source=? AND event=?", (source, event))
        if seen is None:
            db.execute("DELETE FROM observations WHERE source=? AND event=?", (source, event))
        else:
            db.execute("INSERT OR REPLACE INTO observations VALUES (?,?,?,?)", (source, event, *seen))


async def sync_windows(path: Path, cases: dict, collect, *, tenant: str, destination: str | None,
                       base: Path, start: datetime, stop: datetime, hours: int, overlap_seconds: int = 0,
                       audit: bool = False, recheck: bool = False, corrections: bool = False):
    """Advance each contiguous source frontier independently. A crash can replay a window.

    collect(name, case, window) must return True after processing the entire window,
    or False to stop this source. With audit=True, the callback also receives the checked batch. A raised exception aborts without advancing it.
    """
    if (recheck or corrections) and not audit:
        raise ValueError("rechecks and corrections require audited windows")
    if (not 1 <= len(cases) <= 50 or not 1 <= hours <= 744 or not 0 <= overlap_seconds < hours * 3600
            or start.tzinfo is None or stop.tzinfo is None or not start < stop <= datetime.now(timezone.utc)):
        raise ValueError("invalid sync plan or interval")
    origins = {}
    for name, case in cases.items():
        reader = case["reader"]
        if reader == "chain":
            prefix = case["env"]
            origins[name] = [settings[prefix+"_URL"], settings[prefix+"_WALLET"]]
        elif reader == "sql":
            from aether_agentic.sql_reads import origin
            origins[name] = origin(case["env"])
        elif reader in SNAPSHOT_READERS:
            raise ValueError("collect live snapshots with a repeating plan, not a history window")
        elif reader in {"mcp", "rest", "graphql"}:
            origins[name] = settings[case.get("env", "MCP") + "_URL"]
        elif reader == "export":
            origins[name] = str((base / case["file"]).resolve())
        elif reader == "fixture" and destination is None:
            continue
        elif reader == "account" and (address := ADDRESSES.get(case.get("feed", {}).get("provider"))):
            origins[name] = settings[address]
        elif reader == "transfer" and case.get("feed", {}).get("provider") == "privy":
            origins[name] = [settings["PRIVY_APP_ID"], settings["PRIVY_WALLET_ID"]]
        elif reader not in {"account", "payment", "transfer"}:
            raise ValueError("expected account, export, windowed MCP or preview fixture")
    start, stop = start.astimezone(timezone.utc), stop.astimezone(timezone.utc)
    binding = _digest(["v1", destination, tenant, start.isoformat(), cases, origins])
    step, overlap = timedelta(hours=hours), timedelta(seconds=overlap_seconds)
    summaries = []
    with closing(_open_checkpoint(path, binding, _digest(cases))) as db:
        for name, case in cases.items():
            source = _digest(name)
            state = "backlog"
            completed = 0
            for i in range(100):
                # Serialize against a second scheduler. Never let a stale worker move
                # the frontier backwards, even after a long network request.
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("SELECT through_time FROM progress WHERE source=?", (source,)).fetchone()
                through = instant(row[0]) if row else start
                if db.execute("SELECT 1 FROM paused WHERE source=?", (source,)).fetchone():
                    db.rollback()
                    state = "paused"
                    break
                # A fixed run normally performs no work on restart. An explicit
                # recheck may replay only the trailing step, never rewind progress.
                replay = recheck and through == stop
                if through >= stop and not replay:
                    db.rollback()
                    state = "current"
                    break
                left = max(start, through - overlap) if i == 0 else through
                if replay:
                    left = max(start, through - step)
                right = min(stop, left + step)
                batch, late, check, events = [], 0, "ok", {}
                if audit:
                    check, batch, late, events = await _audit(
                        db, source, case, tenant, base, (left, right), through, corrections)
                    if check not in {"ok", "empty"}:
                        _health(db, source, check, stop)
                        db.commit()
                        state = check
                        break
                    if _announce(db, source, batch, events):
                        # This must survive a crash while sending. Take the lock again and check that nobody moved on.
                        db.commit()
                        db.execute("BEGIN IMMEDIATE")
                        if db.execute("SELECT through_time FROM progress WHERE source=?", (source,)).fetchone() != row:
                            raise RuntimeError("another run advanced this checkpoint")
                args = (name, case, (left, right))
                if await collect(*args, *([batch] if audit else [])) is not True:
                    _health(db, source, "retry", stop)
                    db.commit()
                    state = "retry"
                    break
                _record(db, source, batch, events)
                _health(db, source, check, stop, len(batch), late)
                db.execute("INSERT OR REPLACE INTO progress VALUES (?, ?)", (source, right.isoformat()))
                db.commit()
                through = right
                completed += 1
                if through == stop:
                    state = "current"
                    break
            summaries.append({"source": name, "state": state, "completed_windows": completed,
                              "through": through.isoformat(), "target": stop.isoformat()})
    return summaries
