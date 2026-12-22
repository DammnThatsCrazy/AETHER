"""Every recorded grant is read before an action is judged (R03, R04)."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

import repositories.repos as repos
from actions.delegation.engine import DelegationEngine
from repositories.repos import DelegationRepository, reset_in_memory_stores

pytestmark = pytest.mark.asyncio
T, AGENT = "tenant-grants", "agent-1"
NOW = datetime(2026, 12, 22, 9, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    reset_in_memory_stores()
    monkeypatch.setattr(repos, "utc_now", lambda: NOW)
    yield
    reset_in_memory_stores()


async def _grant(repo, ref, *, actions=("read",), starts_at="2026-01-01T00:00:00+00:00", ends_at=None):
    await repo.grant(ref, T, "person-1", AGENT, {"actions": list(actions)}, starts_at=starts_at, ends_at=ends_at)


async def _active(repo):
    return {g["delegation_id"] for g in await repo.active_for(AGENT, T)}


async def test_the_201st_grant_is_read_and_still_permits_the_action():
    repo = DelegationRepository()
    await _grant(repo, "oldest", actions=("purchase",))
    # The store lists newest first, so the oldest grant is the one a cap drops.
    repo._store["oldest"]["created_at"] = "2025-01-01T00:00:00+00:00"
    for i in range(200):
        await _grant(repo, f"g{i}")
    assert len(await repo.history_for(AGENT, T)) == 201
    decision = await DelegationEngine(repo, T).evaluate(AGENT, "purchase", "item:1")
    assert decision.allowed and decision.delegation_id == "oldest"


async def test_a_grant_repeated_across_pages_appears_once(monkeypatch):
    repo = DelegationRepository()
    rows = [{"delegation_id": f"g{i}", "tenant_id": T, "grantee_entity_id": AGENT,
             "starts_at": "2026-01-01T00:00:00+00:00"} for i in range(250)]

    async def shifted(filters, limit, offset=0):
        # A grant recorded between two reads moves every row down by one.
        return rows[max(0, offset - 1):][:limit]

    monkeypatch.setattr(repo, "find_many", shifted)
    refs = [g["delegation_id"] for g in await repo.history_for(AGENT, T)]
    assert refs == [f"g{i}" for i in range(250)]


async def test_times_are_compared_as_moments():
    repo = DelegationRepository()
    await _grant(repo, "started", starts_at="2026-12-22T10:30:00+02:00")      # 08:30Z
    await _grant(repo, "not-yet", starts_at="2026-12-22T08:30:00-02:00")      # 10:30Z
    await _grant(repo, "ended", ends_at="2026-12-22T10:30:00+02:00")
    await _grant(repo, "still-open", ends_at="2026-12-22T08:30:00-02:00")
    assert await _active(repo) == {"started", "still-open"}


async def test_an_unreadable_time_is_not_active():
    repo = DelegationRepository()
    await _grant(repo, "bad-end", ends_at="whenever")
    await _grant(repo, "bad-start", starts_at="soon")
    assert await _active(repo) == set()


async def test_revoked_and_expired_grants_stay_inactive():
    repo = DelegationRepository()
    await _grant(repo, "open")
    await _grant(repo, "expired", ends_at="2026-12-01T00:00:00+00:00")
    await _grant(repo, "revoked")
    await repo.revoke("revoked", "person-1")
    assert await _active(repo) == {"open"}
    assert len(await repo.history_for(AGENT, T)) == 3
