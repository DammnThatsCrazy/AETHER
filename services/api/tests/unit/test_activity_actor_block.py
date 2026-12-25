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
        {"event_id": "a", "actor": actor_block({"user_id": "u1"}), "automation": "human"},
        {"event_id": "b", "actor": actor_block({"user_id": "u1"}, validated_marker=MARKER),
         "automation": "automated"},
        {"event_id": "c"},
    ]

    class _Composer:
        async def get_timeline(self, *, automation=None, **kwargs):
            want = None if automation == "not_recorded" else automation
            return [r for r in rows if automation is None or r.get("automation") == want]

    tenant = SimpleNamespace(tenant_id="t1", require_permission=lambda _p: None)
    request = SimpleNamespace(state=SimpleNamespace(tenant=tenant))
    out = (await get_timeline("u1", request, _Composer(), limit=100, event_type=None, automation=None))["data"]
    assert out["actors"]["byAutomation"]["automated"] == 1
    assert out["actors"]["byAutomation"]["not_recorded"] == 1
    agents = (await get_timeline("u1", request, _Composer(), limit=100, event_type=None, automation="automated"))["data"]
    assert [e["event_id"] for e in agents["events"]] == ["b"]
    with pytest.raises(BadRequestError):
        await get_timeline("u1", request, _Composer(), limit=100, event_type=None, automation="robot")


@pytest.mark.asyncio
async def test_automation_filter_runs_before_the_limit():
    """Many recent agent events must not crowd the person's events out of a filtered page."""
    from identity.profile.composer import ProfileComposer
    from ingestion.ingestion.workers import build_analytics_event_record
    from repositories.repos import AnalyticsRepository

    from dependencies.providers import get_cache

    repo = AnalyticsRepository(get_cache())
    for i in range(3):
        record = build_analytics_event_record(
            {"user_id": "u-limit", "event": "page", "occurred_at": f"2026-12-01T09:0{i}:00Z"},
            tenant_id="t-limit", event_id=f"h{i}")
        assert record["automation"] == "human"
        await repo._events.insert(f"h{i}", {**record, "canonical_entity_id": "u-limit",
                                            "created_at": f"2026-12-01T09:0{i}:00Z"})
    for i in range(10):
        await repo._events.insert(f"a{i}", {"event_id": f"a{i}", "tenant_id": "t-limit",
                                            "canonical_entity_id": "u-limit", "automation": "automated",
                                            "created_at": f"2026-12-02T09:{i:02d}:00Z"})
    await repo._events.insert("old", {"event_id": "old", "tenant_id": "t-limit",
                                      "canonical_entity_id": "u-limit", "created_at": "2026-11-01T00:00:00Z"})
    composer = ProfileComposer.__new__(ProfileComposer)
    composer._analytics = repo
    humans = await composer.get_timeline("u-limit", "t-limit", limit=3, automation="human")
    assert sorted(e["event_id"] for e in humans) == ["h0", "h1", "h2"]
    legacy = await composer.get_timeline("u-limit", "t-limit", limit=3, automation="not_recorded")
    assert [e["event_id"] for e in legacy] == ["old"]


def test_a_client_agent_claim_keeps_only_safe_identity_fields():
    """An email, IP or token-bearing URL in a claim never reaches the stored actor block."""
    payload = {
        "event_type": "page", "user_id": "u1", "session_id": "s1",
        "properties": {"agent": {
            "id": "agent-x", "name": "helper", "owner": "a@b.com", "ip": "10.0.0.1",
            "version": "203.0.113.9", "model": "https://ex.com/m?token=secret#frag",
            "provider": "alice@example.com",
        }},
    }
    block = actor_block(payload)
    claim = block["sourceReported"]["agent"]
    assert claim == {"id": "agent-x", "name": "helper", "model": "https://ex.com/m"}
    record = build_analytics_event_record(payload, tenant_id="t1", event_id="e1")
    blob = repr(record)
    for leaked in ("a@b.com", "10.0.0.1", "203.0.113.9", "token=secret", "alice@example.com"):
        assert leaked not in blob


def test_a_claim_the_filter_empties_still_keeps_the_event_unknown():
    """Filtering decides what is stored, never whether an agent was claimed."""
    for agent in ({"id": "alice@example.com"}, "alice@example.com"):
        payload = {"event_type": "page", "user_id": "u1", "session_id": "s1", "context": {"agent": agent}}
        block = actor_block(payload)
        assert block["automation"] == "unknown"
        assert block["basis"] == "unvalidated_agent_claim"
        assert block["sourceReported"] == {"agent": {}}
        assert "alice@example.com" not in repr(block)
