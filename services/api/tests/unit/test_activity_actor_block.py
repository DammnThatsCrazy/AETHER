"""One actor block on recorded activity: who acted, for whom, person or automation."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from ingestion.ingestion.workers import build_analytics_event_record
from shared.activity.actor import actor_block, summarize_actors

MARKER = {"deployment_id": "dep-1", "agent_id": "agent-1", "attested": True}


def test_a_validated_agent_is_the_performer_and_the_person_the_principal():
    block = actor_block({"user_id": "u1", "session_id": "s1"}, validated_marker=MARKER)
    assert block["automation"] == "automated"
    assert block["performer"] == {"kind": "agent", "agentId": "agent-1", "deploymentId": "dep-1"}
    assert block["principal"] == {"kind": "person", "sdkId": "u1"}
    assert block["executionIdentity"]["attested"] is True
    assert block["basis"] == "validated_agent_deployment"


def test_a_person_in_their_own_session_is_human():
    block = actor_block({"user_id": "u1", "session_id": "s1"})
    assert block["automation"] == "human"
    assert block["performer"] == block["principal"] == {"kind": "person", "sdkId": "u1"}
    assert block["executionIdentity"] == {"kind": "session", "id": "s1"}


def test_a_client_claimed_agent_is_unknown_not_human_and_not_promoted():
    payload = {"user_id": "u1", "context": {"agentDeployment": {"id": "dep-x", "name": "Bot"}}}
    block = actor_block(payload)
    assert block["automation"] == "unknown"
    assert block["performer"] is None
    assert block["sourceReported"]["agent"]["id"] == "dep-x"
    assert block["basis"] == "unvalidated_agent_claim"


def test_no_identity_is_unknown():
    assert actor_block({})["automation"] == "unknown"


def test_the_analytics_row_carries_the_block_from_the_server_marker_only():
    payload = {"event_type": "track", "user_id": "u1", "session_id": "s1",
               "timestamp": "2026-12-01T00:00:00Z", "validated_agent_deployment": MARKER}
    row = build_analytics_event_record(payload, tenant_id="t1", event_id="e1")
    assert row["actor"]["automation"] == "automated"
    forged = build_analytics_event_record(
        {"event_type": "track", "user_id": "u1", "timestamp": "2026-12-01T00:00:00Z",
         "validated_agent_deployment": {"agent_id": "agent-1"}},  # no deployment id: not valid
        tenant_id="t1", event_id="e2",
    )
    assert forged["actor"]["automation"] == "human"


def test_summary_counts_old_rows_as_not_recorded():
    rows = [
        {"actor": actor_block({"user_id": "u1"})},
        {"actor": actor_block({"user_id": "u1"}, validated_marker=MARKER)},
        {"actor": actor_block({"user_id": "u1"}, validated_marker={**MARKER, "agent_id": "agent-2"})},
        {"event_type": "legacy"},
    ]
    summary = summarize_actors(rows)
    assert summary["byAutomation"]["human"] == 1
    assert summary["byAutomation"]["automated"] == 2
    assert summary["byAutomation"]["not_recorded"] == 1
    assert summary["distinctAgents"] == 2


@pytest.mark.asyncio
async def test_timeline_reports_actors_and_filters_by_automation():
    from identity.profile.routes import get_timeline
    from shared.common.common import BadRequestError

    rows = [
        {"event_id": "a", "actor": actor_block({"user_id": "u1"})},
        {"event_id": "b", "actor": actor_block({"user_id": "u1"}, validated_marker=MARKER)},
        {"event_id": "c"},
    ]

    class _Composer:
        async def get_timeline(self, **kwargs):
            return list(rows)

    tenant = SimpleNamespace(tenant_id="t1", require_permission=lambda _p: None)
    request = SimpleNamespace(state=SimpleNamespace(tenant=tenant))
    out = (await get_timeline("u1", request, _Composer(), limit=100, event_type=None, automation=None))["data"]
    assert out["actors"]["byAutomation"]["automated"] == 1
    assert out["actors"]["byAutomation"]["not_recorded"] == 1
    agents = (await get_timeline("u1", request, _Composer(), limit=100, event_type=None, automation="automated"))["data"]
    assert [e["event_id"] for e in agents["events"]] == ["b"]
    with pytest.raises(BadRequestError):
        await get_timeline("u1", request, _Composer(), limit=100, event_type=None, automation="robot")
