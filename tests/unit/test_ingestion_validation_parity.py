"""Parity and live-privacy tests for the canonical ingestion validator."""

from __future__ import annotations

import inspect
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from ingestion.ingestion import batch
from ingestion.ingestion import validation


class _Cache:
    async def get(self, _key):
        return None


def _event(*, event_type: str = "track", properties=None, context=None):
    return batch.BaseEvent(
        id="evt-parity",
        type=event_type,
        timestamp="2026-07-15T00:00:00Z",
        sessionId="session-1",
        anonymousId="anon-1",
        userId="user-1",
        properties=properties or {},
        context=context or batch.EventContext(),
    )


@pytest.mark.asyncio
async def test_v1_and_v2_call_the_same_async_validator():
    assert "await validate_event(" in inspect.getsource(batch._process_single_event)
    assert "await validate_event(" in inspect.getsource(batch._ingest_batch_v2)
    assert "def _classify_event_v2" not in inspect.getsource(batch)


def test_request_privacy_headers_are_normalized_without_raw_values():
    signals = validation.RequestPrivacySignals.from_headers({
        "sec-gpc": "1",
        "dnt": "banana",
    })
    assert signals.gpc is True
    assert signals.dnt is False
    assert signals.malformed == ("dnt",)
    assert "banana" not in repr(signals)


@pytest.mark.asyncio
async def test_live_dnt_suppresses_analytics_before_persistence(monkeypatch):
    event = _event()
    decision = await validation.validate_event(
        sdk_event=event,
        tenant_id="tenant-1",
        batch_id="batch-1",
        received_at="2026-07-15T00:00:01Z",
        request_privacy=validation.RequestPrivacySignals(dnt=True),
    )
    assert decision.allowed is False
    assert decision.reason_code == "dnt_suppressed"
    assert decision.required_purpose == "analytics"
    assert decision.normalized_event is None
    assert validation.format_rejection(decision, event) == "dnt_suppressed:analytics"


@pytest.mark.asyncio
async def test_recursive_fingerprint_classifier_fails_closed(monkeypatch):
    monkeypatch.setattr(
        validation,
        "evaluate_data_policy",
        AsyncMock(return_value=(False, "fingerprinting_not_authorized")),
    )
    event = _event(properties={
        "nested": {"canvasFingerprint": "must-not-be-retained-in-audit"}
    })
    decision = await validation.validate_event(
        sdk_event=event,
        tenant_id="tenant-1",
        batch_id="batch-1",
        received_at="2026-07-15T00:00:01Z",
    )
    assert decision.allowed is False
    assert decision.reason_code == "fingerprinting_not_authorized"
    assert decision.audit_metadata["fingerprint_paths"] == [
        "properties.nested.canvasFingerprint"
    ]
    assert "must-not-be-retained" not in repr(decision.audit_metadata)


@pytest.mark.asyncio
async def test_allowed_result_is_typed_sanitized_and_canonical_id_free(monkeypatch):
    monkeypatch.setattr(
        validation,
        "evaluate_data_policy",
        AsyncMock(return_value=(True, None)),
    )
    event = _event(
        properties={
            "nested": {"api_key": "secret", "canonicalEntityId": "client-owned"}
        },
        context=batch.EventContext(
            privacy={"refresh_token": "secret"},
            fingerprint={"deviceFingerprint": "classified-but-authorized"},
        ),
    )
    decision = await validation.validate_event(
        sdk_event=event,
        tenant_id="tenant-1",
        batch_id="batch-1",
        received_at="2026-07-15T00:00:01Z",
    )
    assert decision.allowed is True
    assert decision.normalized_event is not None
    assert decision.normalized_event["properties"]["nested"]["api_key"] == "[REDACTED]"
    assert "canonicalEntityId" not in decision.normalized_event["properties"]["nested"]
    assert decision.normalized_event["context"]["privacy"]["refresh_token"] == "[REDACTED]"
    assert decision.audit_metadata["sensitive_fields_scrubbed"] is True


@pytest.mark.asyncio
async def test_v1_processor_consumes_precomputed_validation(monkeypatch):
    decision = validation.EventValidationResult(
        allowed=True,
        reason_code=None,
        required_purpose="analytics",
        normalized_event={"event_id": "evt-parity"},
        deployment_id=None,
    )
    validate_spy = AsyncMock(side_effect=AssertionError("must not revalidate"))
    monkeypatch.setattr(batch, "validate_event", validate_spy)
    result = await batch._process_single_event(
        sdk_event=_event(),
        tenant_id="tenant-1",
        batch_id="batch-1",
        received_at="2026-07-15T00:00:01Z",
        cache=_Cache(),
        validation=decision,
    )
    assert result.status == "accepted"
    validate_spy.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("event_type,second", [
    ("content_impression", "personalization"),
    ("recommendation_exposed", "personalization"),
    ("offer_exposed", "personalization"),
    ("seat_assigned", "commerce"),
    ("seat_released", "commerce"),
])
async def test_all_required_grants_are_checked(monkeypatch, event_type, second):
    from dataclasses import replace
    from governance.consent import authority

    def enforce(value):
        monkeypatch.setattr(validation.settings, "consent_authority", replace(
            validation.settings.consent_authority,
            authoritative_consent_enforcement_enabled=value,
        ))

    async def check(snapshot, grants=None):
        return await validation.validate_event(
            sdk_event=_event(event_type=event_type, context=batch.EventContext(consent=snapshot)),
            tenant_id="tenant-1", batch_id="batch-1", received_at="2026-07-15T00:00:01Z",
            granted_consents=None if grants is None else frozenset(grants),
        )

    enforce(False)
    both = {"analytics": True, second: True}
    assert not (await check(None)).allowed
    assert (await check(None, both)).allowed
    assert (await check(both)).allowed
    for denied in ({"analytics": True}, {"analytics": True, second: False},
                   {"analytics": True, second: "true"}):
        result = await check(denied, both)
        assert not result.allowed and result.required_purpose == second
        assert result.normalized_event is None
    assert not (await check(both, [])).allowed
    assert not (await check(both, ["analytics"])).allowed
    assert not (await check({second: True})).allowed

    enforce(True)
    receipts = {"analytics": {"state": "granted", "receipt_id": "receipt-a"}}

    async def lookup(tenant, purpose, **kwargs):
        assert tenant == "tenant-1"
        return receipts.get(purpose)

    monkeypatch.setattr(authority._receipt_repo, "latest_for", lookup)
    result = await check(both)
    assert not result.allowed and result.required_purpose == second
    assert result.reason_code == "consent_receipt_missing"
    receipts[second] = {"state": "granted", "receipt_id": "receipt-b"}
    result = await check(both)
    assert result.allowed
    assert not (await check(both, [])).allowed
    payload = result.normalized_event
    assert payload["privacy"]["purposes"] == ["analytics", second]
    assert batch._consent_receipt_ids([payload, payload]) == ["receipt-a", "receipt-b"]
    receipts[second]["state"] = "revoked"
    result = await check(both)
    assert not result.allowed and result.reason_code == "consent_revoked"
    assert result.required_purpose == second
    assert result.normalized_event is None
    allowed, reason, decisions = await validation.evaluate_ingress_decision(
        tenant_id="tenant-1", subject_id="user-1", purpose="analytics", event_type=event_type,
    )
    assert not allowed and reason == "consent_revoked"
    assert decisions[-1]["purpose"] == second


@pytest.mark.asyncio
@pytest.mark.parametrize("v2", [False, True])
@pytest.mark.parametrize("event_type", ["track", "seat_assigned"])
async def test_explicit_empty_batch_grants_reject_even_with_positive_snapshot(
    monkeypatch, v2, event_type,
):
    from dataclasses import replace

    monkeypatch.setattr(batch, "sdk_v2_selected", lambda tenant_id: v2)
    monkeypatch.setattr(validation.settings, "consent_authority", replace(
        validation.settings.consent_authority,
        authoritative_consent_enforcement_enabled=False,
    ))
    event = _event(
        event_type=event_type,
        context=batch.EventContext(consent={"analytics": True, "commerce": True}),
    )
    response = await batch.ingest_sdk_batch(
        batch.BatchRequest(batch=[event], sentAt=event.timestamp, consents=[]),
        tenant=SimpleNamespace(tenant_id="tenant-1"),
        request_privacy=validation.RequestPrivacySignals(),
        server_context=None,
        producer=AsyncMock(),
        declared_site=None,
    )
    assert response["rejected"] == 1
    assert response["events"][0]["reason"] == "consent_required:analytics"


@pytest.mark.asyncio
async def test_empty_batch_grants_allow_consent_updates():
    event = _event(event_type="consent", properties={"action": "revoke"})
    decision = await validation.validate_event(
        sdk_event=event, tenant_id="tenant-1", batch_id="batch-1",
        received_at="2026-07-15T00:00:01Z", granted_consents=frozenset(),
    )
    assert decision.allowed
