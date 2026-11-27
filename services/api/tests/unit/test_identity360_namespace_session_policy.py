"""Identity360: SDK namespace authority, session inventory, policy decision (WO-08)."""

from __future__ import annotations

import json
import os
from typing import Any

import pytest

os.environ.setdefault("AETHER_ENV", "local")
os.environ.setdefault("JWT_SECRET", "test-secret")

from identity.identity.identity360_provider import (  # noqa: E402
    Identity360Provider,
    IdentityBatchRead,
    RepositoryIdentity360Source,
)
from repositories.repos import reset_in_memory_stores  # noqa: E402
from tests.unit.test_identity360_provider import FakeIdentity360Source, _payload  # noqa: E402


class _SdkSource(FakeIdentity360Source):
    def __init__(self, namespace: str) -> None:
        super().__init__()
        self.source_rows[0].update({"source_system_id": "aether-sdk", "source_kind": "sdk",
                                    "source_namespace": namespace})
        self.sdk_namespace_calls: list[tuple[str, str]] = []
        self.sessions: list[dict[str, Any]] = []
        self.sessions_truncated = False

    async def sdk_namespace_entry(self, tenant_id: str, source_namespace: str):
        self.sdk_namespace_calls.append((tenant_id, source_namespace))
        return await RepositoryIdentity360Source().sdk_namespace_entry(tenant_id, source_namespace)

    async def analytics_sessions_for_entity(self, tenant_id: str, entity_id: str, *, limit: int):
        return IdentityBatchRead(rows=tuple(self.sessions), truncated=self.sessions_truncated)


@pytest.mark.asyncio
async def test_sdk_tenant_namespace_resolves_only_for_the_same_tenant() -> None:
    source = _SdkSource("tenant:tenant-a")
    result = await Identity360Provider(source).read(
        "tenant-a", "entity", "entity-1", requested_slot_ids={"namespace_map"})
    slot = result.slot("namespace_map")
    assert source.provider_registry_reads == []  # never a provider-registry lookup
    assert source.sdk_namespace_calls == [("tenant-a", "tenant:tenant-a")]
    assert slot.state == "available"
    mapping = slot.content["mappings"][0]
    assert mapping["providerIdentity"] == "aether-sdk"
    assert mapping["provider"]["namespaceAuthority"] == "server_stamped_tenant_namespace"

    other = _SdkSource("tenant:tenant-b")
    result = await Identity360Provider(other).read(
        "tenant-a", "entity", "entity-1", requested_slot_ids={"namespace_map"})
    assert result.slot("namespace_map").state == "partial"
    assert result.slot("namespace_map").content["mappings"][0]["providerIdentity"] is None


@pytest.mark.asyncio
async def test_sdk_site_namespace_resolves_only_against_the_tenants_site_registry() -> None:
    from ingestion.sdk_distribution.sites import SDKSiteRepository

    reset_in_memory_stores()
    await SDKSiteRepository().insert("site-own", {"id": "site-own", "site_id": "site-own",
                                                  "tenant_id": "tenant-a", "status": "active"})
    await SDKSiteRepository().insert("site-foreign", {"id": "site-foreign", "site_id": "site-foreign",
                                                      "tenant_id": "tenant-b", "status": "active"})
    repo = RepositoryIdentity360Source()
    own = await repo.sdk_namespace_entry("tenant-a", "site:site-own")
    wallet = await repo.sdk_namespace_entry("tenant-a", "site:site-own:wallet:eip155")
    foreign = await repo.sdk_namespace_entry("tenant-a", "site:site-foreign")
    caller = await repo.sdk_namespace_entry("tenant-a", "app:anything")
    assert own.entry["namespaceAuthority"] == "sdk_site_registry" and own.entry["siteId"] == "site-own"
    assert wallet.entry["siteId"] == "site-own"
    assert foreign.entry is None and foreign.reason == "sdk_site_not_registered_for_tenant"
    assert caller.entry is None and caller.reason == "sdk_namespace_not_server_stamped"


@pytest.mark.asyncio
async def test_devices_sessions_joins_complete_analytics_sessions_without_identifier_values() -> None:
    source = _SdkSource("tenant:tenant-a")
    source.sessions = [{"id": "ses-1", "tenant_id": "tenant-a", "session_id": "private-session",
                        "user_id": "private-user", "record_type": "analytics_session",
                        "first_seen_at": "2026-10-01T00:00:00Z", "last_seen_at": "2026-10-01T00:05:00Z",
                        "event_count": 3}]
    result = await Identity360Provider(source).read(
        "tenant-a", "entity", "entity-1", requested_slot_ids={"devices_sessions"})
    slot = result.slot("devices_sessions")
    assert slot.state == "available"
    assert [item["sessionRecordId"] for item in slot.content["analyticsSessions"]] == ["ses-1"]
    payload = json.dumps(_payload(result))
    assert "private-session" not in payload and "private-user" not in payload

    source.sessions_truncated = True
    result = await Identity360Provider(source).read(
        "tenant-a", "entity", "entity-1", requested_slot_ids={"devices_sessions"})
    assert result.slot("devices_sessions").state != "available"


@pytest.mark.asyncio
async def test_policy_redactions_joins_only_an_evaluated_allowed_frame_decision() -> None:
    source = FakeIdentity360Source()
    allowed = {"state": "allowed", "policyIds": ["experience360-default"],
               "evaluatedAt": "2026-11-27T10:00:00Z", "reasonCodes": []}
    result = await Identity360Provider(source).read(
        "tenant-a", "entity", "entity-1", requested_slot_ids={"policy_redactions"},
        policy_decisions={"policy_redactions": allowed})
    slot = result.slot("policy_redactions")
    assert slot.state == "available"
    assert slot.content["authorizationPolicy"]["authority"] == "experience360_policy_evaluator"
    assert slot.content["authorizationPolicy"]["evaluatedAt"] == "2026-11-27T10:00:00Z"

    for decision in (None, {**allowed, "evaluatedAt": None}, {**allowed, "state": "unknown"}):
        result = await Identity360Provider(source).read(
            "tenant-a", "entity", "entity-1", requested_slot_ids={"policy_redactions"},
            policy_decisions={"policy_redactions": decision} if decision else None)
        assert result.slot("policy_redactions").state == "degraded"
