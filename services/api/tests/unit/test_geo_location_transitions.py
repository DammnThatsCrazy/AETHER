"""Location writes keep moves and late observations in the right order."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from graph.geo.location_producers import _RecentSeen


def test_a_return_to_an_earlier_place_is_not_skipped():
    recent = _RecentSeen()
    a = ("t1", "u1", "US", "FL", "Miami")
    b = ("t1", "u1", "GB", None, "London")
    recent.mark(a)
    assert recent.seen(a) is True  # repeat of the current place: skipped
    recent.mark(b)
    assert recent.seen(a) is False  # back to Miami after London: recorded
    assert recent.seen(b) is True


def test_people_do_not_share_a_last_place():
    recent = _RecentSeen()
    recent.mark(("t1", "u1", "US", None, "Miami"))
    assert recent.seen(("t1", "u2", "US", None, "Miami")) is False


class _Store:
    def __init__(self):
        self.rows: dict[str, dict] = {}

    async def find_by_id(self, location_id):
        return self.rows.get(location_id)

    async def record(self, fact, actor_id=None):
        data = fact.model_dump(mode="json")
        data["lifecycle_state"] = "active"
        self.rows[fact.location_id] = data
        return data

    async def update(self, location_id, data):
        self.rows[location_id].update(data)
        return self.rows[location_id]

    async def supersede(self, location_id, *, superseded_by, tenant_id):
        row = self.rows[location_id]
        row.update({"lifecycle_state": "superseded", "superseded_by": superseded_by})
        return row

    async def active_facts_for_subject(self, tenant_id, subject_type, subject_id, limit=10000):
        return [r for r in self.rows.values() if r.get("lifecycle_state") == "active"]


class _Policies:
    async def for_tenant(self, tenant_id):
        from graph.geo.location_policy import TenantLocationPolicy

        return TenantLocationPolicy(tenant_id=tenant_id, enabled_sources=["declared_address"])


class _Gateway:
    def __init__(self):
        self.calls = 0

    async def __getattr__(self, name):  # pragma: no cover - only to fail loudly
        raise AssertionError(name)


def _record(store, observed_at, city, monkeypatch, projected):
    import graph.geo.location_authority as authority
    from shared.geo.models import LocationFact

    async def _receipt(tenant_id, subject_id):
        return "receipt-1"

    async def _project(*args, **kwargs):
        projected.append(city)
        return authority.LocationRecordOutcome(True)

    monkeypatch.setattr(authority, "_consent_receipt", _receipt)
    monkeypatch.setattr(authority, "_ensure_region_vertex", _project)
    monkeypatch.setattr(authority, "build_location_edge_intents", lambda *a, **k: [])
    monkeypatch.setattr(authority, "_expire_edges", _project)
    region = authority.city_region("US", city)
    fact = LocationFact(location_id="tmp", tenant_id="t1", subject_type="entity", subject_id="s1",
                        role="declared_address", precision_class="city", region=region,
                        observed_at=observed_at)
    return asyncio.run(authority.record_location_fact(
        fact, source="declared_address", store=store, graph_client=object(),
        gateway=_Gateway(), policies=_Policies()))


def test_a_late_older_observation_is_kept_as_history_not_made_current(monkeypatch):
    store = _Store()
    projected: list = []
    new = _record(store, datetime(2026, 12, 20, tzinfo=timezone.utc), "Dubai", monkeypatch, projected)
    old = _record(store, datetime(2026, 11, 1, tzinfo=timezone.utc), "Miami", monkeypatch, projected)
    assert old.superseded_by == new.location_id
    assert store.rows[new.location_id]["lifecycle_state"] == "active"
    assert store.rows[old.location_id]["lifecycle_state"] == "superseded"
    assert store.rows[old.location_id]["conflict_state"] == "late_observation"
    assert "Miami" not in projected  # no graph edges for the late, older place


def test_a_newer_observation_still_supersedes_the_current_value(monkeypatch):
    store = _Store()
    projected: list = []
    old = _record(store, datetime(2026, 11, 1, tzinfo=timezone.utc), "Miami", monkeypatch, projected)
    new = _record(store, datetime(2026, 12, 20, tzinfo=timezone.utc), "Dubai", monkeypatch, projected)
    assert new.superseded == [old.location_id] and new.superseded_by is None
    assert store.rows[old.location_id]["lifecycle_state"] == "superseded"
