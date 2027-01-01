"""Typed repositories bind times sent as ISO text to timestamp columns as aware datetimes."""
from __future__ import annotations

import os
from datetime import datetime

import pytest
from repositories.account_deletion import AccountDeletionWorkflowRepository
from repositories.typed_repo import TypedTableRepository


class _Table(TypedTableRepository):
    table_name = "example"
    columns = ("id", "status", "executed_at", "valid_until")
    instant_columns = frozenset({"valid_until"})


def bind(column: str, value):
    return _Table()._bind(column, value)


@pytest.mark.parametrize("column", ["executed_at", "valid_until"])
@pytest.mark.parametrize("raw", ["2026-11-20T10:00:00+00:00", "2026-11-20T10:00:00Z"])
def test_iso_text_for_a_timestamp_column_becomes_an_aware_datetime(column, raw):
    value = bind(column, raw)
    assert isinstance(value, datetime) and value.tzinfo is not None


def test_other_columns_and_unparseable_values_pass_through():
    assert bind("status", "2026-11-20T10:00:00Z") == "2026-11-20T10:00:00Z"
    assert bind("executed_at", "not a time") == "not a time"
    assert bind("executed_at", None) is None
    moment = datetime(2026, 11, 20)
    assert bind("executed_at", moment) is moment


def test_the_deletion_window_is_bound_as_a_time():
    assert "recovery_until" in AccountDeletionWorkflowRepository.instant_columns


@pytest.mark.skipif(not os.getenv("PAGING_TEST_DSN"), reason="needs a migrated Postgres")
async def test_every_typed_repository_declares_the_column_types_postgres_has():
    """A time or JSON column declared wrongly only fails on a real insert, so compare them all."""
    import importlib
    import subprocess
    from pathlib import Path

    import asyncpg

    root = Path(__file__).resolve().parents[2]
    sources = subprocess.run(
        ["git", "grep", "-l", "TypedTableRepository", "--", "*.py", ":!tests"],
        cwd=root, capture_output=True, text=True, check=True).stdout.split()
    for source in sources:
        importlib.import_module(source.removesuffix(".py").replace("/", "."))

    def subclasses(cls):
        for sub in cls.__subclasses__():
            yield sub
            yield from subclasses(sub)

    connection = await asyncpg.connect(os.environ["PAGING_TEST_DSN"])
    try:
        types: dict[str, dict[str, str]] = {}
        for row in await connection.fetch(
            "SELECT table_name, column_name, data_type FROM information_schema.columns WHERE table_schema = 'public'"):
            types.setdefault(row["table_name"], {})[row["column_name"]] = row["data_type"]
    finally:
        await connection.close()
    wrong, checked = [], 0
    for repo in {r for r in subclasses(TypedTableRepository) if r.table_name in types}:
        checked += 1
        for column in repo.columns:
            kind = types[repo.table_name].get(column)
            is_time = "timestamp" in (kind or "") or kind == "date"
            bound = (column.endswith("_at") and column not in repo.text_instant_columns) or column in repo.instant_columns
            if kind is None or is_time != bound or (kind == "jsonb") != (column in repo.jsonb_columns):
                wrong.append((repo.table_name, column, kind))
    assert checked > 50 and wrong == []
