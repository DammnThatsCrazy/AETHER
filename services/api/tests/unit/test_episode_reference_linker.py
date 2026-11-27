"""Exact episode -> touchpoint -> journey links from a shared source event."""

from __future__ import annotations

import pytest

from graph.operational_intelligence.models import EntityRef
from journeys.measurement.episodes import reference_linker
from journeys.measurement.episodes.engine import EpisodeEngine
from journeys.measurement.repositories import journey_repo, touchpoint_repo
from repositories.repos import _IN_MEMORY_STORES

TENANT = "tenant-linker-a"


@pytest.fixture(autouse=True)
def _clean():
    _IN_MEMORY_STORES.pop("episode_source_event_index", None)
    saved_tp, saved_jv = dict(touchpoint_repo._local_store), dict(journey_repo._local_store)
    touchpoint_repo._local_store.clear()
    journey_repo._local_store.clear()
    yield
    touchpoint_repo._local_store.clear(); touchpoint_repo._local_store.update(saved_tp)
    journey_repo._local_store.clear(); journey_repo._local_store.update(saved_jv)


def _touchpoint(tp_id: str, event_id: str, tenant: str = TENANT) -> None:
    touchpoint_repo._local_store[tp_id] = {
        "tenant_id": tenant, "touchpoint_id": tp_id, "source_event_id": event_id,
    }


def _journey(journey_id: str, touchpoints: list[str], tenant: str = TENANT) -> dict:
    version = {"tenant_id": tenant, "journey_id": journey_id, "journey_version_id": f"{journey_id}-v1",
               "touchpoint_ids": touchpoints, "is_current": True}
    journey_repo._local_store[version["journey_version_id"]] = version
    return version


async def _episode(engine: EpisodeEngine, event_id: str) -> str:
    record = await engine.ingest_observation(
        tenant_id=TENANT, subject=EntityRef(kind="user", id=f"person-{event_id}"), kind="stream",
        event_time="2026-11-20T10:00:00+00:00", source_event_id=event_id, journey_touchpoint_ids=[],
    )
    return record.episode_id


@pytest.mark.asyncio
async def test_episode_links_the_touchpoint_and_the_one_journey_of_its_source_event() -> None:
    engine = EpisodeEngine()
    _touchpoint("tp-1", "evt-1")
    _journey("journey-1", ["tp-1"])
    episode_id = await _episode(engine, "evt-1")

    result = await reference_linker.link_episode_source_event(TENANT, episode_id, "evt-1", engine=engine)

    record = await engine.store.get(TENANT, episode_id)
    assert result == {"touchpoints": 1, "journeys": 1}
    assert record.journey_touchpoint_ids == ["tp-1"]
    assert record.journey_id == "journey-1"
    assert any(ref.id == "evt-1" and ref.type == "event" for ref in record.evidence_refs)


@pytest.mark.asyncio
async def test_a_journey_compiled_after_the_episode_links_it_from_the_journey_side() -> None:
    engine = EpisodeEngine()
    episode_id = await _episode(engine, "evt-2")
    assert await reference_linker.link_episode_source_event(TENANT, episode_id, "evt-2", engine=engine) == {
        "touchpoints": 0, "journeys": 0}
    _touchpoint("tp-2", "evt-2")
    version = _journey("journey-2", ["tp-2"])

    assert await reference_linker.link_journey_version_episodes(TENANT, version, engine=engine) == 1
    record = await engine.store.get(TENANT, episode_id)
    assert record.journey_id == "journey-2" and record.journey_touchpoint_ids == ["tp-2"]


@pytest.mark.asyncio
async def test_two_candidate_journeys_or_another_tenants_rows_link_no_journey() -> None:
    engine = EpisodeEngine()
    _touchpoint("tp-3", "evt-3")
    _journey("journey-a", ["tp-3"])
    _journey("journey-b", ["tp-3"])
    _touchpoint("tp-x", "evt-3", tenant="tenant-linker-b")
    _journey("journey-x", ["tp-x"], tenant="tenant-linker-b")
    episode_id = await _episode(engine, "evt-3")

    result = await reference_linker.link_episode_source_event(TENANT, episode_id, "evt-3", engine=engine)

    record = await engine.store.get(TENANT, episode_id)
    assert result == {"touchpoints": 1, "journeys": 0}
    assert record.journey_id is None
    assert record.journey_touchpoint_ids == ["tp-3"]


@pytest.mark.asyncio
async def test_an_event_indexed_to_one_episode_never_links_a_second() -> None:
    engine = EpisodeEngine()
    _touchpoint("tp-4", "evt-4")
    first = await _episode(engine, "evt-4")
    await reference_linker.link_episode_source_event(TENANT, first, "evt-4", engine=engine)
    assert await reference_linker.link_episode_source_event(TENANT, "ep-other", "evt-4", engine=engine) is None
