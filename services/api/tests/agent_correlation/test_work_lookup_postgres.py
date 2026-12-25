"""Finding runs on a real, migrated database: exact, complete and by index, among sixty thousand facts.

Runs when ``MIGRATION_TEST_ADMIN_DSN`` names a role that may create databases.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

import pytest

from actions.agent import work_lookup
from actions.agent.behavior_read_model import SILVER_TABLE
from ingestion.silver import writer as silver
from repositories import repos

from .test_batched_reads_postgres import ADMIN_DSN, _dsn, _Explained, database  # noqa: F401 - the fixture

pytestmark = pytest.mark.skipif(not ADMIN_DSN, reason="MIGRATION_TEST_ADMIN_DSN not set")
asyncpg = pytest.importorskip("asyncpg")
RUNS = 20_000


class _Pool(_Explained):
    @asynccontextmanager
    async def acquire(self):
        yield self.conn


@pytest.fixture(scope="module")
def filled(database):  # noqa: F811
    async def fill():
        conn = await asyncpg.connect(_dsn(database))
        try:
            await conn.execute(f"""
                INSERT INTO silver_agent_execution_facts (fact_id, tenant_id, agent_id, source_event_id, source_event_type, occurred_at,
                    run_id, deployment_id, task_ref, action_ref, object_id, principal_id, model_id, payment_intent_ref)
                SELECT gen_random_uuid(), 't-w', 'busy', 'w' || i || '-' || k,
                    (ARRAY['agent_action_selected', 'agent_transaction_settled', 'agent_execution_succeeded'])[k],
                    TIMESTAMPTZ '2026-11-01' + i * INTERVAL '1 minute' + k * INTERVAL '1 second', 'run' || i, 'd1', 'task' || i,
                    'act' || i, CASE k WHEN 2 THEN 'order' || i END, CASE k WHEN 1 THEN 'p' || (i % 1000) END, 'm-1',
                    CASE k WHEN 2 THEN 'pi' || i END
                FROM generate_series(1, {RUNS}) i, generate_series(1, 3) k""")
            await conn.execute("ANALYZE silver_agent_execution_facts")
        finally:
            await conn.close()

    asyncio.run(fill())
    return database


def _find(database, monkeypatch, *args, **kwargs):  # noqa: F811
    async def go():
        conn = await asyncpg.connect(_dsn(database))
        pool = _Pool(conn)

        async def connected():
            return pool

        async def nothing(*_args, **_kwargs):
            return []

        async def unbound(_tenant, ref):
            return ref, "agent_id", None

        async def no_agent(*_args):
            return {}

        monkeypatch.setattr(repos, "get_pool", connected)
        monkeypatch.setattr(silver, "_column_cache", {})
        # Grants and bindings have their own tables and their own tests; only the facts are read here.
        monkeypatch.setattr(work_lookup, "load_grant_history", nothing)
        monkeypatch.setattr(work_lookup, "_grants_by", nothing)
        monkeypatch.setattr(work_lookup, "resolve_runtime_ref", unbound)
        monkeypatch.setattr(work_lookup, "_canonical", no_agent)
        try:
            found = await work_lookup.find_work("t-w", *args, show_people=True, analytics=repos.AnalyticsRepository(None), **kwargs)
            return found, [plan for plan in pool.plans if SILVER_TABLE in plan]
        finally:
            await conn.close()

    return asyncio.run(go())


@pytest.mark.parametrize("by, ref", [("run", "run77"), ("task", "task77"), ("action", "act77"), ("object", "order77"),
                                     ("payment", "pi77"), ("event", "w77-2")])
def test_each_reference_finds_the_same_run_by_index(filled, monkeypatch, by, ref):
    found, plans = _find(filled, monkeypatch, by, ref)
    [run] = found["runs"]
    assert (run["run_id"], run["evidence"], run["states"]["settlement"]) == ("run77", ["w77-1", "w77-2", "w77-3"], "settled")
    assert plans and not any("Seq Scan" in plan for plan in plans), plans


@pytest.mark.parametrize("by, ref, first", [("person", "p7", "run19007"), ("model", "m-1", "run20000"), ("agent", "busy", "run20000")])
def test_a_long_history_is_read_a_page_at_a_time(filled, monkeypatch, by, ref, first):
    found, plans = _find(filled, monkeypatch, by, ref)
    assert found["runs"][0]["run_id"] == first and len(plans) <= 3
    assert not any("Seq Scan" in plan for plan in plans), plans
    again, _ = _find(filled, monkeypatch, by, ref, before=found["next_before"]) if found["next_before"] else ({"runs": []}, None)
    assert not {r["run_id"] for r in found["runs"]} & {r["run_id"] for r in again["runs"]}
