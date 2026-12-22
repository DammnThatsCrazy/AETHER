"""Resumable lineage corrections (C4): a large restatement survives a crash.

A root revocation can restate every row under a principal. Postgres applies
such a result in deterministic chunks with durable progress; re-applying the
same result resumes, and a rebuild after a crash writes only what is missing.
"""
from __future__ import annotations

import pytest

from actions.agent_lineage import repository as R
from actions.agent_lineage import synthetic as S
from actions.agent_lineage.engine import LineageEngine, ResolveResult
from actions.agent_lineage.repository import PostgresLineageRepository, correction_identity, correction_operations
from tests.agent_lineage.conftest import migrated_pool


def _result() -> ResolveResult:
    engine = LineageEngine(S.TENANT)
    S.load(engine, S.build_fixture(400))
    return engine.resolve()


def test_correction_identity_is_deterministic_and_content_bound():
    result = _result()
    ops = correction_operations(result)
    assert correction_identity(S.TENANT, 0, ops) == correction_identity(S.TENANT, 0, correction_operations(result))
    assert correction_identity(S.TENANT, 1, ops) != correction_identity(S.TENANT, 0, ops)
    assert [o[0] for o in ops].count("u") == len(result.rows_upserted)


async def test_a_crashed_correction_resumes_from_its_last_chunk(monkeypatch):
    async with migrated_pool() as pool:
        repo = PostgresLineageRepository(pool)
        monkeypatch.setattr(R, "CORRECTION_CHUNK_ROWS", 50)
        result = _result()
        total = len(result.rows_upserted) + len(result.rows_removed)
        assert total > 150
        real = repo._apply_rows  # noqa: SLF001
        calls = {"n": 0}

        async def flaky(conn, tenant, partial):
            calls["n"] += 1
            if calls["n"] == 3:
                raise RuntimeError("database went away")
            await real(conn, tenant, partial)

        monkeypatch.setattr(repo, "_apply_rows", flaky)
        with pytest.raises(RuntimeError):
            await repo.apply(result, expected_generation=0)
        status = await repo.correction_status(S.TENANT)
        assert status["state"] == "in_progress" and status["applied"] == 100 and status["total"] == total

        monkeypatch.setattr(repo, "_apply_rows", real)
        seen = {"n": 0}

        async def counting(conn, tenant, partial):
            seen["n"] += len(partial.rows_upserted) + len(partial.rows_removed)
            await real(conn, tenant, partial)
        monkeypatch.setattr(repo, "_apply_rows", counting)
        await repo.apply(result, expected_generation=0)
        assert seen["n"] == total - 100  # resumed, not restarted
        done = await repo.correction_status(S.TENANT)
        assert done["state"] == "finished" and done["applied"] == total
        stored = await repo.prior_rows(S.TENANT)
        assert len(stored) == len(result.rows_upserted)


async def test_a_rebuild_after_a_crash_writes_only_missing_rows(monkeypatch):
    from tests.agent_lineage.test_lineage_service import _service

    async with migrated_pool() as pool:
        repo = PostgresLineageRepository(pool)
        fixture = S.build_fixture(400)
        service = _service(repo, fixture)
        await service.reconcile(S.TENANT)
        before = await repo.prior_rows(S.TENANT)
        # Fresh process: no cached engine, so the next reconcile rebuilds.
        service._engines.clear()  # noqa: SLF001
        written = {"n": 0}
        real = repo._apply_rows  # noqa: SLF001

        async def counting(conn, tenant, partial):
            written["n"] += len(partial.rows_upserted)
            await real(conn, tenant, partial)
        monkeypatch.setattr(repo, "_apply_rows", counting)
        await service.reconcile(S.TENANT, full=True)
        assert written["n"] == 0  # everything already persisted identically
        assert await repo.prior_rows(S.TENANT) == before


async def test_a_failed_apply_forgets_the_advanced_engine():
    from actions.agent_lineage.repository import InMemoryLineageRepository
    from tests.agent_lineage.test_lineage_service import _service

    repo = InMemoryLineageRepository()
    service = _service(repo, S.build_fixture(200))
    await service.reconcile(S.TENANT)
    assert S.TENANT in service._engines  # noqa: SLF001

    async def boom(*a, **k):
        raise RuntimeError("down")
    original = repo.apply
    repo.apply = boom
    with pytest.raises(RuntimeError):
        await service.reconcile(S.TENANT)
    assert S.TENANT not in service._engines  # noqa: SLF001
    repo.apply = original
