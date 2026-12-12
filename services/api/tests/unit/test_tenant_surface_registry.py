"""WO-15 tenant surface registry: proposals, confirm/merge/retire, pair policy, and the guarded store."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from shared.tenant_surfaces.contracts import (
    SurfaceIdentifier,
    TenantSurfaceError,
    assign_tenant_surface,
    cross_surface_allowed,
)
from tenancy.surfaces.registry import SurfaceRegistry, TenantSurfaceStore, claim_key

T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)


class _Repo:
    def __init__(self):
        self.rows = {}

    async def find_by_id(self, key):
        row = self.rows.get(key)
        return dict(row) if row else None

    async def insert(self, key, row):
        if key in self.rows:
            raise RuntimeError("duplicate key")
        self.rows[key] = dict(row)

    async def insert_if_absent(self, key, row, tenant_id):
        if key in self.rows:
            return False
        self.rows[key] = dict(row)
        return True

    async def delete(self, key):
        return self.rows.pop(key, None) is not None

    async def replace_if_matches(self, key, row, tenant_id, expected):
        current = self.rows.get(key)
        if current is None or current.get("tenant_id") != tenant_id:
            return False
        if any(current.get(k) != v for k, v in expected.items()):
            return False
        self.rows[key] = dict(row)
        return True


def _northstar() -> SurfaceRegistry:
    registry = SurfaceRegistry("t1")
    registry, us = registry.propose("provider_source_account", "northstar-us.myshopify.com",
                                    kind="web_storefront", environment="live", observed_at=T0, display_name="US")
    registry, eu = registry.propose("provider_source_account", "northstar-eu.myshopify.com",
                                    kind="web_storefront", environment="live", observed_at=T0, display_name="EU")
    registry, app = registry.propose("app_id", "com.example.northstar", kind="mobile_app",
                                     environment="live", observed_at=T0, display_name="App")
    return registry


def test_proposals_are_assignable_as_proposed_and_an_existing_claimant_wins():
    registry = _northstar()
    sid = registry.claimed_by("provider_source_account", "northstar-us.myshopify.com", T0)
    assert sid == "ts_northstar_us_myshopify_com"
    again, claimant = registry.propose("provider_source_account", "NORTHSTAR-US.myshopify.com",
                                       kind="web_storefront", environment="live", observed_at=T0)
    assert again is registry and claimant == sid
    assigned = assign_tenant_surface(registry.surfaces, {"provider_source_account": "northstar-us.myshopify.com"},
                                     at=T0 + timedelta(hours=1), mapping_version=registry.mapping_version)
    assert (assigned.status, assigned.id) == ("proposed", sid)


def test_confirm_changes_the_mapping_version_and_assignment_status():
    registry = _northstar()
    sid = registry.claimed_by("app_id", "com.example.northstar", T0)
    confirmed = registry.confirm(sid, display_name="Northstar iOS")
    assert confirmed.mapping_version != registry.mapping_version
    assert confirmed.require(sid).display_name == "Northstar iOS"
    assigned = assign_tenant_surface(confirmed.surfaces, {"app_id": "com.example.northstar"},
                                     at=T0 + timedelta(hours=1), mapping_version=confirmed.mapping_version)
    assert assigned.status == "resolved"
    with pytest.raises(TenantSurfaceError, match="only a proposed"):
        confirmed.confirm(sid)


def test_merge_moves_identifiers_and_allowances_and_keeps_the_source():
    registry = _northstar()
    us = registry.claimed_by("provider_source_account", "northstar-us.myshopify.com", T0)
    eu = registry.claimed_by("provider_source_account", "northstar-eu.myshopify.com", T0)
    app = registry.claimed_by("app_id", "com.example.northstar", T0)
    registry = registry.allow_pair(eu, app, ["journey"]).allow_pair(us, app, ["identity_link"])
    merged = registry.merge(eu, us)
    assert merged.require(eu).state == "merged" and merged.require(eu).merged_into == us
    assert merged.claimed_by("provider_source_account", "northstar-eu.myshopify.com", T0) == us
    assert merged.errors() == []
    us_s, app_s = merged.require(us), merged.require(app)
    assert cross_surface_allowed(merged.policy, us_s, app_s, "journey") == "allowed"
    assert cross_surface_allowed(merged.policy, us_s, app_s, "identity_link") == "allowed"
    with pytest.raises(TenantSurfaceError):
        merged.merge(us, us)


def test_pair_policy_is_explicit_revocable_and_versioned():
    registry = _northstar()
    us = registry.claimed_by("provider_source_account", "northstar-us.myshopify.com", T0)
    app = registry.claimed_by("app_id", "com.example.northstar", T0)
    allowed = registry.allow_pair(us, app, ["identity_link", "journey"])
    assert allowed.policy.policy_version != registry.policy.policy_version
    assert cross_surface_allowed(allowed.policy, allowed.require(us), allowed.require(app), "journey") == "allowed"
    narrowed = allowed.revoke_pair(app, us, ["journey"])
    assert cross_surface_allowed(narrowed.policy, narrowed.require(us), narrowed.require(app), "journey") == "blocked"
    assert cross_surface_allowed(narrowed.policy, narrowed.require(us), narrowed.require(app),
                                 "identity_link") == "allowed"
    with pytest.raises(TenantSurfaceError, match="itself"):
        registry.allow_pair(us, us, ["journey"])
    test_registry, test_sid = registry.propose("page_host", "staging.example.com", kind="web_storefront",
                                               environment="test", observed_at=T0)
    with pytest.raises(TenantSurfaceError, match="never paired"):
        test_registry.allow_pair(us, test_sid, ["journey"])


def test_retire_stops_assignment_and_drops_its_pairs():
    registry = _northstar()
    us = registry.claimed_by("provider_source_account", "northstar-us.myshopify.com", T0)
    app = registry.claimed_by("app_id", "com.example.northstar", T0)
    retired = registry.allow_pair(us, app, ["journey"]).retire(app)
    assert retired.allowances == ()
    assigned = assign_tenant_surface(retired.surfaces, {"app_id": "com.example.northstar"},
                                     at=T0 + timedelta(hours=1), mapping_version=retired.mapping_version)
    assert assigned.status == "unresolved"


def test_registry_round_trips_through_its_row():
    registry = _northstar()
    us = registry.claimed_by("provider_source_account", "northstar-us.myshopify.com", T0)
    app = registry.claimed_by("app_id", "com.example.northstar", T0)
    registry = registry.allow_pair(us, app, ["journey"]).confirm(us)
    back = SurfaceRegistry.from_row("t1", registry.to_row())
    assert back.to_row() == registry.to_row()
    with pytest.raises(TenantSurfaceError):
        SurfaceRegistry.from_row("t2", registry.to_row())


async def test_store_saves_under_compare_and_set_and_rejects_foreign_claims():
    store = TenantSurfaceStore(registries=_Repo(), claims=_Repo())
    before = await store.load("t1")
    after = _northstar()
    await store.save(before, after)
    loaded = await store.load("t1")
    assert loaded.to_row() == after.to_row()
    key = claim_key("app_id", "com.example.northstar")
    assert store.claims.rows[key]["tenant_id"] == "t1"

    # A stale writer loses.
    stale = before
    with pytest.raises(TenantSurfaceError, match="changed while saving"):
        await store.save(SurfaceRegistry("t1", (), (), 1), stale.propose(
            "page_host", "x.example.com", kind="web_storefront", environment="live", observed_at=T0)[0])

    # Another tenant cannot claim the same app ID.
    other = SurfaceRegistry("t2").propose("app_id", "com.example.northstar", kind="mobile_app",
                                          environment="live", observed_at=T0)[0]
    with pytest.raises(TenantSurfaceError, match="another tenant"):
        await store.save(SurfaceRegistry("t2"), other)

    # Retiring releases the claim.
    app = loaded.claimed_by("app_id", "com.example.northstar", T0)
    retired = loaded.retire(app)
    await store.save(loaded, retired)
    assert key not in store.claims.rows


async def test_two_first_saves_cannot_overwrite_each_other():
    class _RacingRepo(_Repo):
        async def find_by_id(self, key):
            return None  # both writers saw no registry yet

    store = TenantSurfaceStore(registries=_RacingRepo(), claims=_Repo())
    first = _northstar()
    await store.save(SurfaceRegistry("t1"), first)
    second = SurfaceRegistry("t1").propose("page_host", "other.example.com", kind="web_storefront",
                                           environment="live", observed_at=T0)[0]
    with pytest.raises(TenantSurfaceError, match="changed while saving"):
        await store.save(SurfaceRegistry("t1"), second)
    assert store.registries.rows["t1"]["surfaces"] == first.to_row()["surfaces"]


async def test_a_claim_won_by_another_tenant_fails_the_save_before_the_registry_is_written():
    store = TenantSurfaceStore(registries=_Repo(), claims=_Repo())
    key = claim_key("app_id", "com.example.northstar")
    store.claims.rows[key] = {"id": key, "tenant_id": "t2"}

    async def no_foreign(registry):
        return []  # the other tenant's claim landed after the pre-save check

    store._foreign_claims = no_foreign
    with pytest.raises(TenantSurfaceError, match="claimed by another tenant"):
        await store.save(SurfaceRegistry("t1"), _northstar())
    assert store.claims.rows[key]["tenant_id"] == "t2"
    assert "t1" not in store.registries.rows
    assert [k for k, v in store.claims.rows.items() if v["tenant_id"] == "t1"] == []  # reservations undone


async def test_a_registry_write_that_loses_releases_the_claims_it_reserved():
    store = TenantSurfaceStore(registries=_Repo(), claims=_Repo())
    await store.save(SurfaceRegistry("t1"), _northstar())
    loaded = await store.load("t1")
    extra = loaded.propose("page_host", "docs.example.com", kind="web_storefront", environment="live",
                           observed_at=T0)[0]
    stale = SurfaceRegistry.from_row("t1", {**loaded.to_row(), "revision": loaded.revision + 5})
    with pytest.raises(TenantSurfaceError, match="changed while saving"):
        await store.save(stale, extra)
    assert claim_key("page_host", "docs.example.com") not in store.claims.rows



async def test_a_losing_save_never_releases_a_claim_the_winning_save_adopted():
    # Save A reserves a claim and pauses; save B of the same tenant adopts that
    # claim and wins; A then loses its compare-and-set. B's claim must survive,
    # so another tenant still cannot take the identifier.
    store = TenantSurfaceStore(registries=_Repo(), claims=_Repo())
    await store.save(SurfaceRegistry("t1"), _northstar())
    base = await store.load("t1")
    docs = claim_key("page_host", "docs.example.com")
    a = base.propose("page_host", "docs.example.com", kind="web_storefront", environment="live",
                     observed_at=T0, display_name="Docs A")[0]
    b = base.propose("page_host", "docs.example.com", kind="web_storefront", environment="live",
                     observed_at=T0, display_name="Docs B")[0]
    real = store.registries.replace_if_matches
    state = {"paused": False}

    async def interleaved(key, row, tenant_id, expected):
        if not state["paused"]:
            state["paused"] = True
            await store.save(base, b)  # B runs to completion while A is between steps
        return await real(key, row, tenant_id, expected)

    store.registries.replace_if_matches = interleaved
    with pytest.raises(TenantSurfaceError, match="changed while saving"):
        await store.save(base, a)
    assert store.claims.rows[docs]["tenant_id"] == "t1"
    other = SurfaceRegistry("t2").propose("page_host", "docs.example.com", kind="web_storefront",
                                         environment="live", observed_at=T0)[0]
    with pytest.raises(TenantSurfaceError):
        await TenantSurfaceStore(registries=store.registries, claims=store.claims).save(
            SurfaceRegistry("t2"), other)

def test_identifier_handover_by_effective_dates():
    registry = _northstar()
    us = registry.claimed_by("provider_source_account", "northstar-us.myshopify.com", T0)
    later = T0 + timedelta(days=30)
    registry, docs = registry.propose("page_host", "docs.example.com", kind="web_storefront",
                                      environment="live", observed_at=later)
    registry = registry.add_identifier(us, SurfaceIdentifier("page_host", "docs.example.com", T0, later))
    assert registry.errors() == []
    assert registry.claimed_by("page_host", "docs.example.com", T0 + timedelta(days=1)) == us
    assert registry.claimed_by("page_host", "docs.example.com", later + timedelta(days=1)) == docs
