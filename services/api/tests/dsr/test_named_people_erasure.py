"""A person can be named inside somebody else's event: who signed, who paid, who checked, who approved.

Erasing that person has to reach every copy of such an event, and no replay or late delivery may bring
the name back. Somebody else's events, and another tenant's, stay.
"""
from __future__ import annotations

import json
import os

import pytest

from governance.consent import erasure_planes
from governance.consent.erasure_fence import erasure_fences_event, record_erasure_markers
from repositories.repos import _IN_MEMORY_STORES, reset_in_memory_stores
from shared.privacy.named_people import (
    ACTOR_FIELDS,
    FEED_ROLES,
    PERSON_KEYS,
    PROPERTY_FIELDS,
    event_names_sql,
    named_in_properties,
    named_people,
    properties_name_sql,
)

SAM = erasure_planes.ErasureSubject("t", "sam")


@pytest.fixture(autouse=True)
def clean():
    from ingestion.silver import writer

    reset_in_memory_stores()
    writer.reset_local_tables()
    yield
    writer.reset_local_tables()
    reset_in_memory_stores()


def event(name, tenant="t", *, actor=None, **properties):
    """An event of Pat's agent, in the shape the intake stores."""
    return {"type": "agent_outcome_recorded", "event_type": "agent_outcome_recorded", "event_id": name, "messageId": name,
            "tenant_id": tenant, "tenantId": tenant, "user_id": "pat", "anonymous_id": "anon-pat", "session_id": "s",
            "timestamp": "2026-12-01T10:00:00Z", "received_at": "2026-12-01T10:00:00Z",
            "context": {"actor_context": actor or {}}, "properties": {"runId": "r1", "agentId": "bot", **properties}}


@pytest.mark.parametrize("key", PERSON_KEYS)
def test_every_field_that_can_name_a_person_is_read_in_both_spellings(key):
    snake = "".join(f"_{c.lower()}" if c.isupper() else c for c in key)
    assert named_people(event("e", **{key: "sam"})) == named_people(event("e", **{snake: "sam"})) == {"sam"}


def test_the_person_behind_the_work_is_named_in_the_context():
    assert named_people(event("e", actor={"principal": "sam"})) == {"sam"}
    assert named_people({"context": {"beneficiaryActorId": "sam"}}) == {"sam"}
    assert named_people(event("e", signerRef=["sam"], offerId="sam")) == set()
    assert named_people({}) == set()


def test_the_parties_of_a_financial_report_are_named():
    from typing import get_args

    from actions.agentic_observability.mcp_feed import _Role

    assert set(FEED_ROLES) == set(get_args(_Role))
    sam = {"kind": "human", "id": "sam"}
    for role in FEED_ROLES:
        assert named_people(event("e", mcpFeed={"participants": {role: sam}})) == {"sam"}
    assert named_people(event("e", mcpFeed={"subject": sam, "provider": "bank"})) == {"sam"}
    assert named_people(event("e", mcpFeed={"provider": "sam", "participants": "sam"})) == set()


async def _facts(*events):
    from ingestion.silver.projectors.agent_execution_projector import AgentExecutionProjector
    from ingestion.silver.writer import SilverFactWriter

    await SilverFactWriter().persist([AgentExecutionProjector().project(e) for e in events])


def _left():
    from ingestion.silver import writer

    return sorted(row["source_event_id"] + row["tenant_id"] for row in writer._local_tables["silver_agent_execution_facts"].values())


async def test_the_processed_facts_that_name_the_person_go():
    await _facts(event("signed", signerRef="sam"), event("paid", payer_ref="sam"), event("own", signerRef="pat"),
                 event("feed", mcpFeed={"participants": {"payer": {"kind": "human", "id": "sam"}}}),
                 event("signed", "other", signerRef="sam"))
    receipts = await erasure_planes.erase_silver_plane(SAM)
    assert receipts[erasure_planes.SILVER_FACTS_COMPONENT].records_impacted == 3
    assert _left() == ["ownt", "signedother"]


async def test_the_raw_events_and_the_outbox_that_name_the_person_go():
    from ingestion.ingestion.bronze_bulk import BronzeSDKEvent, OutboxEvent, ingest_many

    raw = [event("signed", signerRef="sam"), event("behind", actor={"principal": "sam"}), event("own", signerRef="pat"),
           event("feed", mcpFeed={"subject": {"kind": "human", "id": "sam"}}),
           event("signed", "other", signerRef="sam")]
    await ingest_many(
        [BronzeSDKEvent(tenant_id=e["tenant_id"], event_id=e["event_id"], schema_version="2.0", batch_id="b", event_type=e["type"],
                        event_family="agent", event_timestamp=e["timestamp"], received_at=e["received_at"], session_id="s",
                        anonymous_id="anon-pat", user_id="pat", entity_id="pat", payload=e) for e in raw],
        [OutboxEvent(tenant_id=e["tenant_id"], event_id=e["event_id"], topic="sdk.events.validated", partition_key="pat",
                     payload=e) for e in raw])
    await erasure_planes.erase_bronze_plane(SAM)
    for table in ("bronze_sdk_events", "event_outbox"):
        kept = sorted(row["event_id"] + row["tenant_id"] for row in _IN_MEMORY_STORES[table].values() if row["payload"])
        assert kept == ["ownt", "signedother"], table


def test_a_packed_copy_that_names_the_person_goes():
    from shared.storage.lifecycle import _record_matches_subject

    assert _record_matches_subject({"user_id": "pat", "payload": event("signed", signerRef="sam")}, "sam")
    assert not _record_matches_subject({"user_id": "pat", "payload": event("own", signerRef="pat")}, "sam")


async def test_an_event_that_names_the_person_is_not_written_back():
    async def fenced(**more):
        return await erasure_fences_event("t", user_id="pat", anonymous_id=None, received_at="2026-12-01T10:00:00Z", **more)

    await record_erasure_markers("t", user_id="sam", anonymous_id=None, submitted_at="2026-12-02T00:00:00Z")
    assert await fenced(named={"sam"})
    assert not await fenced(named={"pat"})
    assert not await fenced()


async def test_the_analytics_events_that_name_the_person_go():
    from dependencies.providers import get_cache
    from repositories.repos import AnalyticsRepository

    analytics = AnalyticsRepository(get_cache())
    for e in (event("signed", signerRef="sam"), event("own", signerRef="pat"), event("signed", "other", signerRef="sam")):
        await analytics._events.insert(e["tenant_id"] + e["event_id"], e)
    assert (await analytics.erase_subject("t", "sam"))["events_deleted"] == 1
    kept = [row for row in analytics._events._store.values() if row.get("event_id")]
    assert sorted(row["event_id"] + row["tenant_id"] for row in kept) == ["ownt", "signedother"]


@pytest.mark.skipif(not os.getenv("ANALYTICS_TEST_DATABASE_URL"), reason="ANALYTICS_TEST_DATABASE_URL not set")
async def test_the_database_reads_the_same_fields():
    import asyncpg

    events = [event("e", **{key: "sam"}) for key in PROPERTY_FIELDS]
    events += [event("e", actor={key: "sam"}) for key in ACTOR_FIELDS]
    events += [event("e", mcpFeed={"participants": {role: {"kind": "human", "id": "sam"}}}) for role in FEED_ROLES]
    events += [event("e", mcpFeed={"subject": {"kind": "human", "id": "sam"}}), event("e", mcpFeed="sam"),
               event("e", mcpFeed={"provider": "sam", "participants": ["sam"]})]
    events += [{"actorContext": {"principal": "sam"}}, {"context": {"beneficiaryActorId": "sam"}},
               event("e"), event("e", signerRef="pat"), event("e", signerRef=["sam"]), {}, {"properties": None}, {"properties": "sam"}]
    in_properties = properties_name_sql("v.e->'properties'", "$2::text[]")
    conn = await asyncpg.connect(os.environ["ANALYTICS_TEST_DATABASE_URL"])
    try:
        for one in events:
            found = await conn.fetchrow(
                f"SELECT {event_names_sql('v.e', '$2::text[]')} AS event, {in_properties} AS properties FROM (SELECT $1::jsonb AS e) v", json.dumps(one), ["sam"])
            assert found["event"] is ("sam" in named_people(one)), one
            assert found["properties"] is ("sam" in named_in_properties(one.get("properties"))), one
    finally:
        await conn.close()
