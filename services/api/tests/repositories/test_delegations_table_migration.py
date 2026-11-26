"""The ``delegations`` table belongs to DelegationRepository after ``alembic upgrade head``.

The initial schema created an actor-trust ``delegations`` table with different
columns, so on any freshly migrated database every DelegationRepository call
failed with ``column "data" does not exist``. These tests run the real Alembic
chain against a scratch Postgres database for each starting state:

* fresh database (the actor-trust table comes from the initial migration);
* repository-first database (the JSONB table already exists, with grants);
* downgrade, which may reverse the rename only while no grant would be lost.

They run when ``MIGRATION_TEST_ADMIN_DSN`` names a Postgres role that may
create databases, e.g. ``postgresql://aether:pw@localhost:5432/postgres``.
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
BEFORE = "20261125_agent_lineage_runs"

pytestmark = pytest.mark.skipif(not ADMIN_DSN, reason="MIGRATION_TEST_ADMIN_DSN not set")

asyncpg = pytest.importorskip("asyncpg")


def _dsn(database: str) -> str:
    return ADMIN_DSN.rsplit("/", 1)[0] + "/" + database


def _alembic(database: str, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "DATABASE_URL": _dsn(database), "AETHER_ENV": "local",
           "JWT_SECRET": os.environ.get("JWT_SECRET", "migration-test-only")}
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=API_ROOT, env=env,
                          capture_output=True, text=True, timeout=600)


async def _sql(database: str, query: str, *args):
    conn = await asyncpg.connect(_dsn(database))
    try:
        return await conn.fetch(query, *args)
    finally:
        await conn.close()


@pytest.fixture
def database():
    name = f"migtest_{uuid.uuid4().hex[:10]}"
    asyncio.run(_admin(f"CREATE DATABASE {name}"))
    yield name
    asyncio.run(_admin(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))


async def _admin(statement: str) -> None:
    conn = await asyncpg.connect(ADMIN_DSN)
    try:
        await conn.execute(statement)
    finally:
        await conn.close()


def _columns(database: str, table: str) -> set[str]:
    rows = asyncio.run(_sql(database, "SELECT column_name FROM information_schema.columns "
                                      "WHERE table_schema = current_schema() AND table_name = $1", table))
    return {r["column_name"] for r in rows}


def _ok(result: subprocess.CompletedProcess) -> None:
    assert result.returncode == 0, result.stderr[-2000:]


def test_fresh_database_gives_the_repository_a_jsonb_table_and_keeps_actor_trust(database, monkeypatch):
    _ok(_alembic(database, "upgrade", "head"))
    assert {"id", "data", "tenant_id"} <= _columns(database, "delegations")
    assert "delegator_actor_id" in _columns(database, "actor_delegations")

    # The real repository can grant and read on the migrated schema.
    monkeypatch.setenv("DATABASE_URL", _dsn(database))

    async def exercise():
        from repositories import repos

        pool = await asyncpg.create_pool(_dsn(database), min_size=1, max_size=2)
        try:
            repo = repos.DelegationRepository()
            repo._pool = pool  # noqa: SLF001 - bind this scratch database
            await repo.grant("del-1", "tenant-a", "human:alice", "agent:bot", {"actions": ["read"]})
            rows = await repo.find_many(filters={"tenant_id": "tenant-a"}, limit=10)
            return rows
        finally:
            await pool.close()

    rows = asyncio.run(exercise())
    assert [r["grantee_entity_id"] for r in rows] == ["agent:bot"]


def test_repository_first_database_keeps_its_grants(database):
    _ok(_alembic(database, "upgrade", BEFORE))
    # The state where the repository created its table before the migrations ran.
    asyncio.run(_sql(database, "DROP TABLE delegations"))
    asyncio.run(_sql(database, """
        CREATE TABLE delegations (id TEXT PRIMARY KEY, data JSONB NOT NULL DEFAULT '{}',
                                  tenant_id TEXT, created_at TIMESTAMPTZ DEFAULT NOW(),
                                  updated_at TIMESTAMPTZ DEFAULT NOW())"""))
    asyncio.run(_sql(database, "INSERT INTO delegations (id, tenant_id, data) VALUES "
                               "('g1', 't', '{\"grantee_entity_id\": \"a\"}'::jsonb)"))
    _ok(_alembic(database, "upgrade", "head"))
    rows = asyncio.run(_sql(database, "SELECT id FROM delegations"))
    assert [r["id"] for r in rows] == ["g1"]
    assert not _columns(database, "actor_delegations")
    indexes = asyncio.run(_sql(database, "SELECT indexname FROM pg_indexes WHERE tablename = 'delegations'"))
    assert {"idx_delegations_grantee", "idx_delegations_grantor"} <= {r["indexname"] for r in indexes}


def test_downgrade_restores_the_rename_only_without_grants(database):
    _ok(_alembic(database, "upgrade", "head"))
    _ok(_alembic(database, "downgrade", BEFORE))
    assert "delegator_actor_id" in _columns(database, "delegations")
    assert not _columns(database, "actor_delegations")

    _ok(_alembic(database, "upgrade", "head"))
    asyncio.run(_sql(database, "INSERT INTO delegations (id, tenant_id, data) VALUES ('g1', 't', '{}'::jsonb)"))
    refused = _alembic(database, "downgrade", BEFORE)
    assert refused.returncode != 0
    assert "refusing to downgrade" in refused.stderr
    assert [r["id"] for r in asyncio.run(_sql(database, "SELECT id FROM delegations"))] == ["g1"]
