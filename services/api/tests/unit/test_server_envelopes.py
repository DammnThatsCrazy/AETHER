"""Records a server puts on the validated topic carry the same source envelope as SDK and provider events."""

from __future__ import annotations

from dataclasses import replace

import pytest

from config.settings import settings
from ingestion.ingestion.adapters.server import attach_server_envelope
from ingestion.ingestion.spine import to_observation_view
from repositories.repos import _IN_MEMORY_STORES, reset_in_memory_stores


@pytest.fixture(autouse=True)
def _clean():
    reset_in_memory_stores()
    yield
    reset_in_memory_stores()


@pytest.fixture
def envelopes(monkeypatch):
    monkeypatch.setattr(settings, "observation_envelope", replace(settings.observation_envelope, enabled=True))


def _stored():
    return [row["payload"] for row in _IN_MEMORY_STORES.get("bronze_sdk_events", {}).values()]


async def _report(tenant, source="financial_account:c1"):
    from actions.agentic_observability.pipeline import ingest_observation

    await ingest_observation(
        tenant_id=tenant, event_name="agent_activity_observed", provider_id="mcp", integration_id="desk",
        environment_id="prod", provider_event_id="p1", agent_id="a1", observed_at="2026-07-24T00:00:00+00:00",
        properties={"agentId": "a1", "mcpFeed": {"provider": "kraken", "record_id": "r1"},
                    "sourceRights": {"source_id": source, "source_grant_ref": "g1",
                                     "source_relationship": "personal_account"}})


async def _social(tenant):
    from services.social360.ingest import SocialRecordsBody, ingest_social_records

    await ingest_social_records(tenant, SocialRecordsBody.model_validate({"platform": "x", "records": [
        {"kind": "identity", "provider_record_id": "acct-1", "fields": {"provider_account_id": "acct-1"}}]}),
        signature_verified=False, server_credential=True)


async def _message(tenant):
    from journeys.comms.ingest import ingest_normalized_events

    await ingest_normalized_events(tenant, [{
        "event_type": "email_delivered", "external_id": "m-1", "occurred_at": "2026-07-24T00:00:00+00:00",
        "properties": {"provider": "sendgrid", "channel": "email", "message_id": "m-1"}}])


async def _payment(tenant):
    from tests.payment_rails.test_canonical_outbox import ADAPTERS, _moonpay_event, _svc

    adapter, service = ADAPTERS["moonpay"], _svc()
    await service._process_event(tenant, adapter, _moonpay_event(adapter, tenant))
    return [event.payload for event in service.producer.events]


@pytest.mark.parametrize(("send", "path", "kind", "provider"), [
    (_report, "agentic_observability", "connector", "kraken"),
    (_social, "social_import", "import", "x"),
    (_message, "comms", "connector", "sendgrid"),
    (_payment, "payment_rails", "connector", "moonpay"),
])
async def test_every_server_path_names_its_source(envelopes, send, path, kind, provider):
    payloads = await send("t-env") or _stored()
    assert payloads
    for payload in payloads:
        source = payload["observation_envelope"]["source"]
        assert (source["ingress_path"], source["source_type"], source["source_provider"]) == (path, kind, provider)
        view = to_observation_view(payload)
        # The reader sees the same event with and without the envelope.
        flat = to_observation_view({key: value for key, value in payload.items() if key != "observation_envelope"})
        assert view.envelope_source and (view.tenant_id, view.observation_type, view.user_id) == (
            flat.tenant_id, flat.observation_type, flat.user_id)


async def test_an_account_report_keeps_its_rights_and_a_tenant_report_is_a_feed(envelopes):
    await _report("t1")
    await _report("t2", "financial_feed:desk")
    account, collector = (payload["observation_envelope"] for payload in _stored())
    assert account["rights"]["source_id"] == "financial_account:c1" and account["rights"]["source_grant_refs"] == ["g1"]
    assert account["source"]["source_relationship"] == "personal_account"
    assert collector["source"]["source_type"] == "feed"


async def test_switched_off_nothing_changes_and_a_failed_build_never_stops_the_write(monkeypatch, envelopes):
    from ingestion.ingestion.adapters import server

    def broken(*_args, **_options):
        raise RuntimeError

    monkeypatch.setattr(server.ServerIngressAdapter, "build_observation_envelope", broken)
    await _report("t1")
    assert len(_stored()) == 1 and "observation_envelope" not in _stored()[0]
    monkeypatch.setattr(settings, "observation_envelope", replace(settings.observation_envelope, enabled=False))
    payload = {"event_id": "e"}
    attach_server_envelope(payload, ingress_path="x")
    assert payload == {"event_id": "e"}


async def test_an_envelope_never_hides_the_person_of_a_provider_event(monkeypatch):
    """A provider envelope names the customer by the provider's id only. The erasure check must still see the person."""
    from governance.consent import erasure_fence
    from ingestion.ingestion import spine

    asked = []

    async def fenced(tenant, *, user_id, **_):
        asked.append((tenant, user_id))
        return user_id == "erased-person"

    monkeypatch.setattr(erasure_fence, "erasure_fences_event", fenced)
    monkeypatch.setattr(spine, "normalization_spine_enabled", lambda: True)
    payload = {
        "event_id": "e1", "event_type": "commerce.order.created", "event_family": "commerce", "tenant_id": "t",
        "provider": "shopify", "provider_identity": "shopify.orders.read", "subject_id": "erased-person",
        "occurred_at": "2026-09-05T00:00:00Z", "observed_at": "2026-09-05T00:00:01Z", "data": {"amount": 5},
        "observation_envelope": {
            "observation": {"observation_id": "e1", "observation_type": "commerce.order.created"},
            "tenancy": {"tenant_id": "t"}, "source": {"source_type": "connector", "source_provider": "shopify"},
            "subjects": [{"identifier_type": "provider_customer_id", "identifier_value": "77"}]}}
    assert await erasure_fence.erasure_covers("t", payload)
    assert asked == [("t", "erased-person")]
