"""Views, clicks, shares and replies on the exact version of a post (WO-48)."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from ingestion.silver import writer as writer_module
from ingestion.silver.dispatcher import SilverDispatcher
from ingestion.silver.repositories import social_facts as sf
from ingestion.silver.writer import SilverFactWriter
from services.social360.content_evidence import content_evidence
from services.social360.ingest import SocialRecord, SocialRecordsBody, ingest_social_records

T = "t-posts"
DAY = "2026-12-{:02d}T12:00:00+00:00"


@pytest.fixture(autouse=True)
def intake(monkeypatch):
    """The real intake, read back by the real projectors. Bronze keeps the first event of an ID, as its table does."""
    seen: dict[str, dict] = {}

    class Bronze:
        def __init__(self, _name):
            pass

        async def ingest(self, *, provider_record_id, payload, **_):
            seen.setdefault(provider_record_id, payload)

    async def publish(_event):
        return None

    # Memory stores, also in the CI job that sets a database for the last test of this file.
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr("repositories.repos._pool", None)
    monkeypatch.setattr("repositories.lake.BronzeRepository", Bronze)
    monkeypatch.setattr("dependencies.providers.get_registry", lambda: SimpleNamespace(producer=SimpleNamespace(publish=publish)))
    sf.reset_local_stores()
    writer_module.reset_local_tables()
    yield seen
    sf.reset_local_stores()
    writer_module.reset_local_tables()


async def send(seen, *records, platform="x", tenant=T):
    body = SocialRecordsBody(platform=platform, records=[
        SocialRecord(kind=kind, provider_record_id=ref, occurred_at=DAY.format(day), fields=fields) for kind, ref, day, fields in records])
    await ingest_social_records(tenant, body, signature_verified=False)
    for event in seen.values():
        outcome = await SilverDispatcher().project_with_outcome({
            "type": event["event_type"], "messageId": event["event_id"], "timestamp": event["timestamp"],
            "context": event["context"], "properties": event["properties"]})
        await SilverFactWriter().persist(outcome.results)


def post(ref, day, digest, **more):
    return "content", ref, day, {
        "provider_content_id": ref, "author_social_identity_ref": "x:maker", "content_type": "post", "published_at": DAY.format(1),
        "content_hash": digest, **more}


def did(ref, day, kind, who, on, **more):
    return "interaction", ref, day, {"interaction_type": kind, "actor_social_identity_ref": who, "content_ref": on, **more}


async def test_each_action_meets_the_version_that_was_up_and_an_edit_is_not_dropped(intake):
    await send(intake, post("p1", 1, "one", campaign_ref="spring", creative_ref="ad-7"), post("p1", 5, "two", edited_at=DAY.format(5)),
               did("v", 2, "view", "x:ana", "x:p1"), did("c", 6, "click", "x:ana", "p1", link_ref="https://a.example/l", campaign_ref="spring"),
               did("s", 7, "share", "x:bo", "p1", content_hash="one"), did("r", 8, "reply", "x:cy", "p1", content_hash="unknown"))
    seen = await content_evidence(T, "x:p1")
    assert [(v["version"], v["hash"]) for v in seen["versions"]] == [(1, "one"), (2, "two")]
    assert [(i["kind"], i["version"], i["version_known"]) for i in seen["interactions"]] == [
        ("view", 1, "by_time"), ("click", 2, "by_time"), ("share", 1, "stated"), ("reply", None, "stated_version_not_on_record")]
    assert seen["interactions"][1]["link_ref"] == "https://a.example/l"
    assert (seen["versions"][0]["campaign"], seen["versions"][0]["creative"]) == ("spring", "ad-7")
    assert seen["accounts"] == {"all": 3, "by_kind": {"click": 1, "reply": 1, "share": 1, "view": 1}}


async def test_an_action_before_the_first_known_version_is_not_forced_onto_it(intake):
    await send(intake, post("p1", 9, "one", edited_at=DAY.format(9)), did("v", 2, "view", "x:ana", "p1"))
    (view,) = (await content_evidence(T, "x:p1"))["interactions"]
    assert (view["version"], view["version_known"]) == (None, "before_the_first_known_version")


async def test_shared_words_followers_a_wallet_or_a_device_make_nobody_a_reader(intake):
    await send(
        intake, post("p1", 1, "same"), post("p2", 2, "same"), did("v", 3, "view", "x:ana", "p2", wallet="0x1", device_id="d1"),
        did("odd", 3, "view", "x:cy", None, wallet="0x1", device_id="d1", content_hash="same"),
        ("metric", "m", 3, {"metric_name": "follower_count", "value": 9000, "social_identity_ref": "x:maker"}))
    seen = await content_evidence(T, "x:p1")
    assert (seen["interactions"], seen["accounts"]["all"]) == ([], 0)
    assert float(seen["potential_audience"]["followers"]) == 9000


async def test_a_quote_is_its_own_post_and_its_viewers_are_not_added(intake):
    await send(intake, post("p1", 1, "one"), post("q1", 2, "q", parent_content_ref="x:p1", root_content_ref="x:p1"),
               did("v1", 3, "view", "x:ana", "p1"), did("v2", 3, "view", "x:bo", "q1"), did("v3", 3, "view", "x:cy", "q1"))
    seen, quote = await content_evidence(T, "x:p1"), await content_evidence(T, "x:q1")
    assert (seen["accounts"]["all"], seen["derived"]) == (1, ["x:q1"])
    assert (quote["accounts"]["all"], quote["parent"]) == (2, "x:p1")


async def test_the_same_post_number_on_another_platform_or_tenant_is_another_post(intake):
    await send(intake, post("p1", 1, "one"), did("v", 2, "view", "x:ana", "p1"))
    await send(intake, did("v", 2, "view", "farcaster:bo", "p1"), platform="farcaster")
    assert (await content_evidence(T, "x:p1"))["accounts"]["all"] == 1
    assert await content_evidence("someone-else", "x:p1") is None


async def test_a_deleted_post_is_withdrawn_with_all_that_was_on_it(intake):
    await send(intake, post("p1", 1, "one"), did("v", 2, "view", "x:ana", "p1"))
    await send(intake, post("p1", 4, None, deleted_at=DAY.format(4)))
    assert await content_evidence(T, "x:p1") == {
        "content": "x:p1", "platform": "x", "state": "withdrawn", "deleted_at": DAY.format(4)}


async def test_the_same_report_twice_changes_nothing_and_a_return_visit_is_one_account(intake):
    records = (post("p1", 1, "one"), did("v1", 2, "view", "x:ana", "p1"), did("v2", 3, "impression", "x:ana", "p1"))
    await send(intake, *records)
    first = await content_evidence(T, "x:p1")
    await send(intake, *records)
    assert await content_evidence(T, "x:p1") == first
    assert (first["accounts"]["all"], first["times"]) == (1, {"view": 2})


def test_the_reads_run_on_a_real_database(database, monkeypatch):
    asyncpg = pytest.importorskip("asyncpg")
    from tests.agent_correlation.test_batched_reads_postgres import _dsn

    async def go():
        pool = await asyncpg.create_pool(_dsn(database), min_size=1, max_size=2)

        async def connected():
            return pool

        monkeypatch.setattr(sf, "get_pool", connected)
        try:
            base = {"tenant_id": T, "provider_identity": "x", "source_event_type": "social", "source_scope": "tenant_imported",
                    "evidence_basis": "imported_source"}
            await sf.SocialContentFactsRepository().upsert({
                **base, "source_event_id": "e1", "idempotency_key": "e1", "occurred_at": DAY.format(1), "content_id": "x:p1",
                "provider_content_id": "p1", "author_social_identity_ref": "x:maker", "content_type": "post", "content_hash": "one",
                "payload": {"creative_ref": "ad-7"}, "provider_record_ref": "p1"})
            await sf.SocialInteractionFactsRepository().upsert({
                **base, "source_event_id": "e2", "idempotency_key": "e2", "occurred_at": DAY.format(2), "content_ref": "p1",
                "interaction_id": "i", "interaction_type": "view", "actor_social_identity_ref": "x:ana", "payload": {}, "provider_record_ref": "v"})
            return await content_evidence(T, "x:p1")
        finally:
            await pool.close()

    seen = asyncio.run(go())
    assert (seen["versions"][0]["creative"], seen["interactions"][0]["version"], seen["accounts"]["all"]) == ("ad-7", 1, 1)


@pytest.fixture(scope="module")
def database():
    from tests.agent_correlation import test_batched_reads_postgres as postgres

    if not postgres.ADMIN_DSN:
        pytest.skip("MIGRATION_TEST_ADMIN_DSN not set")
    yield from postgres.database.__wrapped__()
