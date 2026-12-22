"""AI invocation telemetry is reportable from a tenant's server credential only."""

from __future__ import annotations

import os
import uuid
from types import SimpleNamespace

import pytest

os.environ.setdefault("AETHER_ENV", "local")

from ingestion.ingestion.batch import BaseEvent, EventContext  # noqa: E402
from ingestion.ingestion.validation import (  # noqa: E402
    REJECT_NON_SDK_EVENT,
    SERVER_CREDENTIAL_EVENT_TYPES,
    is_server_credential,
    validate_event,
)


def _event(event_type: str) -> BaseEvent:
    return BaseEvent(
        id=f"evt-{uuid.uuid4().hex[:8]}", type=event_type, timestamp="2026-11-26T10:00:00Z",
        sessionId="sess-1", anonymousId="anon-1", properties={}, context=EventContext(),
    )


async def _validate(event_type: str, *, server_credential: bool):
    return await validate_event(
        sdk_event=_event(event_type), tenant_id="tenant-1", batch_id="batch-1",
        received_at="2026-11-26T10:00:01+00:00", granted_consents=frozenset({"agent"}),
        server_credential=server_credential,
    )


@pytest.mark.asyncio
async def test_ai_invocation_is_rejected_without_a_server_credential():
    result = await _validate("ai_invocation_observed", server_credential=False)
    assert not result.allowed and result.reason_code == REJECT_NON_SDK_EVENT


@pytest.mark.asyncio
async def test_ai_invocation_passes_the_emittable_gate_from_a_server_credential():
    result = await _validate("ai_invocation_observed", server_credential=True)
    assert result.reason_code != REJECT_NON_SDK_EVENT


@pytest.mark.asyncio
async def test_other_server_authored_events_stay_rejected_for_server_credentials():
    result = await _validate("agent_cost_observed", server_credential=True)
    assert not result.allowed and result.reason_code == REJECT_NON_SDK_EVENT
    assert "agent_cost_observed" not in SERVER_CREDENTIAL_EVENT_TYPES


@pytest.mark.parametrize("credential_class,server", [
    ("publishable_key", False), ("public_ingest_identifier", False),
    ("legacy", True), ("tenant_api_key", True), ("service_credential", True),
])
def test_public_credentials_are_never_server_credentials(credential_class, server):
    assert is_server_credential(SimpleNamespace(credential_class=credential_class)) is server


def test_the_projector_takes_the_tenant_from_the_bound_context_and_rejects_another():
    from ingestion.silver.projectors.ai_invocation_projector import _payload_from_event

    bound = {"type": "ai_invocation_observed", "timestamp": "2026-11-26T10:00:00Z",
             "context": {"tenantId": "tenant-1"}, "properties": {"invocation_id": "i-1"}}
    assert _payload_from_event(bound)["tenant_id"] == "tenant-1"
    same = {**bound, "properties": {"invocation_id": "i-1", "tenant_id": "tenant-1"}}
    assert _payload_from_event(same)["tenant_id"] == "tenant-1"
    other = {**bound, "properties": {"invocation_id": "i-1", "tenant_id": "tenant-2"}}
    with pytest.raises(ValueError):
        _payload_from_event(other)
