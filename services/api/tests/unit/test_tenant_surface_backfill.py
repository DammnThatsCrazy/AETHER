"""WO-15 tenant surface backfill: corrections under transaction time, resumable pages, version restarts."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from tenancy.surfaces import backfill
from tenancy.surfaces.backfill import correct_page, effective_assignment, run_backfill
from tenancy.surfaces.registry import SurfaceRegistry

T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)
NOW = datetime(2026, 12, 11, tzinfo=timezone.utc)


class _Repo:
    def __init__(self):
        self.rows = {}

    @staticmethod
    def key(tenant_id, event_id):
        return f"{tenant_id}:{event_id}"

    async def find_by_id(self, key):
        row = self.rows.get(key)
        return dict(row) if row else None

    async def find_by_ids(self, ids):
        return {i: dict(self.rows[i]) for i in ids if i in self.rows}

    async def insert(self, key, row):
        assert key not in self.rows
        self.rows[key] = dict(row)
        return dict(row)

    async def update(self, key, row):
        self.rows[key] = dict(row)
        return dict(row)


class _Store:
    def __init__(self, registry):
        self.registry = registry

    async def load(self, tenant_id):
        return self.registry


def _registry() -> SurfaceRegistry:
    registry = SurfaceRegistry("t1")
    registry, shop = registry.propose("sdk_key", "shop.example.com", kind="web_storefront",
                                      environment="live", observed_at=T0)
    return registry.confirm(shop)


def _row(n, *, site="shop.example.com", stamp=None, received=T0 + timedelta(days=1), externalized=False):
    context = {"identity_namespace": f"site:{site}" if site else "tenant:t1"}
    if stamp is not None:
        context["tenant_surface"] = stamp
    return {"id": f"b{n:04d}", "payload_externalized": externalized,
            "payload": {"event_id": f"e{n}", "received_at": received.isoformat() if received else None,
                        "context": context}}


def test_unstamped_history_gets_a_correction_and_the_stamp_wins_when_it_already_agrees():
    registry = _registry()
    repo = _Repo()
    resolved = {"id": "ts_shop_example_com", "status": "resolved", "rule": "sdk_key",
                "mapping_version": "map-old"}
    rows = [_row(1), _row(2, stamp=resolved), _row(3, site=None), _row(4, externalized=True),
            _row(5, received=None)]
    counts = asyncio.run(correct_page("t1", registry, rows, repo, now=NOW))
    assert counts == {"rows": 5, "corrected": 1, "unchanged": 1, "resynced": 0, "unplaced": 1, "externalized": 1,
                      "undated": 1}
    row = repo.rows["t1:e1"]
    assert row["current"]["id"] == "ts_shop_example_com"
    assert row["current"]["mapping_version"] == registry.mapping_version
    assert row["recorded_at"] == NOW.isoformat() and row["history"] == []
    assert effective_assignment(rows[0]["payload"], row) == row["current"]
    assert effective_assignment(rows[1]["payload"], None) == resolved


def test_a_changed_assignment_keeps_the_ingestion_stamp_in_dated_history():
    registry = _registry().retire("ts_shop_example_com")
    repo = _Repo()
    stamp = {"id": "ts_shop_example_com", "status": "resolved", "rule": "sdk_key", "mapping_version": "map-1"}
    asyncio.run(correct_page("t1", registry, [_row(1, stamp=stamp)], repo, now=NOW))
    row = repo.rows["t1:e1"]
    assert row["current"]["status"] == "unresolved"
    assert row["history"] == [{**stamp, "recorded_at": (T0 + timedelta(days=1)).isoformat(), "source": "ingestion"}]


def test_run_is_resumable_and_restarts_when_the_mapping_version_changes():
    rows = [_row(n) for n in range(1, 6)]

    async def reader(tenant_id, after, limit):
        return [r for r in rows if r["id"] > after][:limit]

    store, repo, states = _Store(_registry()), _Repo(), _Repo()
    first = asyncio.run(run_backfill("t1", reader=reader, store_factory=lambda: store, corrections=repo,
                                     states=states, page=2, max_pages=1, clock=lambda: NOW))
    assert (first["state"], first["cursor"], first["counts"]["corrected"]) == ("running", "b0002", 2)
    done = asyncio.run(run_backfill("t1", reader=reader, store_factory=lambda: store, corrections=repo,
                                    states=states, page=2, clock=lambda: NOW))
    assert (done["state"], done["cursor"], done["counts"]["rows"]) == ("complete", "b0005", 5)
    again = asyncio.run(run_backfill("t1", reader=reader, store_factory=lambda: store, corrections=repo,
                                     states=states, page=2, clock=lambda: NOW))
    assert again == done
    store.registry = store.registry.retire("ts_shop_example_com")
    restarted = asyncio.run(run_backfill("t1", reader=reader, store_factory=lambda: store, corrections=repo,
                                         states=states, page=2, clock=lambda: NOW + timedelta(hours=1)))
    assert restarted["mapping_version"] == store.registry.mapping_version
    assert restarted["superseded_version"] == done["mapping_version"]
    assert restarted["counts"]["corrected"] == 5
    assert all(r["current"]["status"] == "unresolved" and r["history"][-1]["source"] == "correction"
               for r in repo.rows.values())
    status = asyncio.run(backfill.backfill_status("t1", store_factory=lambda: store, states=states))
    assert status["current"] is True


def test_enqueue_is_idempotent_per_mapping_version():
    calls = []

    class _Jobs:
        async def enqueue(self, tenant_id, job_type, payload, **kwargs):
            calls.append((tenant_id, job_type, payload, kwargs["idempotency_key"]))
            return {"id": "job-1", "status": "accepted", "payload": payload}

    store = _Store(_registry())
    asyncio.run(backfill.enqueue_backfill("t1", store_factory=lambda: store, jobs=_Jobs()))
    version = store.registry.mapping_version
    assert calls == [("t1", backfill.JOB_TYPE, {"mapping_version": version},
                      f"tenant_surfaces_backfill:t1:{version}")]


def test_job_failure_is_reported_not_raised(monkeypatch):
    async def boom(tenant_id, **kwargs):
        raise RuntimeError("db down")

    monkeypatch.setattr(backfill, "run_backfill", boom)
    outcome = asyncio.run(backfill.backfill_job({}, SimpleNamespace(tenant_id="t1", heartbeat=None)))
    assert outcome.status == "failed" and outcome.error == "RuntimeError"


class _AnalyticsStore:
    rows: dict = {}

    def __init__(self, *args, **kwargs):
        pass

    async def find_by_id(self, record_id):
        row = self.rows.get(record_id)
        return dict(row) if row else None

    async def update(self, record_id, row):
        # Mirrors BaseRepository.update: fields merge, so a dropped key survives.
        self.rows[record_id] = {**self.rows.get(record_id, {}), **row}
        return self.rows[record_id]


def _patch_analytics(monkeypatch, rows):
    import repositories.repos as repos

    _AnalyticsStore.rows = rows
    monkeypatch.setattr(repos, "_EventStore", _AnalyticsStore)
    monkeypatch.setattr(repos, "analytics_event_record_id", lambda tenant_id, event_id: f"a:{event_id}")


def test_an_unplaced_correction_clears_the_analytics_surface_explicitly(monkeypatch):
    rows = {"a:e1": {"tenant_id": "t1", "tenant_surface_id": "ts_old", "tenant_surface_status": "resolved"}}
    _patch_analytics(monkeypatch, rows)
    assert asyncio.run(backfill.sync_analytics_row("t1", "e1", {"id": None, "status": "unresolved"}))
    assert rows["a:e1"]["tenant_surface_id"] is None
    assert rows["a:e1"]["tenant_surface_status"] == "unresolved"


def test_a_correction_whose_analytics_sync_failed_is_resynced_on_the_next_run(monkeypatch):
    registry = _registry()
    analytics = {"a:e1": {"tenant_id": "t1", "tenant_surface_id": None, "tenant_surface_status": None}}
    _patch_analytics(monkeypatch, analytics)
    real_sync = backfill.sync_analytics_row
    calls = {"n": 0}

    async def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("analytics down")
        return await real_sync(*args, **kwargs)

    monkeypatch.setattr(backfill, "sync_analytics_row", flaky)
    repo = _Repo()
    try:
        asyncio.run(correct_page("t1", registry, [_row(1)], repo, now=NOW))
    except RuntimeError:
        pass
    assert repo.rows["t1:e1"]["current"]["id"] == "ts_shop_example_com"
    assert analytics["a:e1"]["tenant_surface_id"] is None
    counts = asyncio.run(correct_page("t1", registry, [_row(1)], repo, now=NOW))
    assert (counts["unchanged"], counts["resynced"]) == (1, 1)
    assert analytics["a:e1"]["tenant_surface_id"] == "ts_shop_example_com"
    again = asyncio.run(correct_page("t1", registry, [_row(1)], repo, now=NOW))
    assert again["resynced"] == 0


def test_a_correction_made_before_the_analytics_row_existed_is_applied_later(monkeypatch):
    registry = _registry()
    analytics: dict = {}
    _patch_analytics(monkeypatch, analytics)
    monkeypatch.setattr(backfill, "TenantSurfaceCorrectionRepository", lambda: repo)
    repo = _Repo()
    asyncio.run(correct_page("t1", registry, [_row(1)], repo, now=NOW))
    assert repo.rows["t1:e1"]["current"]["id"] == "ts_shop_example_com" and analytics == {}
    # The recorder writes the row afterwards with the ingestion stamp only.
    analytics["a:e1"] = {"tenant_id": "t1", "tenant_surface_id": None, "tenant_surface_status": "unknown"}
    assert asyncio.run(backfill.apply_existing_correction("t1", "e1"))
    assert analytics["a:e1"]["tenant_surface_id"] == "ts_shop_example_com"
    assert not asyncio.run(backfill.apply_existing_correction("t1", "e1"))
    assert not asyncio.run(backfill.apply_existing_correction("t1", "e2"))
