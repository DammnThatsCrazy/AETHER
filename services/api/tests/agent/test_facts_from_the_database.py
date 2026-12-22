"""Facts read from Postgres carry the same details as facts read from memory.

The database driver returns ``json`` and ``jsonb`` columns as text. The in-memory store
never did, so only rows in the driver's own form can show a reader that forgets to decode.
"""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from ingestion.silver import writer as silver
from intelligence.agent_behavior.facts import normalize_rows
from repositories import repos

TABLE = "silver_agent_execution_facts"
COLUMNS = (("fact_id", "uuid"), ("source_event_id", "uuid"), ("tenant_id", "text"), ("agent_id", "text"),
           ("source_event_type", "text"), ("occurred_at", "timestamp with time zone"),
           ("policy_reason_codes", "jsonb"), ("payload", "jsonb"), ("reason_codes", "json"))


class Pool:
    async def fetch(self, *_args):
        return [{
            "fact_id": uuid4(), "source_event_id": uuid4(), "tenant_id": "t", "agent_id": "bot",
            "source_event_type": "agent_policy_evaluated", "occurred_at": datetime(2026, 3, 2, tzinfo=timezone.utc),
            "policy_reason_codes": '["too_costly", "not_listed"]', "reason_codes": None,
            "payload": '{"candidateSetComplete": true, "merchant": "shop-1", "note": "[1]"}',
        }]


@pytest.mark.asyncio
@pytest.mark.parametrize("paged", [True, False])
async def test_details_and_reason_codes_survive_the_database(monkeypatch, paged):
    async def pool():
        return Pool()

    monkeypatch.setattr(repos, "get_pool", pool)
    monkeypatch.setitem(silver._column_cache, TABLE, COLUMNS)
    analytics = repos.AnalyticsRepository(None)
    filters = {"tenant_id": "t", "agent_id": "bot"}
    rows = (await analytics.query_silver_page(TABLE, filters))[0] if paged else await analytics.query_silver(TABLE, filters)
    (fact,) = normalize_rows(rows, "t")
    assert fact.policy_reason_codes == ("too_costly", "not_listed")
    assert (fact.attr("candidateSetComplete"), fact.attr("merchant"), fact.attr("note")) == (True, "shop-1", "[1]")
    assert rows[0]["reason_codes"] is None
