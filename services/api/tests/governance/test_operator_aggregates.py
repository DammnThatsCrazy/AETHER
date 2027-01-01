"""Operator overview counts come from the database, not capped row reads (C4).

The old overview read at most 10,000 rows per table and counted in Python. These
tests put 12,000+ rows in each table and check every count, and that the list
routes page with a true ``count``. The in-memory leg always runs; the Postgres
leg runs when ``OPERATOR_TEST_DATABASE_URL`` is set (about a minute), and
executes the same assertions through the SQL aggregates.
"""

from __future__ import annotations

import asyncio
import os
import uuid

import pytest

from governance.admin import operator_aggregates as agg
from governance.admin import routes
from repositories.repos import BaseRepository

try:
    import asyncpg
except ImportError:  # pragma: no cover
    asyncpg = None  # type: ignore[assignment]

PG_URL = os.getenv("OPERATOR_TEST_DATABASE_URL")
N = 12_000  # above the old 10,000-row cap


def _repo(kind: str, pool) -> BaseRepository:
    repo = BaseRepository(f"op_agg_{kind}_{uuid.uuid4().hex[:8]}")
    repo._pool = pool  # noqa: SLF001 - None keeps the in-memory path
    if pool is None:
        repo._ensure_pool = _none  # type: ignore[method-assign]
    return repo


async def _none():
    return None


async def _bulk(repo: BaseRepository, rows: list[dict]) -> None:
    pool = await repo._ensure_pool()  # noqa: SLF001
    if pool is None:
        for row in rows:
            repo._store[row["id"]] = row  # noqa: SLF001
        return
    await repo._ensure_table()  # noqa: SLF001
    import json

    await pool.executemany(
        f"INSERT INTO {repo.table_name} (id, tenant_id, data) VALUES ($1, $2, $3::jsonb)",
        [(r["id"], r.get("tenant_id"), json.dumps(r)) for r in rows])


async def _seed(pool):
    agents, profiles, intents = (_repo(k, pool) for k in ("agents", "profiles", "intents"))
    settlements, delegations = _repo("settlements", pool), _repo("delegations", pool)
    await _bulk(agents, [{"id": f"a{i}", "agent_id": f"a{i}", "tenant_id": f"t{i % 30}",
                          "created_at": f"2026-01-01T00:00:{i % 60:02d}"} for i in range(N)])
    await _bulk(profiles, [{"id": f"p{i}", "entity_id": f"a{i}", "tenant_id": f"t{i % 30}",
                            "risk_score": 0.9 if i % 4 == 0 else 0.2} for i in range(N)])
    await _bulk(intents, [{"id": f"i{i}", "agent_id": "whale" if i < 100 else f"a{i % 500}",
                           "amount": "1000" if i < 100 else "1",
                           "protocol": "x402" if i % 3 else "ap2", "provider": f"prov{i % 2}",
                           "capability_requested": "search",
                           "abandoned_reason": "ttl" if i % 10 == 0 else None} for i in range(N)])
    statuses = ["settled"] * 6 + ["failed", "timeout", "paid", "success"]
    await _bulk(settlements, [{"id": f"s{i}", "agent_id": "flaky" if i < 7 else f"a{i}",
                               "status": "failed" if i < 7 else statuses[i % 10],
                               "occurred_at": f"2026-02-{1 + i % 28:02d}T00:00:00"}
                              for i in range(N)])
    await _bulk(delegations, [{"id": f"d{i}", "grantor_entity_id": "human",
                               "grantee_entity_id": f"a{i}" if i % 2 == 0 else f"user{i}",
                               "revoked_at": "2026-03-01" if i % 5 == 0 else None,
                               "created_at": f"2026-01-{1 + i % 28:02d}"} for i in range(N)])
    return agents, profiles, intents, settlements, delegations


class _Req:
    pass


@pytest.fixture(params=["memory", "postgres"])
def seeded(request, monkeypatch):
    pool = None
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    if request.param == "postgres":
        if asyncpg is None or not PG_URL:
            pytest.skip("no asyncpg / OPERATOR_TEST_DATABASE_URL")
        pool = loop.run_until_complete(asyncpg.create_pool(PG_URL, min_size=1, max_size=2))
    repos = loop.run_until_complete(_seed(pool))
    agents, profiles, intents, settlements, delegations = repos
    monkeypatch.setattr(routes, "_op_agent_configs", agents)
    monkeypatch.setattr(routes, "_op_behavior_profiles", profiles)
    monkeypatch.setattr(routes, "_op_payment_intents", intents)
    monkeypatch.setattr(routes, "_op_settlements", settlements)
    monkeypatch.setattr(routes, "_op_delegations", delegations)
    monkeypatch.setattr(routes, "_require_kyber_operator", lambda request: None)
    yield loop, repos
    if pool is not None:
        for repo in repos:
            loop.run_until_complete(pool.execute(f"DROP TABLE IF EXISTS {repo.table_name}"))
        loop.run_until_complete(pool.close())
    loop.close()


def _data(loop, coro):
    return loop.run_until_complete(coro)["data"]


def test_overview_counts_are_exact_above_the_old_cap(seeded):
    loop, _ = seeded
    data = _data(loop, routes.operator_agentic_overview(_Req()))
    assert data["computed"] == "database_aggregate"
    assert data["active_agent_count"] == N
    assert data["tenant_count"] == 30
    assert data["payment_intent_count"] == N
    assert data["settlement_event_count"] == N
    # settled/paid/success = 8 of every 10, minus the first 7 forced to failed
    settled = sum(1 for i in range(7, N) if i % 10 not in (6, 7))
    assert data["settlement_success_rate"] == round(settled / N, 4)
    assert data["failed_settlement_count"] == 7 + sum(1 for i in range(7, N) if i % 10 == 6)
    assert data["timeout_count"] == sum(1 for i in range(7, N) if i % 10 == 7)
    assert data["abandoned_payment_count"] == N // 10
    assert data["high_risk_agent_count"] == N // 4
    # delegations to registered agents (even i) that are not revoked (i % 5 != 0)
    assert data["active_subagent_count"] == sum(1 for i in range(0, N, 2) if i % 5)
    assert data["top_protocols"][0] == {"id": "x402", "count": N - N // 3}
    assert {row["id"] for row in data["top_providers"]} == {"prov0", "prov1"}
    assert len(data["recent_failures"]) == 10
    assert all(r["status"] in ("failed", "timeout") for r in data["recent_failures"])
    stamps = [r["occurred_at"] for r in data["recent_failures"]]
    assert stamps == sorted(stamps, reverse=True)


def test_lists_page_with_true_totals(seeded):
    loop, _ = seeded
    page = _data(loop, routes.operator_agentic_agents(_Req(), limit=50, offset=11_990))
    assert page["count"] == N and len(page["agents"]) == 10 and page["has_more"] is False
    page = _data(loop, routes.operator_x402_failures(_Req(), limit=5, offset=0))
    assert len(page["failures"]) == 5 and page["has_more"] is True
    assert page["count"] == 7 + sum(1 for i in range(7, N) if i % 10 == 6)
    page = _data(loop, routes.operator_agentic_agents(_Req(), limit=10_000, offset=0))
    assert page["limit"] == routes._PAGE_MAX and len(page["agents"]) == routes._PAGE_MAX
    subs = _data(loop, routes.operator_agentic_subagents(_Req(), limit=20, offset=0))
    assert subs["count"] == N // 2  # grantor "human" is not an agent; even grantees are
    assert len(subs["subagent_relationships"]) == 20


def test_anomalies_and_trust_are_grouped_in_the_database(seeded):
    loop, _ = seeded
    anomalies = _data(loop, routes.operator_agentic_anomalies(_Req()))["anomalies"]
    kinds = {(a["type"], a["agent_id"]) for a in anomalies}
    assert ("repeated_payment_failure", "flaky") in kinds
    assert ("agent_spend_limit_exceeded", "whale") in kinds
    spend = _data(loop, routes.operator_agentic_spend_limits(_Req()))
    assert [r["agent_id"] for r in spend["over_limit"]] == ["whale"]
    trust = _data(loop, routes.operator_agentic_trust(_Req(), limit=25, offset=0))
    assert trust["count"] == N
    assert all(r["risk_score"] == 0.9 for r in trust["trust_profiles"])
    revoked = _data(loop, routes.operator_agentic_authorization_violations(_Req(), limit=10, offset=0))
    assert revoked["count"] == N // 5 and len(revoked["violations"]) == 10


def test_field_names_are_validated():
    with pytest.raises(ValueError):
        agg._expr("status'; DROP TABLE x; --")  # noqa: SLF001


@pytest.mark.parametrize("url", [None, pytest.param(PG_URL, marks=pytest.mark.skipif(not PG_URL, reason="needs Postgres"))])
def test_sums_are_exact_per_currency_and_only_count_matching_rows(url):
    async def run():
        pool = await asyncpg.create_pool(url) if url else None
        repo = _repo("sums", pool)
        try:
            await _bulk(repo, [
                {"id": "a", "tenant_id": "t", "amount": "0.1", "currency": "USD", "billable": True},
                {"id": "b", "tenant_id": "t", "amount": 0.2, "currency": "USD", "billable": True},
                {"id": "c", "tenant_id": "t", "amount": 5, "currency": "EUR", "billable": False},
                {"id": "d", "tenant_id": "t", "amount": "n/a", "currency": "GBP", "billable": True},
                {"id": "e", "tenant_id": "t", "amount": 7, "billable": None},
            ])
            return (await agg.sum_by(repo, "amount", "currency"),
                    await agg.sum_by(repo, "amount", "currency", where=("billable", "true")))
        finally:
            if pool:
                await pool.execute(f"DROP TABLE IF EXISTS {repo.table_name}")
                await pool.close()

    everything, billable = asyncio.run(run())
    assert {k: str(v) for k, v in everything.items()} == {"USD": "0.3", "EUR": "5", "": "7"}
    assert {k: str(v) for k, v in billable.items()} == {"USD": "0.3"}
