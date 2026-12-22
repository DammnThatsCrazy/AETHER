"""Stored agent sessions: one row each, owned by one person, gone after 90 days."""
from __future__ import annotations

import asyncio
import copy
from datetime import timedelta

import pytest

from actions.agent_sessions.contract import parse_record
from actions.agent_sessions.store import (
    AgentSessionStore, ImportBlocked, RecordConflict, RecordOnHold, SessionOwnedByAnother, TooManySessions,
)
from repositories.repos import _IN_MEMORY_STORES, reset_in_memory_stores
from shared.storage.lifecycle import StorageLifecycle

from .conftest import NOW, encode, stamp

TENANT, PERSON = "t-1", "person-1"
TABLE = "agent_session_records"
BLOCKS = "agent_session_erasures"


@pytest.fixture(autouse=True)
def _clean():
    reset_in_memory_stores()
    yield
    reset_in_memory_stores()


@pytest.fixture
def store():
    return AgentSessionStore()


@pytest.fixture
def parsed(make_record):
    return lambda *args, **options: parse_record(encode(make_record(*args, **options)), now=NOW)


def rows():
    return list(_IN_MEMORY_STORES.get(TABLE, {}).values())


async def test_an_imported_session_can_be_read_back_whole(store, parsed):
    record = parsed(["ls", "pytest"], end=True)
    assert await store.save(TENANT, PERSON, record, now=NOW) == "imported"
    found = await store.get(TENANT, PERSON, record.session_ref, now=NOW)
    assert found["record"] == record.as_dict()
    assert found["imported_at"] == stamp(NOW)
    assert found["expires_at"] == found["summary"]["expires_at"]


async def test_the_same_file_twice_changes_nothing(store, parsed):
    record = parsed()
    await store.save(TENANT, PERSON, record, now=NOW)
    before = copy.deepcopy(rows())
    assert await store.save(TENANT, PERSON, record, now=NOW + timedelta(hours=1)) == "unchanged"
    assert rows() == before


async def test_a_longer_file_replaces_the_shorter_one(store, parsed):
    short, long = parsed(["ls"]), parsed(["ls", "pwd"], end=True)
    later = NOW + timedelta(hours=1)
    await store.save(TENANT, PERSON, short, now=NOW)
    assert await store.save(TENANT, PERSON, long, now=later) == "replaced"
    assert len(rows()) == 1
    found = await store.get(TENANT, PERSON, long.session_ref, now=later)
    assert found["record"] == long.as_dict()
    assert found["imported_at"] == stamp(NOW)
    # When each event reached Aether, so a later view can show what was known then.
    assert found["arrivals"] == [
        {"at": stamp(NOW), "events": len(short.events)}, {"at": stamp(later), "events": len(long.events)}]


async def test_an_older_file_never_replaces_a_newer_one(store, parsed):
    short, long = parsed(["ls"]), parsed(["ls", "pwd"])
    await store.save(TENANT, PERSON, long, now=NOW)
    assert await store.save(TENANT, PERSON, short, now=NOW) == "older_than_stored"
    assert (await store.get(TENANT, PERSON, long.session_ref, now=NOW))["record"] == long.as_dict()


async def test_a_file_with_the_same_length_but_other_events_is_refused(store, parsed):
    first = parsed(["ls", "pwd"])
    await store.save(TENANT, PERSON, first, now=NOW)
    for other in (parsed(["ls", "cat"]), parsed(["cat", "pwd", "ls"])):
        assert other.session_ref == first.session_ref
        with pytest.raises(RecordConflict):
            await store.save(TENANT, PERSON, other, now=NOW)
    assert (await store.get(TENANT, PERSON, first.session_ref, now=NOW))["record"] == first.as_dict()


async def test_with_the_same_events_the_file_that_knows_of_more_gaps_is_the_newer_one(store, make_record):
    def with_gaps(**counts):
        record = make_record()
        gaps = {gap["kind"]: gap["count"] for gap in record["gaps"]} | counts
        record["gaps"] = [{"kind": kind, "count": count} for kind, count in sorted(gaps.items())]
        return parse_record(encode(record), now=NOW)

    older, newer = with_gaps(), with_gaps(recorder_error=2)
    assert await store.save(TENANT, PERSON, older, now=NOW) == "imported"
    assert await store.save(TENANT, PERSON, newer, now=NOW) == "replaced"
    assert await store.save(TENANT, PERSON, older, now=NOW) == "older_than_stored"
    assert (await store.get(TENANT, PERSON, newer.session_ref, now=NOW))["record"] == newer.as_dict()
    with pytest.raises(RecordConflict):       # each knows of a gap the other lacks
        await store.save(TENANT, PERSON, with_gaps(recorder_error=1, events_not_exported=1), now=NOW)


async def test_a_file_that_changes_where_the_session_ran_is_refused(store, make_record):
    record = make_record()
    await store.save(TENANT, PERSON, parse_record(encode(record), now=NOW), now=NOW)
    record["repository"] = "acme/other"
    with pytest.raises(RecordConflict):
        await store.save(TENANT, PERSON, parse_record(encode(record), now=NOW), now=NOW)


async def test_two_imports_at_once_keep_the_longer_record(store, parsed, monkeypatch):
    first, longer, longest = parsed(["ls"]), parsed(["ls", "pwd"]), parsed(["ls", "pwd", "cat"])
    await store.save(TENANT, PERSON, first, now=NOW)
    read = store._row

    async def slow_read(*args):
        row = copy.deepcopy(await read(*args))
        await asyncio.sleep(0)       # both imports read before either writes
        return row

    monkeypatch.setattr(store, "_row", slow_read)
    results = await asyncio.gather(store.save(TENANT, PERSON, longest, now=NOW),
                                   store.save(TENANT, PERSON, longer, now=NOW))
    assert results == ["replaced", "older_than_stored"]
    assert (await store.get(TENANT, PERSON, first.session_ref, now=NOW))["record"] == longest.as_dict()


async def test_comparing_a_file_writes_nothing(store, parsed):
    assert await store.compare(TENANT, PERSON, parsed(), now=NOW) == "imported"
    assert rows() == []


async def test_another_person_or_tenant_cannot_read_replace_or_delete_it(store, parsed):
    short, long = parsed(["ls"]), parsed(["ls", "pwd"])
    ref = short.session_ref
    await store.save(TENANT, PERSON, short, now=NOW)
    for tenant, person in ((TENANT, "person-2"), ("t-2", PERSON)):
        assert await store.get(tenant, person, ref, now=NOW) is None
        assert (await store.list_for(tenant, person, now=NOW))["sessions"] == []
        assert await store.delete(tenant, person, ref) is False
    with pytest.raises(SessionOwnedByAnother):
        await store.save(TENANT, "person-2", long, now=NOW)
    assert await store.save("t-2", PERSON, long, now=NOW) == "imported"   # tenants never meet
    assert (await store.get(TENANT, PERSON, ref, now=NOW))["record"] == short.as_dict()


async def test_sessions_are_listed_newest_import_first_in_pages(store, parsed):
    refs = []
    for number in range(5):
        record = parsed(session_id=f"s-{number}")
        await store.save(TENANT, PERSON, record, now=NOW + timedelta(minutes=number))
        refs.append(record.session_ref)
    seen, cursor = [], None
    while True:
        page = await store.list_for(TENANT, PERSON, now=NOW, limit=2, cursor=cursor)
        assert len(page["sessions"]) <= 2
        assert all("record" not in session for session in page["sessions"])
        seen += [session["summary"]["session_ref"] for session in page["sessions"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert seen == refs[::-1]


async def test_an_expired_record_is_not_returned_even_before_the_purge(store, parsed):
    record = parsed()
    await store.save(TENANT, PERSON, record, now=NOW)
    before, after = record.expires_at - timedelta(seconds=1), record.expires_at
    assert await store.get(TENANT, PERSON, record.session_ref, now=before) is not None
    assert await store.get(TENANT, PERSON, record.session_ref, now=after) is None
    assert (await store.list_for(TENANT, PERSON, now=after))["sessions"] == []


async def test_a_late_import_does_not_extend_the_90_days(store, parsed):
    record = parsed(start=NOW - timedelta(days=89))
    await store.save(TENANT, PERSON, record, now=NOW)
    assert await store.purge_expired(now=NOW + timedelta(days=2)) == 1
    assert rows() == []


async def test_the_purge_reads_every_page_and_respects_a_legal_hold(store, parsed, monkeypatch):
    monkeypatch.setattr("actions.agent_sessions.store._PAGE", 3)
    for number in range(10):
        await store.save(TENANT, PERSON if number else "held", parsed(session_id=f"s-{number}"), now=NOW)
    current = parsed(session_id="current", start=NOW - timedelta(minutes=1))
    await store.save(TENANT, PERSON, current, now=NOW)
    await StorageLifecycle().place_hold(TENANT, reason="inquiry", resource_type=TABLE, subject_ref="held")
    late = current.expires_at - timedelta(seconds=1)
    assert await store.purge_expired(now=late) == 9
    assert sorted(row["person_id"] for row in rows()) == ["held", PERSON]


async def test_a_session_on_legal_hold_cannot_be_deleted(store, parsed):
    record = parsed()
    await store.save(TENANT, PERSON, record, now=NOW)
    hold = await StorageLifecycle().place_hold(TENANT, reason="inquiry", subject_ref=PERSON)
    with pytest.raises(RecordOnHold):
        await store.delete(TENANT, PERSON, record.session_ref)
    await StorageLifecycle().release_hold(hold["hold_id"])
    assert await store.delete(TENANT, PERSON, record.session_ref) is True
    assert rows() == []


async def test_the_daily_retention_pass_purges_sessions(store, parsed):
    from governance.security.retention_worker import agent_session_retention_pass

    await store.save(TENANT, PERSON, parsed(), now=NOW)
    assert await agent_session_retention_pass(now=NOW + timedelta(days=91)) == 1


# ── Erasure, limits and leavers ──────────────────────────────────────────────


async def erase(person=PERSON, tenant=TENANT):
    from governance.consent import erasure_planes as planes

    subject = planes.ErasureSubject(tenant_id=tenant, user_id=person)
    return (await planes.erase_agent_session_plane(subject))[planes.AGENT_SESSION_COMPONENT]


async def test_a_person_can_import_again_after_their_own_delete(store, parsed):
    record = parsed()
    await store.save(TENANT, PERSON, record, now=NOW)
    assert await store.delete(TENANT, PERSON, record.session_ref)
    assert await store.save(TENANT, PERSON, record, now=NOW) == "imported"


async def test_an_erased_session_cannot_be_imported_again(store, parsed):
    record, longer, other = parsed(["ls"]), parsed(["ls", "pwd"]), parsed(session_id="s-2")
    await store.save(TENANT, PERSON, record, now=NOW)
    assert (await erase()).records_impacted == 1
    assert rows() == []
    for file in (record, longer):
        for person in (PERSON, "person-2"):
            with pytest.raises(ImportBlocked):
                await store.save(TENANT, person, file, now=NOW)
            with pytest.raises(ImportBlocked):
                await store.compare(TENANT, person, file, now=NOW)
    assert rows() == []
    assert await store.save(TENANT, PERSON, other, now=NOW) == "imported"
    assert await store.save("t-2", PERSON, record, now=NOW) == "imported"     # tenants never meet


async def test_the_erasure_block_holds_no_person_or_repository(store, parsed):
    record = parsed()
    await store.save(TENANT, PERSON, record, now=NOW)
    await erase()
    (block,) = _IN_MEMORY_STORES[BLOCKS].values()
    assert set(block) == {"id", "tenant_id", "created_at", "updated_at"}
    assert record.session_ref not in str(block) and PERSON not in str(block)


async def test_an_erasure_that_overlaps_an_import_still_wins(store, parsed, monkeypatch):
    record = parsed()
    await store.save(TENANT, PERSON, record, now=NOW)
    row_id = rows()[0]["id"]
    await store.delete(TENANT, PERSON, record.session_ref)
    write = store.repo.insert_if_absent

    async def erased_just_before(*args):
        await store.blocks.insert_if_absent(row_id, {"tenant_id": TENANT}, TENANT)
        return await write(*args)

    monkeypatch.setattr(store.repo, "insert_if_absent", erased_just_before)
    with pytest.raises(ImportBlocked):
        await store.save(TENANT, PERSON, record, now=NOW)
    assert rows() == []


async def test_an_erasure_stopped_by_a_legal_hold_blocks_nothing(store, parsed):
    record = parsed()
    await store.save(TENANT, PERSON, record, now=NOW)
    await StorageLifecycle().place_hold(TENANT, reason="inquiry", resource_type=TABLE, subject_ref=PERSON)
    assert (await erase()).status == "skipped_legal_hold"
    assert len(rows()) == 1 and not _IN_MEMORY_STORES.get(BLOCKS)


async def test_a_session_past_the_limit_is_refused_and_replacing_one_is_not(store, parsed, monkeypatch):
    from actions.agent_sessions import store as module

    assert module.MAX_SESSIONS == 500
    monkeypatch.setattr(module, "MAX_SESSIONS", 2)
    first, longer = parsed(["ls"]), parsed(["ls", "pwd"])
    await store.save(TENANT, PERSON, first, now=NOW)
    await store.save(TENANT, PERSON, parsed(session_id="s-2"), now=NOW)
    third = parsed(session_id="s-3")
    with pytest.raises(TooManySessions):
        await store.compare(TENANT, PERSON, third, now=NOW)
    with pytest.raises(TooManySessions):
        await store.save(TENANT, PERSON, third, now=NOW)
    assert await store.save(TENANT, PERSON, longer, now=NOW) == "replaced"
    assert await store.save(TENANT, "person-2", third, now=NOW) == "imported"   # each person has their own limit


async def test_ending_access_deletes_only_that_persons_sessions(store, parsed, monkeypatch):
    monkeypatch.setattr("actions.agent_sessions.store._PAGE", 2)
    for number in range(5):
        await store.save(TENANT, PERSON, parsed(session_id=f"s-{number}"), now=NOW)
    await store.save(TENANT, "person-2", parsed(session_id="theirs"), now=NOW)
    await store.save("t-2", PERSON, parsed(session_id="elsewhere"), now=NOW)
    assert await store.delete_for_person(TENANT, PERSON) == 5
    assert sorted((row["tenant_id"], row["person_id"]) for row in rows()) == [(TENANT, "person-2"), ("t-2", PERSON)]


async def test_a_legal_hold_keeps_a_leavers_sessions(store, parsed):
    await store.save(TENANT, PERSON, parsed(), now=NOW)
    await StorageLifecycle().place_hold(TENANT, reason="inquiry", resource_type=TABLE, subject_ref=PERSON)
    assert await store.delete_for_person(TENANT, PERSON) == 0
    assert len(rows()) == 1


async def test_expired_sessions_do_not_count_toward_the_limit(store, parsed, monkeypatch):
    monkeypatch.setattr("actions.agent_sessions.store.MAX_SESSIONS", 2)
    monkeypatch.setattr("actions.agent_sessions.store._PAGE", 1)
    await StorageLifecycle().place_hold(TENANT, reason="inquiry", resource_type=TABLE, subject_ref=PERSON)
    old = parsed(session_id="old", start=NOW - timedelta(days=80))
    await store.save(TENANT, PERSON, old, now=NOW)
    await store.save(TENANT, PERSON, parsed(session_id="current"), now=NOW)
    third, fourth = parsed(session_id="third"), parsed(session_id="fourth")
    before, after = old.expires_at - timedelta(seconds=1), old.expires_at
    with pytest.raises(TooManySessions):
        await store.compare(TENANT, PERSON, third, now=before)
    assert await store.compare(TENANT, PERSON, third, now=after) == "imported"
    assert await store.save(TENANT, PERSON, third, now=after) == "imported"
    assert len(rows()) == 3                       # the old one is still held
    with pytest.raises(TooManySessions):
        await store.save(TENANT, PERSON, fourth, now=after)
