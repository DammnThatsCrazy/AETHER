"""Hosted ingestion replay against real PostgreSQL jobs, outbox and relay.

The scenarios live in ``services/api/tests/ingestion/replay_job_scenarios.py`` and
also run in memory. Skips (never fails) when DATABASE_URL is unset; runs under
.github/workflows/production-equivalent-ci.yml after migrations are applied.
"""

from __future__ import annotations

import asyncio
import importlib
import importlib.util
import os
import sys
from dataclasses import replace
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = ROOT / "services" / "api"
SCENARIOS = BACKEND_ROOT / "tests" / "ingestion" / "replay_job_scenarios.py"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

_BACKEND_PREFIXES = frozenset(
    path.name for path in BACKEND_ROOT.iterdir() if (path / "__init__.py").exists()
) - {"tests"}


def _evict_backend() -> None:
    for name in list(sys.modules):
        if name.split(".", 1)[0] in _BACKEND_PREFIXES:
            sys.modules.pop(name, None)


async def _cleanup(database_url: str, tenant: str) -> None:
    import asyncpg

    conn = await asyncpg.connect(database_url)
    try:
        for table in ("event_outbox", "bronze_sdk_events", "jobs"):
            await conn.execute(f"DELETE FROM {table} WHERE tenant_id = $1", tenant)
    finally:
        await conn.close()


@pytest.mark.parametrize("name", [
    "a_run_delivers_each_event_once_with_its_original_identity",
    "a_crash_between_queueing_and_checkpoint_repeats_nothing",
    "rights_are_read_when_the_run_reaches_the_event",
    "an_unreadable_authority_is_retried_and_loses_nothing",
    "the_outbox_chain_stays_intact",
    "a_refused_request_never_restarts_a_failed_run",
])
def test_hosted_replay(name, monkeypatch):
    database_url = os.getenv("DATABASE_URL", "")
    if not database_url:
        pytest.skip("DATABASE_URL not set; hosted replay is only proven against a real Postgres")
    pytest.importorskip("asyncpg")
    _evict_backend()

    async def main() -> None:
        spec = importlib.util.spec_from_file_location("replay_job_scenarios", SCENARIOS)
        scenarios = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(scenarios)
        repos = importlib.import_module("repositories.repos")
        settings = importlib.import_module("config.settings").settings
        settings.ingest_replay = replace(settings.ingest_replay, enabled=True)
        scenarios.replay_jobs.register_ingestion_replay_handler()
        assert await repos.get_pool() is not None, "expected a real asyncpg pool"
        tenant = scenarios.new_tenant()
        try:
            scenario = getattr(scenarios, name)
            needs_patch = "monkeypatch" in scenario.__code__.co_varnames[
                :scenario.__code__.co_argcount]
            await (scenario(tenant, monkeypatch) if needs_patch else scenario(tenant))
        finally:
            await _cleanup(database_url, tenant)

    try:
        asyncio.run(main())
    finally:
        monkeypatch.undo()
        _evict_backend()
