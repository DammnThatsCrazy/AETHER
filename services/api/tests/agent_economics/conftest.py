"""The seven synthetic scenarios as economic records, plus a clean in-memory store."""
from __future__ import annotations

from typing import Any

import pytest

from intelligence.work_evidence.economics import engine, synthetic
from intelligence.work_evidence.economics.contracts import parse_record
from repositories import repos


@pytest.fixture(autouse=True)
def _local_store(monkeypatch: pytest.MonkeyPatch):
    async def no_pool():
        return None

    monkeypatch.setattr(repos, "get_pool", no_pool)
    repos.reset_in_memory_stores()
    yield
    repos.reset_in_memory_stores()


def raw(case: str = "baseline") -> list[dict[str, Any]]:
    """A scenario's records as plain dicts, ready to change and pass to :func:`cut_of`."""
    return synthetic.records(case)


def cut_of(rows: list[dict[str, Any]], **options: Any) -> engine.Cut:
    return engine.build_cut([parse_record(r) for r in rows], tenant="demo",
                            **{"start": synthetic.START, **options})
