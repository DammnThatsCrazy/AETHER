from types import SimpleNamespace

import pytest

from repositories.repos import reset_in_memory_stores
from governance.consent.control_plane import (
    TenantProcessingProfile,
    integration_policy_manifests,
    tenant_processing_profiles,
)
from connectors.integrations import discovery
from connectors.integrations.connectors.base import ConnectorConfig
from connectors.integrations.consent_policy import evaluate_connector_processing
from shared.common.common import BadRequestError, ForbiddenError
from shared.privacy.generated_integration_consent import (
    INTEGRATION_CONSENT_REGISTRY_VERSION,
)


@pytest.fixture(autouse=True)
def reset_stores():
    reset_in_memory_stores()
    yield
    reset_in_memory_stores()


@pytest.fixture
def discovery_enabled(monkeypatch):
    monkeypatch.setattr(
        discovery.settings,
        "integration_consent",
        SimpleNamespace(
            control_plane_v2_enabled=True,
            integration_discovery_enabled=True,
        ),
    )


def _stripe_config(tenant_id: str) -> dict:
    config = ConnectorConfig(
        tenant_id=tenant_id,
        connector_type="stripe",
        enabled=False,
        secret_configured=True,
        secret_ref="vault:must-not-be-copied",
    ).model_dump()
    return {**config, "id": f"{tenant_id}:stripe"}


@pytest.mark.asyncio
async def test_discovery_is_default_off_and_fails_closed(monkeypatch):
    monkeypatch.setattr(
        discovery.settings,
        "integration_consent",
        SimpleNamespace(
            control_plane_v2_enabled=True,
            integration_discovery_enabled=False,
        ),
    )

    with pytest.raises(ForbiddenError):
        await discovery.discover_configured_integrations(
            "tenant-1",
            [_stripe_config("tenant-1")],
        )


@pytest.mark.asyncio
async def test_discovery_persists_registry_backed_non_secret_detections(
    discovery_enabled,
):
    items = await discovery.discover_configured_integrations(
        "tenant-1",
        [_stripe_config("tenant-1")],
    )

    assert {item["capability"] for item in items} == {"pull", "webhook"}
    assert {item["provider"] for item in items} == {"Stripe"}
    assert {item["status"] for item in items} == {"manifested"}
    assert {
        item["policy_manifest_version"] for item in items
    } == {INTEGRATION_CONSENT_REGISTRY_VERSION}
    assert "secret_ref" not in str(items)
    assert "must-not-be-copied" not in str(items)


@pytest.mark.asyncio
async def test_draft_manifest_never_infers_admin_approval_or_consent(
    discovery_enabled,
):
    await discovery.discover_configured_integrations(
        "tenant-1",
        [_stripe_config("tenant-1")],
    )

    manifest = await discovery.create_draft_manifest(
        "tenant-1",
        "stripe",
        actor_id="admin-1",
    )

    assert manifest["status"] == "draft"
    assert manifest["tenant_admin_approved"] is False
    assert manifest["provider_admin_installed"] is False
    assert manifest["approved_purposes"] == []
    assert manifest["processing_basis"] == "contract"
    detections = await discovery.list_detections("tenant-1")
    assert {item["status"] for item in detections} == {"manifested"}


@pytest.mark.asyncio
async def test_manifest_approval_validates_registry_and_unblocks_policy(
    discovery_enabled,
):
    with pytest.raises(BadRequestError):
        await discovery.approve_manifest(
            "tenant-1",
            "stripe",
            approved_purposes=[],
            processing_basis="contract",
            allowed_fields=["event_id"],
            provider_admin_installed=True,
            actor_id="admin-1",
        )

    manifest = await discovery.approve_manifest(
        "tenant-1",
        "stripe",
        approved_purposes=["commerce"],
        processing_basis="contract",
        allowed_fields=["event_id"],
        provider_admin_installed=True,
        actor_id="admin-1",
    )
    await tenant_processing_profiles.upsert_profile(
        TenantProcessingProfile(
            tenant_id="tenant-1",
            status="active",
            policy_version=INTEGRATION_CONSENT_REGISTRY_VERSION,
            tenant_admin_approved=True,
            approved_purposes=["commerce"],
            allowed_processing_bases=["contract"],
        )
    )

    decision = await evaluate_connector_processing(
        "tenant-1",
        "stripe",
        source_kind="configuration",
        processing_basis="contract",
        action="enable",
    )

    assert manifest["status"] == "approved"
    assert manifest["tenant_admin_approved"] is True
    assert decision.allowed is True


@pytest.mark.asyncio
async def test_discovery_and_manifests_remain_tenant_scoped(discovery_enabled):
    await discovery.discover_configured_integrations(
        "tenant-1",
        [_stripe_config("tenant-1")],
    )
    await discovery.create_draft_manifest(
        "tenant-1",
        "stripe",
        actor_id="admin-1",
    )

    assert await discovery.list_detections("tenant-2") == []
    assert await integration_policy_manifests.for_connector(
        "tenant-2",
        "stripe",
    ) is None


@pytest.mark.asyncio
async def test_staging_worker_discovers_configurations_without_granting_access(monkeypatch):
    """Exercise the actual worker factory and two passes, not the manual scan API."""
    import asyncio
    from dataclasses import replace
    from pathlib import Path

    import yaml

    from connectors.integrations.connectors.service import connector_service
    from connectors.managed_integrations import scheduler
    from workers.runtime.specs import build_worker_specs

    root = Path(__file__).resolve().parents[4]
    profile = yaml.safe_load((root / "config/release/feature_flags/staging.yaml").read_text())
    flags = profile["runtime"]["flags"]
    enabled = set(flags["task_environment"]) & set(flags["on"])
    settings = discovery.settings
    monkeypatch.setattr(settings, "integration_consent", replace(
        settings.integration_consent,
        control_plane_v2_enabled="AETHER_CONSENT_CONTROL_PLANE_V2" in enabled,
        integration_discovery_enabled="AETHER_INTEGRATION_DISCOVERY" in enabled,
    ))
    control = replace(
        settings.reconciled_control,
        enabled="AETHER_RECONCILED_CONTROL_PLANE_ENABLED" in enabled,
        reconciler_enabled="AETHER_RECONCILED_CONTROL_RECONCILER_ENABLED" in enabled,
        scheduler_enabled="AETHER_RECONCILED_CONTROL_SCHEDULER_ENABLED" in enabled,
    )
    monkeypatch.setattr(settings, "reconciled_control", control)
    assert control.reconciler_enabled
    spec = next(spec for spec in build_worker_specs(registry=None, settings=settings)
                if spec.name == "reconciled_control_scheduler")
    assert spec.enabled()
    repo = connector_service.repo
    for tenant in ("tenant-a", "tenant-b"):
        await repo.insert(f"{tenant}:stripe", _stripe_config(tenant))
    await repo.insert("wrong-owner:stripe", _stripe_config("tenant-c"))

    passes = []
    real_pass = scheduler.run_scheduler_pass

    async def reconcile(**kwargs):
        passes.append(await real_pass(**kwargs))
        return passes[-1]

    async def tick(seconds):
        assert seconds == control.scheduler_interval_seconds
        if len(passes) == 1:
            await repo.insert("tenant-b:stripe", {**_stripe_config("tenant-b"), "enabled": True})
        else:
            settings.reconciled_control = replace(control, scheduler_enabled=False)

    monkeypatch.setattr(scheduler, "run_scheduler_pass", reconcile)
    monkeypatch.setattr(scheduler, "asyncio", SimpleNamespace(sleep=tick, CancelledError=asyncio.CancelledError))
    await asyncio.wait_for(spec.factory(), timeout=5)
    assert len(passes) == 2
    assert all(not p["plans_created"] and not p["execution_outcomes"] for p in passes)
    for tenant in ("tenant-a", "tenant-b"):
        rows = await discovery.list_detections(tenant)
        assert len(rows) == 2
        assert {d["capability"] for d in rows} == {"pull", "webhook"}
        assert all(d["tenant_id"] == tenant and d["status"] == "manifested" for d in rows)
        assert all(d["metadata"]["enabled"] == (tenant == "tenant-b") for d in rows)
        assert "vault:" not in str(rows)
        draft, = await discovery.list_manifests(tenant)
        assert draft["status"] == "draft"
        assert draft["approved_purposes"] == [] and draft["allowed_fields"] == []
        assert not draft["tenant_admin_approved"] and not draft["provider_admin_installed"]
        assert draft["metadata"]["registry_required_purposes"] == ["commerce"]
        assert draft["metadata"]["created_by"] == "integration_discovery"
    assert await discovery.list_detections("tenant-c") == []
    assert not spec.enabled()


@pytest.mark.asyncio
async def test_disabled_discovery_does_not_scan(monkeypatch):
    from connectors.integrations.connectors.service import connector_service
    from unittest.mock import AsyncMock

    monkeypatch.setattr(discovery.settings, "integration_consent", SimpleNamespace(
        control_plane_v2_enabled=False, integration_discovery_enabled=True,
    ))
    page = AsyncMock()
    monkeypatch.setattr(connector_service.repo, "discovery_page", page)
    assert await discovery.discover_on_schedule() == (0, 0)
    page.assert_not_awaited()


@pytest.mark.asyncio
async def test_discovery_only_router_preserves_tenant_permissions(discovery_enabled):
    from unittest.mock import Mock
    from connectors.integrations.connectors.routes import discovery_router
    from connectors.integrations.connectors.service import connector_service

    routes = {route.path: route for route in discovery_router.routes}
    prefix = "/v1/integrations/connectors/discovery"
    manifests = "/v1/integrations/connectors/manifests"
    assert set(routes) == {f"{prefix}/scan", f"{prefix}/detections", manifests}
    tenant = SimpleNamespace(tenant_id="tenant-1", require_permission=Mock())
    request = SimpleNamespace(state=SimpleNamespace(tenant=tenant))
    await connector_service.repo.insert("tenant-1:stripe", _stripe_config("tenant-1"))
    scan = await routes[f"{prefix}/scan"].endpoint(request)
    assert scan["data"]["count"] == 2
    tenant.require_permission.assert_called_once_with("write")
    read = await routes[manifests].endpoint(request)
    assert read["data"]["items"][0]["status"] == "draft"
    tenant.require_permission.assert_called_with("read")
    tenant.tenant_id = "tenant-2"
    result = await routes[f"{prefix}/detections"].endpoint(request)
    tenant.require_permission.assert_called_with("read")
    assert result["data"]["items"] == []

    # A forged payload, even one with a plausible id, cannot claim another key.
    await connector_service.repo.insert(
        "wrong-owner:stripe", _stripe_config("tenant-2"),
    )
    scan = await routes[f"{prefix}/scan"].endpoint(request)
    assert scan["data"]["count"] == 0
    assert await discovery.list_detections("tenant-2") == []


@pytest.mark.asyncio
async def test_provider_metadata_recommends_once_and_never_overwrites_review(discovery_enabled):
    from connectors.provider_runtime.connection import ProviderConnectionRepository
    from connectors.integrations.connectors.service import connector_service

    repo = ProviderConnectionRepository()
    for key, tenant, identity, state in [
        ("a", "t", "stripe.ingestion.connector", "verified"),
        ("b", "t", "stripe.ingestion.connector", "connected"),
        ("f", "other", "stripe.payment_rails.observe", "verified"),
        ("c", "other", "stripe.unknown", "verified"),
        ("d", "other", "stripe.ingestion.connector", "available"),
        ("e", "other", "stripe.ingestion.connector", "connected"),
    ]:
        await repo.insert(key, {
            "connection_id": key if key != "e" else "forged",
            "tenant_id": tenant, "provider_identity": identity, "state": state,
            "credential_ref": "private-token", "config": {"password": "hidden"},
        })
    # A verified product without a policy of its own is reported, and gets no draft.
    other, = await discovery.discover_for_tenant("other")
    assert other["connector_type"] == "stripe.payment_rails.observe" and other["status"] == "manifest_required"
    assert "private-token" not in str(other) and "hidden" not in str(other)
    first = await discovery.discover_for_tenant("t")
    assert len(first) == 2 and all(x["source"] == "provider_connection" for x in first)
    assert "private-token" not in str(first) and "hidden" not in str(first)
    draft, = await discovery.list_manifests("t")
    assert draft["status"] == "draft" and draft["processing_basis"] == "contract"
    assert await discovery.discover_on_schedule() == (3, 0)
    assert await discovery.list_manifests("t") == [draft]
    assert await discovery.list_manifests("other") == []
    approved = await discovery.approve_manifest(
        "t", "stripe", approved_purposes=["commerce"], processing_basis="contract",
        allowed_fields=["event_id"], provider_admin_installed=True, actor_id="reviewer",
    )
    await connector_service.repo.insert("t:stripe", _stripe_config("t"))
    assert await discovery.discover_on_schedule() == (3, 0)
    assert all(x["source"] == "connector_config" for x in await discovery.list_detections("t"))
    assert await discovery.create_draft_manifest("t", "stripe", actor_id="admin") == approved
    assert await discovery.list_manifests("t") == [approved]


@pytest.mark.asyncio
async def test_webhook_discovery_uses_one_canonical_manifest(discovery_enabled):
    from connectors.integrations.connectors.service import connector_service
    from connectors.provider_runtime.connection import ProviderConnectionRepository

    await ProviderConnectionRepository().insert("connection", {
        "connection_id": "connection", "tenant_id": "t",
        "provider_identity": "webhook.ingestion.connector", "state": "verified",
    })
    assert await discovery.discover_on_schedule() == (2, 0)
    detections = await discovery.list_detections("t")
    assert {row["capability"] for row in detections} == {"pull", "webhook"}
    assert all(row["source"] == "provider_connection" for row in detections)
    draft, = await discovery.list_manifests("t")
    assert draft["connector_type"] == "generic_webhook"
    assert draft["metadata"]["registry_required_purposes"] == ["analytics"]
    assert draft["status"] == "draft" and draft["processing_basis"] is None
    assert not draft["tenant_admin_approved"] and not draft["approved_purposes"]

    approved = await discovery.approve_manifest(
        "t", "webhook", approved_purposes=["analytics"], processing_basis="consent",
        allowed_fields=["event_id"], provider_admin_installed=False, actor_id="admin",
    )
    config = ConnectorConfig(tenant_id="t", connector_type="webhook").model_dump()
    config["id"] = "t:webhook"
    await connector_service.repo.insert(config["id"], config)
    direct = await discovery.discover_configured_integrations("t", [config])
    assert len(direct) == 2
    assert all(row["connector_type"] == "generic_webhook" for row in direct)
    assert await discovery.discover_on_schedule() == (2, 0)
    persisted = await discovery.list_detections("t")
    assert len(persisted) == 2 and all(row["source"] == "connector_config" for row in persisted)
    assert await discovery.list_manifests("t") == [approved]
