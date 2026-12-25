"""Every ``ON CONFLICT (columns)`` names an index that the migrated table has.

A target that matches no unique index makes Postgres refuse the whole insert. Tests with an in-memory store
never notice. Runs when ``MIGRATION_TEST_ADMIN_DSN`` names a role that may create databases.
"""
from __future__ import annotations

import asyncio
import re
from pathlib import Path

import pytest

from tests.agent_correlation.test_batched_reads_postgres import ADMIN_DSN, _dsn, database  # noqa: F401 - the fixture

pytestmark = pytest.mark.skipif(not ADMIN_DSN, reason="MIGRATION_TEST_ADMIN_DSN not set")
asyncpg = pytest.importorskip("asyncpg")
API = Path(__file__).resolve().parents[2]
INSERT = re.compile(r"INSERT INTO\s+\"?(\{[\w.]+\}|\w+)\"?(.*?)(?=INSERT INTO|\"\"\"|\Z)", re.S)
TARGET = re.compile(r"ON CONFLICT\s*\(([^)]*)\)\s*(?:[\"'\s]*WHERE\s+([\w ]+?)(?=\s*[\"']|\s+DO\b))?", re.S)


def _statements():
    """(file, table, columns, predicate) of every upsert in the service. ``{self.table}`` names all tables of its module."""
    for path in sorted(API.rglob("*.py")):
        where = path.relative_to(API)
        if where.parts[0] in ("tests", "alembic") or "scripts" in where.parts:
            continue
        text = path.read_text()
        if "ON CONFLICT" not in text:
            continue
        for match in INSERT.finditer(text):
            target = TARGET.search(match[2][:6000])
            if target is None:
                continue
            columns = tuple(sorted(c.strip(" \"'\n") for c in target[1].split(",")))
            if not all(re.fullmatch(r"\w+", c) for c in columns):
                continue
            tables = [match[1]]
            if match[1].startswith("{"):
                name = match[1].strip("{}").split(".")[-1].lstrip("_")
                tables = re.findall(rf"^\s*_?{re.escape(name)}\s*(?::\s*str\s*)?=\s*[\"'](\w+)[\"']", text, re.M | re.I)
            for table in tables:
                yield str(where), table, columns, " ".join((target[2] or "").lower().split())


def test_every_upsert_names_an_index_of_its_table(database):  # noqa: F811
    async def unique():
        conn = await asyncpg.connect(_dsn(database))
        try:
            return await conn.fetch("""
                SELECT t.relname AS name, array(SELECT a.attname::text FROM unnest(i.indkey) k JOIN pg_attribute a
                           ON a.attrelid = t.oid AND a.attnum = k) AS columns,
                       coalesce(pg_get_expr(i.indpred, i.indrelid), '') AS only
                FROM pg_index i JOIN pg_class t ON t.oid = i.indrelid WHERE i.indisunique""")
        finally:
            await conn.close()

    indexes: dict[str, list[tuple[tuple[str, ...], str]]] = {}
    for row in asyncio.run(unique()):
        indexes.setdefault(row["name"], []).append((tuple(sorted(row["columns"])), row["only"].lower().strip("()")))
    statements = set(_statements())
    checked = {s for s in statements if s[1] in indexes}
    assert len(checked) > 40, "the scan no longer finds the upserts"
    wrong = sorted(s for s in checked if not any(columns == s[2] and only in ("", s[3]) for columns, only in indexes[s[1]]))
    assert wrong == []
