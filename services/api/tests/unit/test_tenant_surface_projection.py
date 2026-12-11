"""WO-15 step 2f: projections read effective tenant-surface assignments."""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

import pytest

from identity.profile.profile360_provider import EventRead, _with_surface_activity
from ingestion.ingestion.workers import build_analytics_event_record
from repositories.repos import reset_in_memory_stores
from tenancy.surfaces import assignment, projection
from tenancy.surfaces.backfill import TenantSurfaceCorrectionRepository

TENANT = "tenant_surface_projection"


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    reset_in_memory_stores()
    monkeypatch.setattr(assignment, "surfaces_enabled", lambda: True)
    yield
    reset_in_memory_stores()


def _row(event_id: str, surface: str | None, status: str | None = "resolved") -> dict[str, Any]:
    row: dict[str, Any] = {"tenant_id": TENANT, "event_id": event_id, "canonical_entity_id": "ent_1"}
    if status:
        row["tenant_surface_status"] = status
    if surface:
        row["tenant_surface_id"] = surface
    return row


def test_analytics_rows_keep_the_ingestion_stamp():
    payload = {"event_type": "page", "timestamp": "2026-12-01T00:00:00Z",
               "context": {"tenant_surface": {"id": "ts_us", "status": "resolved", "rule": "sdk_key",
                                              "mapping_version": 3}}}
    record = build_analytics_event_record(payload, tenant_id=TENANT, event_id="e1")
    assert record["tenant_surface_id"] == "ts_us" and record["tenant_surface_status"] == "resolved"

    unstamped = build_analytics_event_record({"event_type": "page"}, tenant_id=TENANT, event_id="e2")
    assert "tenant_surface_id" not in unstamped and "tenant_surface_status" not in unstamped


@pytest.mark.asyncio
async def test_a_correction_wins_over_the_ingestion_stamp():
    repo = TenantSurfaceCorrectionRepository()
    await repo.insert(repo.key(TENANT, "e1"), {"tenant_id": TENANT, "event_id": "e1",
                                               "current": {"id": "ts_eu", "status": "resolved"}})
    await repo.insert(repo.key("other", "e2"), {"tenant_id": "other", "event_id": "e2",
                                                "current": {"id": "ts_x", "status": "resolved"}})
    effective = await projection.effective_surfaces(TENANT, [_row("e1", "ts_us"), _row("e2", "ts_us"),
                                                             _row("e3", None, None)])
    assert effective["e1"] == {"id": "ts_eu", "status": "resolved", "source": "correction"}
    assert effective["e2"] == {"id": "ts_us", "status": "resolved", "source": "ingestion"}
    assert effective["e3"] is None


def test_the_dimension_counts_by_surface_and_reports_unplaced_events():
    dimension = projection.surface_activity_dimension({
        "e1": {"id": "ts_us", "status": "resolved", "source": "ingestion"},
        "e2": {"id": "ts_us", "status": "proposed", "source": "ingestion"},
        "e3": {"id": "ts_eu", "status": "resolved", "source": "correction"},
        "e4": {"id": None, "status": "unresolved", "source": "ingestion"},
        "e5": None,
    })
    assert dimension["state"] == "observed"
    assert dimension["surfaces"] == [{"tenant_surface_id": "ts_eu", "events": 1},
                                     {"tenant_surface_id": "ts_us", "events": 2}]
    assert dimension["unplaced_events"] == 2 and dimension["corrected_events"] == 1

    none_placed = projection.surface_activity_dimension({"e1": None})
    assert none_placed["state"] == "unknown" and none_placed["reason"] == "no_event_assigned_to_a_surface"
    assert projection.surface_activity_dimension({})["reason"] == "no_events_in_window"


@dataclass
class _Section:
    id: str
    content: Any

    def model_copy(self, update):
        return replace(self, **update)


@dataclass
class _Result:
    sections: list

    def model_copy(self, update):
        return replace(self, **update)


@dataclass
class _Request:
    tenantId: str = TENANT


def _result() -> _Result:
    items = [{"kind": "observation", "id": "e1"}, {"kind": "observation", "id": "e2"},
             {"kind": "graph_mutation", "id": "m1"}]
    return _Result([_Section("state", {"dimensions": []}), _Section("timeline", {"items": items})])


@pytest.mark.asyncio
async def test_profile_state_and_timeline_carry_the_effective_surface():
    events = EventRead(rows=[_row("e1", "ts_us"), _row("e2", "ts_eu")], available=True, scope_known=True)
    result = await _with_surface_activity(_result(), _Request(), events)
    state, timeline = result.sections
    assert state.content["dimensions"][0]["id"] == "tenant_surface_activity"
    assert [i.get("tenantSurfaceId") for i in timeline.content["items"]] == ["ts_us", "ts_eu", None]


@pytest.mark.asyncio
async def test_profile_is_unchanged_when_the_feature_is_off(monkeypatch):
    monkeypatch.setattr(assignment, "surfaces_enabled", lambda: False)
    events = EventRead(rows=[_row("e1", "ts_us")], available=True, scope_known=True)
    original = _result()
    assert await _with_surface_activity(original, _Request(), events) == original


# ── Episode 360 (2f) ────────────────────────────────────────────────────────

from datetime import datetime, timezone  # noqa: E402

from repositories.repos import AnalyticsRepository  # noqa: E402
from tenancy.surfaces.registry import SurfaceRegistry  # noqa: E402

T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)
US, EU, APP = "ts_us_example_com", "ts_eu_example_com", "ts_app_example_com"


def _surface_registry() -> SurfaceRegistry:
    registry = SurfaceRegistry(TENANT)
    for site in ("us.example.com", "eu.example.com", "app.example.com"):
        registry, sid = registry.propose("sdk_key", site, kind="web_storefront", environment="live",
                                         observed_at=T0)
        registry = registry.confirm(sid)
    return registry


def test_transitions_check_journey_per_pair_and_skip_unplaced_events():
    registry = _surface_registry().allow_pair(US, APP, ["journey"])
    placed = {"status": "resolved", "source": "ingestion"}
    out = projection.surface_transitions([
        ("e1", {**placed, "id": US}), ("e2", None), ("e3", {**placed, "id": APP}),
        ("e4", {**placed, "id": EU}), ("e5", {**placed, "id": EU}),
    ], registry)
    assert out["tenantSurfaces"] == [US, APP, EU]
    assert out["surfaceTransitions"] == [
        {"from": US, "to": APP, "atEventId": "e3", "journey": "allowed"},
        {"from": APP, "to": EU, "atEventId": "e4", "journey": "blocked"},
    ]
    assert out["crossSurfaceRestricted"] is True


@pytest.mark.asyncio
async def test_episode_timeline_names_the_surfaces_it_crosses(monkeypatch):
    from repositories.repos import analytics_event_record_id

    registry = _surface_registry()

    async def load(_tenant):
        return registry

    monkeypatch.setattr(assignment, "registry_for_ingestion", load)
    events = AnalyticsRepository(None)._events
    for event_id, surface in (("e1", US), ("e2", EU)):
        await events.insert(analytics_event_record_id(TENANT, event_id), _row(event_id, surface))
    refs = [{"id": "e2", "type": "event", "observedAt": "2026-12-01T00:02:00Z"},
            {"id": "e1", "type": "event", "observedAt": "2026-12-01T00:01:00Z"}]
    result = _Result([_Section("timeline", {"timeline": [{"episodeId": "ep1", "evidenceRefs": refs}]})])

    out = await projection.with_episode_surfaces(result, TENANT)
    item = out.sections[0].content["timeline"][0]
    assert item["tenantSurfaces"] == [US, EU]
    assert item["surfaceTransitions"][0]["journey"] == "blocked"
    assert item["crossSurfaceRestricted"] is True
    assert out.sections[0].content["tenantSurfacePolicyVersion"] == registry.policy.policy_version


@pytest.mark.asyncio
async def test_episode_timeline_is_unchanged_when_off(monkeypatch):
    async def off(_tenant):
        return None

    monkeypatch.setattr(assignment, "registry_for_ingestion", off)
    result = _Result([_Section("timeline", {"timeline": [{"episodeId": "ep1", "evidenceRefs": []}]})])
    assert await projection.with_episode_surfaces(result, TENANT) == result


# ── Relationship 360 (2f) ───────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_relationship_timeline_cites_each_source_event_surface():
    from repositories.repos import analytics_event_record_id

    events = AnalyticsRepository(None)._events
    await events.insert(analytics_event_record_id(TENANT, "e1"), _row("e1", US))
    items = [{"mutationId": "m1", "sourceEventId": "e1"}, {"mutationId": "m2", "sourceEventId": None}]
    sections = [_Section("timeline", {"events": items}), _Section("state", {})]
    out = await projection.cite_item_surfaces(sections, TENANT, section_id="timeline",
                                              list_key="events", event_key="sourceEventId")
    cited = out[0].content["events"]
    assert cited[0]["tenantSurfaceId"] == US and cited[0]["tenantSurfaceStatus"] == "resolved"
    assert cited[1]["tenantSurfaceId"] is None
    assert out[1] is sections[1]


@pytest.mark.asyncio
async def test_relationship_citations_are_unchanged_when_off(monkeypatch):
    monkeypatch.setattr(assignment, "surfaces_enabled", lambda: False)
    sections = [_Section("timeline", {"events": [{"sourceEventId": "e1"}]})]
    assert await projection.cite_item_surfaces(sections, TENANT, section_id="timeline", list_key="events",
                                               event_key="sourceEventId") is sections
