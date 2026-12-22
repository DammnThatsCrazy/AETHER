"""Tenant social records: provenance is stamped and identity bindings are earned."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("AETHER_ENV", "local")

from services.social360.ingest import (  # noqa: E402
    SOCIAL_RECORD_EVENT_TYPES,
    SocialRecordsBody,
    ingest_social_records,
)


def _body(entity: str) -> SocialRecordsBody:
    return SocialRecordsBody.model_validate({"platform": "x", "records": [
        {"kind": "identity", "provider_record_id": "acct-1",
         "fields": {"provider_account_id": "acct-1", "canonical_entity_ref": entity,
                    "source_scope": "olympus_corpus", "tenant_id": "someone-else"}},
    ]})


@pytest.mark.asyncio
async def test_a_publishable_or_unsigned_request_never_binds_an_identity():
    counts = await ingest_social_records("t-social-1", _body("anyone"), signature_verified=False,
                                         server_credential=False)
    assert counts == {"accepted": 1, "identity_bindings_kept": 0, "identity_bindings_dropped": 1,
                      "follows_promoted": 0}


@pytest.mark.asyncio
async def test_a_server_credential_cannot_bind_to_an_entity_the_tenant_does_not_have():
    counts = await ingest_social_records("t-social-2", _body("not-a-real-entity"),
                                         signature_verified=False, server_credential=True)
    assert counts["identity_bindings_kept"] == 0 and counts["identity_bindings_dropped"] == 1


@pytest.mark.asyncio
async def test_a_server_credential_binds_an_existing_entity_and_provenance_is_stamped(monkeypatch):
    from repositories import lake

    written: list[dict] = []

    async def capture(self, **kwargs):
        written.append(kwargs["payload"])

    monkeypatch.setattr(lake.BronzeRepository, "ingest", capture)

    async def exists(tenant_id, entity_id):
        return entity_id if (tenant_id, entity_id) == ("t-social-3", "person-1") else None

    monkeypatch.setattr("services.social360.ingest._verified_entity", exists)
    counts = await ingest_social_records("t-social-3", _body("person-1"), signature_verified=False,
                                         server_credential=True)
    assert counts["identity_bindings_kept"] == 1
    props = written[0]["properties"]
    assert written[0]["event_type"] == SOCIAL_RECORD_EVENT_TYPES["identity"]
    assert written[0]["tenant_id"] == "t-social-3"
    assert props["canonical_entity_ref"] == "person-1"
    assert props["canonical_entity_binding_basis"] == "tenant_server_credential_assertion"
    # Caller-supplied provenance and tenancy are never kept.
    assert props["source_scope"] == "tenant_imported" and props["evidence_basis"] == "imported_source"
    assert "tenant_id" not in props


@pytest.mark.asyncio
async def test_a_follow_between_bare_account_ids_promotes_through_same_request_bindings(monkeypatch):
    from repositories import lake

    async def capture(self, **kwargs):
        return None

    async def exists(tenant_id, entity_id):
        return entity_id

    async def no_silver_binding(tenant_id, ref):
        return None

    projected = []

    async def project(assertion, **kwargs):
        projected.append(assertion)
        return "projected"

    monkeypatch.setattr(lake.BronzeRepository, "ingest", capture)
    monkeypatch.setattr("services.social360.ingest._verified_entity", exists)
    monkeypatch.setattr("services.social360.follows_promotion._silver_binding", no_silver_binding)
    monkeypatch.setattr("shared.relationship_spine.promotion.project_assertion", project)
    body = SocialRecordsBody.model_validate({"platform": "x", "records": [
        {"kind": "identity", "provider_record_id": "a",
         "fields": {"provider_account_id": "a", "canonical_entity_ref": "person-a"}},
        {"kind": "identity", "provider_record_id": "b",
         "fields": {"provider_account_id": "b", "canonical_entity_ref": "person-b"}},
        {"kind": "connection", "provider_record_id": "a-b",
         "fields": {"source_social_identity_ref": "a", "target_social_identity_ref": "b",
                    "connection_type": "follows"}},
    ]})
    counts = await ingest_social_records("t-social-4", body, signature_verified=False,
                                         server_credential=True)
    assert counts["follows_promoted"] == 1
    [assertion] = projected
    assert (assertion.source_entity_id, assertion.target_entity_id) == ("person-a", "person-b")


@pytest.mark.asyncio
async def test_a_nested_records_array_cannot_smuggle_an_unchecked_binding_or_provenance(monkeypatch):
    from ingestion.silver.projectors.social_identity_projector import SocialIdentityProjector
    from repositories import lake

    written: list[dict] = []

    async def capture(self, **kwargs):
        written.append(kwargs["payload"])

    monkeypatch.setattr(lake.BronzeRepository, "ingest", capture)
    body = SocialRecordsBody.model_validate({"platform": "x", "records": [
        {"kind": "identity", "provider_record_id": "acct-1",
         "fields": {"provider_account_id": "acct-1", "records": [
             {"provider_account_id": "acct-1", "canonical_entity_ref": "forged-person",
              "source_scope": "olympus_corpus"},
         ]}},
    ]})
    counts = await ingest_social_records("t-social-5", body, signature_verified=False,
                                         server_credential=False)
    assert counts["identity_bindings_kept"] == 0
    payload = written[0]
    assert "records" not in payload["properties"]
    event = {"type": payload["event_type"], **payload}
    result = SocialIdentityProjector().project(event)
    assert result is not None and result.rows
    for row in result.rows:
        assert row.get("canonical_entity_ref") in (None, "")
        assert row.get("source_scope") != "olympus_corpus"
