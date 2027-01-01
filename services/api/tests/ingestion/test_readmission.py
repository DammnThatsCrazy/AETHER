"""Every path that reads Bronze again applies the rights of today."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from connectors.provider_runtime import rights_admission
from governance.consent.erasure_fence import record_erasure_markers
from ingestion.ingestion import readmission
from ingestion.ingestion.generated_registry import EVENT_CONSENT_PURPOSES
from intelligence.semantic_intelligence.replay import SemanticReplayRunner
from intelligence.semantic_intelligence.repositories.replay_repo import SemanticReplayJobRepository
from repositories import repos
from repositories.lake import BronzeRepository
from shared.integration_contracts.events import make_aether_event, make_raw_record
from shared.semantic.backfill import reconcile_tenant_facts, tenants_with_evidence
from shared.semantic.store import SemanticFactStore

T = "tenant-readmit"
RECEIVED = datetime(2026, 12, 1, tzinfo=timezone.utc)
ERASED_AT = RECEIVED + timedelta(days=1)


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    async def no_pool():
        return None

    monkeypatch.setattr(repos, "get_pool", no_pool)
    repos.reset_in_memory_stores()
    SemanticFactStore._memory.clear()
    yield
    SemanticFactStore._memory.clear()
    repos.reset_in_memory_stores()


def _sdk(event_id: str, user: str, received: datetime = RECEIVED) -> dict:
    return {
        "event_type": "order_completed", "event_id": event_id, "tenant_id": T,
        "user_id": user, "anonymous_id": f"anon-{user}", "session_id": "s",
        "timestamp": received.isoformat(), "received_at": received.isoformat(),
        "properties": {"orderId": event_id, "revenue": "5", "currency": "USD"}, "context": {},
    }


def _store(payload: dict, *, received: datetime = RECEIVED) -> None:
    repos._IN_MEMORY_STORES.setdefault("bronze_sdk_events", {})[payload["event_id"]] = {
        "id": payload["event_id"], "tenant_id": T, "event_id": payload["event_id"],
        "event_type": payload["event_type"], "event_family": "commerce",
        "received_at": received.isoformat(), "payload": payload,
    }


async def _provider_event(*, subject: str | None = None) -> dict:
    record = make_raw_record(
        provider_identity="shopify.orders.catalog", provider_record_id="order-1",
        provider_record_type="order", tenant_id=T, connection_id="c1", account_id="a1",
        stream_id="orders", payload={"id": "order-1"},
    )
    row = await BronzeRepository("provider_records").ingest(
        source=record.provider_identity, source_tag="t", provider_record_id="order-1",
        payload=record.model_dump(), schema_version="1", entity_id="order-1",
        entity_type="order", tenant_id=T,
    )
    stored = repos._IN_MEMORY_STORES["bronze_provider_records"]
    key = next(k for k, v in stored.items() if v["payload"]["record_id"] == record.record_id)
    stored[key].update(quarantine_status="not_quarantined", provenance_status="valid")
    assert row
    event = make_aether_event(
        provider_identity=record.provider_identity, event_type="commerce.order.created",
        event_family="commerce", tenant_id=T, source_record_id=record.record_id,
        account_id="a1", occurred_at=RECEIVED.isoformat(), observed_at=RECEIVED.isoformat(),
        subject_id=subject, data={"order_id": "order-1"},
    )
    return {**event.model_dump(), "source_type": "provider"}


def _rights(monkeypatch, outcome: Exception | None) -> None:
    class Admission:
        async def authorize_replay(self, record):
            if outcome is not None:
                raise outcome

    monkeypatch.setattr(rights_admission, "ProviderRawRightsAdmission", Admission)


async def _erase(user: str) -> None:
    await record_erasure_markers(T, user_id=user, anonymous_id=None, submitted_at=ERASED_AT)


async def test_an_erased_person_is_refused_only_for_what_arrived_before_the_request():
    await _erase("gone")
    assert await readmission.replay_refusal(T, _sdk("e1", "gone")) == readmission.ERASED
    later = _sdk("e2", "gone", ERASED_AT + timedelta(days=1))
    assert await readmission.replay_refusal(T, later) is None
    assert await readmission.replay_refusal(T, _sdk("e3", "here")) is None


async def test_a_provider_event_about_an_erased_person_is_refused(monkeypatch):
    _rights(monkeypatch, None)
    payload = await _provider_event(subject="gone")
    assert await readmission.replay_refusal(T, payload) is None
    await _erase("gone")
    assert await readmission.replay_refusal(T, payload) == readmission.ERASED


async def test_a_provider_event_needs_its_raw_record_and_a_current_grant(monkeypatch):
    payload = await _provider_event()
    _rights(monkeypatch, None)
    assert await readmission.replay_refusal(T, payload) is None
    for change in ({"source_record_id": "missing"}, {"account_id": "other"}):
        assert await readmission.replay_refusal(T, {**payload, **change}) == readmission.SOURCE_RIGHTS
    _rights(monkeypatch, rights_admission.ProviderRawRightsDenied())
    assert await readmission.replay_refusal(T, payload) == readmission.SOURCE_RIGHTS


async def test_an_unreadable_rights_authority_is_not_a_refusal(monkeypatch):
    payload = await _provider_event()
    _rights(monkeypatch, rights_admission.ProviderRightsAuthorityUnavailable())
    with pytest.raises(readmission.ReadmissionUnavailable):
        await readmission.replay_refusal(T, payload)


async def test_withdrawing_one_of_several_purposes_refuses_the_event(monkeypatch):
    from config.settings import settings
    from ingestion.ingestion import validation

    asked = []

    async def consent(*, purpose, **_kw):
        asked.append(purpose)
        return purpose != "personalization", "consent_revoked"

    monkeypatch.setattr(validation, "evaluate_consent", consent)
    monkeypatch.setattr(settings, "consent_authority", replace(
        settings.consent_authority, authoritative_consent_enforcement_enabled=True))
    assert EVENT_CONSENT_PURPOSES["offer_exposed"] == ("analytics", "personalization")
    event = {**_sdk("e1", "u1"), "event_type": "offer_exposed"}
    assert await readmission.replay_refusal(T, event) == readmission.CONSENT
    assert asked == ["analytics", "personalization"]


async def test_reconcile_stores_missing_facts_and_never_an_erased_persons():
    for event_id, user in (("r1", "here"), ("r2", "gone"), ("r3", "here")):
        _store(_sdk(event_id, user))
    await _erase("gone")
    report = await reconcile_tenant_facts(T, repair=False)
    assert report["facts_missing"] == 2 and report["refused"] == 1 and report["facts_written"] == 0
    assert (await reconcile_tenant_facts(T))["facts_written"] == 2
    again = await reconcile_tenant_facts(T)
    assert again["facts_missing"] == 0 and again["facts_written"] == 0 and again["refused"] == 1
    counts = await SemanticFactStore().count_by_actor(T, ["here", "gone"], "purchased")
    assert counts["here"]["count"] == 2 and "gone" not in counts


async def test_reconcile_window_and_row_limit_are_reported():
    _store(_sdk("old", "u"), received=RECEIVED)
    _store(_sdk("new", "u"), received=ERASED_AT)
    windowed = await reconcile_tenant_facts(T, since=ERASED_AT, repair=False)
    assert windowed["bronze_rows"] == 1 and windowed["more"] == 0
    limited = await reconcile_tenant_facts(T, max_rows=1, repair=False)
    assert limited["bronze_rows"] == 1 and limited["more"] == 1
    assert await tenants_with_evidence(ERASED_AT) == [T]
    assert await tenants_with_evidence(ERASED_AT + timedelta(days=1)) == []


async def test_the_reconciler_worker_repairs_recent_facts():
    from intelligence.semantic_intelligence.reconciler import reconcile_facts_once

    _store(_sdk("w1", "u"))
    results = await reconcile_facts_once(now=RECEIVED + timedelta(hours=1))
    assert results[T]["facts_written"] == 1


async def test_semantic_replay_names_failures_and_skips_the_erased(monkeypatch):
    for event_id, user in (("s1", "here"), ("s2", "gone"), ("s3", "here")):
        _store(_sdk(event_id, user))
    await _erase("gone")
    jobs = SemanticReplayJobRepository()
    job = await jobs.create(T, dry_run=False, filters={})
    runner = SemanticReplayRunner(jobs)

    async def consume(event):
        if event.payload["event_id"] == "s3":
            raise RuntimeError("store down")

    monkeypatch.setattr(runner._consumer, "on_validated_event", consume)
    result = await runner.run(T, job["id"])
    assert result["status"] == "partial"
    assert (result["replayed"], result["skipped"], result["failed"]) == (1, 1, 1)
    assert result["failed_event_ids"] == ["s3"]
    assert (await jobs.get(T, job["id"]))["status"] == "partial"


def _report(*people: str, event_id: str = "f1") -> dict:
    roles = dict(zip(("payer", "payee"), ({"kind": "human", "id": person} for person in people)))
    feed = {"tenant_id": T, "provider": "kraken", "integration_id": "desk", "server_name": "s", "tool_name": "t",
            "record_id": "a" * 64, "observed_at": RECEIVED.isoformat(), "activity": "transfer", "category": "payment",
            "metrics": {"amount": "5"}, **({"participants": roles} if roles else {"public_sample": True})}
    return {"event_type": "agent_activity_observed", "event_id": event_id, "tenant_id": T, "user_id": None,
            "anonymous_id": None, "timestamp": RECEIVED.isoformat(), "received_at": RECEIVED.isoformat(),
            "source": "agentic_observability", "properties": {"mcpFeed": feed}, "context": {}}


async def test_a_financial_report_is_judged_by_the_consent_of_the_people_it_names(monkeypatch):
    from config.settings import settings
    from governance.consent import authority

    asked, withdrawn = [], set()

    async def consent(tenant_id, subject_id, anonymous_id, purpose, **_kw):
        asked.append((subject_id, purpose))
        return subject_id not in withdrawn, None

    monkeypatch.setattr(authority, "evaluate_consent", consent)
    monkeypatch.setattr(settings, "consent_authority", replace(
        settings.consent_authority, authoritative_consent_enforcement_enabled=True))
    assert await readmission.replay_refusal(T, _report()) is None and asked == []  # a public sample names nobody
    assert await readmission.replay_refusal(T, _report("ann", "bob")) is None
    assert sorted(asked) == [("ann", "financial_activity"), ("bob", "financial_activity")]
    withdrawn.add("bob")
    assert await readmission.replay_refusal(T, _report("ann", "bob")) == readmission.CONSENT
    broken = _report("ann")
    broken["properties"]["mcpFeed"].pop("record_id")
    assert await readmission.replay_refusal(T, broken) == readmission.CONSENT  # who it names is unknown


async def test_an_sdk_event_cannot_pass_for_a_financial_report(monkeypatch):
    """Its properties are the sender's own, so a report in them changes neither its consent nor its source."""
    from actions.agentic_observability.mcp_feed import stored_rights_source
    from config.settings import settings
    from governance.consent import authority

    async def refused(tenant_id, subject_id, anonymous_id, purpose, **_kw):
        return False, "consent_denied"

    monkeypatch.setattr(authority, "evaluate_consent", refused)
    monkeypatch.setattr(settings, "consent_authority", replace(
        settings.consent_authority, authoritative_consent_enforcement_enabled=True))
    forged = {**_report(), "event_type": "order_completed", "user_id": "ann", "source": "sdk"}
    forged["properties"]["sourceRights"] = {"source_id": "financial_account:someone"}
    assert await readmission.replay_refusal(T, forged) == readmission.CONSENT
    assert stored_rights_source(forged) is None
    assert stored_rights_source(_report()) == "financial_feed:desk"


def test_two_replay_deliveries_never_share_an_outbox_key():
    from ingestion.ingestion.replay import replay_delivery_id

    assert replay_delivery_id("nightly:2027-01-01", "e1") != replay_delivery_id("nightly", "2027-01-01:e1")
    assert replay_delivery_id("nightly", "e1") == replay_delivery_id("nightly", "e1")


async def test_a_stored_message_is_asked_what_its_live_intake_asks(monkeypatch):
    """The connector toggle decides for both, and only the server's marker brings an event under it."""
    from config.settings import settings
    from journeys.comms.ingest import ingest_normalized_events

    def toggle(on: bool) -> None:
        monkeypatch.setattr(settings, "ingress_consent", replace(
            settings.ingress_consent, connector_comms_consent_enforcement_enabled=on))

    message = {"event_type": "email_delivered", "external_id": "m-1", "occurred_at": RECEIVED.isoformat(),
               "properties": {"provider": "sendgrid", "channel": "email", "message_id": "m-1"}}
    monkeypatch.setattr(settings, "consent_authority", replace(
        settings.consent_authority, authoritative_consent_enforcement_enabled=True))
    toggle(True)
    await ingest_normalized_events(T, [message])
    assert not repos._IN_MEMORY_STORES.get("bronze_sdk_events")  # live refuses it: nobody consented
    toggle(False)
    await ingest_normalized_events(T, [message])
    row, = repos._IN_MEMORY_STORES["bronze_sdk_events"].values()
    assert await readmission.replay_refusal(T, row["payload"]) is None
    sdk = {**row["payload"], "source": "sdk", "connector_ingress": None}
    assert await readmission.replay_refusal(T, sdk) == readmission.CONSENT
    toggle(True)
    assert await readmission.replay_refusal(T, row["payload"]) == readmission.CONSENT
