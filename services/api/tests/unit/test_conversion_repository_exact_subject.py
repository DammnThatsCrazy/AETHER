"""Exact tenant/account and tenant/agent reads of canonical conversions."""

from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))
os.environ.setdefault("AETHER_ENV", "local")

from journeys.measurement.repositories import conversion_repo  # noqa: E402


@pytest.mark.asyncio
async def test_exact_account_and_agent_conversion_reads_keep_tenant_and_time_scope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def no_pool(_self: conversion_repo.ConversionRepository) -> None:
        return None

    monkeypatch.setattr(conversion_repo.ConversionRepository, "_pool", no_pool)
    monkeypatch.setattr(
        conversion_repo,
        "_local_store",
        {
            "first": {
                "tenant_id": "tenant-a",
                "conversion_id": "conversion-1",
                "account_id": "account-1",
                "agent_id": "agent-1",
                "occurred_at": "2026-10-01T10:00:00Z",
            },
            "second": {
                "tenant_id": "tenant-a",
                "conversion_id": "conversion-2",
                "account_id": "account-1",
                "agent_id": "agent-2",
                "occurred_at": "2026-10-02T10:00:00Z",
            },
            "other-account": {
                "tenant_id": "tenant-a",
                "conversion_id": "conversion-3",
                "account_id": "account-2",
                "agent_id": "agent-1",
                "occurred_at": "2026-10-03T10:00:00Z",
            },
            "other-tenant": {
                "tenant_id": "tenant-b",
                "conversion_id": "conversion-4",
                "account_id": "account-1",
                "agent_id": "agent-1",
                "occurred_at": "2026-10-04T10:00:00Z",
            },
        },
    )
    repository = conversion_repo.ConversionRepository()

    account_rows = await repository.list_by_account("tenant-a", "account-1", limit=3)
    agent_rows = await repository.list_by_agent("tenant-a", "agent-1", limit=3)
    bounded_rows = await repository.list_by_account(
        "tenant-a",
        "account-1",
        after_occurred=datetime(2026, 10, 1, 12, tzinfo=timezone.utc),
        limit=3,
    )

    assert [row["conversion_id"] for row in account_rows] == ["conversion-1", "conversion-2"]
    assert [row["conversion_id"] for row in agent_rows] == ["conversion-1", "conversion-3"]
    assert [row["conversion_id"] for row in bounded_rows] == ["conversion-2"]
    assert [row["conversion_id"] for row in await repository.list_by_account("tenant-a", "account-1", limit=1)] == [
        "conversion-1"
    ]


@pytest.mark.asyncio
async def test_exact_subject_conversion_read_rejects_unscoped_inputs() -> None:
    repository = conversion_repo.ConversionRepository()
    with pytest.raises(ValueError, match="tenant, subject and positive limit"):
        await repository.list_by_account("", "account-1")
    with pytest.raises(ValueError, match="tenant, subject and positive limit"):
        await repository.list_by_agent("tenant-a", "", limit=1)


@pytest.mark.asyncio
async def test_exact_subject_conversion_postgres_query_filters_before_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[tuple[str, tuple[object, ...]]] = []

    class Connection:
        async def fetch(self, sql: str, *params: object) -> list[dict[str, object]]:
            captured.append((sql, params))
            return []

    class Acquire:
        async def __aenter__(self) -> Connection:
            return Connection()

        async def __aexit__(self, *_args: object) -> None:
            return None

    class Pool:
        def acquire(self) -> Acquire:
            return Acquire()

    async def pool(_self: conversion_repo.ConversionRepository) -> Pool:
        return Pool()

    monkeypatch.setattr(conversion_repo.ConversionRepository, "_pool", pool)
    repository = conversion_repo.ConversionRepository()
    after = datetime(2026, 10, 1, tzinfo=timezone.utc)
    before = datetime(2026, 10, 3, tzinfo=timezone.utc)

    await repository.list_by_account(
        "tenant-a", "account-1", after_occurred=after, before_occurred=before, limit=8
    )
    await repository.list_by_agent("tenant-a", "agent-1", limit=4)

    account_sql, account_params = captured[0]
    assert "tenant_id = $1 AND account_id = $2" in account_sql
    assert "occurred_at > $3 AND occurred_at < $4" in account_sql
    assert "LIMIT $5" in account_sql
    assert account_params == ("tenant-a", "account-1", after, before, 8)
    agent_sql, agent_params = captured[1]
    assert "tenant_id = $1 AND agent_id = $2" in agent_sql
    assert "LIMIT $3" in agent_sql
    assert agent_params == ("tenant-a", "agent-1", 4)


def test_postgres_merge_moves_ownership_with_the_winning_source() -> None:
    """A provider-confirmed order that wins the merge carries the canonical buyer."""
    sql = " ".join(conversion_repo._UPSERT_SQL.split())
    assert (
        f"profile_id = CASE WHEN ({' '.join(conversion_repo._SQL_EXCLUDED_WINS.split())}) "
        "AND EXCLUDED.profile_id IS NOT NULL "
        "AND canonical_conversions.conversion_status <> 'privacy_tombstoned' "
        "THEN EXCLUDED.profile_id ELSE canonical_conversions.profile_id END"
    ) in sql


async def test_local_merge_keeps_the_owner_when_the_winner_names_none(monkeypatch) -> None:
    async def no_pool(_self):
        return None

    monkeypatch.setattr(conversion_repo.ConversionRepository, "_pool", no_pool)
    monkeypatch.setattr(conversion_repo, "_local_store", {})
    repo = conversion_repo.ConversionRepository()
    base = {"tenant_id": "tenant-a", "conversion_type": "purchase", "deduplication_key": "k-1",
            "occurred_at": "2026-10-01T10:00:00Z", "currency": "USD", "gross_value": "10"}
    await repo.upsert({**base, "conversion_id": "c-1", "profile_id": "person-1", "authority_rank": 50})
    await repo.upsert({**base, "conversion_id": "c-2", "profile_id": None, "authority_rank": 90})
    (row,) = conversion_repo._local_store.values()
    assert row["profile_id"] == "person-1" and row["authority_rank"] == 90


def test_postgres_merge_restores_eligibility_with_the_winning_source() -> None:
    """A reconfirmed purchase is attributable again; a tombstoned row never is."""
    sql = " ".join(conversion_repo._UPSERT_SQL.split())
    assert (
        f"attribution_eligible = CASE WHEN ({' '.join(conversion_repo._SQL_EXCLUDED_WINS.split())}) "
        "AND canonical_conversions.conversion_status <> 'privacy_tombstoned' "
        "THEN EXCLUDED.attribution_eligible ELSE canonical_conversions.attribution_eligible END"
    ) in sql


async def test_local_merge_never_revives_a_tombstoned_row(monkeypatch) -> None:
    async def no_pool(_self):
        return None

    monkeypatch.setattr(conversion_repo.ConversionRepository, "_pool", no_pool)
    monkeypatch.setattr(conversion_repo, "_local_store", {})
    repo = conversion_repo.ConversionRepository()
    base = {"tenant_id": "tenant-a", "conversion_type": "purchase", "deduplication_key": "k-1",
            "occurred_at": "2026-10-01T10:00:00Z", "currency": "USD", "gross_value": "10"}
    await repo.upsert({**base, "conversion_id": "c-1", "profile_id": "person-1", "authority_rank": 50})
    (row,) = conversion_repo._local_store.values()
    row.update(conversion_status="privacy_tombstoned", attribution_eligible=False, profile_id=None)
    await repo.upsert({**base, "conversion_id": "c-2", "profile_id": None, "authority_rank": 90})
    (row,) = conversion_repo._local_store.values()
    assert row["attribution_eligible"] is False


def test_postgres_merge_keeps_a_tombstone_terminal() -> None:
    """Replaying a winning record never lifts the tombstone or refills the erased profile."""
    sql = " ".join(conversion_repo._UPSERT_SQL.split())
    wins = " ".join(conversion_repo._SQL_EXCLUDED_WINS.split())
    assert (
        f"conversion_status = CASE WHEN ({wins}) "
        "AND canonical_conversions.conversion_status <> 'privacy_tombstoned' "
        "THEN EXCLUDED.conversion_status ELSE canonical_conversions.conversion_status END"
    ) in sql
    assert (
        f"profile_id = CASE WHEN ({wins}) AND EXCLUDED.profile_id IS NOT NULL "
        "AND canonical_conversions.conversion_status <> 'privacy_tombstoned' "
        "THEN EXCLUDED.profile_id ELSE canonical_conversions.profile_id END"
    ) in sql
    assert sql.count("conversion_status = CASE") == 1


async def test_local_repeated_replay_never_undoes_privacy_erasure(monkeypatch) -> None:
    async def no_pool(_self):
        return None

    monkeypatch.setattr(conversion_repo.ConversionRepository, "_pool", no_pool)
    monkeypatch.setattr(conversion_repo, "_local_store", {})
    repo = conversion_repo.ConversionRepository()
    base = {"tenant_id": "tenant-a", "conversion_type": "purchase", "deduplication_key": "k-1",
            "occurred_at": "2026-10-01T10:00:00Z", "currency": "USD", "gross_value": "10",
            "conversion_status": "confirmed"}
    await repo.upsert({**base, "conversion_id": "c-1", "profile_id": "person-1", "authority_rank": 50})
    assert await repo.tombstone_for_profile("tenant-a", "person-1") == 1
    for attempt in range(2):
        await repo.upsert({**base, "conversion_id": f"c-r{attempt}", "profile_id": "person-1",
                           "account_id": "acct-1", "attribution_eligible": True, "authority_rank": 90})
    (row,) = conversion_repo._local_store.values()
    assert row["conversion_status"] == "privacy_tombstoned"
    assert row["attribution_eligible"] is False
    assert row["profile_id"] is None and row["account_id"] is None
