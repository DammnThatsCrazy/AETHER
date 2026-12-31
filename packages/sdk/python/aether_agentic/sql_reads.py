"""Read-only warehouse and SQL sources. The operator owns the connection and its role."""
from __future__ import annotations

import asyncio
import re
import sqlite3
import threading
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

from aether_agentic.settings import settings

MAX_RECORDS = 10_000
TIMEOUT_SECONDS = 30
_TOKEN = re.compile(r"""
    (?P<skip>--[^\n]*|/\*.*?\*/|'(?:[^']|'')*'|"(?:[^"]|"")*"|`[^`]*`|::)
  | :(?P<bind>[a-z_][a-z0-9_]*)
  | (?P<word>[A-Za-z_][A-Za-z0-9_$]*)
  | (?P<other>.)
""", re.X | re.S)
_FORBIDDEN = frozenset(
    "insert update delete merge into create alter drop truncate grant revoke call execute attach pragma copy set".split())
_CUSTOM: dict[str, tuple] = {}


def register_warehouse(prefix: str, connect, *, paramstyle: str = "named") -> None:
    """Bind an operator-created DB-API connection factory, for example Snowflake or BigQuery.

    Use a role limited to reading. The text check below cannot replace database permissions.
    Set a statement timeout in the driver or on the role. This module cannot stop its queries.
    """
    if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,47}", prefix) or paramstyle not in {"named", "pyformat", "dollar"}:
        raise ValueError("expected an environment prefix and supported parameter style")
    _CUSTOM[prefix] = (connect, paramstyle)


def compile_query(query: str, style: str, names: set[str]) -> str:
    """Accept one SELECT and rewrite only bound parameters. Values never enter the text."""
    if not isinstance(query, str) or not 1 <= len(query) <= 20_000:
        raise ValueError("expected one bounded query")
    text = query.strip()
    if text.endswith(";"):
        text = text[:-1].rstrip()
    output, used, first = [], set(), None
    for token in _TOKEN.finditer(text):
        value = token.group()
        if "\\" in value or value.startswith("/*!"):
            # Escape strings and executable comments read differently across databases.
            raise ValueError("use standard quoting without backslashes")
        if name := token.group("bind"):
            if name not in names:
                raise ValueError("unbound query parameter")
            used.add(name)
            value = {"named": f":{name}", "pyformat": f"%({name})s", "dollar": f"${name}"}[style]
        elif word := token.group("word"):
            first = first or word.lower()
            if word.lower() in _FORBIDDEN:
                raise ValueError("use a single read-only query")
        elif token.group("other") in {";", "'", '"', "`", "$"}:
            # An unmatched quote, a second statement or a dollar-quoted body.
            raise ValueError("use a single read-only query")
        elif style == "pyformat":
            value = value.replace("%", "%%")
        output.append(value)
    if first not in {"select", "with"}:
        raise ValueError("start with SELECT or WITH")
    if used != names:
        raise ValueError("bind every declared parameter, including :start and :end for a window")
    return "".join(output)


def _sqlite(dsn: str):
    path = Path(dsn.removeprefix("sqlite://"))
    if not path.is_absolute() or not path.is_file():
        raise ValueError("use sqlite:// with an absolute path to an existing file")
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA query_only=ON")
    allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, 33}  # 33 is SQLITE_RECURSIVE
    db.set_authorizer(lambda action, *_: sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY)
    deadline = time.monotonic() + TIMEOUT_SECONDS
    db.set_progress_handler(lambda: int(time.monotonic() > deadline), 100_000)
    return db


def _postgres(dsn: str):
    import psycopg

    db = psycopg.connect(dsn, connect_timeout=10, options=f"-c statement_timeout={TIMEOUT_SECONDS * 1000}")
    db.read_only = True
    return db


def _duckdb(dsn: str):
    import duckdb

    path = Path(dsn.removeprefix("duckdb://"))
    if not path.is_absolute() or not path.is_file():
        raise ValueError("use duckdb:// with an absolute path to an existing file")
    return duckdb.connect(str(path), read_only=True, config={"enable_external_access": "false"})


def _connection(prefix: str):
    if not isinstance(prefix, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,47}", prefix):
        raise ValueError("invalid environment prefix")
    if prefix in _CUSTOM:
        return _CUSTOM[prefix]
    dsn = settings[prefix + "_DSN"]
    scheme = urlsplit(dsn).scheme
    if scheme == "sqlite":
        return lambda: _sqlite(dsn), "named"
    if scheme in {"postgres", "postgresql"}:
        return lambda: _postgres(dsn), "pyformat"
    if scheme == "duckdb":
        return lambda: _duckdb(dsn), "dollar"
    raise ValueError("register this warehouse before reading it")


def origin(prefix: str) -> str:
    """A checkpoint binding without the username or password."""
    if prefix in _CUSTOM:
        return "registered:" + prefix
    parts = urlsplit(settings[prefix + "_DSN"])
    return f"{parts.scheme}://{parts.hostname or ''}:{parts.port or ''}{parts.path}"


def _value(value):
    if isinstance(value, datetime):
        # A naive timestamp has no agreed instant. The mapper rejects it.
        return value.isoformat()
    if value is None or type(value) in (str, int, bool, float, Decimal):
        return value
    return str(value)


async def read_sql(case, feed, args, scope, window=None):
    """Yield mapped rows from one bounded query, or fail before yielding any."""
    connect, style = _connection(case["env"])
    params = dict(args)
    if window:
        if params.keys() & {"start", "end"}:
            raise ValueError("start and end belong to the collection window")
        as_text = case.get("window_format", "iso") == "iso"
        params.update(zip(("start", "end"), (at.astimezone(timezone.utc) for at in window)))
        if style == "named" or not as_text:
            style_of = case.get("window_format", "iso")
            params.update(start=window_value(params["start"], style_of), end=window_value(params["end"], style_of, end=True))
    if any(not re.fullmatch(r"[a-z_][a-z0-9_]*", key) for key in params):
        raise ValueError("invalid parameter name")
    query = compile_query(case["query"], style, set(params))

    def fetch():
        db = connect()
        timer = None
        try:
            cursor = db.cursor()
            if style == "dollar" and hasattr(cursor, "interrupt"):
                # DuckDB has no statement timeout. Interrupt the cursor, because it is a connection of its own.
                timer = threading.Timer(TIMEOUT_SECONDS, cursor.interrupt)
                timer.start()
            if params:
                cursor.execute(query, params)
            else:
                cursor.execute(query.replace("%%", "%") if style == "pyformat" else query)
            columns = [column[0] for column in cursor.description]
            if len(set(columns)) != len(columns):
                raise ValueError("name each selected column once")
            rows = cursor.fetchmany(MAX_RECORDS + 1)
            if len(rows) > MAX_RECORDS:
                raise ValueError("narrow the query")
            return [dict(zip(columns, map(_value, row))) for row in rows]
        finally:
            if timer:
                timer.cancel()
            db.close()

    rows = await asyncio.to_thread(fetch)
    mapped = [item for at in range(0, len(rows), 1000)
              for item in feed.map_page(rows[at:at + 1000], channel="import", **scope)]
    for item in mapped:
        yield item


def window_value(at: datetime, style: str, *, end: bool = False):
    """Window arguments in the form a source documents.

    Whole units round outwards. The reader drops rows outside the exact window afterwards.
    """
    if style == "iso":
        return at.astimezone(timezone.utc).isoformat()
    if style in {"unix", "unix_ms"}:
        whole = int(at.replace(microsecond=0).timestamp())
        if style == "unix":
            return whole + int(end and at.microsecond > 0)
        return whole * 1000 + (-(-at.microsecond // 1000) if end else at.microsecond // 1000)
    raise ValueError("choose iso, unix or unix_ms window arguments")
