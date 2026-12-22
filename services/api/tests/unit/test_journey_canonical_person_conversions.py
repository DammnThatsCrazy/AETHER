"""An SDK-user journey records the canonical person's conversion it produced."""

from __future__ import annotations

import pytest

from journeys.measurement.engine import journey_compiler
from journeys.measurement.repositories import journey_repo

TENANT = "tenant-a"


class Conversions:
    def __init__(self, rows):
        self.rows = rows
        self.calls: list[tuple] = []

    async def list_by_profile(self, tenant_id, profile_id, **kwargs):
        self.calls.append((tenant_id, profile_id))
        return [r for r in self.rows if r["profile_id"] == profile_id]


@pytest.fixture
def resolves_to(monkeypatch):
    def install(owner):
        async def canonical(tenant_id, user_id, **_):
            return owner

        from identity.identity import profile_identity

        monkeypatch.setattr(profile_identity, "canonical_entity_for_sdk_user", canonical)

    return install


def _conversion(conversion_id, evidence):
    return {"conversion_id": conversion_id, "profile_id": "entity-1", "evidence_ids": evidence}


async def test_conversion_built_from_this_journeys_activity_is_recorded(resolves_to) -> None:
    resolves_to("entity-1")
    repo = Conversions([
        _conversion("c-own", ["act-2", "ev-ledger"]),
        _conversion("c-other-device", ["act-elsewhere"]),
    ])
    merged = await journey_compiler._with_canonical_person_conversions(
        TENANT, "sdk-user-1", [{"activity_id": "act-1"}, {"activity_id": "act-2"}], [], repo,
    )
    assert [c["conversion_id"] for c in merged] == ["c-own"]
    assert repo.calls == [(TENANT, "entity-1")]


async def test_unresolved_or_same_id_user_adds_nothing(resolves_to) -> None:
    repo = Conversions([_conversion("c-own", ["act-1"])])
    resolves_to(None)
    assert await journey_compiler._with_canonical_person_conversions(
        TENANT, "sdk-user-1", [{"activity_id": "act-1"}], [], repo,
    ) == []
    resolves_to("sdk-user-1")
    assert await journey_compiler._with_canonical_person_conversions(
        TENANT, "sdk-user-1", [{"activity_id": "act-1"}], [], repo,
    ) == []
    assert repo.calls == []


async def test_already_loaded_conversion_is_not_duplicated(resolves_to) -> None:
    resolves_to("entity-1")
    existing = [{"conversion_id": "c-own"}]
    merged = await journey_compiler._with_canonical_person_conversions(
        TENANT, "sdk-user-1", [{"activity_id": "act-1"}],
        existing, Conversions([_conversion("c-own", '["act-1"]')]),
    )
    assert merged == existing


async def test_current_journey_lookup_by_conversion_is_exact(monkeypatch) -> None:
    monkeypatch.setattr(journey_repo, "_local_store", {
        "v1": {"tenant_id": TENANT, "journey_version_id": "v1", "is_current": True, "conversion_ids": ["c-1"]},
        "v0": {"tenant_id": TENANT, "journey_version_id": "v0", "is_current": False, "conversion_ids": ["c-1"]},
        "v2": {"tenant_id": "tenant-b", "journey_version_id": "v2", "is_current": True, "conversion_ids": ["c-1"]},
    })
    repo = journey_repo.JourneyRepository()
    monkeypatch.setattr(repo, "_pool", _no_pool)
    rows = await repo.find_current_by_conversion_id(TENANT, "c-1")
    assert [r["journey_version_id"] for r in rows] == ["v1"]
    assert await repo.find_current_by_conversion_id(TENANT, "c-2") == []


async def _no_pool():
    return None
