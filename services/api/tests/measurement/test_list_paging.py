"""Paging shows every record once, also when many share one timestamp."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from journeys.measurement.row_values import (
    local_page,
    next_page_cursor,
    page_cursor,
    parse_ts,
    query_ts,
    read_page_cursor,
)
from shared.common.common import BadRequestError

AT = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)


def _rows(count: int) -> list[dict]:
    """Three records share each time, so most page edges fall between equals."""
    return [{"id": str(uuid4()), "at": (AT + timedelta(minutes=i // 3)).isoformat()} for i in range(count)]


@pytest.mark.parametrize("newest_first", [False, True])
def test_every_record_is_shown_once(newest_first):
    rows, seen, cursor = _rows(20), [], None
    while True:
        page = local_page(rows, "at", "id", limit=4, cursor=cursor, newest_first=newest_first)
        seen += [r["id"] for r in page]
        cursor = next_page_cursor(page, 4, "at", "id")
        if cursor is None:
            break
    assert sorted(seen) == sorted(r["id"] for r in rows) and len(seen) == 20


@pytest.mark.parametrize("cursor", ["garbage", "2026-12-01T09:00:00+00:00", "nonsense|00000000-0000-4000-8000-000000000001", "|"])
def test_an_unreadable_cursor_is_refused_not_restarted(cursor):
    with pytest.raises(BadRequestError):
        read_page_cursor(cursor)


def test_a_cursor_reads_back_to_the_record_it_ended_at():
    row = {"id": str(uuid4()), "at": AT}
    at, record = read_page_cursor(page_cursor(row, "at", "id"))
    assert (at, str(record)) == (AT, row["id"])


def test_an_unreadable_time_is_never_replaced_by_now():
    assert parse_ts("not a time") is None
    with pytest.raises(BadRequestError):
        query_ts("after", "not a time")
    assert query_ts("after", None) is None


async def test_the_backfill_reaches_conversions_that_share_a_time(monkeypatch):
    from journeys.measurement.engine.attribution_engine import AttributionEngine
    from journeys.measurement.repositories import conversion_repo

    tenant = f"t-{uuid4()}"
    stored = {f"k{i}-{tenant}": {"tenant_id": tenant, "conversion_id": str(uuid4()), "attribution_eligible": True,
                                "occurred_at": AT.isoformat()} for i in range(120)}
    monkeypatch.setattr(conversion_repo, "_local_store", stored)

    async def no_pool(self):
        return None
    monkeypatch.setattr(conversion_repo.ConversionRepository, "_pool", no_pool)
    done = []

    class _Runs:
        async def get_active_run(self, *_):
            return None

    engine = AttributionEngine.__new__(AttributionEngine)
    engine._run_repo = _Runs()

    async def run(tenant_id, conversion_id, **_):
        done.append(conversion_id)
    monkeypatch.setattr(engine, "run_for_conversion", run, raising=False)
    method = next(getattr(engine, n) for n in dir(engine) if "backfill" in n)
    report = await method(tenant, start_at=AT - timedelta(days=1), end_at=AT + timedelta(days=1))
    assert report["total_conversions"] == 120 and len(set(done)) == 120


@pytest.mark.skipif(not os.getenv("PAGING_TEST_DSN"), reason="needs a migrated Postgres")
async def test_every_list_pages_on_postgres(monkeypatch):
    import asyncpg
    from journeys.measurement.repositories.adjustment_repo import AdjustmentRepository
    from journeys.measurement.repositories.attribution_run_repo import AttributionRunRepository
    from journeys.measurement.repositories.conversion_repo import ConversionRepository
    from journeys.measurement.repositories.journey_repo import CAMPAIGN_ORDER, JourneyRepository
    from journeys.measurement.repositories.spend_repo import SpendRepository
    from journeys.measurement.repositories.touchpoint_repo import TouchpointRepository

    pool = await asyncpg.create_pool(os.environ["PAGING_TEST_DSN"])
    tenant = f"t-{uuid4()}"

    async def fill(table: str, id_column: str, time_column: str, extra: dict) -> set[str]:
        """Seven rows, all at one time, with every other required column filled in."""
        needed = await pool.fetch(
            "SELECT column_name, data_type, udt_name FROM information_schema.columns WHERE table_name=$1 "
            "AND is_nullable='NO' AND column_default IS NULL", table)
        ids = set()
        for i in range(7):
            values = {r["column_name"]: uuid4() if r["udt_name"] == "uuid" else AT if "timestamp" in r["data_type"]
                      else 1 if r["data_type"] in ("integer", "numeric", "bigint", "smallint") else False if r["data_type"] == "boolean"
                      else "{}" if r["data_type"] == "jsonb" else f"v{i}-{uuid4()}" for r in needed}
            values |= {"tenant_id": tenant, id_column: uuid4(), time_column: AT, **extra}
            await pool.execute(f"INSERT INTO {table} ({','.join(values)}) VALUES ({','.join(f'${n + 1}' for n in range(len(values)))})",
                               *values.values())
            ids.add(str(values[id_column]))
        return ids

    async def walk(read, time_column, id_column) -> list[str]:
        seen, cursor = [], None
        while True:
            page = await read(limit=3, cursor=cursor)
            seen += [str(r[id_column]) for r in page]
            cursor = next_page_cursor(page, 3, time_column, id_column)
            if cursor is None:
                return seen

    def on_pool(repo):
        async def _pool():
            return pool
        repo._pool = _pool
        return repo

    conversions, touchpoints = on_pool(ConversionRepository()), on_pool(TouchpointRepository())
    journeys, runs = on_pool(JourneyRepository()), on_pool(AttributionRunRepository())
    checks = [
        ("canonical_conversions", "conversion_id", "occurred_at", {"profile_id": "p"}, [
            lambda **k: conversions.list_by_tenant(tenant, **k), lambda **k: conversions.list_by_profile(tenant, "p", **k)]),
        ("silver_campaign_touchpoint_facts", "touchpoint_id", "occurred_at", {"profile_id": "p", "campaign_id": "c"}, [
            lambda **k: touchpoints.list_by_campaign(tenant, "c", **k), lambda **k: touchpoints.list_by_profile(tenant, "p", **k)]),
        ("spend_records", "spend_record_id", "period_start", {}, [
            lambda **k: on_pool(SpendRepository()).list_by_tenant(tenant, **k)]),
        ("revenue_adjustments", "adjustment_id", "occurred_at", {}, [
            lambda **k: on_pool(AdjustmentRepository()).list_by_tenant(tenant, **k)]),
        ("journey_versions", "journey_version_id", "computed_at", {"is_current": True, "campaign_ids": '["c"]'}, [
            lambda **k: journeys.list_current(tenant, **k), lambda **k: journeys.list_by_campaign(tenant, "c", **k)]),
        ("attribution_runs", "attribution_run_id", "created_at", {}, [lambda **k: runs.list_runs(tenant, **k)]),
    ]
    try:
        for table, id_column, time_column, extra, reads in checks:
            ids = await fill(table, id_column, time_column, extra)
            for read in reads:
                order = CAMPAIGN_ORDER if table == "journey_versions" else time_column
                seen = await walk(read, order, id_column)
                assert sorted(seen) == sorted(ids), table
        linked = await walk(lambda **k: conversions.list_by_campaign(tenant, "c", include_unattributed=True, **k), "occurred_at", "conversion_id")
        assert len(linked) == len(set(linked)) == 7
        assert await conversions.list_by_campaign(tenant, "c", limit=3) == []
    finally:
        await pool.close()
