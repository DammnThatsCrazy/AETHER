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

from aether_agentic.feed_workflows import instant


def validate_receipt(receipt: dict, tenant: str) -> str:
    """Only a confirmed insert or an acknowledged duplicate can advance a window."""
    count = receipt.get("graph_mutations_queued")
    if (receipt.get("tenant_id") != tenant or type(count) is not int or count not in (0, 1)
            or not re.fullmatch(r"[a-f0-9]{32}", receipt.get("observation_id", ""))):
        raise ValueError("invalid ingestion receipt")
    return "queued" if count else "duplicates"


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _open_checkpoint(path: Path, binding: str) -> sqlite3.Connection:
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
        db.commit()
        return db
    except BaseException:
        db.close()
        raise


async def sync_windows(path: Path, cases: dict, collect, *, tenant: str, destination: str | None,
                       base: Path, start: datetime, stop: datetime, hours: int, overlap_seconds: int = 0):
    """Advance each contiguous source frontier independently. A crash can replay a window.

    collect(name, case, window) must return True after processing the entire window,
    or False to stop this source. A raised exception aborts without advancing it.
    """
    if (not 1 <= len(cases) <= 50 or not 1 <= hours <= 744 or not 0 <= overlap_seconds < hours * 3600
            or start.tzinfo is None or stop.tzinfo is None or not start < stop <= datetime.now(timezone.utc)):
        raise ValueError("invalid sync plan or interval")
    origins = {}
    for name, case in cases.items():
        reader = case["reader"]
        if reader == "mcp":
            origins[name] = os.environ[case.get("env", "MCP") + "_URL"]
        elif reader == "export":
            origins[name] = str((base / case["file"]).resolve())
        elif reader == "fixture" and destination is None:
            continue
        elif reader != "account":
            raise ValueError("expected account, export, windowed MCP or preview fixture")
    start, stop = start.astimezone(timezone.utc), stop.astimezone(timezone.utc)
    binding = _digest(["v1", destination, tenant, start.isoformat(), cases, origins])
    step, overlap = timedelta(hours=hours), timedelta(seconds=overlap_seconds)
    summaries = []
    with closing(_open_checkpoint(path, binding)) as db:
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
                if through >= stop:
                    db.rollback()
                    state = "current"
                    break
                left = max(start, through - overlap) if i == 0 else through
                right = min(stop, left + step)
                if await collect(name, case, (left, right)) is not True:
                    db.rollback()
                    state = "retry"
                    break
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
