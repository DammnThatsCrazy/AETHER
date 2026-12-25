"""An upgrade from either deployed schema gives what a fresh install gives, and keeps what an old image reads (WO-06).

``staging`` and ``main`` each run an image whose newest migration is named below. While a release is rolled
back, that image reads the newer schema, so every column it knows must still be there with its rows.

Runs when ``MIGRATION_TEST_ADMIN_DSN`` names a role that may create databases.
"""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

ADMIN_DSN = os.getenv("MIGRATION_TEST_ADMIN_DSN")
API_ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(not ADMIN_DSN, reason="MIGRATION_TEST_ADMIN_DSN not set")
asyncpg = pytest.importorskip("asyncpg")

BASELINES = {"staging": "20261205_agent_lineage_fleet_investigations", "main": "20261224_agent_session_erasures"}
#: The one changed type: a Silver event ID, which an old reader gets as text and uses as text.
EVENT_ID = ("source_event_id", "uuid", "text")
EVENT = "7d5f0a52-0a52-4a52-8a52-7d5f0a527d5f"
#: Tables ``BaseRepository`` makes on first use, so a deployed database has them whether or not a migration does.
DOCUMENT_TABLES = ("agent_correlation_observations", "agent_origin_records", "agent_origin_account_mappings",
                   "work_evidence_cases", "transfers")
MADE_ON_FIRST_USE = """
    CREATE TABLE IF NOT EXISTS {table} (id TEXT PRIMARY KEY, data JSONB NOT NULL DEFAULT '{{}}', tenant_id TEXT,
        created_at TIMESTAMPTZ DEFAULT NOW(), updated_at TIMESTAMPTZ DEFAULT NOW());
    CREATE INDEX IF NOT EXISTS idx_{table}_tenant ON {table} (tenant_id)"""
SHAPES = {
    "columns": "SELECT table_name || '.' || column_name || ' ' || data_type || ' ' || is_nullable || ' ' || coalesce(column_default, '-') "
               "FROM information_schema.columns WHERE table_schema = 'public'",
    "indexes": "SELECT indexdef FROM pg_indexes WHERE schemaname = 'public'",
    "constraints": "SELECT conrelid::regclass || ' ' || conname || ' ' || pg_get_constraintdef(oid) FROM pg_constraint "
                   "WHERE connamespace = 'public'::regnamespace",
}
COLUMNS = ("SELECT c.table_name, c.column_name, c.data_type, c.is_nullable, c.column_default FROM information_schema.columns c "
           "JOIN information_schema.tables t USING (table_schema, table_name) "
           "WHERE c.table_schema = 'public' AND t.table_type = 'BASE TABLE'")


def _run(work):
    return asyncio.run(work)


def _use(name):
    async def make():
        conn = await asyncpg.connect(ADMIN_DSN.rsplit("/", 1)[0] + "/" + name)
        try:
            for table in DOCUMENT_TABLES:
                await conn.execute(MADE_ON_FIRST_USE.format(table=table))
        finally:
            await conn.close()

    _run(make())


async def _fetch(name, sql, *args):
    conn = await asyncpg.connect(ADMIN_DSN.rsplit("/", 1)[0] + "/" + name if name else ADMIN_DSN)
    try:
        return await conn.fetch(sql, *args)
    finally:
        await conn.close()


def _upgrade(name, revision):
    env = {**os.environ, "DATABASE_URL": ADMIN_DSN.rsplit("/", 1)[0] + "/" + name, "AETHER_ENV": "local",
           "JWT_SECRET": "migration-test-only"}
    done = subprocess.run([sys.executable, "-m", "alembic", "upgrade", revision], cwd=API_ROOT, env=env,
                          capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stderr[-3000:]


@pytest.fixture(scope="module")
def make_database():
    names = []

    def make():
        names.append(f"baseline_{uuid.uuid4().hex[:10]}")
        _run(_fetch(None, f"CREATE DATABASE {names[-1]}"))
        return names[-1]

    yield make
    for name in names:
        _run(_fetch(None, f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))


def _shape(name):
    return {what: {row[0] for row in _run(_fetch(name, sql))} for what, sql in SHAPES.items()}


@pytest.fixture(scope="module")
def fresh(make_database):
    name = make_database()
    _upgrade(name, "head")
    _use(name)
    return _shape(name)


@pytest.fixture(scope="module", params=sorted(BASELINES))
def upgraded(request, make_database):
    """A database with rows an old image wrote, before and after the upgrade."""
    name = make_database()
    _upgrade(name, BASELINES[request.param])
    _use(name)
    before = {(r["table_name"], r["column_name"]): dict(r) for r in _run(_fetch(name, COLUMNS))}
    _run(_fetch(name, "INSERT INTO silver_agent_execution_facts (fact_id, tenant_id, agent_id, run_id, source_event_id, "
                      "source_event_type, occurred_at, idempotency_key) VALUES (gen_random_uuid(), 't-old', 'bot', 'run-1', $1, "
                      "'agent_tool_called', TIMESTAMPTZ '2026-11-01 00:00+00', $1::uuid::text)", uuid.UUID(EVENT)))
    for table in DOCUMENT_TABLES:
        _run(_fetch(name, f"""INSERT INTO {table} (id, tenant_id, data) VALUES ('old', 't-old', '{{"kept": "yes"}}')"""))
    _upgrade(name, "head")
    return name, before


def test_it_gives_what_a_fresh_install_gives(upgraded, fresh):
    shape = _shape(upgraded[0])
    for what, expected in fresh.items():
        assert sorted(shape[what] ^ expected) == [], what


def test_an_old_image_still_finds_every_column_it_knows(upgraded):
    name, before = upgraded
    after = {(r["table_name"], r["column_name"]): dict(r) for r in _run(_fetch(name, COLUMNS))}
    assert sorted(set(before) - set(after)) == []
    changed = {(key[1], before[key]["data_type"], after[key]["data_type"]) for key in before
               if before[key]["data_type"] != after[key]["data_type"]}
    assert changed <= {EVENT_ID}
    assert [key for key in before if before[key]["is_nullable"] == "YES" and after[key]["is_nullable"] == "NO"] == []


def test_an_old_image_can_leave_out_every_column_it_does_not_know(upgraded):
    name, before = upgraded
    known = {table for table, _ in before}
    assert [(r["table_name"], r["column_name"]) for r in _run(_fetch(name, COLUMNS))
            if r["table_name"] in known and (r["table_name"], r["column_name"]) not in before
            and r["is_nullable"] == "NO" and r["column_default"] is None] == []


def test_the_rows_an_old_image_wrote_read_the_same(upgraded):
    name, _ = upgraded
    row = _run(_fetch(name, "SELECT * FROM silver_agent_execution_facts WHERE tenant_id = 't-old'"))
    assert [(r["run_id"], str(r["source_event_id"]), r["idempotency_key"]) for r in row] == [("run-1", EVENT, EVENT)]
    for table in DOCUMENT_TABLES:
        found = _run(_fetch(name, f"SELECT data->>'kept' AS kept FROM {table} WHERE tenant_id = 't-old'"))
        assert [r["kept"] for r in found] == ["yes"], table
