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


async def test_every_place_that_counts_active_grants_compares_moments(monkeypatch):
    import actions.agent.economic as economic
    from identity.profile import aggregator

    for module in (economic, aggregator):
        monkeypatch.setattr(module, "utc_now", lambda: NOW)
    repo = DelegationRepository()
    for ref, starts, ends in (
        ("started", "2026-12-22T10:30:00+02:00", None),                 # 08:30Z
        ("not-yet", "2026-12-22T08:30:00-02:00", None),                 # 10:30Z
        ("ended", "2026-01-01T00:00:00Z", "2026-12-22T10:30:00+02:00"),
        ("still-open", "2026-01-01T00:00:00Z", "2026-12-22T08:30:00-02:00"),
        ("bad-end", "2026-01-01T00:00:00Z", "whenever"),
    ):
        await repo.grant(ref, T, AGENT, f"to-{ref}", {}, starts_at=starts, ends_at=ends)
    profile = aggregator.Profile360Aggregator(delegation_repo=repo)
    counts = (await profile.summary(AGENT, T))["snapshot"]["counts"]
    assert (counts["delegations_granted"], counts["active_delegations_granted"]) == (5, 2)
    edges = {e["to"]: e["active"] for e in (await profile.relationships(AGENT, T))["items"] if e["type"] == "delegation"}
    assert {to for to, active in edges.items() if active} == {"to-started", "to-still-open"}
    views = economic.AgentEconomicViews(payment_intents=None, settlements=None, delegations=repo, identities=None)
    assert (await views.delegation_policy_view(AGENT, T))["granted_delegation_count"] == 2


@pytest.mark.parametrize("count", [200, 201])
async def test_the_profile_list_says_it_is_cut_short_only_when_it_is(count):
    from types import SimpleNamespace

    from identity.profile.routes import get_delegations

    repo = DelegationRepository()
    for i in range(count):
        await _grant(repo, f"g{i}")
    tenant = SimpleNamespace(tenant_id=T, require_permission=lambda _: None)
    request = SimpleNamespace(state=SimpleNamespace(tenant=tenant))

    async def read(user, role, active):
        return await get_delegations(user, request, role=role, active=active, repo=repo)

    active = await read(AGENT, "grantee", True)              # every page is read, so nothing is missing
    assert len(active["data"]["received"]) == active["meta"]["received"]["returned"] == count
    assert active["meta"]["received"]["truncated"] is active["meta"]["received"]["has_more"] is False
    for answer, side in ((await read(AGENT, "grantee", False), "received"), (await read("person-1", "grantor", True), "granted")):
        assert len(answer["data"][side]) == 200
        assert answer["meta"][side]["truncated"] is (count > 200)


async def test_the_second_check_sees_what_changed_since_the_first(monkeypatch):
    """Two readers of one process: what the first check found decides nothing for the second (WO-84)."""
    from actions.delegation import routes

    monkeypatch.setattr(routes, "_repo", None)
    checker = routes._get_repo()
    await _grant(checker, "ending", ends_at="2026-12-22T09:00:30+00:00")
    await _grant(checker, "coming", starts_at="2026-12-22T09:00:30+00:00")
    await _grant(checker, "revoked")
    assert await _active(checker) == {"ending", "revoked"}
    await DelegationRepository().revoke("revoked", "person-1")            # by another part of the system
    assert await _active(checker) == {"ending"}
    monkeypatch.setattr(repos, "utc_now", lambda: datetime(2026, 12, 22, 9, 0, 31, tzinfo=timezone.utc))
    assert await _active(checker) == {"coming"}


@pytest.mark.parametrize("field, value", [("starts_at", None), ("ends_at", "whenever"), ("starts_at", "soon")])
async def test_a_grant_whose_times_cannot_be_read_is_never_called_in_force(field, value):
    from actions.delegation.authority_boundary import grant_active_at

    grant = {"delegation_id": "g", "tenant_id": T, "grantee_entity_id": AGENT, "starts_at": "2026-01-01T00:00:00+00:00", field: value}
    assert grant_active_at(grant, NOW.isoformat()) is None
