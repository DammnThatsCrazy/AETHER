"""WO-15 identity policy input: identities on surfaces the tenant has not linked stay apart."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from repositories.repos import reset_in_memory_stores
from identity.identity.audit import IdentityAuditWriter
from identity.identity.conflicts import IdentityConflictManager
from identity.identity.graph_writer import IdentityGraphWriter
from identity.identity.metrics import IdentityMetrics
from identity.identity.models import MergeDecision
from identity.identity.repository import IdentityResolutionRepository
from identity.identity.resolver import IdentityResolutionService
from identity.identity.schemas import IdentityResolveRequest
from ingestion.ingestion.batch import BaseEvent
from ingestion.ingestion.validation import build_normalized_payload
from tenancy.surfaces import identity_gate
from tenancy.surfaces.identity_gate import RESTRICTED_REASON_CODE, apply_gate
from tenancy.surfaces.registry import SurfaceRegistry

TENANT = "tenant_surface_gate"
T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)
CONSENT = {"analytics": True, "marketing": False, "personalization": False, "web3": False,
           "agent": False, "commerce": False, "updatedAt": "2026-12-01T09:00:00Z", "policyVersion": "2026-09"}


def _registry(tenant=TENANT) -> SurfaceRegistry:
    registry = SurfaceRegistry(tenant)
    for site in ("us.example.com", "eu.example.com", "app.example.com"):
        registry, sid = registry.propose("sdk_key", site, kind="web_storefront", environment="live",
                                         observed_at=T0)
        registry = registry.confirm(sid)
    return registry


US, EU, APP = "ts_us_example_com", "ts_eu_example_com", "ts_app_example_com"


# -- The gate rule ------------------------------------------------------------


def test_same_surface_and_unknown_surfaces_are_kept():
    result = apply_gate(_registry(), US, ["e1", "e2"], {"e1": [US]})
    assert result.kept == ["e1", "e2"] and not result.restricted
    assert result.ledger()["policy_result"] == "allowed"


def test_an_unlinked_pair_drops_the_candidate_and_records_the_ledger():
    registry = _registry()
    result = apply_gate(registry, US, ["e1"], {"e1": [EU]})
    assert result.kept == [] and result.dropped == ["e1"]
    ledger = result.ledger()
    assert ledger["policy_result"] == "blocked" and ledger["outcome"] == "restricted"
    assert ledger["tenant_surface_ids"] == sorted([EU, US])
    assert ledger["policy_version"] == registry.policy.policy_version
    assert EU in ledger["restricted_reason"] and US in ledger["restricted_reason"]
    assert set(ledger) >= {"tenant_surface_ids", "policy_result", "policy_version",
                           "supersedes_decision_id", "restricted_reason"}


def test_links_are_never_implied_through_a_third_surface():
    registry = _registry().allow_pair(US, EU, ["identity_link"]).allow_pair(US, APP, ["identity_link"])
    result = apply_gate(registry, US, ["eu_person", "app_person"], {"eu_person": [EU], "app_person": [APP]})
    # EU is kept first; APP would then join EU with APP, which was never allowed.
    assert result.kept == ["eu_person"] and result.dropped == ["app_person"]
    assert (APP, EU) in [tuple(sorted(p)) for p in result.blocked_pairs]


def test_an_entity_spanning_two_surfaces_needs_both_pairs():
    registry = _registry().allow_pair(US, EU, ["identity_link"])
    result = apply_gate(registry, US, ["e1"], {"e1": [EU, APP]})
    assert result.dropped == ["e1"]


def test_only_identity_link_counts():
    registry = _registry().allow_pair(US, EU, ["journey", "export"])
    assert apply_gate(registry, US, ["e1"], {"e1": [EU]}).dropped == ["e1"]


def test_a_merged_surface_resolves_to_its_target():
    registry = _registry().merge(EU, US)
    assert apply_gate(registry, US, ["e1"], {"e1": [EU]}).kept == ["e1"]


# -- Through the resolver -----------------------------------------------------


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    reset_in_memory_stores()
    monkeypatch.delenv("AETHER_IDENTITY_STRONG_AUTOLINK", raising=False)
    yield
    reset_in_memory_stores()


def _resolver() -> IdentityResolutionService:
    repo = IdentityResolutionRepository()
    metrics = IdentityMetrics()
    return IdentityResolutionService(repo=repo, graph_writer=IdentityGraphWriter(repo, metrics),
                                     audit_writer=IdentityAuditWriter(repo),
                                     conflict_manager=IdentityConflictManager(repo), metrics=metrics)


def _identify(event_id, anonymous_id, user_id, email, surface):
    sdk_event = BaseEvent(
        id=event_id, type="identify", timestamp="2026-12-01T10:00:00Z", sessionId=f"s_{event_id}",
        anonymousId=anonymous_id, userId=user_id,
        properties={"userId": user_id, "traits": {"email": email}},
        context={"library": {"name": "@olympuslabs/aether-web", "version": "9.1.0"}, "consent": CONSENT,
                 "device": {"type": "desktop"}},
    )
    normalized = build_normalized_payload(sdk_event, TENANT, "batch_1", "2026-12-01T10:00:01Z")
    context = dict(normalized.get("context") or {})
    if surface:
        context["tenant_surface"] = {"id": surface, "status": "resolved", "rule": "sdk_key",
                                     "mapping_version": "map-test"}
    return IdentityResolveRequest(
        event_id=normalized["event_id"], tenant_id=TENANT, user_id=normalized.get("user_id"),
        anonymous_id=normalized.get("anonymous_id"), session_id=normalized.get("session_id"),
        properties=normalized.get("properties") or {}, context=context,
    ).model_dump()


def _use_registry(monkeypatch, registry):
    async def load(tenant_id):
        return registry

    monkeypatch.setattr(identity_gate, "registry_for_ingestion", load)


async def _evidence(resolver, entity_id):
    return await resolver._decision_evidence.list_for_entity(TENANT, entity_id)


@pytest.mark.asyncio
async def test_same_email_on_unlinked_surfaces_stays_two_people(monkeypatch):
    _use_registry(monkeypatch, _registry())
    resolver = _resolver()
    us = await resolver.resolve_event(_identify("e1", "anon_us", "u_us", "jane@example.com", US), TENANT)
    eu = await resolver.resolve_event(_identify("e2", "anon_eu", "u_eu", "jane@example.com", EU), TENANT)

    assert eu.canonical_entity_id != us.canonical_entity_id
    assert RESTRICTED_REASON_CODE in eu.reason_codes
    assert eu.decision != MergeDecision.MERGE
    rows = await _evidence(resolver, eu.canonical_entity_id)
    ledger = rows[-1]["tenant_surface"]
    assert ledger["policy_result"] == "blocked" and ledger["outcome"] == "restricted"
    assert us.canonical_entity_id in ledger["dropped_entity_ids"]
    surfaces = await identity_gate.EntitySurfaceRepository().surfaces_for(
        TENANT, [us.canonical_entity_id, eu.canonical_entity_id])
    assert surfaces == {us.canonical_entity_id: [US], eu.canonical_entity_id: [EU]}


@pytest.mark.asyncio
async def test_an_allowed_pair_lets_the_resolver_see_the_candidate(monkeypatch):
    _use_registry(monkeypatch, _registry().allow_pair(US, EU, ["identity_link"]))
    resolver = _resolver()
    us = await resolver.resolve_event(_identify("e1", "anon_us", "u_us", "jane@example.com", US), TENANT)
    eu = await resolver.resolve_event(_identify("e2", "anon_eu", "u_eu", "jane@example.com", EU), TENANT)

    assert RESTRICTED_REASON_CODE not in eu.reason_codes
    rows = await _evidence(resolver, eu.canonical_entity_id)
    assert rows[-1]["tenant_surface"]["policy_result"] == "allowed"
    # The email match reached the US person: the surface gate did not hide it.
    # (The merge policy's own veto on conflicting user IDs then decides.)
    assert "same_email_hash" in eu.reason_codes


@pytest.mark.asyncio
async def test_without_the_feature_or_a_surface_nothing_changes(monkeypatch):
    async def off(tenant_id):
        return None

    monkeypatch.setattr(identity_gate, "registry_for_ingestion", off)
    resolver = _resolver()
    await resolver.resolve_event(_identify("e1", "anon_us", "u_us", "jane@example.com", US), TENANT)
    eu = await resolver.resolve_event(_identify("e2", "anon_eu", "u_eu", "jane@example.com", EU), TENANT)
    assert RESTRICTED_REASON_CODE not in eu.reason_codes
    rows = await _evidence(resolver, eu.canonical_entity_id)
    assert "tenant_surface" not in rows[-1]


@pytest.mark.asyncio
async def test_erasing_an_entity_removes_its_surface_index_and_nothing_else():
    repo = identity_gate.EntitySurfaceRepository()
    await repo.add(TENANT, "ent_erased", US)
    await repo.add(TENANT, "ent_kept", EU)
    await repo.add("other_tenant", "ent_erased", US)

    assert await repo.delete_for_tenant_where(TENANT, "canonical_entity_id", ["ent_erased"]) == 1
    assert await repo.surfaces_for(TENANT, ["ent_erased", "ent_kept"]) == {"ent_kept": [EU]}
    assert await repo.surfaces_for("other_tenant", ["ent_erased"]) == {"ent_erased": [US]}


# -- The surface index stays complete (Codex review on PR 918) -----------------


@pytest.mark.asyncio
async def test_concurrent_additions_both_survive():
    import asyncio

    repo = identity_gate.EntitySurfaceRepository()
    await asyncio.gather(repo.add(TENANT, "ent_race", US), repo.add(TENANT, "ent_race", EU))
    assert sorted((await repo.surfaces_for(TENANT, ["ent_race"]))["ent_race"]) == sorted([US, EU])


@pytest.mark.asyncio
async def test_the_index_is_never_truncated():
    repo = identity_gate.EntitySurfaceRepository()
    ids = [f"ts_s{i:03d}" for i in range(75)]
    for sid in ids:
        await repo.add(TENANT, "ent_wide", sid)
    assert sorted((await repo.surfaces_for(TENANT, ["ent_wide"]))["ent_wide"]) == ids


@pytest.mark.asyncio
async def test_a_merge_folds_the_merged_entitys_surfaces_into_the_survivor():
    # S1-S2 and S1-S3 are allowed, S2-S3 is not. After e_s2 merges into e_s1, an
    # S3 event must not join the survivor: the gate has to see S2 on it.
    registry = _registry().allow_pair(US, EU, ["identity_link"]).allow_pair(US, APP, ["identity_link"])
    repo = identity_gate.EntitySurfaceRepository()
    await repo.add(TENANT, "e_s1", US)
    await repo.add(TENANT, "e_s2", EU)
    await identity_gate.merge_entity_surfaces(TENANT, "e_s1", ["e_s2"], entity_surfaces=repo)
    spans = await repo.surfaces_for(TENANT, ["e_s1"])
    assert sorted(spans["e_s1"]) == sorted([US, EU])
    result = apply_gate(registry, APP, ["e_s1"], spans)
    assert result.dropped == ["e_s1"]
    assert result.blocked_pairs == [tuple(sorted((APP, EU)))]


@pytest.mark.asyncio
async def test_an_operator_merge_folds_surfaces_too(monkeypatch):
    _use_registry(monkeypatch, _registry().allow_pair(US, EU, ["identity_link"]))
    resolver = _resolver()
    us = await resolver.resolve_event(_identify("e1", "anon_us", "u_us", "jane@example.com", US), TENANT)
    eu = await resolver.resolve_event(_identify("e2", "anon_eu", "u_eu", "joe@example.com", EU), TENANT)
    assert us.canonical_entity_id != eu.canonical_entity_id
    await resolver.operator_merge(TENANT, us.canonical_entity_id, eu.canonical_entity_id, actor_id="op-1")
    spans = await identity_gate.EntitySurfaceRepository().surfaces_for(TENANT, [us.canonical_entity_id])
    assert sorted(spans[us.canonical_entity_id]) == sorted([US, EU])


# -- The check and the record are one step (Codex review on PR 918) ------------


class _StaleSnapshot(identity_gate.EntitySurfaceRepository):
    """Answers the gate's snapshot read with what it saw before a concurrent
    event recorded its surface: the race window between check and write."""

    def __init__(self, stale: dict[str, list[str]]) -> None:
        super().__init__()
        self.stale = stale

    async def surfaces_for(self, tenant_id, entity_ids, *, include_reserved=False):
        return {e: list(self.stale[e]) for e in entity_ids if e in self.stale}


def _event(surface):
    return {"context": {"tenant_surface": {"id": surface}}}


@pytest.mark.asyncio
async def test_two_events_on_blocked_surfaces_cannot_both_join_one_entity():
    # US-EU and US-APP are allowed, EU-APP is not. The entity is on US.
    registry = _registry().allow_pair(US, EU, ["identity_link"]).allow_pair(US, APP, ["identity_link"])
    repo = identity_gate.EntitySurfaceRepository()
    await repo.add(TENANT, "e_us", US)

    eu = await identity_gate.gate_candidates(TENANT, _event(EU), ["e_us"], entity_surfaces=repo,
                                             registry=registry)
    assert eu.kept == ["e_us"]
    await eu.release()  # the EU resolution committed; its join lease ends
    # The APP event read its snapshot before the EU event recorded EU.
    app = await identity_gate.gate_candidates(TENANT, _event(APP), ["e_us"],
                                              entity_surfaces=_StaleSnapshot({"e_us": [US]}),
                                              registry=registry)
    assert app.kept == [] and app.dropped == ["e_us"]
    assert app.blocked_pairs == [tuple(sorted((APP, EU)))]
    assert app.ledger()["outcome"] == "restricted"
    assert sorted((await repo.surfaces_for(TENANT, ["e_us"], include_reserved=True))["e_us"]) == sorted([US, EU])
    # EU is a policy reservation, not activity: the entity was only seen on US.
    assert (await repo.surfaces_for(TENANT, ["e_us"]))["e_us"] == [US]


@pytest.mark.asyncio
async def test_a_surface_added_to_one_candidate_is_checked_against_the_others():
    # The event on APP joins e_us (US) and e_eu (EU); every pair among APP, US
    # and EU is allowed. Meanwhile e_eu gained a fourth surface that US may not
    # be linked with, so joining both would put US and that surface together.
    registry = _registry()
    registry, other = registry.propose("sdk_key", "other.example.com", kind="web_storefront",
                                       environment="live", observed_at=T0)
    registry = registry.confirm(other)
    for a, b in ((US, EU), (US, APP), (EU, APP), (EU, other), (APP, other)):
        registry = registry.allow_pair(a, b, ["identity_link"])
    repo = identity_gate.EntitySurfaceRepository()
    await repo.add(TENANT, "e_us", US)
    await repo.add_many(TENANT, "e_eu", [EU, other])

    result = await identity_gate.gate_candidates(
        TENANT, _event(APP), ["e_us", "e_eu"],
        entity_surfaces=_StaleSnapshot({"e_us": [US], "e_eu": [EU]}), registry=registry)
    assert result.kept == ["e_us"] and result.dropped == ["e_eu"]
    assert result.blocked_pairs == [tuple(sorted((US, other)))]


@pytest.mark.asyncio
async def test_a_first_surface_is_recorded_when_the_entity_has_none():
    registry = _registry()
    repo = identity_gate.EntitySurfaceRepository()
    result = await identity_gate.gate_candidates(TENANT, _event(US), ["e_new"], entity_surfaces=repo,
                                                 registry=registry)
    assert result.kept == ["e_new"]
    assert await repo.surfaces_for(TENANT, ["e_new"], include_reserved=True) == {"e_new": [US]}
    assert await repo.surfaces_for(TENANT, ["e_new"]) == {"e_new": []}


@pytest.mark.asyncio
async def test_a_reservation_never_makes_an_unmerged_entity_qualify_for_a_surface():
    # Separate US-only and EU-only entities, US-EU allowed for identity_link,
    # and the resolver then does not merge them (Codex review on PR 918).
    from identity.population.resolvers import tenant_surface_resolver

    registry = _registry().allow_pair(US, EU, ["identity_link"])
    repo = identity_gate.EntitySurfaceRepository()
    await repo.add(TENANT, "e_us", US)
    await repo.add(TENANT, "e_eu", EU)
    result = await identity_gate.gate_candidates(TENANT, _event(US), ["e_us", "e_eu"], entity_surfaces=repo,
                                                 registry=registry)
    assert result.kept == ["e_us", "e_eu"]

    async def loader(_tenant):
        return registry

    class _Predicate:
        tenant_surface_ids = (EU,)
        match = "any"

    resolve = tenant_surface_resolver(registry_loader=loader, index=repo)
    outcomes = await resolve(TENANT, _Predicate(), ["e_us", "e_eu"])
    assert outcomes["e_us"].matched is False and outcomes["e_eu"].matched is True
    # The gate still sees the reservation, so a surface blocked with EU cannot join e_us.
    assert sorted((await repo.surfaces_for(TENANT, ["e_us"], include_reserved=True))["e_us"]) == sorted([US, EU])


@pytest.mark.asyncio
async def test_a_merge_folds_reservations_as_reservations_and_activity_as_activity():
    repo = identity_gate.EntitySurfaceRepository()
    await repo.add(TENANT, "survivor", US)
    await repo.add(TENANT, "fragment", APP)
    await repo.add_many(TENANT, "fragment", [EU], field=identity_gate.RESERVED_FIELD)
    await identity_gate.merge_entity_surfaces(TENANT, "survivor", ["survivor", "fragment"], entity_surfaces=repo)
    assert sorted((await repo.surfaces_for(TENANT, ["survivor"]))["survivor"]) == sorted([US, APP])
    assert sorted((await repo.surfaces_for(TENANT, ["survivor"], include_reserved=True))["survivor"]) == sorted(
        [US, APP, EU])
    with pytest.raises(ValueError):
        await repo.add_many(TENANT, "survivor", [EU], field="other")


PG_URL = __import__("os").getenv("IDENTITY_GATE_TEST_DATABASE_URL")


class _InterleavingPool:
    """Runs ``before_write`` just before the next UPDATE, so another reservation
    lands between this one's read and its compare-and-set."""

    def __init__(self, pool, before_write):
        self._pool = pool
        self.before_write = before_write

    def __getattr__(self, name):
        return getattr(self._pool, name)

    async def fetchval(self, query, *args):
        if self.before_write is not None and query.lstrip().startswith("UPDATE"):
            hook, self.before_write = self.before_write, None
            await hook()
        return await self._pool.fetchval(query, *args)


@pytest.mark.asyncio
async def test_on_postgres_the_losing_reservation_rereads_and_fails_closed():
    if not PG_URL:
        pytest.skip("IDENTITY_GATE_TEST_DATABASE_URL not set")
    asyncpg = pytest.importorskip("asyncpg")
    try:
        pool = await asyncpg.create_pool(PG_URL, min_size=1, max_size=3)
    except Exception as exc:  # pragma: no cover - environment
        pytest.skip(f"postgres unavailable: {exc}")
    tenant = f"{TENANT}_pg_{__import__('uuid').uuid4().hex[:8]}"
    registry = _registry(tenant).allow_pair(US, EU, ["identity_link"]).allow_pair(US, APP, ["identity_link"])
    try:
        winner = identity_gate.EntitySurfaceRepository()
        winner._pool = pool
        await winner.add(tenant, "e_us", US)

        def allowed_with(surface):
            return lambda current: all(o == surface or identity_gate.pair_allowed(registry, surface, o)
                                       for o in current)

        async def eu_lands_first():
            assert await winner.reserve_if_compatible(tenant, "e_us", [EU], allowed_with(EU))

        loser = identity_gate.EntitySurfaceRepository()
        loser._pool = _InterleavingPool(pool, eu_lands_first)
        loser._table_ensured = True
        assert not await loser.reserve_if_compatible(tenant, "e_us", [APP], allowed_with(APP))
        assert sorted((await winner.surfaces_for(tenant, ["e_us"], include_reserved=True))["e_us"]) == sorted([US, EU])
        assert (await winner.surfaces_for(tenant, ["e_us"]))["e_us"] == [US]  # activity untouched
        # A compatible reservation that loses a race retries and succeeds.
        await winner.add(tenant, "e_two", US)
        other = identity_gate.EntitySurfaceRepository()
        other._pool = _InterleavingPool(pool, lambda: winner.add(tenant, "e_two", APP))
        other._table_ensured = True
        checked = []
        assert await other.reserve_if_compatible(tenant, "e_two", [EU], lambda cur: checked.append(sorted(cur)) or True)
        assert checked == [[US], sorted([US, APP])]  # re-read after the lost compare-and-set
        assert sorted((await winner.surfaces_for(tenant, ["e_two"], include_reserved=True))["e_two"]) == sorted(
            [US, EU, APP])
        assert sorted((await winner.surfaces_for(tenant, ["e_two"]))["e_two"]) == sorted([US, APP])
        # A reservation on an entity with no row seeds reservations only.
        assert await winner.reserve_if_compatible(tenant, "e_three", [EU], lambda cur: True)
        assert await winner.surfaces_for(tenant, ["e_three"]) == {"e_three": []}
        assert await winner.surfaces_for(tenant, ["e_three"], include_reserved=True) == {"e_three": [EU]}
        # Activity written after a reservation is seen by the compare-and-set.
        await winner.add(tenant, "e_three", APP)
        assert sorted((await winner.surfaces_for(tenant, ["e_three"], include_reserved=True))["e_three"]) == sorted(
            [EU, APP])
    finally:
        await pool.execute("DELETE FROM identity_entity_surfaces WHERE tenant_id = $1", tenant)
        await pool.close()


# -- The whole candidate set is serialized through the merge ---------------


@pytest.mark.asyncio
async def test_concurrent_additions_to_two_candidates_cannot_meet_in_one_merge(monkeypatch):
    # US-EU and US-APP are allowed, EU-APP is not. Two candidates are on US
    # alone. While the US event that joins both has not committed its merge,
    # an EU event resolving to the first and an APP event resolving to the
    # second must not land, or the merge would put EU and APP in one identity.
    monkeypatch.setattr(identity_gate, "LEASE_WAIT_ATTEMPTS", 2)
    registry = _registry().allow_pair(US, EU, ["identity_link"]).allow_pair(US, APP, ["identity_link"])
    repo = identity_gate.EntitySurfaceRepository()
    await repo.add(TENANT, "c1", US)
    await repo.add(TENANT, "c2", US)

    joining = await identity_gate.gate_candidates(TENANT, _event(US), ["c1", "c2"], entity_surfaces=repo,
                                                  registry=registry)
    assert joining.kept == ["c1", "c2"]
    eu = await identity_gate.gate_candidates(TENANT, _event(EU), ["c1"], entity_surfaces=repo,
                                             registry=registry)
    app = await identity_gate.gate_candidates(TENANT, _event(APP), ["c2"], entity_surfaces=repo,
                                              registry=registry)
    assert eu.kept == [] and eu.dropped == ["c1"] and eu.contended == ["c1"]
    assert app.kept == [] and app.dropped == ["c2"] and app.contended == ["c2"]
    assert app.ledger()["outcome"] == "restricted"
    assert "concurrent resolution" in app.ledger()["restricted_reason"]
    spans = await repo.surfaces_for(TENANT, ["c1", "c2"], include_reserved=True)
    assert spans == {"c1": [US], "c2": [US]}

    # The merge commits and the leases end; the merged identity is checked as one.
    await identity_gate.merge_entity_surfaces(TENANT, "c1", ["c1", "c2"], entity_surfaces=repo)
    await joining.release()
    eu = await identity_gate.gate_candidates(TENANT, _event(EU), ["c1"], entity_surfaces=repo,
                                             registry=registry)
    await eu.release()
    assert eu.kept == ["c1"]
    app = await identity_gate.gate_candidates(TENANT, _event(APP), ["c1"], entity_surfaces=repo,
                                              registry=registry)
    assert app.kept == [] and app.blocked_pairs == [tuple(sorted((APP, EU)))]
    # A resolution that still names the merged fragment does not join it.
    stale = await identity_gate.gate_candidates(TENANT, _event(APP), ["c2"], entity_surfaces=repo,
                                                registry=registry)
    assert stale.kept == [] and stale.contended == ["c2"]


@pytest.mark.asyncio
async def test_a_waiting_resolution_proceeds_once_the_merge_commits():
    import asyncio

    registry = _registry().allow_pair(US, EU, ["identity_link"]).allow_pair(US, APP, ["identity_link"])
    repo = identity_gate.EntitySurfaceRepository()
    await repo.add(TENANT, "w1", US)
    await repo.add(TENANT, "w2", US)
    await repo.add(TENANT, "w3", US)
    leased = asyncio.Event()

    async def joining():
        async with identity_gate.join_lease_scope():
            result = await identity_gate.gate_candidates(TENANT, _event(US), ["w1", "w2"],
                                                         entity_surfaces=repo, registry=registry)
            assert result.kept == ["w1", "w2"]
            leased.set()
            await asyncio.sleep(0.05)
            await identity_gate.merge_entity_surfaces(TENANT, "w1", ["w1", "w2"], entity_surfaces=repo)

    async def eu_event():
        await leased.wait()
        return await identity_gate.gate_candidates(TENANT, _event(EU), ["w1", "w3"],
                                                   entity_surfaces=repo, registry=registry)

    _, eu = await asyncio.gather(joining(), eu_event())
    await eu.release()
    assert eu.kept == ["w1", "w3"]  # waited for the lease, then joined the merged identity
    assert sorted((await repo.surfaces_for(TENANT, ["w1"], include_reserved=True))["w1"]) == sorted([US, EU])
    # The scope released every lease it held.
    assert all(identity_gate.LEASE_FIELD not in (repo._store.get(repo.key(TENANT, e)) or {})
               for e in ("w1", "w2", "w3"))


@pytest.mark.asyncio
async def test_a_restored_identity_is_no_longer_dropped_as_merged():
    registry = _registry()
    repo = identity_gate.EntitySurfaceRepository()
    await repo.add(TENANT, "r1", US)
    await repo.add(TENANT, "r2", US)
    await identity_gate.merge_entity_surfaces(TENANT, "r1", ["r1", "r2"], entity_surfaces=repo)
    merged = await identity_gate.gate_candidates(TENANT, _event(US), ["r2"], entity_surfaces=repo,
                                                 registry=registry)
    await merged.release()
    assert merged.kept == [] and merged.contended == ["r2"]
    await identity_gate.restore_entity_surfaces(TENANT, "r2", entity_surfaces=repo)
    restored = await identity_gate.gate_candidates(TENANT, _event(US), ["r2"], entity_surfaces=repo,
                                                   registry=registry)
    await restored.release()
    assert restored.kept == ["r2"]


@pytest.mark.asyncio
async def test_on_postgres_restoring_an_identity_clears_its_merge_tombstone():
    if not PG_URL:
        pytest.skip("IDENTITY_GATE_TEST_DATABASE_URL not set")
    asyncpg = pytest.importorskip("asyncpg")
    try:
        pool = await asyncpg.create_pool(PG_URL, min_size=1, max_size=2)
    except Exception as exc:  # pragma: no cover - environment
        pytest.skip(f"postgres unavailable: {exc}")
    tenant = f"{TENANT}_pg_{__import__('uuid').uuid4().hex[:8]}"
    try:
        repo = identity_gate.EntitySurfaceRepository()
        repo._pool = pool
        await repo.add(tenant, "p1", US)
        await repo.add(tenant, "p2", US)
        await identity_gate.merge_entity_surfaces(tenant, "p1", ["p1", "p2"], entity_surfaces=repo)
        assert await repo.merged_into_for(tenant, ["p1", "p2"]) == {"p2": "p1"}
        await identity_gate.restore_entity_surfaces(tenant, "p2", entity_surfaces=repo)
        assert await repo.merged_into_for(tenant, ["p1", "p2"]) == {}
        assert (await repo.surfaces_for(tenant, ["p2"]))["p2"] == [US]  # its own surfaces stay
        # Another tenant's restore cannot clear this tenant's tombstone.
        await identity_gate.merge_entity_surfaces(tenant, "p1", ["p1", "p2"], entity_surfaces=repo)
        await identity_gate.restore_entity_surfaces(tenant + "_other", "p2", entity_surfaces=repo)
        assert await repo.merged_into_for(tenant, ["p2"]) == {"p2": "p1"}
    finally:
        await pool.execute(f"DELETE FROM {repo.table_name} WHERE tenant_id = $1", tenant)
        await pool.close()


@pytest.mark.asyncio
async def test_an_expired_lease_is_taken_over():
    repo = identity_gate.EntitySurfaceRepository()
    assert await repo.acquire_lease(TENANT, "x1", "dead", ttl=-1)
    assert await repo.acquire_lease(TENANT, "x1", "alive")
    assert not await repo.acquire_lease(TENANT, "x1", "third")
    await repo.release_lease(TENANT, "x1", "third")  # not the holder: no effect
    assert not await repo.acquire_lease(TENANT, "x1", "third")
    await repo.release_lease(TENANT, "x1", "alive")
    assert await repo.acquire_lease(TENANT, "x1", "third")


@pytest.mark.asyncio
async def test_on_postgres_a_held_lease_blocks_other_reservations_until_released(monkeypatch):
    if not PG_URL:
        pytest.skip("IDENTITY_GATE_TEST_DATABASE_URL not set")
    asyncpg = pytest.importorskip("asyncpg")
    try:
        pool = await asyncpg.create_pool(PG_URL, min_size=1, max_size=3)
    except Exception as exc:  # pragma: no cover - environment
        pytest.skip(f"postgres unavailable: {exc}")
    monkeypatch.setattr(identity_gate, "LEASE_WAIT_ATTEMPTS", 2)
    tenant = f"{TENANT}_pg_{__import__('uuid').uuid4().hex[:8]}"
    registry = _registry(tenant).allow_pair(US, EU, ["identity_link"]).allow_pair(US, APP, ["identity_link"])
    try:
        repo = identity_gate.EntitySurfaceRepository()
        repo._pool = pool
        await repo.add(tenant, "c1", US)
        await repo.add(tenant, "c2", US)
        joining = await identity_gate.gate_candidates(tenant, _event(US), ["c1", "c2"], entity_surfaces=repo,
                                                      registry=registry)
        assert joining.kept == ["c1", "c2"]
        other = identity_gate.EntitySurfaceRepository()
        other._pool = pool
        eu = await identity_gate.gate_candidates(tenant, _event(EU), ["c1"], entity_surfaces=other,
                                                 registry=registry)
        app = await identity_gate.gate_candidates(tenant, _event(APP), ["c2"], entity_surfaces=other,
                                                  registry=registry)
        assert eu.contended == ["c1"] and app.contended == ["c2"]
        # A reservation that bypasses the gate is refused by the lease condition too.
        assert not await other.reserve_if_compatible(tenant, "c1", [EU], lambda cur: True, holder="someone")
        assert await repo.surfaces_for(tenant, ["c1", "c2"], include_reserved=True) == {"c1": [US], "c2": [US]}
        await identity_gate.merge_entity_surfaces(tenant, "c1", ["c1", "c2"], entity_surfaces=repo)
        await joining.release()
        eu = await identity_gate.gate_candidates(tenant, _event(EU), ["c1"], entity_surfaces=other,
                                                 registry=registry)
        await eu.release()
        assert eu.kept == ["c1"]
        app = await identity_gate.gate_candidates(tenant, _event(APP), ["c1"], entity_surfaces=other,
                                                  registry=registry)
        assert app.kept == [] and app.blocked_pairs == [tuple(sorted((APP, EU)))]
        stale = await identity_gate.gate_candidates(tenant, _event(APP), ["c2"], entity_surfaces=other,
                                                    registry=registry)
        assert stale.contended == ["c2"]
        # An expired lease is taken over; a live one is not.
        assert await repo.acquire_lease(tenant, "c3", "dead", ttl=-1)
        assert await other.acquire_lease(tenant, "c3", "alive")
        assert not await repo.acquire_lease(tenant, "c3", "third")
        await repo.release_lease(tenant, "c3", "alive")
        assert await repo.acquire_lease(tenant, "c3", "third")
    finally:
        await pool.execute("DELETE FROM identity_entity_surfaces WHERE tenant_id = $1", tenant)
        await pool.close()
