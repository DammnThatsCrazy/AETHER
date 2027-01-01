"""Unit tests — aggregated comms graph projection (Phase 17, ADR-C6)."""

from __future__ import annotations

import os
import uuid
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BACKEND_ROOT = ROOT / "services" / "api"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import pytest

pytest.importorskip("fastapi", reason="Backend deps not installed")


def _fact(event_type: str, **extra) -> dict:
    return {
        "tenant_id": "tenant-g",
        "source_event_type": event_type,
        "source_event_id": extra.pop("source_event_id", f"src-{event_type}"),
        "occurred_at": "2026-07-01T00:00:00+00:00",
        "channel": "email",
        "message_category": "marketing",
        "organization_id": "org-1",
        "recipient_entity_id": "ent-1",
        "provider": "klaviyo",
        "provider_account_id": "acct-1",
        **extra,
    }


@pytest.fixture(autouse=True)
def _clean():
    from journeys.comms.graph_projection import reset_local_relationships
    reset_local_relationships()
    yield
    reset_local_relationships()


class TestSenderResolution:
    def test_never_uses_global_system_sender(self):
        from journeys.comms.graph_projection import resolve_sender_ref
        assert resolve_sender_ref(_fact("email_delivered")) == "org:org-1"
        assert resolve_sender_ref(_fact("email_delivered", organization_id=None,
                                        agent_id="ag-1")) == "agent:ag-1"
        assert resolve_sender_ref(_fact("email_delivered", organization_id=None,
                                        sender_entity_id="ent-9")) == "entity:ent-9"
        assert resolve_sender_ref(_fact("email_delivered", organization_id=None)) == \
            "provider_account:klaviyo:acct-1"
        bare = _fact("email_delivered", organization_id=None,
                     provider=None, provider_account_id=None)
        assert resolve_sender_ref(bare) is None  # unresolvable → no edge, never "system"


class TestAggregation:
    @pytest.mark.asyncio
    async def test_events_aggregate_into_one_relationship(self):
        from journeys.comms.graph_projection import CommsGraphProjector
        projector = CommsGraphProjector()
        agg = None
        for i in range(5):
            agg = await projector.project_fact(
                _fact("email_delivered", source_event_id=f"e-{i}")
            )
        assert agg["message_count"] == 5
        assert agg["delivered_count"] == 5
        assert agg["reply_count"] == 0

    @pytest.mark.asyncio
    async def test_no_event_node_explosion(self):
        """100 events → exactly one relationship aggregate (ADR-C6)."""
        from journeys.comms.graph_projection import (
            CommsGraphProjector, _local_relationships,
        )
        projector = CommsGraphProjector()
        for i in range(100):
            await projector.project_fact(
                _fact("email_delivered", source_event_id=f"e-{i}")
            )
        assert len(_local_relationships) == 1

    @pytest.mark.asyncio
    async def test_lifecycle_noise_and_machine_events_excluded(self):
        from journeys.comms.graph_projection import (
            CommsGraphProjector, _local_relationships,
        )
        projector = CommsGraphProjector()
        assert await projector.project_fact(_fact("email_queued")) is None
        assert await projector.project_fact(_fact("email_bounced")) is None
        assert await projector.project_fact(
            _fact("email_clicked", suspected_machine_activity=True)
        ) is None
        assert len(_local_relationships) == 0

    @pytest.mark.asyncio
    async def test_evidence_refs_bounded(self):
        from journeys.comms.graph_projection import CommsGraphProjector
        projector = CommsGraphProjector()
        agg = None
        for i in range(30):
            agg = await projector.project_fact(
                _fact("email_delivered", source_event_id=f"e-{i}")
            )
        assert len(agg["evidence_refs"]) <= 20


class TestEdgeTypes:
    @pytest.mark.asyncio
    async def test_marketing_send_is_contacted(self):
        from journeys.comms.graph_projection import CommsGraphProjector
        agg = await CommsGraphProjector().project_fact(_fact("email_delivered"))
        assert agg["edge_type"] == "CONTACTED"

    @pytest.mark.asyncio
    async def test_reply_upgrades_to_communicates_with(self):
        from journeys.comms.graph_projection import CommsGraphProjector
        agg = await CommsGraphProjector().project_fact(_fact("email_replied"))
        assert agg["edge_type"] == "COMMUNICATES_WITH"
        # inbound reply flows recipient → sender context
        assert agg["sender_ref"] == "entity:ent-1"

    @pytest.mark.asyncio
    async def test_agent_notification_layer(self):
        from journeys.comms.graph_projection import CommsGraphProjector
        agg = await CommsGraphProjector().project_fact(_fact(
            "notification_delivered", organization_id=None, agent_id="ag-7",
            message_category="operational", channel="push",
        ))
        assert agg["edge_type"] == "NOTIFIES"
        assert agg["sender_ref"] == "agent:ag-7"

    @pytest.mark.asyncio
    async def test_tenant_isolation_in_aggregate_key(self):
        from journeys.comms.graph_projection import (
            CommsGraphProjector, _local_relationships,
        )
        projector = CommsGraphProjector()
        await projector.project_fact(_fact("email_delivered"))
        await projector.project_fact({**_fact("email_delivered"), "tenant_id": "tenant-h"})
        assert len(_local_relationships) == 2


@pytest.mark.parametrize("dsn", [None, os.getenv("PAGING_TEST_DSN")])
async def test_an_older_message_does_not_move_the_relationship_dates_inward(dsn):
    from journeys.comms import graph_projection
    from journeys.measurement.row_values import parse_ts

    projector = next(v for v in vars(graph_projection).values() if isinstance(v, type) and hasattr(v, "_upsert_aggregate"))
    projector = projector.__new__(projector)
    pool = None
    if dsn:
        import asyncpg
        pool = await asyncpg.create_pool(dsn)

    async def use() -> object:
        return pool
    projector._pool = use
    sender = f"s-{uuid.uuid4()}"
    try:
        for at in ("2026-12-05T00:00:00Z", "2026-12-01T00:00:00Z", "not a time", "2026-12-03T00:00:00Z"):
            aggregate, *_ = await projector._upsert_aggregate(
                "t", sender, "r", "email", "MESSAGED", occurred_at=at, campaign_id=None, consent_purpose="marketing",
                evidence="e", confidence=0.5,
                deltas={"message_count": 1, "delivered_count": 0, "human_click_count": 0, "reply_count": 0})
    finally:
        if pool:
            await pool.close()
    assert parse_ts(aggregate["first_observed_at"]).day == 1 and parse_ts(aggregate["last_observed_at"]).day == 5
