"""Flag-gated integration discovery and policy-manifest lifecycle.

Discovery observes tenant-scoped connector and verified provider metadata. It
never reads connector secrets, enables a connector, approves a manifest, or
creates consent evidence. Approval remains an explicit tenant-admin action and
the runtime processing authority continues to require subject consent where the
canonical registry says it is required.
"""
from __future__ import annotations

from typing import Any, Iterable

from config.settings import settings
from shared.common.all_rows import ALL_ROWS
from shared.common.common import BadRequestError, ForbiddenError
from shared.privacy.generated_integration_consent import (
    INTEGRATION_CONSENT_REGISTRY_VERSION,
)

from governance.consent.control_plane import (
    DetectedIntegration,
    IntegrationPolicyManifest,
    detected_integrations,
    integration_policy_manifests,
)
from governance.consent.integration_governance import (
    get_integration_consent_policy,
    normalize_connector_type,
)
from connectors.integrations.connectors.registry import descriptor_for


DISCOVERY_DISABLED = "Integration discovery is not enabled for this deployment"
MANIFEST_APPROVAL_INCOMPLETE = "Integration manifest approval is incomplete"


def integration_discovery_enabled() -> bool:
    rollout = settings.integration_consent
    return bool(
        rollout.control_plane_v2_enabled
        and rollout.integration_discovery_enabled
    )


def require_integration_discovery() -> None:
    if not integration_discovery_enabled():
        raise ForbiddenError(DISCOVERY_DISABLED)


def _capabilities(policy: dict[str, Any]) -> list[str]:
    return list(policy.get("supportedCapabilities") or ["configured"])


def _owns_configuration(tenant_id: str, row: dict[str, Any]) -> bool:
    return (
        bool(tenant_id)
        and row.get("tenant_id") == tenant_id
        and row.get("id") == f"{tenant_id}:{row.get('connector_type')}"
    )


async def discover_configured_integrations(
    tenant_id: str,
    configured_connectors: Iterable[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Persist registry-backed detections from non-secret connector metadata."""

    require_integration_discovery()
    discovered: list[dict[str, Any]] = []
    for configured in configured_connectors:
        if not _owns_configuration(tenant_id, configured):
            continue
        adapter = str(configured.get("connector_type") or "").strip().lower()
        discovered.extend(await _recommend(tenant_id, adapter, configured))
    return discovered


def _draft(
    tenant_id: str, canonical_type: str, policy: dict[str, Any], actor_id: str,
) -> IntegrationPolicyManifest:
    default_basis = str(policy["defaultProcessingBasis"])
    supported_bases = set(policy["supportedProcessingBases"])
    return IntegrationPolicyManifest(
        tenant_id=tenant_id,
        connector_type=canonical_type,
        status="draft",
        policy_version=INTEGRATION_CONSENT_REGISTRY_VERSION,
        tenant_admin_approved=False,
        provider_admin_installed=False,
        approved_purposes=[],
        processing_basis=(
            default_basis if default_basis in supported_bases else None
        ),
        allowed_fields=[],
        metadata={
            "created_by": actor_id,
            "registry_risk_tier": policy["riskTier"],
            "registry_capabilities": _capabilities(policy),
            "registry_supported_bases": list(policy["supportedProcessingBases"]),
            "registry_requires_provider_install": policy["requiresProviderAdminInstall"],
            "registry_required_permissions": list(policy["requiredTenantPermissions"]),
            "registry_required_purposes": list(
                policy["requiredSubjectPurposes"]
            ),
            "registry_data_categories": list(policy["dataCategories"]),
        },
    )


async def _ensure_draft(
    tenant_id: str, connector_type: str, policy: dict[str, Any], actor_id: str,
) -> dict[str, Any]:
    repo = integration_policy_manifests
    existing = await repo.for_connector(tenant_id, connector_type)
    if existing is None:
        # A concurrent admin approval, suspension or edit must always win.
        await repo.insert_if_absent(
            repo.record_id(tenant_id, connector_type),
            _draft(tenant_id, connector_type, policy, actor_id).model_dump(),
            tenant_id,
        )
        existing = await repo.for_connector(tenant_id, connector_type)
    if not existing or existing.get("tenant_id") != tenant_id or existing.get("connector_type") != connector_type:
        raise BadRequestError("Integration manifest ownership mismatch")
    return existing


async def _recommend(
    tenant_id: str, adapter: str, row: dict[str, Any], *, provider: bool = False,
) -> list[dict[str, Any]]:
    # The live adapter may have a different name from its canonical policy.
    policy = get_integration_consent_policy(adapter)
    if policy is None or descriptor_for(adapter) is None:
        return []
    connector_type = policy["connectorType"]
    await _ensure_draft(tenant_id, connector_type, policy, "integration_discovery")
    metadata = {"provider_identity": row["provider_identity"]} if provider else {
        "enabled": bool(row.get("enabled")),
        "secret_configured": bool(row.get("secret_configured")),
    }
    result = []
    for capability in _capabilities(policy):
        detection = DetectedIntegration(
            tenant_id=tenant_id, connector_type=connector_type, provider=policy["provider"],
            capability=capability, status="manifested",
            policy_manifest_version=INTEGRATION_CONSENT_REGISTRY_VERSION,
            source="provider_connection" if provider else "connector_config",
            source_ref=row["id"] if provider else row.get("config_id"),
            metadata=metadata,
        )
        result.append(await detected_integrations.upsert_detection(detection))
    return result


async def _ungoverned(tenant_id: str, row: dict[str, Any], manifest: Any) -> dict[str, Any]:
    """A verified connection whose product has no consent policy in the registry yet.

    It is reported as ``manifest_required`` and gets no draft: there is nothing
    reviewed to draft from, and a policy of another product must not stand in.
    """
    return await detected_integrations.upsert_detection(DetectedIntegration(
        tenant_id=tenant_id, connector_type=manifest.identity_key, provider=manifest.display_name,
        capability=f"{manifest.product_id}.{manifest.capability_id}", status="manifest_required",
        policy_manifest_version=INTEGRATION_CONSENT_REGISTRY_VERSION, source="provider_connection",
        source_ref=row["id"], metadata={"provider_identity": manifest.identity_key},
    ))


async def _scan(tenant_id: str | None = None) -> tuple[list[dict[str, Any]], int, int]:
    """Prefer connector metadata when both sources describe the same integration."""
    from connectors.integrations.connectors.service import connector_service
    from connectors.provider_runtime.connection import ProviderConnectionRepository
    from shared.integration_contracts.catalog import manifest_by_identity

    items = []
    detected = failed = 0
    seen: set[tuple[str, str]] = set()
    for provider, repo in ((False, connector_service.repo), (True, ProviderConnectionRepository())):
        after = ""
        while integration_discovery_enabled():
            rows = await repo.discovery_page(after=after, limit=200, tenant_id=tenant_id)
            if not rows:
                break
            for row in rows:
                owner = row.get("tenant_id")
                if not owner or (tenant_id is not None and owner != tenant_id):
                    failed += 1
                    continue
                if provider:
                    identity = row.get("provider_identity")
                    if not isinstance(identity, str) or identity not in manifest_by_identity:
                        continue
                    if not identity.endswith(".ingestion.connector"):
                        # The policy of a provider's connector does not cover its other products.
                        if (owner, identity) in seen:
                            continue
                        try:
                            items_found = [await _ungoverned(owner, row, manifest_by_identity[identity])]
                        except Exception:
                            if tenant_id is not None:
                                raise
                            failed += 1
                            continue
                        seen.add((owner, identity))
                        detected += 1
                        if tenant_id is not None:
                            items.extend(items_found)
                        continue
                    adapter = identity.split(".", 1)[0]
                else:
                    if not _owns_configuration(owner, row):
                        failed += 1
                        continue
                    adapter = str(row.get("connector_type") or "").strip().lower()
                kind = normalize_connector_type(adapter)
                if (owner, kind) in seen:
                    continue
                try:
                    found = await _recommend(owner, adapter, row, provider=provider)
                except Exception:
                    if tenant_id is not None:
                        raise
                    # Isolate individual scheduler failures without logging customer data.
                    failed += 1
                    continue
                seen.add((owner, kind))
                detected += len(found)
                if tenant_id is not None:
                    items.extend(found)
            after = rows[-1]["id"]
    return items, detected, failed


async def discover_on_schedule() -> tuple[int, int]:
    if not integration_discovery_enabled():
        return 0, 0
    _, detected, failed = await _scan()
    return detected, failed


async def discover_for_tenant(tenant_id: str) -> list[dict[str, Any]]:
    require_integration_discovery()
    if not tenant_id:
        raise ForbiddenError("Tenant required for discovery")
    items, _, _ = await _scan(tenant_id)
    return items


async def create_draft_manifest(
    tenant_id: str,
    connector_type: str,
    *,
    actor_id: str,
) -> dict[str, Any]:
    """Ensure a draft exists without rolling back a reviewed manifest."""
    require_integration_discovery()
    canonical_type = normalize_connector_type(connector_type)
    policy = get_integration_consent_policy(canonical_type)
    if policy is None:
        raise BadRequestError(f"unknown integration policy: {canonical_type}")
    stored = await _ensure_draft(tenant_id, canonical_type, policy, actor_id)
    await _mark_detections_manifested(tenant_id, canonical_type)
    return stored


async def approve_manifest(
    tenant_id: str,
    connector_type: str,
    *,
    approved_purposes: Iterable[str],
    processing_basis: str,
    allowed_fields: Iterable[str],
    provider_admin_installed: bool,
    actor_id: str,
) -> dict[str, Any]:
    """Validate and persist explicit tenant-admin manifest approval."""

    require_integration_discovery()
    canonical_type = normalize_connector_type(connector_type)
    policy = get_integration_consent_policy(canonical_type)
    if policy is None:
        raise BadRequestError(f"unknown integration policy: {canonical_type}")

    purposes = sorted(set(approved_purposes))
    fields = sorted({field.strip() for field in allowed_fields if field.strip()})
    required_purposes = set(policy["requiredSubjectPurposes"])
    supported_bases = set(policy["supportedProcessingBases"])
    provider_install_ok = (
        not policy["requiresProviderAdminInstall"] or provider_admin_installed
    )
    if (
        not required_purposes.issubset(purposes)
        or processing_basis not in supported_bases
        or not fields
        or not provider_install_ok
    ):
        raise BadRequestError(MANIFEST_APPROVAL_INCOMPLETE)

    manifest = IntegrationPolicyManifest(
        tenant_id=tenant_id,
        connector_type=canonical_type,
        status="approved",
        policy_version=INTEGRATION_CONSENT_REGISTRY_VERSION,
        tenant_admin_approved=True,
        provider_admin_installed=provider_admin_installed,
        approved_purposes=purposes,
        processing_basis=processing_basis,
        allowed_fields=fields,
        metadata={
            "approved_by": actor_id,
            "registry_version": INTEGRATION_CONSENT_REGISTRY_VERSION,
        },
    )
    stored = await integration_policy_manifests.upsert_manifest(manifest)
    await _mark_detections_manifested(tenant_id, canonical_type)
    return stored


async def list_detections(tenant_id: str) -> list[dict[str, Any]]:
    require_integration_discovery()
    return await detected_integrations.list_for_tenant(tenant_id, limit=ALL_ROWS)


async def list_manifests(tenant_id: str) -> list[dict[str, Any]]:
    require_integration_discovery()
    return await integration_policy_manifests.list_for_tenant(
        tenant_id,
        limit=ALL_ROWS,
    )


async def _mark_detections_manifested(
    tenant_id: str,
    connector_type: str,
) -> None:
    detections = await detected_integrations.list_for_tenant(
        tenant_id,
        limit=ALL_ROWS,
    )
    for record in detections:
        if record.get("connector_type") != connector_type:
            continue
        detection = DetectedIntegration.model_validate(
            {**record, "status": "manifested"}
        )
        await detected_integrations.upsert_detection(detection)
