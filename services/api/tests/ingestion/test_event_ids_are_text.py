"""An accepted event always becomes its facts, whatever unique ID its sender gave it.

The intake takes any ID of 1 to 128 characters, and Aether's own connectors send ``iterable:<id>`` and
``sendgrid:<id>``. A UUID column refuses those: the raw event was stored, the caller was told it was accepted,
and the fact was dropped with one line in the log.
"""
from __future__ import annotations

import importlib.util
import os
import re
import uuid
from pathlib import Path

import pytest

from ingestion.silver import writer as silver_writer
from ingestion.silver.dispatcher import SilverDispatcher
from ingestion.silver.projectors.base import ProjectionResult

DATABASE = os.getenv("SILVER_TEST_DATABASE_URL")
needs_database = pytest.mark.skipif(not DATABASE, reason="SILVER_TEST_DATABASE_URL (a migrated database) not set")

SENT = [
    ("silver_agent_execution_facts", "agent_action_selected", {"agentId": "bot", "decisionId": "d", "candidateId": "a"}),
    ("silver_revenue_facts", "order_completed", {"orderId": "o-1", "amount": 12.5, "currency": "USD"}),
    ("silver_commerce_flow_facts", "checkout_started", {"productId": "p-1"}),
    ("silver_identity_evidence_facts", "signup_completed", {"method": "email"}),
]


@pytest.fixture
async def pool(monkeypatch):
    import asyncpg

    pool = await asyncpg.create_pool(DATABASE, min_size=1, max_size=2)

    async def get_pool():
        return pool

    monkeypatch.setattr(silver_writer, "get_pool", get_pool)
    monkeypatch.setattr(silver_writer, "_column_cache", {})
    yield pool
    await pool.close()


def test_every_table_made_with_a_uuid_event_id_is_changed_to_text():
    """Runs without a database: a new Silver table must not bring the UUID column back."""
    versions = Path(__file__).resolve().parents[2] / "alembic" / "versions"
    spec = importlib.util.spec_from_file_location("_event_ids", versions / "20261225_silver_event_ids_text.py")
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    made = set()
    for path in versions.glob("*.py"):
        source = path.read_text()
        if path.stem == migration.revision or not re.search(r"source_event_id\s+UUID", source, re.I):
            continue
        made |= set(re.findall(r"""_create_silver_table\(\s*"(silver_\w+)"|CREATE TABLE IF NOT EXISTS (silver_\w+)""", source))
    assert {a or b for a, b in made} == set(migration._TABLES)


@needs_database
async def test_no_silver_table_holds_the_senders_event_id_as_a_uuid(pool):
    rows = await pool.fetch(
        "SELECT table_name FROM information_schema.columns WHERE table_schema = 'public' "
        "AND table_name LIKE 'silver\\_%' AND column_name = 'source_event_id' AND data_type = 'uuid'")
    assert sorted(row["table_name"] for row in rows) == []


@needs_database
@pytest.mark.parametrize("event_id", ["iterable:evt-1", "msg 7/é", "x" * 128, "3F1E1C1A-6B8E-4C1E-9F3E-2D8A1B7C9E01"])
@pytest.mark.parametrize(("table", "event_type", "properties"), SENT)
async def test_an_accepted_event_is_stored_once_under_its_own_id(pool, table, event_type, properties, event_id):
    tenant = f"ids-{uuid.uuid4().hex[:8]}"
    event = {"type": event_type, "messageId": event_id, "tenantId": tenant, "userId": "pat", "anonymousId": "anon",
             "timestamp": "2026-12-01T10:00:00Z", "context": {}, "properties": properties}
    try:
        for _ in range(2):
            results = [r for r in await SilverDispatcher().project(event) if r.table == table]
            assert results
            await silver_writer.SilverFactWriter().persist(results)
        stored = await pool.fetch(f"SELECT source_event_id FROM {table} WHERE tenant_id = $1", tenant)
        assert [row["source_event_id"] for row in stored] == [event_id]
    finally:
        await pool.execute(f"DELETE FROM {table} WHERE tenant_id = $1", tenant)


class _Conn:
    """A table whose ID column has become text since this worker read it."""

    def __init__(self, types):
        self.types, self.stored = types, []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    def acquire(self):
        return self

    async def fetch(self, *_):
        return [{"column_name": name, "data_type": kind} for name, kind in self.types.items()]

    async def execute(self, _sql, *values):
        if any(isinstance(value, uuid.UUID) for value in values):
            raise TypeError("expected str, got UUID")
        self.stored.append(values)


ROW = {"tenant_id": "t", "source_event_id": "3f1e1c1a-6b8e-4c1e-9f3e-2d8a1b7c9e01"}


async def test_a_worker_that_read_the_old_column_type_reads_it_again(monkeypatch):
    conn = _Conn({"tenant_id": "text", "source_event_id": "text"})

    async def get_pool():
        return conn

    monkeypatch.setattr(silver_writer, "get_pool", get_pool)
    monkeypatch.setattr(silver_writer, "_column_cache", {"silver_x_facts": (("tenant_id", "text"), ("source_event_id", "uuid"))})
    writer = silver_writer.SilverFactWriter()
    assert await writer.persist([ProjectionResult("silver_x_facts", [ROW])]) == 1
    assert conn.stored == [("t", ROW["source_event_id"])]
    assert writer.failed_tables == []


async def test_a_failed_write_names_its_table(monkeypatch):
    conn = _Conn({"tenant_id": "text", "source_event_id": "uuid"})

    async def get_pool():
        return conn

    monkeypatch.setattr(silver_writer, "get_pool", get_pool)
    monkeypatch.setattr(silver_writer, "_column_cache", {})
    writer = silver_writer.SilverFactWriter()
    assert await writer.persist([ProjectionResult("silver_x_facts", [ROW])]) == 0
    assert writer.failed_tables == ["silver_x_facts"]
