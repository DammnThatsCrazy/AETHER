"""C3: Geographic 360 "as of" composes on graph history, not on the current store."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import pytest

from repositories.graph_mutation_ledger import (
    GraphMutationLedgerRepository,
    reset_graph_ledger_memory,
)
from repositories.repos import reset_in_memory_stores

from test_location_authority import TENANT, _consent, _policy  # noqa: E402


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    import config.settings as settings_module
    import shared.graph.graph as graph_module
    from shared.graph.graph import GraphClient

    monkeypatch.setattr(
        settings_module.settings, "temporal_observatory",
        settings_module.TemporalObservatoryConfig(mutation_gateway_mode="shadow"),
    )
    client = GraphClient()
    monkeypatch.setattr(graph_module, "get_graph_client", lambda: client)
    reset_in_memory_stores()
    reset_graph_ledger_memory()
    yield client
    reset_in_memory_stores()
    reset_graph_ledger_memory()


async def _declare(entity, city, region, country="US"):
    from graph.geo.location_producers import record_address

    return await record_address(TENANT, entity_id=entity, role="declared_address",
                                address={"country": country, "region": region, "city": city},
                                source="declared_address", provider="test")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@pytest.mark.asyncio
async def test_as_of_returns_where_history_said_the_subject_was(_env):
    from graph.geographic360.history import historical_view

    await _policy(["declared_address"])
    await _consent("person-1")
    await _declare("person-1", "San Francisco", "CA")
    await asyncio.sleep(0.01)
    between = _now()
    await asyncio.sleep(0.01)
    await _declare("person-1", "Austin", "TX")

    then = await historical_view(TENANT, "entity", "person-1", between, graph_client=_env)
    assert [f.city for f in then.posture.facts] == ["San Francisco"]
    now = await historical_view(TENANT, "entity", "person-1", _now(), graph_client=_env)
    assert [f.city for f in now.posture.facts] == ["Austin"]
    before = await historical_view(TENANT, "entity", "person-1", "2020-01-01T00:00:00+00:00",
                                   graph_client=_env)
    assert before.posture is None and "no location" in before.missing_reason


@pytest.mark.asyncio
async def test_an_erased_location_is_structure_only_in_history(_env):
    from governance.consent.erasure_planes import _revoke_graph_edges
    from graph.geographic360.history import historical_view

    await _policy(["declared_address"])
    await _consent("person-2")
    await _declare("person-2", "Boston", "MA")
    await asyncio.sleep(0.01)
    then = _now()
    await asyncio.sleep(0.01)
    await _revoke_graph_edges(TENANT, {"person-2"})  # the erasure's edge tombstones

    view = await historical_view(TENANT, "entity", "person-2", then, graph_client=_env)
    (fact,) = view.posture.facts
    assert fact.precision_state == "suppressed"
    assert len(await GraphMutationLedgerRepository().list_erasure_records(TENANT)) == 1


@pytest.mark.asyncio
async def test_provider_answers_as_of_from_history_and_never_passes_off_current_data():
    from graph.geographic360.provider import Geographic360Provider
    from shared.intelligence_projections.contracts import ProjectionRequest

    await _policy(["declared_address"])
    await _consent("person-3")
    await _declare("person-3", "Denver", "CO")
    request = ProjectionRequest.model_validate({
        "tenantId": TENANT, "projectionId": "geographic360",
        "subject": {"kind": "entity", "id": "person-3"},
        "temporalMode": "as_of", "timeRange": {"from": "2020-01-01T00:00:00+00:00"},
    })
    from shared.intelligence_projections.registry import ProviderRegistry

    context = await ProviderRegistry().build_context("geographic360", request)
    result = await Geographic360Provider().project(request, context)
    assert result.temporalMode == "as_of"
    summary = next(s for s in result.sections if s.id == "summary")
    assert summary.state == "unknown"  # nothing was known then; current Denver is not shown

    no_anchor = ProjectionRequest.model_validate({
        "tenantId": TENANT, "projectionId": "geographic360",
        "subject": {"kind": "entity", "id": "person-3"}, "temporalMode": "as_of"})
    result = await Geographic360Provider().project(no_anchor, context)
    assert result.temporalMode == "window"
