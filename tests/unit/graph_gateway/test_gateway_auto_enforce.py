"""Gateway auto-enforcement on verified parity (C2 decision 4)."""

from __future__ import annotations

import pytest

from graph.temporal360 import enforcement as E


class _Repo:
    def __init__(self):
        self.rows = {}

    async def find_by_id(self, key):
        return self.rows.get(key)

    async def insert(self, key, row):
        self.rows[key] = row

    async def update(self, key, row):
        self.rows[key] = row

    async def find_many(self, filters=None, limit=100):
        return list(self.rows.values())


PASS = {"tenant_id": "t1", "parity_verified": True, "digest_verified": True, "truncated": False,
        "ledger_digest": "d1", "ledger_rows": 10, "checkpoint_id": "c1"}


@pytest.fixture(autouse=True)
def _fresh_cache(monkeypatch):
    E.invalidate_cache()
    E._cache["tenants"] = frozenset()
    yield
    E.invalidate_cache()
    E._cache["tenants"] = frozenset()


@pytest.mark.asyncio
async def test_a_passing_run_promotes_and_a_failing_one_never_does():
    repo = _Repo()
    assert (await E.record_parity_result({**PASS, "tenant_id": "t2", "parity_verified": False}, repo=repo))[
        "promoted"] is False
    truncated = await E.record_parity_result({**PASS, "tenant_id": "t3", "truncated": True}, repo=repo)
    assert truncated["promoted"] is False
    out = await E.record_parity_result(PASS, repo=repo)
    assert out["promoted"] and out["newly_promoted"] and repo.rows["t1"]["ledger_digest"] == "d1"


@pytest.mark.asyncio
async def test_a_later_failure_is_recorded_not_demoted():
    repo = _Repo()
    await E.record_parity_result(PASS, repo=repo)
    out = await E.record_parity_result({**PASS, "parity_verified": False, "projection_digest": "p9"}, repo=repo)
    assert out["promoted"] is True and repo.rows["t1"]["last_parity_failed"]["projection_digest"] == "p9"
    again = await E.record_parity_result(PASS, repo=repo)
    assert again["newly_promoted"] is False and repo.rows["t1"]["last_parity_failed"] is None


@pytest.mark.asyncio
async def test_effective_mode_raises_only_promoted_tenants_and_only_from_shadow(monkeypatch):
    repo = _Repo()
    await E.record_parity_result(PASS, repo=repo)
    monkeypatch.setattr(E, "GatewayPromotionRepository", lambda: repo)
    E.invalidate_cache()
    assert await E.effective_mode("shadow", "t1", auto_enforce=True) == "enforce"
    assert await E.effective_mode("shadow", "other", auto_enforce=True) == "shadow"
    assert await E.effective_mode("shadow", "t1", auto_enforce=False) == "shadow"
    assert await E.effective_mode("off", "t1", auto_enforce=True) == "off"
    assert await E.effective_mode("enforce", "other", auto_enforce=True) == "enforce"


@pytest.mark.asyncio
async def test_an_invalidated_cache_reloads_on_a_machine_that_just_booted(monkeypatch):
    repo = _Repo()
    await E.record_parity_result(PASS, repo=repo)
    monkeypatch.setattr(E.time, "monotonic", lambda: 5.0)
    E.invalidate_cache()
    assert await E.promoted_tenants(repo=repo) == frozenset({"t1"})


@pytest.mark.asyncio
async def test_the_gateway_writes_a_promoted_tenant_through_enforce(monkeypatch):
    from shared.graph import mutation_gateway as G

    repo = _Repo()
    await E.record_parity_result(PASS, repo=repo)
    monkeypatch.setattr(E, "GatewayPromotionRepository", lambda: repo)
    monkeypatch.setattr(G, "_gateway_mode", lambda: "shadow")
    E.invalidate_cache()
    assert await G._tenant_mode("t1") == "enforce"
    assert await G._tenant_mode("t9") == "shadow"

    # A promotion store failure keeps shadow behaviour on the write path.
    async def boom(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(E, "effective_mode", boom)
    assert await G._tenant_mode("t1") == "shadow"


@pytest.mark.asyncio
async def test_the_parity_job_records_the_promotion(monkeypatch):
    from graph.temporal360 import parity
    from workers.jobs.handlers import HANDLER_REGISTRY

    repo = _Repo()
    monkeypatch.setattr(E, "GatewayPromotionRepository", lambda: repo)

    async def fake_verify(tenant_id, **kw):
        return {**PASS, "tenant_id": tenant_id}
    monkeypatch.setattr(parity, "verify_history_parity", fake_verify)
    parity.register_history_parity_handler()
    handler = HANDLER_REGISTRY[parity.HISTORY_PARITY_JOB_TYPE]
    fn = getattr(handler, "handler", None) or getattr(handler, "fn", None) or handler
    from types import SimpleNamespace
    outcome = await fn({}, SimpleNamespace(tenant_id="t7"))
    assert outcome.status == "succeeded" and "t7" in repo.rows
