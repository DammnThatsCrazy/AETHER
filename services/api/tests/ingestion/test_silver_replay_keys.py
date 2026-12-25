"""A replayed or redelivered event is stored once in every processed-fact table.

The writer inserts with ``ON CONFLICT DO NOTHING``, which does nothing at all unless the table has a unique
key that a second copy hits. ``fact_id`` is made anew for each insert, so it is not such a key. The in-memory
store keys rows by hand and hides a missing one, so this reads what the migrations really create.
"""
from __future__ import annotations

import importlib.util
import os
import re
import sys
import types
import uuid
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from ingestion.silver.generated_ownership import PROJECTOR_TABLES

VERSIONS = Path(__file__).resolve().parents[2] / "alembic" / "versions"
KEYS = ("idempotency_key", "source_event_id")


def _statements(table: str) -> str:
    """The SQL that the migrations naming this table emit."""
    emitted: list[str] = []
    for path in sorted(VERSIONS.glob("*.py")):
        if table not in path.read_text():
            continue
        op = MagicMock()
        op.execute = lambda sql, *a, **k: emitted.append(str(sql))
        spec = importlib.util.spec_from_file_location(f"_key_{path.stem}", path)
        module = importlib.util.module_from_spec(spec)
        saved = sys.modules.get("alembic")
        sys.modules["alembic"] = types.SimpleNamespace(op=op, context=MagicMock())
        try:
            spec.loader.exec_module(module)
        finally:
            sys.modules.pop("alembic")
            if saved is not None:
                sys.modules["alembic"] = saved
        module.op = op
        module.upgrade()
    return "\n".join(emitted)


@pytest.mark.parametrize("table", sorted(t for t in set(PROJECTOR_TABLES.values()) if t.startswith("silver_")))
def test_a_second_copy_of_an_event_hits_a_unique_key(table):
    sql = _statements(table)
    keys = "|".join(KEYS)
    assert re.search(rf"UNIQUE INDEX[^;]*?\bON {table}\s*\(\s*tenant_id\s*,\s*({keys})\s*\)", sql) or \
        re.search(rf"CREATE TABLE IF NOT EXISTS {table}\b(?:(?!CREATE TABLE).)*?UNIQUE\s*\(\s*tenant_id\s*,\s*({keys})\s*\)", sql, re.S), table


@pytest.mark.skipif(not os.getenv("SILVER_TEST_DATABASE_URL"), reason="SILVER_TEST_DATABASE_URL (a migrated database) not set")
async def test_a_restarted_worker_stores_each_agent_fact_once(monkeypatch):
    import asyncpg

    from ingestion.silver import writer
    from ingestion.silver.projectors.agent_execution_projector import AgentExecutionProjector

    pool = await asyncpg.create_pool(os.environ["SILVER_TEST_DATABASE_URL"], min_size=1, max_size=2)
    tenant = f"replay-{uuid.uuid4().hex[:8]}"

    async def get_pool():
        return pool

    monkeypatch.setattr(writer, "get_pool", get_pool)
    event = {"type": "agent_action_selected", "messageId": str(uuid.uuid4()), "tenantId": tenant, "timestamp": "2026-12-01T10:00:00Z",
             "context": {}, "properties": {"agentId": "bot", "decisionId": "d", "candidateId": "a"}}
    try:
        for _ in range(3):
            await writer.SilverFactWriter().persist([AgentExecutionProjector().project(event)])
        count = "SELECT count(*) FROM silver_agent_execution_facts WHERE tenant_id = $1"
        assert await pool.fetchval(count, tenant) == 1
    finally:
        await pool.execute("DELETE FROM silver_agent_execution_facts WHERE tenant_id = $1", tenant)
        await pool.close()
