"""DSR erasure of person-session episodes and the indexes that name the person."""

from __future__ import annotations

import pytest

from governance.consent import erasure_planes as planes
from journeys.measurement.episodes import session_producer
from journeys.measurement.episodes.engine import EpisodeEngine
from journeys.measurement.episodes.reference_linker import EpisodeSourceEventIndex
from repositories.repos import reset_in_memory_stores
from shared.store import reset_in_memory_stores as reset_kv_stores

TENANT = "tenant-dsr-sessions"


@pytest.fixture(autouse=True)
def _clean():
    reset_in_memory_stores()
    reset_kv_stores()
    yield
    reset_in_memory_stores()
    reset_kv_stores()


def activity(profile: str, session: str, event: str, tenant: str = TENANT) -> dict:
    return {"tenant_id": tenant, "profile_id": profile, "session_id": session,
            "source_event_id": event, "occurred_at": "2026-11-20T10:00:00+00:00"}


async def _rows(repo, tenant: str) -> list[dict]:
    return [r for r in await repo.find_many(filters={"tenant_id": tenant}, limit=500)
            if r.get("tenant_id") == tenant]


@pytest.mark.asyncio
async def test_erasure_removes_the_persons_session_episodes_and_indexes_only() -> None:
    erased_s1 = await session_producer.record_session_activity(activity("person-a", "s1", "evt-a1"))
    erased_s2 = await session_producer.record_session_activity(activity("person-a", "s2", "evt-a2"))
    kept = await session_producer.record_session_activity(activity("person-b", "s9", "evt-b1"))
    other_tenant = await session_producer.record_session_activity(
        activity("person-a", "s1", "evt-x1", tenant="tenant-other"))
    # A non-session episode about the same person is not this plane's to erase.
    stream = await EpisodeEngine().ingest_observation(
        tenant_id=TENANT, subject=session_producer_subject("person-a"), kind="stream",
        event_time="2026-11-20T10:00:00+00:00", source_event_id="evt-stream", journey_touchpoint_ids=[],
    )

    from journeys.measurement.episodes.conversion_linker import EpisodeConversionOutcomeIndex

    conversions = EpisodeConversionOutcomeIndex()
    await conversions.record(TENANT, "conv-a", [{"episode_id": erased_s1, "outcome_id": "o-a"}])
    await conversions.record(TENANT, "conv-b", [{"episode_id": kept, "outcome_id": "o-b"}])

    receipts = await planes.erase_activity_session_episodes_plane(
        planes.ErasureSubject(tenant_id=TENANT, user_id="person-a"))

    receipt = receipts[planes.ACTIVITY_SESSION_EPISODES_COMPONENT]
    assert receipt.status == "completed"
    assert receipt.detail == {"activity_session_episodes": 2, "episode_session_index": 2,
                              "episode_source_event_index": 2,
                              "episode_conversion_outcome_index": 1}
    assert await conversions.links_for(TENANT, "conv-a") == []
    assert await conversions.links_for(TENANT, "conv-b") == [{"episode_id": kept, "outcome_id": "o-b"}]
    store = EpisodeEngine().store
    assert await store.get(TENANT, erased_s1) is None
    assert await store.get(TENANT, erased_s2) is None
    assert await store.get(TENANT, kept) is not None
    assert await store.get(TENANT, stream.episode_id) is not None
    assert await store.get("tenant-other", other_tenant) is not None

    index = await _rows(session_producer.EpisodeSessionIndex(), TENANT)
    assert [r["profile_id"] for r in index] == ["person-b"]
    events = await _rows(EpisodeSourceEventIndex(), TENANT)
    assert {r["episode_id"] for r in events} == {kept}
    assert len(await _rows(session_producer.EpisodeSessionIndex(), "tenant-other")) == 1


def session_producer_subject(profile: str):
    from graph.operational_intelligence.models import EntityRef

    return EntityRef(kind="user", id=profile)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "held_resource",
    ["episode_session_index", "episode_source_event_index", "episode_conversion_outcome_index"],
)
async def test_a_legal_hold_skips_the_plane(monkeypatch, held_resource) -> None:
    episode = await session_producer.record_session_activity(activity("person-a", "s1", "evt-a1"))
    from shared.storage import lifecycle

    async def held(self, tenant_id, resource_type, ref):
        return {"hold_id": "hold-1", "reason": "litigation"} if resource_type == held_resource else None

    monkeypatch.setattr(lifecycle.StorageLifecycle, "active_hold", held)
    receipts = await planes.erase_activity_session_episodes_plane(
        planes.ErasureSubject(tenant_id=TENANT, user_id="person-a"))

    assert receipts[planes.ACTIVITY_SESSION_EPISODES_COMPONENT].status == "skipped_legal_hold"
    assert await EpisodeEngine().store.get(TENANT, episode) is not None
