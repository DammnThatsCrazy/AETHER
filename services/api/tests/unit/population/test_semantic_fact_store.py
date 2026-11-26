"""Semantic fact store (C6): persisted canonical facts that qualification can count.

Memory leg always runs. The Postgres leg runs the real migrations on a scratch
database when ``MIGRATION_TEST_ADMIN_DSN`` is set, and also proves the Bronze
backfill and the erasure plane against it.
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from identity.population.qualification import compile_definition, evaluate
from identity.population.resolvers import semantic_fact_resolver
from shared.semantic.normalize import fact_from_sdk_event
from shared.semantic.store import SemanticFactStore

ADMIN_DSN = os.getenv("MIGRATION_TEST_ADMIN_DSN")
API_ROOT = Path(__file__).resolve().parents[3]
T = "tenant-facts"
NOW = datetime.now(timezone.utc)


def _order(user: str, n: int, days_ago: int) -> dict:
    return {"id": f"ord-{user}-{n}", "type": "order_completed", "userId": user, "anonymousId": f"anon-{user}",
            "sessionId": "s1", "timestamp": (NOW - timedelta(days=days_ago)).isoformat(),
            "properties": {"orderId": f"o-{user}-{n}", "revenue": "19.90", "currency": "USD"},
            "context": {"tenantId": T}}


def _facts():
    envelopes = [_order("u1", 1, 2), _order("u1", 2, 5), _order("u2", 1, 3), _order("u2", 2, 90),
                 _order("u3", 1, 1)]
    return [fact_from_sdk_event(e, tenant_id=T) for e in envelopes]


@pytest.fixture(params=["memory", "postgres"])
def store(request):
    if request.param == "memory":
        SemanticFactStore._memory.clear()
        yield SemanticFactStore(), None
        SemanticFactStore._memory.clear()
        return
    if not ADMIN_DSN:
        pytest.skip("MIGRATION_TEST_ADMIN_DSN not set")
    asyncpg = pytest.importorskip("asyncpg")
    name = f"facts_{uuid.uuid4().hex[:10]}"
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    async def admin(sql):
        conn = await asyncpg.connect(ADMIN_DSN)
        try:
            await conn.execute(sql)
        finally:
            await conn.close()

    loop.run_until_complete(admin(f"CREATE DATABASE {name}"))
    dsn = ADMIN_DSN.rsplit("/", 1)[0] + "/" + name
    env = {**os.environ, "DATABASE_URL": dsn, "AETHER_ENV": "local", "JWT_SECRET": "test-only"}
    done = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=API_ROOT, env=env,
                          capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stderr[-1500:]
    pool = loop.run_until_complete(asyncpg.create_pool(dsn, min_size=1, max_size=2))
    yield SemanticFactStore(pool), (loop, pool)
    loop.run_until_complete(pool.close())
    loop.run_until_complete(admin(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
    loop.close()


def _run(store_and_pg, coro):
    pg = store_and_pg[1]
    if pg is None:
        return asyncio.run(coro)
    return pg[0].run_until_complete(coro)


def test_facts_are_stored_once_and_counted_per_actor_in_a_window(store):
    s = store[0]
    assert _run(store, s.upsert_many(_facts())) == 5
    _run(store, s.upsert_many(_facts()))  # replay: idempotent on fact id
    all_time = _run(store, s.count_by_actor(T, ["u1", "u2", "u3", "u4"], "purchased"))
    assert {k: v["count"] for k, v in all_time.items()} == {"u1": 2, "u2": 2, "u3": 1}
    month = _run(store, s.count_by_actor(T, ["u1", "u2"], "purchased", within_days=30))
    assert {k: v["count"] for k, v in month.items()} == {"u1": 2, "u2": 1}
    assert _run(store, s.count_by_actor("other-tenant", ["u1"], "purchased")) == {}
    assert _run(store, s.count_by_actor(T, ["u1"], "purchased", object_kind="order",
                                        object_id="o-u1-1"))["u1"]["count"] == 1


def test_semantic_predicates_resolve_against_the_store(store):
    s = store[0]
    _run(store, s.upsert_many(_facts()))
    plan = compile_definition({"expression": {"kind": "semantic_fact", "action": "purchased",
                                              "min_count": 2, "within_days": 30}})
    results = {q.entity_id: q for q in _run(store, evaluate(plan, T, ["u1", "u2", "u4"],
                                                            {"semantic_fact": semantic_fact_resolver(s)}))}
    assert results["u1"].qualified is True and results["u1"].evidence_refs
    assert results["u2"].qualified is False and "observed 1 of 2" in results["u2"].failed[0]
    assert results["u4"].qualified is False and "observed 0 of 2" in results["u4"].failed[0]


def test_erasure_removes_facts_by_actor_principal_and_object(store):
    s = store[0]
    _run(store, s.upsert_many(_facts()))
    assert _run(store, s.erase_subject(T, ["u1"])) == 2
    assert "u1" not in _run(store, s.count_by_actor(T, ["u1", "u2"], "purchased"))
    assert _run(store, s.erase_subject(T, ["o-u2-1"])) == 1  # an object ref


def test_backfill_replays_bronze_into_facts(store):
    s, pg = store
    if pg is None:
        pytest.skip("backfill reads Bronze from Postgres")
    from ingestion.ingestion.validation import build_normalized_payload  # noqa: F401 - shape owner
    from shared.semantic.backfill import backfill_tenant

    loop, pool = pg

    async def seed():
        for index, user in enumerate(["b1", "b1", "b2"]):
            payload = {"event_type": "order_completed", "event_id": f"bk-{index}", "tenant_id": T,
                       "user_id": user, "anonymous_id": f"anon-{user}", "session_id": "s",
                       "timestamp": NOW.isoformat(), "received_at": NOW.isoformat(),
                       "properties": {"orderId": f"bo-{index}", "revenue": "5", "currency": "USD"},
                       "context": {}}
            await pool.execute(
                "INSERT INTO bronze_sdk_events (id, tenant_id, event_id, schema_version, event_type, payload) "
                "VALUES ($1, $2, $3, '1', 'order_completed', $4::jsonb)",
                f"bk-row-{index}", T, f"bk-{index}", json.dumps(payload))
        await pool.execute(
            "INSERT INTO bronze_sdk_events (id, tenant_id, event_id, schema_version, event_type, payload, "
            "payload_externalized) VALUES ('bk-row-x', $1, 'bk-x', '1', 'order_completed', '{}'::jsonb, true)", T)

    loop.run_until_complete(seed())
    counts = loop.run_until_complete(backfill_tenant(T, pool=pool, store=s))
    assert counts["bronze_rows"] == 4 and counts["externalized"] == 1
    assert counts["facts_written"] == 3
    again = loop.run_until_complete(backfill_tenant(T, pool=pool, store=s))
    assert again["facts_written"] == 3  # attempted; ON CONFLICT keeps one copy
    found = loop.run_until_complete(s.count_by_actor(T, ["b1", "b2"], "purchased"))
    assert {k: v["count"] for k, v in found.items()} == {"b1": 2, "b2": 1}


async def test_the_dsr_plane_erases_the_subjects_facts(monkeypatch):
    from governance.consent import erasure_planes as planes

    SemanticFactStore._memory.clear()
    store = SemanticFactStore()
    store._pool = _no_pool  # type: ignore[method-assign]
    monkeypatch.setattr("shared.semantic.store.SemanticFactStore._pool", _no_pool)

    class _NoHold:
        async def active_hold(self, *a, **k):
            return None
    monkeypatch.setattr("shared.storage.lifecycle.StorageLifecycle", _NoHold)
    await store.upsert_many(_facts())
    receipts = await planes.erase_semantic_facts_plane(planes.ErasureSubject(tenant_id=T, user_id="u1"))
    receipt = receipts[planes.SEMANTIC_FACTS_COMPONENT]
    assert receipt.records_impacted == 2 and receipt.detail == {"semantic_facts": 2}
    assert "u1" not in await store.count_by_actor(T, ["u1", "u2"], "purchased")
    SemanticFactStore._memory.clear()


async def _no_pool(*_a, **_k):
    return None


async def test_the_stream_projector_records_the_events_fact(monkeypatch):
    from ingestion.ingestion import workers

    SemanticFactStore._memory.clear()
    monkeypatch.setattr("shared.semantic.store.SemanticFactStore._pool", _no_pool)
    await workers._record_semantic_fact(_order("s1", 1, 0), T)
    found = await SemanticFactStore().count_by_actor(T, ["s1"], "purchased")
    assert found["s1"]["count"] == 1

    # A store failure never fails projection.
    async def boom(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr("shared.semantic.store.SemanticFactStore.upsert_many", boom)
    await workers._record_semantic_fact(_order("s1", 2, 0), T)
    SemanticFactStore._memory.clear()


async def test_provider_deliveries_record_canonical_facts(monkeypatch):
    from ingestion.ingestion import workers

    SemanticFactStore._memory.clear()
    monkeypatch.setattr("shared.semantic.store.SemanticFactStore._pool", _no_pool)
    payload = {
        "event_id": "evt-1", "event_type": "commerce.order.paid", "tenant_id": T,
        "provider": "shopify", "source_record_id": "raw-1", "account_id": "shop:acme",
        "occurred_at": "2026-11-20T10:00:05Z", "observed_at": "2026-11-20T10:01:00Z",
        "data": {"order_id": "1001", "customer": {"customer_id": "c-7"},
                 "totals": {"total": {"amount": "40.00", "currency": "USD"}}},
        "context": {},
    }
    await workers._record_provider_semantic_fact(payload)
    rows = [r for k, r in SemanticFactStore._memory.items() if k[0] == T]
    assert len(rows) == 1 and rows[0]["action"] == "paid" and rows[0]["object_kind"] == "order"

    async def boom(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr("shared.semantic.store.SemanticFactStore.upsert_many", boom)
    await workers._record_provider_semantic_fact(payload)  # never raises
    SemanticFactStore._memory.clear()


async def test_sdk_events_without_a_silver_projector_still_record_their_fact(monkeypatch):
    from types import SimpleNamespace

    from ingestion.ingestion import workers
    from ingestion.silver.dispatcher import SilverDispatcher

    recorded = []

    async def record(envelope, tenant_id):
        recorded.append((envelope.get("type"), tenant_id))

    monkeypatch.setattr(workers, "_record_semantic_fact", record)
    monkeypatch.setattr(SilverDispatcher, "handles", lambda self, event_type: False)
    event = SimpleNamespace(
        payload={"event_type": "payment_initiated", "tenant_id": T, "event_id": "e-1",
                 "timestamp": "2026-11-20T10:00:00Z", "properties": {"payment_id": "p-1"}},
        tenant_id=T, source_service="ingestion.api", outbox_id=None)
    assert await workers._silver_fact_projector(event) is True
    assert recorded and recorded[0][1] == T


# ── Codex review on #909: membership is never inferred from a capped page ────

async def test_population_membership_is_looked_up_per_candidate(monkeypatch):
    from identity.population import resolvers
    from identity.population.registry import MembershipRepository
    from repositories.repos import reset_in_memory_stores

    reset_in_memory_stores()
    repo = MembershipRepository()
    await repo.add_member("pop-1", "member-a", tenant_id="t1")
    await repo.add_member("pop-1", "other-tenant", tenant_id="t2")
    # A tiny page proves the direct lookup does not depend on it.
    monkeypatch.setattr(resolvers, "MEMBERSHIP_PAGE", 1)
    predicate = type("P", (), {"population_id": "pop-1"})()
    out = await resolvers.population_resolver(repo)("t1", predicate, ["member-a", "nobody", "other-tenant"])
    assert out["member-a"].matched is True and out["member-a"].evidence_refs == ("population:pop-1",)
    assert out["nobody"].matched is False and out["other-tenant"].matched is False
    reset_in_memory_stores()


async def test_a_full_page_makes_absence_unknown_not_false(monkeypatch):
    from identity.population import resolvers

    class PagedOnly:
        async def get_members(self, population_id, limit, include_inactive=False):
            return [{"entity_id": f"e{i}", "tenant_id": "t1"} for i in range(limit)]

    monkeypatch.setattr(resolvers, "MEMBERSHIP_PAGE", 3)
    predicate = type("P", (), {"population_id": "pop-1"})()
    out = await resolvers.population_resolver(PagedOnly())("t1", predicate, ["e1", "e99"])
    assert out["e1"].matched is True
    assert out["e99"].matched is None and "truncated" in out["e99"].reason
