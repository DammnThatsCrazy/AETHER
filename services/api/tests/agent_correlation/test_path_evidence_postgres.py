"""Transfer evidence on a real, migrated database: the reads that memory-only tests cannot prove.

Runs when ``MIGRATION_TEST_ADMIN_DSN`` names a role that may create databases.
"""
from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest

from journeys.measurement.repositories import adjustment_repo, conversion_repo
from repositories import repos
from repositories.repos import FlowTracePathRepository, TransferRepository
from shared.auth.auth import Role, TenantContext
from value.flow_trace import path_evidence

from .test_batched_reads_postgres import ADMIN_DSN, _dsn, database  # noqa: F401 - the fixture

pytestmark = pytest.mark.skipif(not ADMIN_DSN, reason="MIGRATION_TEST_ADMIN_DSN not set")
asyncpg = pytest.importorskip("asyncpg")
T = "t-pg-paths"


def test_a_dispute_is_placed_on_its_transfer_and_leads_back(database, monkeypatch):  # noqa: F811
    async def go():
        pool = await asyncpg.create_pool(_dsn(database), min_size=1, max_size=2)

        async def connected():
            return pool

        for module in (repos, adjustment_repo, conversion_repo):
            monkeypatch.setattr(module, "get_pool", connected)
        try:
            for ref, event, tenant in (("pg-one", "buy", T), ("pg-two", None, T), ("pg-theirs", "buy", "other")):
                await TransferRepository().insert(ref, {
                    "transfer_id": ref, "tenant_id": tenant, "from_entity_id": "A", "to_entity_id": "B", "asset_id": "USD",
                    "amount": "10", "occurred_at": "2026-12-01T10:00:00+00:00", "attributed_event_id": event})
            await FlowTracePathRepository().create(
                {"id": "pg-path", "trace_id": "tr", "tenant_id": T, "path_nodes": ["A", "B"], "path_edges": ["pg-one"]})
            conversion = uuid4()
            await pool.execute(
                "INSERT INTO canonical_conversions (tenant_id, conversion_id, conversion_type, source_event_id, occurred_at, deduplication_key) "
                "VALUES ($1, $2, 'purchase', 'buy', now(), 'k')", T, conversion)
            kept = await adjustment_repo.AdjustmentRepository().append({
                "tenant_id": T, "adjustment_id": uuid4(), "conversion_id": conversion, "adjustment_type": "chargeback", "amount": "-10",
                "currency": "USD", "occurred_at": "2026-12-02T10:00:00+00:00", "idempotency_key": "k"})
            caller = TenantContext(tenant_id=T, user_id="u", role=Role.VIEWER, permissions=["fraud:read"])
            seen = await path_evidence.evidence_of(caller, await FlowTracePathRepository().list_by_trace("tr"))
            back = [await path_evidence.paths_holding(T, ref) for ref in ("pg-one", "buy", str(kept["adjustment_id"]), "pg-theirs")]
            return str(kept["adjustment_id"]), seen, back
        finally:
            await pool.close()

    ref, seen, back = asyncio.run(go())
    assert [(d["id"], d["transfers"], d["paths"]) for d in seen["disputes"]] == [(ref, ["pg-one"], ["pg-path"])]
    assert float(seen["disputed"]["USD"]) == 10
    assert [(b["kind"], b["transfers"], [p["id"] for p in b["paths"]]) for b in back] == [
        ("transfer", ["pg-one"], ["pg-path"]), ("purchase", ["pg-one"], ["pg-path"]), ("dispute", ["pg-one"], ["pg-path"]),
        ("not_found", [], [])]
