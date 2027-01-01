"""Workstream E, T10–T12: client model-call reports are a separate channel.

A phone or browser app may report what it saw about a model call. The report
is graded as a client declaration, is never promoted to a canonical server
fact, deduplicates on (tenant, invocation), quarantines a conflicting replay,
and links to a server fact that arrives later exactly once.
"""

from __future__ import annotations

import asyncio
import dataclasses
import os
import uuid

import pytest

os.environ.setdefault("AETHER_ENV", "local")

from config.settings import settings  # noqa: E402
from ingestion.ingestion.batch import BaseEvent, EventContext  # noqa: E402
from ingestion.ingestion.validation import REJECT_NON_SDK_EVENT, validate_event  # noqa: E402
from ingestion.silver.projectors import ai_client_observation_projector as projector  # noqa: E402
from ingestion.silver.projectors.ai_client_observation_projector import (  # noqa: E402
    AI_CLIENT_OBSERVATIONS_STORE,
    DISPOSITION_CONFLICT,
    DISPOSITION_DUPLICATE,
    DISPOSITION_INVALID,
    DISPOSITION_WRITTEN,
    client_observations_for,
    link_late_parents,
    project_client_observation,
)
from ingestion.silver.projectors.ai_invocation_projector import AI_EXECUTION_FACTS_STORE  # noqa: E402
from repositories.installation_repo import get_installation_repository  # noqa: E402
from shared.store import get_store  # noqa: E402

pytestmark = pytest.mark.asyncio(loop_scope="function")


@pytest.fixture(autouse=True)
def _facts_on(monkeypatch):
    monkeypatch.setattr(settings, "ai_economics",
                        dataclasses.replace(settings.ai_economics, execution_facts_enabled=True))


def _tenant() -> str:
    return f"t-{uuid.uuid4().hex[:8]}"


async def _installation(tenant: str, *, revoke: bool = False) -> str:
    repo = get_installation_repository()
    row = await repo.register(
        tenant_scope=f"t:{tenant}", principal_id="user-1", installation_id=None, app_kind="aether",
        platform="ios", bundle_id="ai.aether.mobile", environment="production", device_name="Phone",
        app_version="1.4.0", distribution_profile=None,
    )
    if revoke:
        await repo.revoke(f"t:{tenant}", row["id"])
    return row["id"]


def _event(tenant: str, installation: str, **props) -> dict:
    payload = {
        "schema_version": "ai.client.v1", "invocation_id": f"inv-{uuid.uuid4().hex[:10]}",
        "installation_id": installation, "observed_at": "2026-10-01T10:00:00Z",
        "workflow_run_id": "run-42", "action_id": "action-1", "agent_id": "agent-guide",
        "requested_model": "small-local", "compute_site": "device", "status": "timeout",
        "latency_ms": 3000.0,
    }
    payload.update(props)
    return {"type": "ai_invocation_client_observed", "messageId": f"msg-{uuid.uuid4().hex[:8]}",
            "timestamp": payload["observed_at"], "properties": payload, "context": {"tenantId": tenant}}


def _sdk_event(event_type: str) -> BaseEvent:
    return BaseEvent(id=f"evt-{uuid.uuid4().hex[:8]}", type=event_type, timestamp="2026-11-26T10:00:00Z",
                     sessionId="s-1", anonymousId="a-1", properties={}, context=EventContext())


async def test_a_public_credential_may_send_the_client_type_but_never_the_server_type():
    async def check(event_type: str):
        return await validate_event(
            sdk_event=_sdk_event(event_type), tenant_id="tenant-1", batch_id="b-1",
            received_at="2026-11-26T10:00:01+00:00", granted_consents=frozenset({"agent"}),
            server_credential=False,
        )

    client = await check("ai_invocation_client_observed")
    server = await check("ai_invocation_observed")
    assert client.reason_code != REJECT_NON_SDK_EVENT
    assert not server.allowed and server.reason_code == REJECT_NON_SDK_EVENT


async def test_a_report_is_stored_as_a_client_declaration_with_its_installation():
    tenant = _tenant()
    installation = await _installation(tenant)
    event = _event(tenant, installation)
    disposition, record = await project_client_observation(event)

    assert disposition == DISPOSITION_WRITTEN
    assert record["evidence_grade"] == "declared"
    assert record["installation_state"] == "resolved"
    assert record["server_fact_state"] == "pending"
    assert record["tenant_id"] == tenant
    # Never written to the canonical server facts.
    assert await get_store(AI_EXECUTION_FACTS_STORE).get(f"{tenant}:{record['invocation_id']}") is None


async def test_the_tenant_comes_from_the_envelope_not_the_payload():
    tenant = _tenant()
    installation = await _installation(tenant)
    disposition, _ = await project_client_observation(_event(tenant, installation, tenant_id="someone-else"))
    assert disposition == DISPOSITION_INVALID


@pytest.mark.parametrize("second, expected", [
    ({"latency_ms": 9.0}, DISPOSITION_CONFLICT),
    ({}, DISPOSITION_DUPLICATE),
])
async def test_simultaneous_reports_of_one_call_keep_exactly_one(monkeypatch, second, expected):
    tenant = _tenant()
    installation = await _installation(tenant)
    both_looked = asyncio.Barrier(2)

    async def slow_lookup(*_):
        await asyncio.wait_for(both_looked.wait(), 2)
        return "resolved"

    monkeypatch.setattr(projector, "_installation_state", slow_lookup)
    base = {"invocation_id": "inv-race"}
    results = await asyncio.gather(
        project_client_observation(_event(tenant, installation, **base)),
        project_client_observation(_event(tenant, installation, **base, **second)),
    )

    assert sorted(d for d, _ in results) == sorted([DISPOSITION_WRITTEN, expected])
    won = next(record for d, record in results if d == DISPOSITION_WRITTEN)
    [kept] = await client_observations_for(tenant, ["inv-race"])
    assert (kept["latency_ms"], kept["digest"]) == (won["latency_ms"], won["digest"])
    quarantined = await get_store(projector.CONFLICTS_STORE).find(tenant_id=tenant)
    assert len(quarantined) == (1 if expected == DISPOSITION_CONFLICT else 0)


async def test_unknown_and_revoked_installations_are_kept_with_their_state():
    tenant = _tenant()
    revoked = await _installation(tenant, revoke=True)
    _, unknown = await project_client_observation(_event(tenant, "inst-not-registered"))
    _, gone = await project_client_observation(_event(tenant, revoked))
    other_tenant_install = await _installation(_tenant())
    _, foreign = await project_client_observation(_event(tenant, other_tenant_install))

    assert unknown["installation_state"] == "unresolved"
    assert gone["installation_state"] == "revoked"
    assert foreign["installation_state"] == "unresolved"


async def test_an_identical_replay_counts_once_and_a_changed_digest_is_quarantined():
    tenant = _tenant()
    installation = await _installation(tenant)
    event = _event(tenant, installation)
    first, _ = await project_client_observation(event)
    again, _ = await project_client_observation(dict(event, messageId="msg-replay"))
    changed = _event(tenant, installation, invocation_id=event["properties"]["invocation_id"], status="succeeded")
    conflict, _ = await project_client_observation(changed)

    assert (first, again, conflict) == (DISPOSITION_WRITTEN, DISPOSITION_DUPLICATE, DISPOSITION_CONFLICT)
    stored = await client_observations_for(tenant, [event["properties"]["invocation_id"]])
    assert len(stored) == 1 and stored[0]["status"] == "timeout"
    quarantined = await get_store(AI_CLIENT_OBSERVATIONS_STORE + "_conflicts").find(tenant_id=tenant)
    assert len(quarantined) == 1


async def test_prompt_content_is_rejected():
    tenant = _tenant()
    disposition, _ = await project_client_observation(_event(tenant, "inst-1", prompt="hello"))
    assert disposition == DISPOSITION_INVALID


async def test_a_late_server_fact_links_exactly_once():
    tenant = _tenant()
    installation = await _installation(tenant)
    _, record = await project_client_observation(_event(tenant, installation))
    invocation = record["invocation_id"]
    assert await link_late_parents(tenant) == 0

    await get_store(AI_EXECUTION_FACTS_STORE).set(
        f"{tenant}:{invocation}", {"tenant_id": tenant, "invocation_id": invocation})
    assert await link_late_parents(tenant) == 1
    assert await link_late_parents(tenant) == 0
    (linked,) = await client_observations_for(tenant, [invocation])
    assert linked["server_fact_state"] == "matched"
    assert linked["evidence_grade"] == "declared"


@pytest.mark.parametrize("when", ["yesterday", "2026-10-01T10:00:00", "2026-13-01T00:00:00Z"])
def test_a_report_without_an_exact_time_is_refused(when):
    from pydantic import ValidationError

    from value.economic.ai_models import AIInvocationClientObserved

    fields = {"schema_version": "ai.client.v1", "invocation_id": "i", "tenant_id": "t", "installation_id": "d",
              "status": "succeeded"}
    assert AIInvocationClientObserved(**fields, observed_at="2026-10-01T10:00:00.000Z")
    with pytest.raises(ValidationError):
        AIInvocationClientObserved(**fields, observed_at=when)
