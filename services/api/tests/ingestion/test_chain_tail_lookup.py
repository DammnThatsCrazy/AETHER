"""The per-tenant integrity-chain tail is one index probe, not a scan of history.

Every ingest batch reads each tenant's last chained ``integrity_hash`` from
``bronze_sdk_events`` and ``event_outbox``. The old ``DISTINCT ON`` query read
every row of the tenant, so ingest slowed as Bronze grew. These tests run the real
migrations on a scratch Postgres database and check that the new query returns
exactly what the old one did, and that its plan is an index probe without a sort.

They run when ``MIGRATION_TEST_ADMIN_DSN`` names a role that may create databases.
"""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from ingestion.ingestion.bronze_bulk import _BRONZE_CHAIN_TAIL_SQL, _OUTBOX_CHAIN_TAIL_SQL

ADMIN_DSN = os.getenv("MIGRATION_TEST_ADMIN_DSN")
API_ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(not ADMIN_DSN, reason="MIGRATION_TEST_ADMIN_DSN not set")
asyncpg = pytest.importorskip("asyncpg")

OLD_BRONZE = """
SELECT DISTINCT ON (tenant_id) tenant_id, integrity_hash
FROM bronze_sdk_events
WHERE tenant_id = ANY($1::text[]) AND integrity_hash IS NOT NULL
ORDER BY tenant_id, created_at DESC, event_id DESC, schema_version DESC
"""
OLD_OUTBOX = """
SELECT DISTINCT ON (tenant_id) tenant_id, integrity_hash
FROM event_outbox
WHERE tenant_id = ANY($1::text[]) AND integrity_hash IS NOT NULL
ORDER BY tenant_id, created_at DESC, event_id DESC, topic DESC
"""
TENANTS = ["t-a", "t-b", "t-legacy", "t-absent"]
BASE = datetime(2026, 11, 1, tzinfo=timezone.utc)


def _dsn(database: str) -> str:
    return ADMIN_DSN.rsplit("/", 1)[0] + "/" + database


@pytest.fixture(scope="module")
def database():
    name = f"chaintail_{uuid.uuid4().hex[:10]}"

    async def admin(statement: str) -> None:
        conn = await asyncpg.connect(ADMIN_DSN)
        try:
            await conn.execute(statement)
        finally:
            await conn.close()

    asyncio.run(admin(f"CREATE DATABASE {name}"))
    env = {**os.environ, "DATABASE_URL": _dsn(name), "AETHER_ENV": "local",
           "JWT_SECRET": os.environ.get("JWT_SECRET", "migration-test-only")}
    result = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=API_ROOT,
                            env=env, capture_output=True, text=True, timeout=600)
    assert result.returncode == 0, result.stderr[-2000:]
    asyncio.run(_seed(name))
    yield name
    asyncio.run(admin(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))


async def _seed(database: str) -> None:
    conn = await asyncpg.connect(_dsn(database))
    try:
        rows = []
        for tenant, count in (("t-a", 3000), ("t-b", 50)):
            for i in range(count):
                # Ties on created_at are broken by event_id, then schema_version / topic.
                rows.append((f"{tenant}-{i}", tenant, f"ev-{i % 997:04d}-{i}", f"v{i % 3}",
                             BASE + timedelta(seconds=i % 600), f"h-{tenant}-{i}"))
        # A tenant with only pre-cutover (NULL hash) rows has no tail.
        rows.append(("legacy-1", "t-legacy", "ev-legacy", "v1", BASE + timedelta(days=1), None))
        await conn.executemany(
            "INSERT INTO bronze_sdk_events (id, tenant_id, event_id, schema_version, created_at, integrity_hash) "
            "VALUES ($1, $2, $3, $4, $5, $6)", rows)
        await conn.executemany(
            "INSERT INTO event_outbox (id, tenant_id, event_id, topic, created_at, integrity_hash) "
            "VALUES ($1, $2, $3, $4, $5, $6)", rows)
        await conn.execute("ANALYZE bronze_sdk_events")
        await conn.execute("ANALYZE event_outbox")
    finally:
        await conn.close()


async def _fetch(database: str, sql: str, *args):
    conn = await asyncpg.connect(_dsn(database))
    try:
        return await conn.fetch(sql, *args)
    finally:
        await conn.close()


@pytest.mark.parametrize("new, old", [(_BRONZE_CHAIN_TAIL_SQL, OLD_BRONZE), (_OUTBOX_CHAIN_TAIL_SQL, OLD_OUTBOX)])
def test_the_probe_returns_exactly_the_old_tails(database, new, old):
    got = {r["tenant_id"]: r["integrity_hash"] for r in asyncio.run(_fetch(database, new, TENANTS))}
    want = {r["tenant_id"]: r["integrity_hash"] for r in asyncio.run(_fetch(database, old, TENANTS))}
    assert got == want
    assert set(got) == {"t-a", "t-b"}  # legacy-only and absent tenants have no tail


@pytest.mark.parametrize("sql, index", [(_BRONZE_CHAIN_TAIL_SQL, "ix_bronze_sdk_events_chain_tail"),
                                        (_OUTBOX_CHAIN_TAIL_SQL, "ix_event_outbox_chain_tail")])
def test_the_probe_is_an_index_lookup_without_a_sort(database, sql, index):
    plan = "\n".join(r[0] for r in asyncio.run(_fetch(database, "EXPLAIN " + sql, ["t-a"])))
    assert index in plan, plan
    assert "Sort" not in plan and "Seq Scan on" not in plan.replace("Function Scan", ""), plan
