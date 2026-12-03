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
    touchpoint_repo._local_store.clear()
    touchpoint_repo._local_store.update(saved_tp)
    journey_repo._local_store.clear()
    journey_repo._local_store.update(saved_jv)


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
async def test_every_episode_one_event_produced_is_linked() -> None:
    # One identified event can form a session episode and a semantic stream
    # episode; each gets the event's touchpoint and journey links.
    engine = EpisodeEngine()
    _touchpoint("tp-4", "evt-4")
    _journey("journey-4", ["tp-4"])
    first = await _episode(engine, "evt-4")
    second = (await engine.ingest_observation(
        tenant_id=TENANT, subject=EntityRef(kind="wallet", id="wallet-4"), kind="semantic_observation_stream",
        event_time="2026-11-20T10:00:00+00:00", source_event_id="evt-4", journey_touchpoint_ids=[],
    )).episode_id
    assert first != second

    for episode_id in (first, second):
        result = await reference_linker.link_episode_source_event(TENANT, episode_id, "evt-4", engine=engine)
        assert result == {"touchpoints": 1, "journeys": 1}
        record = await engine.store.get(TENANT, episode_id)
        assert record.journey_touchpoint_ids == ["tp-4"] and record.journey_id == "journey-4"
    assert await reference_linker.EpisodeSourceEventIndex().episodes_for(TENANT, "evt-4") == sorted([first, second])


@pytest.mark.asyncio
async def test_a_journey_compiled_later_links_every_episode_of_its_events() -> None:
    engine = EpisodeEngine()
    _touchpoint("tp-14", "evt-14")
    first = await _episode(engine, "evt-14")
    second = (await engine.ingest_observation(
        tenant_id=TENANT, subject=EntityRef(kind="wallet", id="wallet-14"), kind="semantic_observation_stream",
        event_time="2026-11-20T10:00:00+00:00", source_event_id="evt-14", journey_touchpoint_ids=[],
    )).episode_id
    for episode_id in (first, second):
        await reference_linker.link_episode_source_event(TENANT, episode_id, "evt-14", engine=engine)
    version = _journey("journey-14", ["tp-14"])

    assert await reference_linker.link_journey_version_episodes(TENANT, version, engine=engine) == 2
    for episode_id in (first, second):
        assert (await engine.store.get(TENANT, episode_id)).journey_id == "journey-14"


@pytest.mark.asyncio
async def test_journey_compile_records_a_complete_link_scan_for_its_version() -> None:
    engine = EpisodeEngine()
    _touchpoint("tp-5", "evt-5")
    episode_id = await _episode(engine, "evt-5")
    await reference_linker.link_episode_source_event(TENANT, episode_id, "evt-5", engine=engine)
    version = _journey("journey-5", ["tp-5"])

    await reference_linker.link_journey_version_episodes(TENANT, version, engine=engine)

    scans = reference_linker.JourneyEpisodeLinkScan()
    assert await scans.complete_for(TENANT, "journey-5", "journey-5-v1") is True
    assert await scans.complete_for(TENANT, "journey-5", "other-version") is False
    assert await scans.complete_for("tenant-linker-b", "journey-5", "journey-5-v1") is False


@pytest.mark.asyncio
async def test_identified_session_activity_forms_one_episode_per_person_session(monkeypatch) -> None:
    from journeys.measurement.episodes import session_producer

    _IN_MEMORY_STORES.pop("episode_session_index", None)
    engine = EpisodeEngine()
    _touchpoint("tp-6", "evt-6a")
    _journey("journey-6", ["tp-6"])

    def activity(event_id: str, session: str, at: str, profile: str | None = "person-six") -> dict:
        return {"tenant_id": TENANT, "profile_id": profile, "session_id": session,
                "source_event_id": event_id, "occurred_at": at}

    first = await session_producer.record_session_activity(activity("evt-6a", "s1", "2026-11-20T10:00:00+00:00"), engine=engine)
    same = await session_producer.record_session_activity(activity("evt-6b", "s1", "2026-11-20T10:01:00+00:00"), engine=engine)
    second = await session_producer.record_session_activity(activity("evt-6c", "s2", "2026-11-20T12:00:00+00:00"), engine=engine)
    anonymous = await session_producer.record_session_activity(activity("evt-6d", "s3", "2026-11-20T12:05:00+00:00", None), engine=engine)

    assert first == same and second != first and anonymous is None
    record = await engine.store.get(TENANT, first)
    assert record.kind == session_producer.SESSION_EPISODE_KIND
    assert record.subject.kind == "user" and record.subject.id == "person-six"
    assert record.status == "closed"  # the person's next session closed it
    assert record.journey_touchpoint_ids == ["tp-6"] and record.journey_id == "journey-6"
    assert {ref.id for ref in record.evidence_refs} >= {"evt-6a", "evt-6b"}
    assert (await engine.store.get(TENANT, second)).status == "open"


@pytest.mark.asyncio
async def test_late_activity_for_an_earlier_session_never_mixes_two_sessions() -> None:
    """Sessions s1, s2, s1, s3, each written by a fresh engine as in production."""
    from journeys.measurement.episodes import session_producer

    _IN_MEMORY_STORES.pop("episode_session_index", None)

    def activity(event_id: str, session: str, at: str) -> dict:
        return {"tenant_id": TENANT, "profile_id": "person-seven", "session_id": session,
                "source_event_id": event_id, "occurred_at": at}

    s1 = await session_producer.record_session_activity(activity("evt-7a", "s1", "2026-11-20T10:00:00+00:00"))
    s2 = await session_producer.record_session_activity(activity("evt-7b", "s2", "2026-11-20T11:00:00+00:00"))
    late = await session_producer.record_session_activity(activity("evt-7c", "s1", "2026-11-20T10:30:00+00:00"))
    s3 = await session_producer.record_session_activity(activity("evt-7d", "s3", "2026-11-20T12:00:00+00:00"))

    assert late == s1
    assert len({s1, s2, s3}) == 3
    store = EpisodeEngine().store
    episodes = {eid: await store.get(TENANT, eid) for eid in (s1, s2, s3)}
    assert {eid: rec.session_id for eid, rec in episodes.items()} == {s1: "s1", s2: "s2", s3: "s3"}
    assert {ref.id for ref in episodes[s3].evidence_refs} == {"evt-7d"}
    assert {ref.id for ref in episodes[s2].evidence_refs} == {"evt-7b"}
    # Only the latest session stays open.
    assert [eid for eid, rec in episodes.items() if rec.status == "open"] == [s3]


@pytest.mark.asyncio
async def test_two_sessions_starting_at_the_same_instant_are_two_episodes() -> None:
    from journeys.measurement.episodes import session_producer

    _IN_MEMORY_STORES.pop("episode_session_index", None)
    at = "2026-11-20T10:00:00+00:00"
    first = await session_producer.record_session_activity(
        {"tenant_id": TENANT, "profile_id": "person-eight", "session_id": "s1", "source_event_id": "evt-8a", "occurred_at": at})
    second = await session_producer.record_session_activity(
        {"tenant_id": TENANT, "profile_id": "person-eight", "session_id": "s2", "source_event_id": "evt-8b", "occurred_at": at})

    assert first != second
    store = EpisodeEngine().store
    assert {ref.id for ref in (await store.get(TENANT, first)).evidence_refs} == {"evt-8a"}
    assert (await store.get(TENANT, first)).session_id == "s1"


@pytest.mark.asyncio
async def test_ids_containing_the_delimiter_never_share_a_session_episode() -> None:
    from journeys.measurement.episodes import session_producer

    _IN_MEMORY_STORES.pop("episode_session_index", None)
    at = "2026-11-20T10:00:00+00:00"
    first = await session_producer.record_session_activity(
        {"tenant_id": TENANT, "profile_id": "a:b", "session_id": "c", "source_event_id": "evt-9a", "occurred_at": at})
    second = await session_producer.record_session_activity(
        {"tenant_id": TENANT, "profile_id": "a", "session_id": "b:c", "source_event_id": "evt-9b", "occurred_at": at})

    assert first and second and first != second
    store = EpisodeEngine().store
    assert (await store.get(TENANT, first)).subject.id == "a:b"
    assert {ref.id for ref in (await store.get(TENANT, first)).evidence_refs} == {"evt-9a"}
    assert (await store.get(TENANT, second)).subject.id == "a"


@pytest.mark.asyncio
async def test_an_index_row_naming_another_persons_episode_is_never_reused() -> None:
    from journeys.measurement.episodes import session_producer

    _IN_MEMORY_STORES.pop("episode_session_index", None)
    at = "2026-11-20T10:00:00+00:00"
    theirs = await session_producer.record_session_activity(
        {"tenant_id": TENANT, "profile_id": "person-ten", "session_id": "s1", "source_event_id": "evt-10a", "occurred_at": at})
    index = session_producer.EpisodeSessionIndex()
    # A corrupt or stale row that points this person's session at another person's episode.
    await index.record(TENANT, "person-eleven", "s1", theirs)

    result = await session_producer.record_session_activity(
        {"tenant_id": TENANT, "profile_id": "person-eleven", "session_id": "s1", "source_event_id": "evt-10b", "occurred_at": at})

    assert result is None
    record = await EpisodeEngine().store.get(TENANT, theirs)
    assert {ref.id for ref in record.evidence_refs} == {"evt-10a"}


@pytest.mark.asyncio
async def test_ids_that_spell_the_same_episode_input_are_still_two_episodes() -> None:
    from journeys.measurement.episodes import session_producer

    _IN_MEMORY_STORES.pop("episode_session_index", None)
    at = "2026-11-20T10:00:00+00:00"
    first = await session_producer.record_session_activity(
        {"tenant_id": TENANT, "profile_id": "a", "session_id": "b:activity_session:session:c",
         "source_event_id": "evt-11a", "occurred_at": at})
    second = await session_producer.record_session_activity(
        {"tenant_id": TENANT, "profile_id": "a:activity_session:session:b", "session_id": "c",
         "source_event_id": "evt-11b", "occurred_at": at})

    assert first and second and first != second
    store = EpisodeEngine().store
    assert {ref.id for ref in (await store.get(TENANT, first)).evidence_refs} == {"evt-11a"}
    assert (await store.get(TENANT, first)).subject.id == "a"
    assert (await store.get(TENANT, second)).subject.id == "a:activity_session:session:b"


def _hold_reads_until_both_workers_read(monkeypatch, store, key: str) -> None:
    """Make the first two reads of ``key`` wait until both have happened.

    This forces the interleaving a concurrent consumer produces: two workers
    read the same episode snapshot before either one writes.
    """
    import asyncio

    reads = {"n": 0}
    both_read = asyncio.Event()

    def held(original):
        async def read(read_key, *args, **kwargs):
            result = await original(read_key, *args, **kwargs)
            if read_key == key and reads["n"] < 2:
                reads["n"] += 1
                if reads["n"] == 2:
                    both_read.set()
                await asyncio.wait_for(both_read.wait(), timeout=2)
            return result
        return read

    monkeypatch.setattr(store, "get", held(store.get))
    monkeypatch.setattr(store, "get_versioned", held(store.get_versioned))


@pytest.mark.asyncio
@pytest.mark.parametrize("existing", [True, False], ids=["open-episode", "new-session"])
async def test_concurrent_activity_for_one_session_keeps_every_event(monkeypatch, existing) -> None:
    import asyncio

    from journeys.measurement.episodes import session_producer
    from journeys.measurement.episodes.engine import _episode_id

    _IN_MEMORY_STORES.pop("episode_session_index", None)
    profile, session = f"person-race-{existing}", "s1"

    def activity(event_id: str, at: str) -> dict:
        return {"tenant_id": TENANT, "profile_id": profile, "session_id": session,
                "source_event_id": event_id, "occurred_at": at}

    events = {"evt-race-b", "evt-race-c"}
    if existing:
        await session_producer.record_session_activity(activity("evt-race-a", "2026-11-20T10:00:00+00:00"))
        events.add("evt-race-a")
    store = EpisodeEngine().store
    episode_id = _episode_id(TENANT, EntityRef(kind="user", id=profile), session_producer.SESSION_EPISODE_KIND,
                             session_producer._session_genesis(TENANT, profile, session))
    _hold_reads_until_both_workers_read(monkeypatch, store._store, store._key(TENANT, episode_id))

    results = await asyncio.gather(
        session_producer.record_session_activity(activity("evt-race-b", "2026-11-20T10:01:00+00:00")),
        session_producer.record_session_activity(activity("evt-race-c", "2026-11-20T10:02:00+00:00")),
    )

    assert results == [episode_id, episode_id]
    record = await store.get(TENANT, episode_id)
    assert {ref.id for ref in record.evidence_refs} == events
    assert record.occurred_to == "2026-11-20T10:02:00+00:00" and record.status == "open"
    assert record.session_id == session


@pytest.mark.asyncio
async def test_appending_through_a_stale_snapshot_keeps_the_other_workers_evidence() -> None:
    from graph.operational_intelligence.models import EvidenceRef

    engine = EpisodeEngine()
    episode_id = await _episode(engine, "evt-stale-a")
    first_read = await engine.store.get(TENANT, episode_id)
    second_read = await engine.store.get(TENANT, episode_id)

    await engine.append(first_read, evidence=EvidenceRef(id="evt-stale-b", type="event", source="sdk"))
    await engine.link_journey_touchpoint(TENANT, episode_id, "tp-stale")
    await engine.append(second_read, evidence=EvidenceRef(id="evt-stale-c", type="event", source="sdk"))

    record = await engine.store.get(TENANT, episode_id)
    assert {"evt-stale-b", "evt-stale-c"} <= {ref.id for ref in record.evidence_refs}
    assert record.journey_touchpoint_ids == ["tp-stale"]


@pytest.mark.asyncio
async def test_a_serialized_touchpoint_array_is_decoded_before_the_scan() -> None:
    engine = EpisodeEngine()
    _touchpoint("tp-12", "evt-12")
    episode_id = await _episode(engine, "evt-12")
    await reference_linker.link_episode_source_event(TENANT, episode_id, "evt-12", engine=engine)
    _IN_MEMORY_STORES.pop("journey_episode_link_scan", None)
    version = {"tenant_id": TENANT, "journey_id": "journey-12", "journey_version_id": "journey-12-v1",
               "touchpoint_ids": '["tp-12"]', "is_current": True}
    journey_repo._local_store[version["journey_version_id"]] = version

    linked = await reference_linker.link_journey_version_episodes(TENANT, version, engine=engine)

    assert linked == 1
    assert await reference_linker.JourneyEpisodeLinkScan().complete_for(
        TENANT, "journey-12", "journey-12-v1") is True


@pytest.mark.asyncio
@pytest.mark.parametrize("stored", ["not json", '{"tp": 1}', '[1, 2]', 7])
async def test_an_unreadable_touchpoint_inventory_leaves_completeness_unknown(stored) -> None:
    _IN_MEMORY_STORES.pop("journey_episode_link_scan", None)
    version = {"tenant_id": TENANT, "journey_id": "journey-13", "journey_version_id": "journey-13-v1",
               "touchpoint_ids": stored, "is_current": True}

    assert await reference_linker.link_journey_version_episodes(TENANT, version) == 0
    assert await reference_linker.JourneyEpisodeLinkScan().complete_for(
        TENANT, "journey-13", "journey-13-v1") is False


@pytest.mark.asyncio
async def test_an_outcome_link_and_a_concurrent_append_both_survive(monkeypatch) -> None:
    """link_outcome merges into the stored episode; neither write drops the other."""
    import asyncio

    from graph.operational_intelligence.models import EvidenceRef

    engine = EpisodeEngine()
    episode_id = await _episode(engine, "evt-outcome-a")
    snapshot = await engine.store.get(TENANT, episode_id)
    store = engine.store
    _hold_reads_until_both_workers_read(monkeypatch, store._store, store._key(TENANT, episode_id))

    await asyncio.gather(
        engine.link_outcome(TENANT, episode_id, "conversion:c-1:episode:" + episode_id),
        engine.append(snapshot, evidence=EvidenceRef(id="evt-outcome-b", type="event", source="sdk")),
    )

    record = await engine.store.get(TENANT, episode_id)
    assert record.outcome_ids == ["conversion:c-1:episode:" + episode_id]
    assert "evt-outcome-b" in {ref.id for ref in record.evidence_refs}
