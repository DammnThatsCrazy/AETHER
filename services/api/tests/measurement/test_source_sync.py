"""The ad sync worker: what runs, what is recorded, and who may record it.

Every test runs on the in-memory store, and on a real migrated database when
``MIGRATION_TEST_ADMIN_DSN`` names a role that may create databases.
"""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import threading
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio

from journeys.measurement import source_sync
from journeys.measurement.connectors.base import BaseConnector
from journeys.measurement.connectors.google_ads import GoogleAdsConnector
from journeys.measurement.repositories import measurement_connector_repo as store

ADMIN_DSN = os.getenv("MIGRATION_TEST_ADMIN_DSN")
SECRET = "EAAB/secret+token=="


def _dsn(name: str) -> str:
    return ADMIN_DSN.rsplit("/", 1)[0] + "/" + name


@pytest.fixture(scope="module")
def database():
    if not ADMIN_DSN:
        pytest.skip("MIGRATION_TEST_ADMIN_DSN not set")
    asyncpg = pytest.importorskip("asyncpg")
    name = f"sourcesync_{uuid.uuid4().hex[:10]}"

    async def admin(statement: str) -> None:
        conn = await asyncpg.connect(ADMIN_DSN)
        try:
            await conn.execute(statement)
        finally:
            await conn.close()

    asyncio.run(admin(f"CREATE DATABASE {name}"))
    try:
        env = {**os.environ, "DATABASE_URL": _dsn(name), "AETHER_ENV": "local", "JWT_SECRET": "migration-test-only"}
        done = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=Path(__file__).resolve().parents[2],
                              env=env, capture_output=True, text=True, timeout=600)
        assert done.returncode == 0, done.stderr[-2000:]
        yield name
    finally:
        asyncio.run(admin(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))


@pytest.fixture(params=["memory", "postgres"])
def dsn(request):
    return _dsn(request.getfixturevalue("database")) if request.param == "postgres" else None


@pytest_asyncio.fixture
async def repo(dsn, monkeypatch):
    pool = None
    if dsn:
        import asyncpg

        pool = await asyncpg.create_pool(dsn, min_size=1, max_size=8)
        await pool.execute("TRUNCATE measurement_connectors")

    async def get_pool():
        return pool

    monkeypatch.setattr(store, "get_pool", get_pool)
    store._reset_local_connectors()
    yield store.MeasurementConnectorRepository()
    store._reset_local_connectors()
    if pool is not None:
        await pool.close()


@pytest.fixture
def platforms(monkeypatch):
    """Stand-ins for the provider connectors: family -> ``async (connector, cursor) -> dict of result fields``."""
    behaviour: dict = {}

    def load(family):
        class _Connector(BaseConnector):
            connector_type = family

            async def sync_incremental(self, cursor):
                return self._sync_result(**await behaviour[family](self, cursor))

            async def backfill(self, start, end): ...
            async def health_check(self): ...
            async def validate_credentials(self): ...

        return _Connector

    monkeypatch.setattr(source_sync, "load_connector_class", load)
    return behaviour


async def _synced(connector, cursor):
    return {"spend_records_written": 3, "cursor_state": {"last_sync_date": "2026-12-31"}}


async def _connect(repo, family, tenant="t-1", **config):
    row = await repo.create(tenant_id=tenant, connector_type=family, config={"access_token": SECRET, **config})
    return str(row["connector_id"])


def _wait(row) -> timedelta:
    return datetime.fromisoformat(row["next_sync_at"]) - datetime.now(timezone.utc)


def _cursor(row):
    value = row["cursor_state"]
    return store.json.loads(value) if isinstance(value, str) else value


@pytest.mark.asyncio
@pytest.mark.parametrize("family, hours", [("meta_ads", 6), ("linkedin_ads", 12)])
async def test_a_new_source_syncs_and_waits_for_its_platforms_cadence(repo, platforms, family, hours):
    platforms[family] = _synced
    source = await _connect(repo, family)

    assert await source_sync.sync_due_sources() == {"healthy": 1}
    assert await source_sync.sync_due_sources() == {}

    row = await repo.get("t-1", source)
    assert _cursor(row) == {"last_sync_date": "2026-12-31"}
    assert (row["health_status"], row["health_message"]) == ("healthy", None)
    assert row["last_success_at"] and row["sync_run_count"] == 1
    assert timedelta(hours=hours, minutes=-1) < _wait(row) <= timedelta(hours=hours)


@pytest.mark.asyncio
async def test_a_failed_source_keeps_its_cursor_hides_its_token_and_holds_nobody_up(repo, platforms):
    async def rejected(connector, cursor):
        raise RuntimeError(f"401 for https://graph.test/insights?access_token={source_sync.quote(SECRET, safe='')} ({SECRET})")

    platforms.update(meta_ads=rejected, google_ads=_synced)
    bad = await _connect(repo, "meta_ads", ad_account_id="act_1234567")
    await repo.update_cursor("t-1", bad, {"last_sync_date": "2026-12-01"})
    good = await _connect(repo, "google_ads", tenant="t-2")

    assert await source_sync.sync_due_sources() == {"error": 1, "healthy": 1}

    row = await repo.get("t-1", bad)
    assert _cursor(row) == {"last_sync_date": "2026-12-01"}
    assert (row["health_status"], row["error_count"], row["last_success_at"]) == ("error", 1, None)
    assert row["health_message"] == "RuntimeError: 401 for https://graph.test/insights?access_token=[redacted] ([redacted])"
    assert timedelta(minutes=59) < _wait(row) <= timedelta(hours=1)
    assert (await repo.get("t-2", good))["health_status"] == "healthy"


@pytest.mark.asyncio
async def test_a_partly_written_sync_is_degraded(repo, platforms):
    async def partly(connector, cursor):
        return {"spend_records_written": 2, "errors": ["one row rejected"], "cursor_state": {"last_sync_date": "x"}}

    platforms["x_ads"] = partly
    source = await _connect(repo, "x_ads")
    assert await source_sync.sync_due_sources() == {"degraded": 1}
    row = await repo.get("t-1", source)
    assert (_cursor(row), row["health_message"]) == ({}, "one row rejected")


@pytest.mark.asyncio
async def test_a_sync_requested_during_a_run_waits_for_it(repo, platforms):
    """Side by side, the older run could overwrite the newer run's spend."""
    runs, beside = [], []

    async def asked_again(connector, cursor):
        runs.append(cursor)
        if len(runs) == 1:
            await repo.request_sync("t-1", connector.connector_id)
            beside.append(await source_sync.sync_due_sources())  # another worker's pass
        return await _synced(connector, cursor)

    platforms["tiktok_ads"] = asked_again
    await _connect(repo, "tiktok_ads")
    assert await source_sync.sync_due_sources() == {"superseded": 1, "healthy": 1}
    assert beside == [{}] and len(runs) == 2


@pytest.mark.asyncio
async def test_a_run_on_old_credentials_cannot_fail_the_new_ones(repo, platforms):
    async def reconnected_meanwhile(connector, cursor):
        if connector._config["access_token"] == "new-token":
            return await _synced(connector, cursor)
        await repo.reconnect("t-1", connector.connector_id, config={"access_token": "new-token"})
        return {"errors": ["token expired"]}

    platforms["reddit_ads"] = reconnected_meanwhile
    source = await _connect(repo, "reddit_ads")
    assert await source_sync.sync_due_sources() == {"superseded": 1, "healthy": 1}
    row = await repo.get("t-1", source)
    assert (row["health_status"], row["error_count"]) == ("healthy", 0)


@pytest.mark.asyncio
async def test_disabled_sources_and_other_connectors_are_left_alone(repo, platforms):
    disabled = await _connect(repo, "meta_ads")
    await repo.set_status("t-1", disabled, "disabled")
    await _connect(repo, "shopify")
    assert await source_sync.sync_due_sources() == {}


@pytest.mark.asyncio
async def test_a_platform_that_never_answers_is_cut_off(repo, platforms):
    async def hangs(connector, cursor):
        await asyncio.sleep(60)

    platforms["microsoft_ads"] = hangs
    source = await _connect(repo, "microsoft_ads")
    assert await source_sync.sync_due_sources(timeout=0.05) == {"error": 1}
    assert (await repo.get("t-1", source))["health_message"] == "Sync timed out after 0.05 seconds"


@pytest.mark.asyncio
async def test_two_workers_never_hold_the_same_source_until_a_lease_runs_out(repo):
    sources = {(f"t-{i}", await _connect(repo, "x_ads", tenant=f"t-{i}")) for i in range(12)}
    now = datetime.now(timezone.utc)
    lease = now + timedelta(minutes=15)

    async def claim(at, until):
        return await repo.claim_due(["x_ads"], now=at, lease_until=until, limit=4)

    taken = [c for batch in await asyncio.gather(*(claim(now, lease) for _ in range(6))) for c in batch]
    # A worker may find rows locked by another and come back short; it must never come back with theirs.
    taken += [c for _ in range(3) for c in await claim(now, lease)]
    first = {(row["tenant_id"], row["connector_id"]): row for row in taken}
    assert len(taken) == len(sources) and set(first) == sources

    # The first worker died; another takes over, and a late answer from the first is refused.
    later = lease + timedelta(seconds=1)
    second = (await claim(later, later + timedelta(minutes=15)))[0]
    outcome = dict(success=True, health_status="healthy", health_message=None, next_sync_at=later + timedelta(hours=6))
    key = second["tenant_id"], second["connector_id"]
    assert not await repo.finish_claimed_sync(first[key], cursor_state={"last_sync_date": "late"}, **outcome)
    assert await repo.finish_claimed_sync(second, cursor_state={"last_sync_date": "new"}, **outcome)
    assert _cursor(await repo.get(*key)) == {"last_sync_date": "new"}


@pytest.mark.asyncio
async def test_google_calls_do_not_block_other_sources():
    threads = []

    class _Service:
        def search(self, **_):
            threads.append(threading.current_thread())
            yield SimpleNamespace(
                campaign=SimpleNamespace(id=1, name="c"), segments=SimpleNamespace(date="2026-12-01"),
                metrics=SimpleNamespace(impressions=1, clicks=1, cost_micros=1),
                customer=SimpleNamespace(currency_code="USD", time_zone="UTC"))

    client = SimpleNamespace(get_service=lambda _name: _Service())
    rows = await GoogleAdsConnector("c", "t", {"customer_id": "1"}, {})._fetch_campaign_spend(
        client, date(2026, 12, 1), date(2026, 12, 1))
    assert len(rows) == 1 and threads[0] is not threading.main_thread()


def test_the_worker_is_off_until_switched_on():
    from config.settings import CampaignSourceSyncConfig
    from workers.runtime.specs import build_worker_specs

    class _Settings:
        campaign_source_sync = CampaignSourceSyncConfig()

    specs = {s.name: s for s in build_worker_specs(registry=SimpleNamespace(), settings=_Settings())}
    assert specs["campaign_source_sync"].enabled() is False
    _Settings.campaign_source_sync = CampaignSourceSyncConfig(enabled=True)
    assert specs["campaign_source_sync"].enabled() is True
