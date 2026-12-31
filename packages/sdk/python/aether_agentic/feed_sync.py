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

from aether_agentic.feed_workflows import instant, read_source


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
        db.commit()
        return db
    except BaseException:
        db.close()
        raise


def connector_status(path: Path, cases: dict, *, pause=None, resume=None):
    """Inspect a local checkpoint, or schedule a pause/resume between windows."""
    if not path.is_file() or path.is_symlink() or path.stat().st_nlink != 1 or (
        os.name == "posix" and path.stat().st_mode & 0o077
    ):
        raise ValueError("expected a private checkpoint")
    if (pause and resume) or (pause or resume) and (pause or resume) not in cases:
        raise ValueError("select one source")
    with closing(sqlite3.connect(path, timeout=5)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        if db.execute("SELECT digest FROM plan").fetchone()[0] != _digest(cases):
            raise ValueError("checkpoint does not match this plan")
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
            result.append(dict(row) | {"source": name,
                "paused": bool(db.execute("SELECT 1 FROM paused WHERE source=?", (key,)).fetchone()),
                "seconds_since_check": int((datetime.now(timezone.utc)-instant(row["checked"])).total_seconds())})
        return result


def _health(db, source, state, target, count=0, late=0):
    failures = int(state not in {"ok", "empty", "current"})
    db.execute("""INSERT INTO health VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(source) DO UPDATE SET
        state=excluded.state, checked=excluded.checked, target=excluded.target,
        failures=CASE WHEN excluded.failures=0 THEN 0 ELSE failures+1 END, rows=excluded.rows,
        late=late+excluded.late, empty_windows=empty_windows+excluded.empty_windows""",
        (source, state, datetime.now(timezone.utc).isoformat(), target.isoformat(),
         failures, count, late, int(state == "empty")))


async def _audit(db, source, case, tenant, base, window, through):
    """Read first so incomplete or changed windows never reach the submit callback."""
    rows, events = [], {}
    left, right = window
    try:
        async for row in read_source(case, tenant_id=tenant, base=base, window=window):
            event = row["record_id"]
            if event in events:
                return "duplicate_identity", [], 0
            if len(events) >= 10000:
                return "window_limit", [], 0
            at = instant(row["observed_at"]).astimezone(timezone.utc)
            if not left <= at < right:
                return "outside_window", [], 0
            events[event] = (at.isoformat(), _digest(row))
            rows.append(row)
    except Exception:
        return "read_failed", [], 0
    expected = case.get("expected_counts")
    if expected is not None:
        key = left.isoformat() + "/" + right.isoformat()
        if not isinstance(expected, dict) or type(expected.get(key)) is not int or expected[key] != len(events):
            return "count_mismatch", [], 0
    if not events and case.get("require_nonempty"):
        return "unexpected_empty", [], 0
    existing = db.execute("""SELECT event FROM observations WHERE source=? AND at>=? AND at<?""",
                          (source, left.isoformat(), right.isoformat()))
    if any(event not in events for event, in existing):
        return "missing_record", [], 0
    late = 0
    for event, (at, fingerprint) in events.items():
        old = db.execute("SELECT fingerprint FROM observations WHERE source=? AND event=?",
                         (source, event)).fetchone()
        if old and old[0] != fingerprint:
            return "changed_record", [], 0
        if not old and instant(at) < through:
            late += 1
    return "ok" if rows else "empty", rows, late


async def sync_windows(path: Path, cases: dict, collect, *, tenant: str, destination: str | None,
                       base: Path, start: datetime, stop: datetime, hours: int, overlap_seconds: int = 0,
                       audit: bool = False, recheck: bool = False):
    """Advance each contiguous source frontier independently. A crash can replay a window.

    collect(name, case, window) must return True after processing the entire window,
    or False to stop this source. With audit=True, the callback also receives the checked batch. A raised exception aborts without advancing it.
    """
    if recheck and not audit:
        raise ValueError("rechecking requires audited windows")
    if (not 1 <= len(cases) <= 50 or not 1 <= hours <= 744 or not 0 <= overlap_seconds < hours * 3600
            or start.tzinfo is None or stop.tzinfo is None or not start < stop <= datetime.now(timezone.utc)):
        raise ValueError("invalid sync plan or interval")
    origins = {}
    for name, case in cases.items():
        reader = case["reader"]
        if reader == "chain":
            prefix = case["env"]
            origins[name] = [os.environ[prefix+"_URL"], os.environ[prefix+"_WALLET"]]
        elif reader in {"mcp", "rest"}:
            origins[name] = os.environ[case.get("env", "MCP") + "_URL"]
        elif reader == "export":
            origins[name] = str((base / case["file"]).resolve())
        elif reader == "fixture" and destination is None:
            continue
        elif reader == "account" and case.get("feed", {}).get("provider") == "hyperliquid":
            origins[name] = os.environ["HYPERLIQUID_USER"]
        elif reader != "account":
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
                batch, late, check = [], 0, "ok"
                if audit:
                    check, batch, late = await _audit(db, source, case, tenant, base, (left, right), through)
                    if check not in {"ok", "empty"}:
                        _health(db, source, check, stop)
                        db.commit()
                        state = check
                        break
                args = (name, case, (left, right))
                if await collect(*args, *([batch] if audit else [])) is not True:
                    _health(db, source, "retry", stop)
                    db.commit()
                    state = "retry"
                    break
                db.executemany("INSERT OR IGNORE INTO observations VALUES (?,?,?,?)", (
                    (source, item["record_id"], instant(item["observed_at"]).astimezone(timezone.utc).isoformat(),
                     _digest(item)) for item in batch
                ))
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
