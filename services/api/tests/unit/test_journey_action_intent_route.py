"""POST /v1/journeys/{journey_id}/action-intents: governed, non-executable intents."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from journeys.measurement.episodes import related_authorities
from journeys.measurement.routes import journeys as routes
from shared.common.common import BadRequestError, ConflictError, NotFoundError

TENANT = "tenant-a"
JOURNEY = "journey-1"
VERSION = "version-2"


class _Tenant:
    tenant_id = TENANT
    user_id = "operator-1"

    def __init__(self) -> None:
        self.permissions: list[str] = []

    def require_permission(self, permission: str) -> None:
        self.permissions.append(permission)


class _Journeys:
    def __init__(self, current: dict | None) -> None:
        self.current = current

    async def get_current(self, tenant_id: str, journey_id: str):
        assert (tenant_id, journey_id) == (TENANT, JOURNEY)
        return self.current


class _Steps:
    async def list_by_version(self, tenant_id: str, version_id: str, *, limit: int):
        assert (tenant_id, version_id) == (TENANT, VERSION)
        return [{"step_id": "step-1", "journey_id": JOURNEY, "tenant_id": TENANT}]


class _Writer:
    recorded: list = []
    error: Exception | None = None

    async def record_action_intent(self, record):
        if self.error is not None:
            raise self.error
        self.recorded.append(record)
        return record


def _request(tenant: _Tenant) -> SimpleNamespace:
    return SimpleNamespace(state=SimpleNamespace(tenant=tenant))


def _body(**overrides) -> routes.ActionIntentRequest:
    values = {"recommendation_id": "rec-1", "action_key": "send_follow_up",
              "action_type": "send_message", "label": "Follow up", "step_ids": ["step-1"]}
    values.update(overrides)
    return routes.ActionIntentRequest(**values)


@pytest.fixture
def wired(monkeypatch):
    current = {"journey_id": JOURNEY, "journey_version_id": VERSION, "is_current": True,
               "tenant_id": TENANT}
    monkeypatch.setattr(routes, "_journey_repo", _Journeys(current))
    monkeypatch.setattr(routes, "_step_repo", _Steps())
    _Writer.recorded = []
    _Writer.error = None
    monkeypatch.setattr(related_authorities, "EpisodeJourneyAuthorityWriter", _Writer)
    return current


@pytest.mark.asyncio
async def test_records_intent_with_server_derived_version_step_evidence_and_actor(wired):
    tenant = _Tenant()
    response = await routes.record_action_intent(JOURNEY, _request(tenant), _body())

    assert tenant.permissions == ["write"]
    (record,) = _Writer.recorded
    assert record.journey_version_id == VERSION
    assert record.status == "proposed" and record.non_executable is True
    assert record.actor_ref == "user:operator-1"
    assert [(ref.id, ref.uri) for ref in record.evidence_refs] == [
        (VERSION, f"store://journey_versions/{VERSION}"),
        ("step-1", "store://journey_steps/step-1"),
    ]
    assert record.evidence_refs[1].source == related_authorities._JOURNEY_STEP_SOURCE
    assert response["data"]["record_id"] == record.record_id


@pytest.mark.asyncio
async def test_postgres_uuid_journey_ids_still_match_the_route_id(monkeypatch):
    journey_uuid = uuid.UUID("12345678-1234-5678-1234-567812345678")

    class _UuidJourneys:
        async def get_current(self, tenant_id: str, journey_id: str):
            return {"journey_id": journey_uuid, "journey_version_id": VERSION,
                    "is_current": True, "tenant_id": TENANT}

    class _UuidSteps:
        async def list_by_version(self, tenant_id: str, version_id: str, *, limit: int):
            return [{"step_id": "step-1", "journey_id": journey_uuid, "tenant_id": TENANT}]

    monkeypatch.setattr(routes, "_journey_repo", _UuidJourneys())
    monkeypatch.setattr(routes, "_step_repo", _UuidSteps())
    _Writer.recorded = []
    _Writer.error = None
    monkeypatch.setattr(related_authorities, "EpisodeJourneyAuthorityWriter", _Writer)

    await routes.record_action_intent(str(journey_uuid), _request(_Tenant()), _body())
    assert len(_Writer.recorded) == 1


@pytest.mark.asyncio
async def test_rejects_steps_outside_the_current_version(wired):
    with pytest.raises(BadRequestError):
        await routes.record_action_intent(
            JOURNEY, _request(_Tenant()), _body(step_ids=["step-1", "other-step"]))
    assert _Writer.recorded == []


@pytest.mark.asyncio
async def test_missing_or_noncurrent_journey_is_not_found(wired, monkeypatch):
    monkeypatch.setattr(routes, "_journey_repo", _Journeys({**wired, "is_current": False}))
    with pytest.raises(NotFoundError):
        await routes.record_action_intent(JOURNEY, _request(_Tenant()), _body())


@pytest.mark.asyncio
@pytest.mark.parametrize("error, expected", [
    (ValueError("episode_journey_authority_record_is_append_only"), ConflictError),
    (ValueError("action_intent_requires_exact_current_tenant_journey_version"), BadRequestError),
])
async def test_writer_refusals_map_to_typed_errors(wired, error, expected):
    _Writer.error = error
    with pytest.raises(expected):
        await routes.record_action_intent(JOURNEY, _request(_Tenant()), _body())
