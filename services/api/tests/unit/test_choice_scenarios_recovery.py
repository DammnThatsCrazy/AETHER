"""The agent-choice addendum's scenarios S09 (revocation and parity) and S10 (recovery and gaps), by number.

Synthetic data only, through the real projector, store, erasure and routes. ``test_silver_replay_keys.py`` and
``test_event_ids_are_text.py`` repeat the restart on a migrated PostgreSQL database.
"""
from __future__ import annotations

import dataclasses
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from actions.agent import behavior_read_model
from governance.consent import erasure_planes
from ingestion.silver import writer as silver_writer
from ingestion.silver.projectors.agent_execution_projector import AgentExecutionProjector
from intelligence.agent_choice import ghost_routes, pattern_routes
from journeys.campaign.attribution_cursor import AttributionCursorStale
from repositories.repos import reset_in_memory_stores
from shared.auth.auth import Role, TenantContext

from .test_attribution_graph import EDGES, VERTICES, FakeGraph, _graph
from .test_attribution_graph import _reader as graph_reader
from .test_attribution_reader import CAMPAIGN_ID, TENANT, FakeConversions, _conversion, _credit, _reader

DAY = datetime(2026, 12, 10, 10, tzinfo=timezone.utc)
FACTS = "silver_agent_execution_facts"


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    reset_in_memory_stores()
    silver_writer.reset_local_tables()
    monkeypatch.setattr(ghost_routes.settings, "external_agent_telemetry",
                        dataclasses.replace(ghost_routes.settings.external_agent_telemetry, enabled=True))
    yield
    silver_writer.reset_local_tables()
    reset_in_memory_stores()


def decided(n, who="pat", option="a", tenant="t"):
    """One decision of ``who``: opened, two options considered, one selected."""
    def step(kind, second, **properties):
        return {"type": kind, "messageId": f"{who}-{n}-{second}", "tenantId": tenant, "userId": who, "anonymousId": f"anon-{who}",
                "timestamp": (DAY + timedelta(minutes=n, seconds=second)).isoformat(), "context": {},
                "properties": {"agentId": "bot", "runId": f"{who}-{n}", "decisionId": f"{who}-{n}", "taskRef": f"{who}-{n}", **properties}}

    return [step("agent_candidate_considered", 1, candidateId="a"), step("agent_candidate_considered", 2, candidateId="b"),
            step("agent_action_selected", 3, candidateId=option)]


async def deliver(events):
    projector = AgentExecutionProjector()
    await silver_writer.SilverFactWriter().persist([projector.project(event) for event in events])


def caller(*permissions, tenant="t"):
    app = FastAPI()

    @app.middleware("http")
    async def signed_in(request, call_next):
        request.state.tenant = TenantContext(tenant_id=tenant, role=Role.VIEWER, permissions=list(permissions))
        return await call_next(request)

    app.include_router(pattern_routes.router)
    app.include_router(ghost_routes.router)
    return TestClient(app, raise_server_exceptions=False)


def shown(client, about="selection"):
    answer = client.get(f"/v1/choice360/patterns/{about}")
    assert answer.status_code == 200, answer.text
    return answer.json()


# ── S09: a person is erased and a join is revoked ────────────────────────────


async def test_s09_after_an_erasure_every_answer_is_as_if_the_person_had_never_worked(monkeypatch):
    monkeypatch.setattr(behavior_read_model, "WINDOW_FACT_PAGE_LIMIT", 50)      # both histories are longer than one page
    pat, sam = [e for n in range(30) for e in decided(n)], [e for n in range(25) for e in decided(n, "sam", "b")]
    manager = caller("agent:manage")
    await deliver(pat)
    alone = {about: shown(manager, about) for about in ("selection", "corrections", "dependencies", "commitments")}
    market = manager.get("/v1/choice360/ghosts").json()

    await deliver(sam)
    assert shown(manager)["decisions"] == 55
    await erasure_planes.erase_silver_plane(erasure_planes.ErasureSubject("t", "sam"))

    assert {about: shown(manager, about) for about in alone} == alone
    assert manager.get("/v1/choice360/ghosts").json() == market
    assert "sam" not in json.dumps(alone)
    assert alone["selection"]["decisions"] == 30 and alone["selection"]["source_truncated"] is False


async def test_s09_a_caller_without_the_permission_learns_nothing_not_even_a_count():
    await deliver([e for n in range(3) for e in decided(n)])
    reader, empty = caller("read"), caller("read", tenant="nobody")
    for about in ("selection", "instructions", "corrections", "dependencies", "commitments"):
        full, none = (c.get(f"/v1/choice360/patterns/{about}") for c in (reader, empty))
        assert full.status_code == none.status_code != 200
        assert full.json() == none.json()
    assert shown(caller("agent:manage", tenant="nobody"))["decisions"] == 0


def test_s09_the_command_line_and_mcp_have_no_reading_of_their_own():
    """Both call the one route, so they cannot show what it refuses or keep what it dropped."""
    catalog = json.loads((Path(__file__).resolve().parents[4] / "packages/shared/contracts/agent-operation-catalog.json").read_text())
    text = json.dumps(catalog)
    assert text.count("GET /v1/choice360/patterns/{about}") >= 1
    source = (Path(__file__).resolve().parents[4] / "packages/access-kit/src/api.mjs").read_text()
    assert source.count("/v1/choice360/patterns/") == 1


async def test_s09_a_revoked_join_leaves_the_graph_and_ends_the_pages_read_before_it():
    graph = FakeGraph(VERTICES, EDGES)
    reader = graph_reader(graph)
    before, page = await _graph(reader), await _graph(reader, max_edges=2)
    graph.edges = [e for e in graph.edges if e.edge_type != "CORRELATED_ACROSS_SOURCES"]    # the client leaves revoked edges out
    with pytest.raises(AttributionCursorStale):
        await _graph(reader, max_edges=2, continuation_token=page["continuation_token"])
    after = await _graph(reader)
    gone = {e["id"] for e in before["edges"]} - {e["id"] for e in after["edges"]}
    assert len(gone) == 1 and before["credits"] == after["credits"]
    assert not any(e["type"] == "CORRELATED_ACROSS_SOURCES" for e in after["edges"])


# ── S10: a worker restarts, a row is missing, edges change between pages ─────


async def test_s10_a_replay_in_any_order_changes_no_number():
    events = [e for n in range(4) for e in decided(n)]
    manager = caller("agent:manage")
    await deliver(events)
    once = shown(manager)
    await deliver(events[::-1] + events)                        # the worker stopped before it could say it was done
    assert shown(manager) == once
    assert len(silver_writer._local_tables[FACTS]) == len(events)


async def test_s10_a_missing_conversion_row_is_a_gap_and_not_an_absence():
    credits = [_credit("cr-1", "conv-1", CAMPAIGN_ID, "1.000000", net="100.00")]
    reader = _reader(credits)
    whole = await reader.list_conversions(TENANT, CAMPAIGN_ID)
    reader._conversions = FakeConversions()
    listed = await reader.list_conversions(TENANT, CAMPAIGN_ID)
    # The credit is still counted, so the totals still reconcile to the run. Its money is not known.
    assert [c["campaign_weight"] for c in listed["conversions"]] == [c["campaign_weight"] for c in whole["conversions"]]
    assert (listed["conversions"][0]["monetary_state"], listed["conversions"][0]["attributed_net"]) == ("unavailable", None)
    explained = await reader.explain_conversion(TENANT, CAMPAIGN_ID, "conv-1")
    assert (explained["state"], explained["reason"], explained["conversion"]["money"]) == ("unavailable", "conversion_row_missing", None)


async def test_s10_another_workspaces_conversion_is_still_not_found():
    from journeys.campaign.attribution_reader import AttributionNotFound

    reader = _reader([_credit("cr-1", "conv-1", "c-other", "1.000000")])
    reader._conversions = FakeConversions()
    with pytest.raises(AttributionNotFound):
        await reader.explain_conversion(TENANT, CAMPAIGN_ID, "conv-1")
    reader = _reader([_credit("cr-1", "conv-1", CAMPAIGN_ID, "1.000000")])
    reader._conversions = FakeConversions(_conversion(tenant_id="tenant-b"))
    reader._conversions.get = lambda *_: _foreign()
    with pytest.raises(AttributionNotFound):
        await reader.explain_conversion(TENANT, CAMPAIGN_ID, "conv-1")


async def _foreign():
    return _conversion(tenant_id="tenant-b")
