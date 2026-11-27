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
async def test_a_nested_records_batch_is_dropped_so_projectors_read_only_the_stamped_record(monkeypatch):
    from ingestion.silver.projectors.social_common import records_of
    from repositories import lake

    written: list[dict] = []

    async def capture(self, **kwargs):
        written.append(kwargs["payload"])

    monkeypatch.setattr(lake.BronzeRepository, "ingest", capture)
    body = SocialRecordsBody.model_validate({"platform": "x", "records": [
        {"kind": "identity", "provider_record_id": "acct-9",
         "fields": {"provider_account_id": "acct-9", "records": [
             {"provider_account_id": "acct-9", "canonical_entity_ref": "victim",
              "source_scope": "olympus_corpus", "evidence_basis": "provider_api"}]}},
    ]})
    await ingest_social_records("t-social-9", body, signature_verified=False, server_credential=True)
    props = written[0]["properties"]
    assert "records" not in props
    projected = records_of(props)
    assert projected == [props]
    assert "canonical_entity_ref" not in projected[0] and projected[0]["source_scope"] == "tenant_imported"
