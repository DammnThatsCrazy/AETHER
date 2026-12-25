"""The batched task and link reads on a real, migrated database: the same rows, and never a scan of a tenant.

Runs when ``MIGRATION_TEST_ADMIN_DSN`` names a role that may create databases.
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from actions.agent_correlation import repository as correlation

ADMIN_DSN = os.getenv("MIGRATION_TEST_ADMIN_DSN")
pytestmark = pytest.mark.skipif(not ADMIN_DSN, reason="MIGRATION_TEST_ADMIN_DSN not set")
asyncpg = pytest.importorskip("asyncpg")
TASKS, LINKS = 20_000, 40_000


def _dsn(name):
    return ADMIN_DSN.rsplit("/", 1)[0] + "/" + name


@pytest.fixture(scope="module")
def database():
    name = f"agentreads_{uuid.uuid4().hex[:10]}"

    async def on(dsn, *statements):
        conn = await asyncpg.connect(dsn)
        try:
            for statement in statements:
                await conn.execute(statement)
        finally:
            await conn.close()

    asyncio.run(on(ADMIN_DSN, f"CREATE DATABASE {name}"))
    try:
        env = {**os.environ, "DATABASE_URL": _dsn(name), "AETHER_ENV": "local", "JWT_SECRET": "migration-test-only"}
        done = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=Path(__file__).resolve().parents[2],
                              env=env, capture_output=True, text=True, timeout=600)
        assert done.returncode == 0, done.stderr[-2000:]
        # One busy agent: every 100th task is Sam's, one in ten cites nobody, the rest is Pat's.
        asyncio.run(on(_dsn(name), f"""
            INSERT INTO agent_correlation_tasks (id, tenant_id, created_at, data)
            SELECT 't' || i, 't-a', TIMESTAMPTZ '2026-11-01' + i * INTERVAL '1 second', jsonb_strip_nulls(jsonb_build_object(
                'tenant_id', 't-a', 'task_ref', 't' || i, 'agent_ref', 'bot',
                'delegation_id', CASE WHEN i % 100 = 0 THEN 'g-sam' WHEN i % 10 = 1 THEN NULL ELSE 'g-pat' END))
            FROM generate_series(1, {TASKS}) i""", f"""
            INSERT INTO agent_correlation_verdicts (id, tenant_id, created_at, data)
            SELECT 'v' || i, 't-a', TIMESTAMPTZ '2026-11-01' + i * INTERVAL '1 second', jsonb_build_object(
                'tenant_id', 't-a', 'verdict_id', 'v' || i, 'left_observation_id', 'o' || i, 'right_observation_id', 'o' || (i + 1))
            FROM generate_series(1, {LINKS}) i""", """
            INSERT INTO silver_agent_execution_facts (fact_id, tenant_id, agent_id, source_event_id, source_event_type, occurred_at)
            SELECT gen_random_uuid(), 't-a', 'bot', 'e' || i, 'agent_tool_called', TIMESTAMPTZ '2026-11-01 00:00+00' + i * INTERVAL '1 hour'
            FROM generate_series(0, 47) i""", "ANALYZE"))
        yield name
    finally:
        asyncio.run(on(ADMIN_DSN, f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))


class _Explained:
    """A pool that also keeps the plan of every query."""

    def __init__(self, conn):
        self.conn, self.plans = conn, []

    async def fetch(self, sql, *args):
        self.plans.append("\n".join(row[0] for row in await self.conn.fetch("EXPLAIN " + sql, *args)))
        return await self.conn.fetch(sql, *args)


def _read(database, repository, call):
    async def go():
        conn = await asyncpg.connect(_dsn(database))
        try:
            repo = repository()
            repo._pool, repo._table_ensured = _Explained(conn), True
            return await call(repo), repo._pool.plans
        finally:
            await conn.close()

    return asyncio.run(go())


def test_a_persons_tasks_are_found_among_twenty_thousand(database):
    (rows, truncated), plans = _read(database, correlation.CorrelationTaskRepository,
                                     lambda repo: repo.for_agents("t-a", {"bot"}, limit=5_000, mine={"g-sam"}, others={"g-pat"}))
    cited = [row["task_ref"] for row in rows if row.get("delegation_id") == "g-sam"]
    assert cited == [f"t{i}" for i in range(TASKS, 0, -100)] and truncated is False
    assert len(rows) == len(cited) + TASKS // 10 and not any(row.get("delegation_id") == "g-pat" for row in rows)
    assert "ix_agent_correlation_tasks_grant" in plans[0], plans[0]


def test_links_of_many_records_are_index_lookups(database):
    wanted = [f"o{i}" for i in range(10, 210)]
    found, plans = _read(database, correlation.CorrelationVerdictRepository, lambda repo: repo.for_observations("t-a", wanted))
    assert len(plans) == 2 and not any("Seq Scan" in plan for plan in plans), plans
    assert {name: sorted(row["verdict_id"] for row in rows) for name, rows in found.items()} == {
        f"o{i}": sorted([f"v{i - 1}", f"v{i}"]) for i in range(10, 210)}


def test_another_tenant_finds_nothing(database):
    assert _read(database, correlation.CorrelationTaskRepository, lambda repo: repo.for_agents("t-b", {"bot"}, limit=10))[0] == ([], False)
    found, _ = _read(database, correlation.CorrelationVerdictRepository, lambda repo: repo.for_observations("t-b", ["o10"]))
    assert found == {"o10": []}
    rows, _ = _read(database, correlation.CorrelationTaskRepository, lambda repo: repo.find_by_ids(["t1", "t2", "nobody"]))
    assert sorted(row["task_ref"] for row in rows) == ["t1", "t2"] and json.dumps(rows)


def test_facts_are_counted_by_their_utc_day(database, monkeypatch):
    from datetime import datetime, timezone

    from repositories import repos

    async def count():
        opened = await asyncpg.create_pool(_dsn(database), server_settings={"timezone": "America/Los_Angeles"})

        async def pool():
            return opened

        monkeypatch.setattr(repos, "get_pool", pool)
        try:
            return await repos.AnalyticsRepository(None).count_silver_by_day(
                "silver_agent_execution_facts", {"tenant_id": "t-a", "agent_id": "bot"},
                datetime(2026, 11, 1, 3, tzinfo=timezone.utc), datetime(2026, 11, 3, tzinfo=timezone.utc))
        finally:
            await opened.close()

    assert asyncio.run(count()) == {datetime(2026, 11, 1, tzinfo=timezone.utc): 21, datetime(2026, 11, 2, tzinfo=timezone.utc): 24}


def test_many_graph_vertices_are_read_at_once_and_only_the_tenants_own(database):
    from shared.graph.graph import Vertex, _PostgresGraphBackend

    async def read():
        pool = await asyncpg.create_pool(_dsn(database), min_size=1, max_size=1)
        try:
            graph = _PostgresGraphBackend(pool)
            for ref, tenant in (("v-1", "t-a"), ("v-2", "t-a"), ("v-3", "t-b")):
                await graph.add_vertex(Vertex("Entity", ref, {"tenantId": tenant}))
            return [v.vertex_id for v in await graph.get_vertices_by_ids("t-a", ["v-1", "v-2", "v-3", "v-1", "none"])]
        finally:
            await pool.close()

    assert sorted(asyncio.run(read())) == ["v-1", "v-2"]


def test_a_held_kind_of_job_stays_queued_while_others_are_claimed(database, monkeypatch):
    from repositories.jobs_repo import JobsRepository

    async def check():
        conn = await asyncpg.connect(_dsn(database))

        async def backend(_self):
            return conn

        monkeypatch.setattr(JobsRepository, "_backend", backend)
        try:
            repo = JobsRepository()
            await conn.execute("DELETE FROM jobs")
            await repo.enqueue("t", "held", {})
            await repo.enqueue("t", "free", {})
            assert (await repo.claim_next("w", except_types=["held"]))["job_type"] == "free"
            assert await repo.claim_next("w", except_types=["held"]) is None
            [waiting] = await repo.list_jobs("t", job_type="held")
            assert (waiting["status"], waiting["attempts"]) == ("queued", 0)
            assert (await repo.claim_next("w"))["job_type"] == "held"
        finally:
            await conn.close()

    asyncio.run(check())
