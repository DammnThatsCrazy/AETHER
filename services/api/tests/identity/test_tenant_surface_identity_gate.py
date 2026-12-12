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
