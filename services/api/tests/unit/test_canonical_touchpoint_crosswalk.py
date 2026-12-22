"""Canonical conversions join touchpoints observed under their SDK user ids.

Touchpoints carry the SDK ``userId``; canonical conversions carry the canonical
entity id. Attribution and the campaign conversion join cross that namespace
only through the verified identity crosswalk, and never widen on a partial one.
"""

from __future__ import annotations

import pytest

from identity.identity import profile_identity
from identity.identity.profile_identity import SdkUserIdsRead
from journeys.measurement.engine import attribution_engine
from journeys.measurement.repositories import conversion_repo, touchpoint_repo

TENANT = "tenant-a"
ENTITY = "entity-1"
CAMPAIGN = "campaign-1"


@pytest.fixture(autouse=True)
def _local_stores(monkeypatch):
    monkeypatch.setattr(touchpoint_repo, "_local_store", {})
    monkeypatch.setattr(conversion_repo, "_local_store", {})

    async def no_pool(self):
        return None

    monkeypatch.setattr(touchpoint_repo.TouchpointRepository, "_pool", no_pool)
    monkeypatch.setattr(conversion_repo.ConversionRepository, "_pool", no_pool)


def _touchpoint(tp_id, profile_id, *, campaign=CAMPAIGN, tenant=TENANT, at="2026-11-01T10:00:00+00:00"):
    touchpoint_repo._local_store[tp_id] = {
        "touchpoint_id": tp_id, "tenant_id": tenant, "campaign_id": campaign,
        "profile_id": profile_id, "occurred_at": at,
    }


def _crosswalk(monkeypatch, read: SdkUserIdsRead, owners: dict[str, str] | None = None):
    async def resolved(tenant_id, entity_id, **_):
        return read if (tenant_id, entity_id) == (TENANT, ENTITY) else SdkUserIdsRead()

    async def owner(tenant_id, user_id, **_):
        return (owners or {}).get(user_id) if tenant_id == TENANT else None

    monkeypatch.setattr(profile_identity, "resolved_sdk_user_ids", resolved)
    monkeypatch.setattr(profile_identity, "canonical_entity_for_sdk_user", owner)


async def test_canonical_profile_reads_its_verified_sdk_user_touchpoints(monkeypatch) -> None:
    _touchpoint("tp-canonical", ENTITY, at="2026-11-01T09:00:00+00:00")
    _touchpoint("tp-sdk", "sdk-user-1", at="2026-11-01T10:00:00+00:00")
    _touchpoint("tp-other", "sdk-user-2")
    _touchpoint("tp-other-tenant", "sdk-user-1", tenant="tenant-b")
    _crosswalk(monkeypatch, SdkUserIdsRead(user_ids=("sdk-user-1",)))

    rows = await touchpoint_repo.TouchpointRepository().list_by_canonical_profile(TENANT, ENTITY)
    assert [r["touchpoint_id"] for r in rows] == ["tp-canonical", "tp-sdk"]


@pytest.mark.parametrize(
    "read",
    [
        pytest.param(SdkUserIdsRead(user_ids=("sdk-user-1",), truncated=True), id="truncated"),
        pytest.param(SdkUserIdsRead(available=False, reason="source_identities_Error"), id="unavailable"),
    ],
)
async def test_partial_crosswalk_never_widens(monkeypatch, read) -> None:
    _touchpoint("tp-canonical", ENTITY)
    _touchpoint("tp-sdk", "sdk-user-1")
    _crosswalk(monkeypatch, read)

    rows = await touchpoint_repo.TouchpointRepository().list_by_canonical_profile(TENANT, ENTITY)
    assert [r["touchpoint_id"] for r in rows] == ["tp-canonical"]


async def test_campaign_touchers_map_to_canonical_entities_and_bound(monkeypatch) -> None:
    _touchpoint("tp-1", "sdk-user-1")
    _touchpoint("tp-2", "sdk-user-ambiguous")
    _touchpoint("tp-3", "sdk-user-3", campaign="campaign-2")
    _crosswalk(monkeypatch, SdkUserIdsRead(), owners={"sdk-user-1": ENTITY, "sdk-user-3": "entity-3"})

    repo = touchpoint_repo.TouchpointRepository()
    assert await repo.canonical_profiles_for_campaign(TENANT, CAMPAIGN) == {ENTITY}
    assert await repo.canonical_profiles_for_campaign(TENANT, CAMPAIGN, limit=1) is None


async def test_campaign_conversion_join_crosses_sdk_to_canonical(monkeypatch) -> None:
    _touchpoint("tp-1", "sdk-user-1")
    _crosswalk(monkeypatch, SdkUserIdsRead(), owners={"sdk-user-1": ENTITY})
    conversion_repo._local_store["c-1"] = {
        "conversion_id": "c-1", "tenant_id": TENANT, "profile_id": ENTITY,
        "occurred_at": "2026-11-01T11:00:00+00:00", "conversion_status": "confirmed",
    }
    conversion_repo._local_store["c-2"] = {
        "conversion_id": "c-2", "tenant_id": TENANT, "profile_id": "entity-2",
        "occurred_at": "2026-11-01T11:00:00+00:00", "conversion_status": "confirmed",
    }

    repo = conversion_repo.ConversionRepository()
    linked = await repo.list_by_campaign(TENANT, CAMPAIGN, include_unattributed=True)
    assert [r["conversion_id"] for r in linked] == ["c-1"]
    # Attributed-only reads stay on active credits; the crosswalk never adds rows there.
    assert await repo.list_by_campaign(TENANT, CAMPAIGN) == []


async def test_engine_reads_profile_touchpoints_through_the_crosswalk() -> None:
    calls: list[tuple] = []

    class Repo:
        async def list_by_canonical_profile(self, tenant_id, profile_id, **kw):
            calls.append(("canonical", profile_id, kw.get("before_occurred")))
            return []

        async def list_by_profile(self, tenant_id, profile_id, **kw):
            calls.append(("raw", profile_id, kw.get("identity_type")))
            return []

    await attribution_engine._identity_touchpoints(Repo(), TENANT, ENTITY, "profile")
    await attribution_engine._identity_touchpoints(Repo(), TENANT, "cluster-1", "cluster")
    assert calls == [("canonical", ENTITY, None), ("raw", "cluster-1", "cluster")]
