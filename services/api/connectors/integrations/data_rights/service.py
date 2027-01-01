"""
Aether — Data Rights Service

Fail-closed policy engine for data use decisions.

Policy rules:
1. All permissions default to False — explicit grant required.
2. BYOK credential ≠ lake rights, baseline rights, or training rights.
3. Tenant BYOD data cannot enter Olympus baseline without olympus_baseline_allowed=True.
4. Revoked grants block use even if original boolean was True.
5. Expired grants block use.

This service is the gatekeeper before any lake write, graph write,
model training job, or cross-tenant aggregation is permitted.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from shared.logger.logger import get_logger, metrics

from connectors.integrations.data_rights.models import (
    DataRightsGrant,
    DataRightsGrantCreate,
    DataRightsGrantRevoke,
    DataRightsGrantSummary,
    DisclosureAuthority,
    ExternalDisclosureRights,
    GeneratedOutputRights,
    GrantStatus,
    LearningAuthority,
    LegalBasis,
    OlympusDerivationRights,
    PolicyCheckResult,
    SourceUseAuthority,
    SurvivalRights,
    TenantLicenseRights,
    TerminationAuthority,
)
from connectors.integrations.data_rights.repository import DataRightsGrantRepository
from shared.integration_contracts.source_relationship import (
    OLYMPUS_SOURCE_TENANT_ID,
    REQUIRED_RAW_DATA_OWNER,
    TENANT_SELF_SERVICE_RELATIONSHIPS,
    UNCLASSIFIED,
    relationship_consistent,
)

logger = get_logger("aether.service.data_rights")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _audit_event_id() -> str:
    return f"audit_{uuid.uuid4().hex}"


# ── Policy check helpers (fail-closed) ────────────────────────────────────────

def can_write_olympus_baseline(grant: DataRightsGrant) -> bool:
    """Fail closed: requires explicit olympus_baseline_allowed=True and active grant."""
    return (
        grant.olympus_baseline_allowed
        and grant.status == GrantStatus.ACTIVE
        and grant.revoked_at is None
        and _is_not_expired(grant)
    )


def can_use_for_model_training(grant: DataRightsGrant) -> bool:
    """Fail closed: requires explicit model_training_allowed=True and active grant."""
    return (
        grant.model_training_allowed
        and grant.status == GrantStatus.ACTIVE
        and grant.revoked_at is None
        and _is_not_expired(grant)
    )


def can_use_for_cross_tenant_aggregate(grant: DataRightsGrant) -> bool:
    """Fail closed: requires explicit cross_tenant_aggregate_allowed=True and active grant."""
    return (
        grant.cross_tenant_aggregate_allowed
        and grant.status == GrantStatus.ACTIVE
        and grant.revoked_at is None
        and _is_not_expired(grant)
    )


def can_use_for_commercial_reuse(grant: DataRightsGrant) -> bool:
    """Fail closed: requires explicit commercial_reuse_allowed=True and active grant."""
    return (
        grant.commercial_reuse_allowed
        and grant.status == GrantStatus.ACTIVE
        and grant.revoked_at is None
        and _is_not_expired(grant)
    )


def can_write_tenant_lake(grant: DataRightsGrant) -> bool:
    return (
        grant.tenant_lake_allowed
        and grant.status == GrantStatus.ACTIVE
        and grant.revoked_at is None
        and _is_not_expired(grant)
    )


def can_write_tenant_graph(grant: DataRightsGrant) -> bool:
    return (
        grant.tenant_graph_allowed
        and grant.status == GrantStatus.ACTIVE
        and grant.revoked_at is None
        and _is_not_expired(grant)
    )


def _is_not_expired(grant: DataRightsGrant) -> bool:
    if grant.expires_at is None:
        return True
    try:
        expires = datetime.fromisoformat(grant.expires_at.replace("Z", "+00:00"))
        return datetime.now(timezone.utc) < expires
    except (ValueError, AttributeError):
        return False


# ── Structured rights compatibility adapters (blueprint §3 / M0) ───────────────
# These never broaden a legacy grant beyond its booleans. DataRightsGrant.
# structured_rights() lazily imports derive_source_use_from_legacy and
# effective_learning_authority from here (this module imports models, never the
# reverse at import time), keeping a single source of truth for the migration map.

def derive_source_use_from_legacy(
    *,
    tenant_lake_allowed: bool,
    tenant_graph_allowed: bool,
    tenant_insights_allowed: bool,
    olympus_baseline_allowed: bool,
    cross_tenant_aggregate_allowed: bool,
    commercial_reuse_allowed: bool,
) -> SourceUseAuthority:
    """Map the six legacy source-use booleans 1:1 into SourceUseAuthority (§3.1)."""
    return SourceUseAuthority(
        tenant_lake=tenant_lake_allowed,
        tenant_graph=tenant_graph_allowed,
        tenant_insights=tenant_insights_allowed,
        olympus_baseline=olympus_baseline_allowed,
        cross_tenant_aggregate=cross_tenant_aggregate_allowed,
        commercial_reuse=commercial_reuse_allowed,
    )


def derive_learning_from_legacy(model_training_allowed: bool) -> LearningAuthority:
    """Migrate model_training_allowed → contributed_model_training ONLY (§3.3).

    Every other LearningClass flag defaults False — raw-data model-training rights
    remain explicit and nothing is broadened by migration.
    """
    return LearningAuthority(contributed_model_training=model_training_allowed)


def effective_learning_authority(grant: DataRightsGrant) -> LearningAuthority:
    """Explicit learning_authority wins; otherwise derive from the legacy boolean."""
    if grant.learning_authority is not None:
        return grant.learning_authority
    return derive_learning_from_legacy(grant.model_training_allowed)


def default_generated_output_rights() -> GeneratedOutputRights:
    """Canonical STANDARD commercial preset for generated output (§3.2).

    Exposed for the Effective Rights Resolver to apply when a grant's profile /
    agreement makes STANDARD terms effective. NOT auto-applied to legacy grants.
    """
    return GeneratedOutputRights(
        proprietary_holder="olympus",
        tenant_license=TenantLicenseRights(
            view=True,
            use=True,
            reproduce=True,
            integrate=True,
            export=True,
            internal_commercial_use=True,
        ),
        olympus=OlympusDerivationRights(
            retain=True,
            analyze=True,
            transform=True,
            derive=True,
            platform_improvement=True,
            internal_research=True,
        ),
        external_disclosure=ExternalDisclosureRights(
            identifiable=False,
            generalized="governed",
        ),
        survival=SurvivalRights(
            tenant_exported_outputs=True,
            olympus_generalized_derivatives=True,
        ),
    )


def default_disclosure_authority() -> DisclosureAuthority:
    """Canonical STANDARD commercial disclosure preset (§3.4)."""
    return DisclosureAuthority(
        tenant_internal=True,
        olympus_internal=True,
        cross_tenant_identifiable=False,
        external_identifiable=False,
        generalized_cross_tenant=True,
        generalized_external="governed",
    )


def default_termination_authority() -> TerminationAuthority:
    """Canonical default termination dispositions (§3.5 / §14 table)."""
    return TerminationAuthority(
        contributed_source_data="delete_by_policy",
        tenant_identifiable_derived_data="recompute_or_delete",
        tenant_exports="tenant_retains",
        audit_records="retain_as_required",
        generalized_derivatives="retain_if_independently_qualified",
        model_weights="retain_if_non_reconstructable_and_permitted",
        benchmarks="retain_if_generalization_passed",
        ontology_improvements="retain",
        security_fraud_signatures="governed_retention",
    )


def resolve_structured_rights(grant: DataRightsGrant) -> Dict[str, Any]:
    """Structured nested view of a grant, used by the resolver stream.

    Delegates to DataRightsGrant.structured_rights(); see its docstring for the
    non-broadening resolution semantics.
    """
    return grant.structured_rights()


class GrantClassificationError(ValueError):
    """A grant's source relationship conflicts with its owner, class, scope or basis."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _catalog_relationship(connector_id: str) -> Optional[str]:
    """The Olympus provider catalog's declared relationship for a provider id, if catalogued."""
    try:
        from connectors.provider_catalog.catalog import PROVIDER_CATALOG
    except Exception:  # catalog unavailable: no catalog constraint
        return None
    entries = PROVIDER_CATALOG.values() if isinstance(PROVIDER_CATALOG, dict) else PROVIDER_CATALOG
    for entry in entries:
        if getattr(entry, "provider_id", None) == connector_id:
            return getattr(entry, "source_relationship", None)
    return None


def validate_grant_classification(body: DataRightsGrantCreate) -> None:
    """Reject grants whose relationship does not match owner, class, scope and basis."""
    rel = body.source_relationship
    if rel == UNCLASSIFIED:
        raise GrantClassificationError("unclassified_grant_creation_forbidden")
    if body.raw_data_owner != REQUIRED_RAW_DATA_OWNER[rel]:
        raise GrantClassificationError("raw_data_owner_mismatch")
    if not relationship_consistent(rel, body.connector_class):
        raise GrantClassificationError("rights_class_mismatch")
    if body.tenant_export_allowed and body.raw_data_owner != "tenant":
        raise GrantClassificationError("export_requires_tenant_owned_data")
    olympus_scope = body.tenant_id == OLYMPUS_SOURCE_TENANT_ID
    olympus_class = (
        rel in ("olympus_source", "internal_system") or body.connector_class == "olympus_provider"
    )
    if olympus_class and not olympus_scope:
        raise GrantClassificationError("olympus_scope_required")
    if (rel in TENANT_SELF_SERVICE_RELATIONSHIPS or rel == "first_party_application") and olympus_scope:
        raise GrantClassificationError("tenant_scope_required")
    if rel == "personal_account":
        if (
            not (body.subject_ref or "").strip()
            or not (body.consent_basis or "").strip()
            or body.legal_basis == LegalBasis.OPERATOR_POLICY.value
        ):
            raise GrantClassificationError("personal_account_requires_subject_consent")
    elif body.subject_ref:
        raise GrantClassificationError("subject_ref_requires_personal_account")
    if rel == "partner_feed" and not (body.contract_id or "").strip():
        raise GrantClassificationError("partner_feed_requires_contract")
    if rel == "public_reference" and (
        body.commercial_reuse_allowed or body.model_training_allowed or body.cross_tenant_aggregate_allowed
    ):
        # Invariant #9: public reference data is context, not licensed content.
        raise GrantClassificationError("public_reference_reuse_forbidden")
    if olympus_scope:
        declared = _catalog_relationship(body.connector_id)
        if declared is not None and declared != rel:
            # An Olympus grant for a catalogued provider carries the relationship
            # the catalog declares (e.g. CoinGecko is public_reference).
            raise GrantClassificationError("catalog_relationship_mismatch")


class DataRightsService:
    """Canonical data-rights ledger with local-memory and durable backends."""

    def __init__(self, repository: Optional[DataRightsGrantRepository] = None) -> None:
        self._grants: Dict[str, DataRightsGrant] = {}
        self._events: List[Dict[str, Any]] = []
        self._repository = repository or DataRightsGrantRepository(
            local_grants=self._grants,
            local_events=self._events,
        )

    async def is_durable(self) -> bool:
        """True only when the configured persistent backend and schema are ready."""
        return await self._repository.is_ready()

    async def create_grant(
        self,
        body: DataRightsGrantCreate,
        granted_by_user_id: str,
    ) -> DataRightsGrant:
        """Create a new data rights grant.

        For Olympus provider sources (connector_class=olympus_provider):
        - olympus_baseline_allowed is set to True (Olympus owns the data)
        - model_training_allowed remains False (requires explicit compliance review)

        Raises GrantClassificationError when the source relationship does not
        match the owner, class, scope or basis; validated before any write.
        """
        validate_grant_classification(body)
        grant_id = f"drg_{uuid.uuid4().hex}"
        now = _utc_now()
        audit_id = _audit_event_id()

        # Olympus provider override: baseline is allowed, training requires compliance review
        olympus_baseline = body.olympus_baseline_allowed
        if body.connector_class == "olympus_provider":
            olympus_baseline = True

        # Model training requires compliance review for Olympus providers — cannot be
        # set directly via API request body; must go through the compliance review flow.
        model_training = body.model_training_allowed
        if body.connector_class == "olympus_provider":
            model_training = False

        # BYOK credentials confer credential control only, NOT data ownership or lake/
        # graph rights. Callers must obtain a separate grant via the consent flow.
        tenant_lake = body.tenant_lake_allowed
        tenant_graph = body.tenant_graph_allowed
        if body.connector_class == "byok_gateway":
            tenant_lake = False
            tenant_graph = False

        grant = DataRightsGrant(
            data_rights_grant_id=grant_id,
            tenant_id=body.tenant_id,
            contract_id=body.contract_id,
            source_id=body.source_id,
            connector_id=body.connector_id,
            connector_class=body.connector_class,
            source_manifest_id=body.source_manifest_id,
            data_category=body.data_category,
            data_sensitivity=body.data_sensitivity,
            raw_data_owner=body.raw_data_owner,
            tenant_lake_allowed=tenant_lake,
            tenant_graph_allowed=tenant_graph,
            tenant_insights_allowed=body.tenant_insights_allowed,
            olympus_baseline_allowed=olympus_baseline,
            cross_tenant_aggregate_allowed=body.cross_tenant_aggregate_allowed,
            model_training_allowed=model_training,
            commercial_reuse_allowed=body.commercial_reuse_allowed,
            legal_basis=body.legal_basis,
            consent_basis=body.consent_basis,
            subject_ref=body.subject_ref,
            source_relationship=body.source_relationship,
            generated_output_rights=(
                GeneratedOutputRights(tenant_license=TenantLicenseRights(export=True))
                if body.tenant_export_allowed else None
            ),
            granted_by_user_id=granted_by_user_id,
            granted_at=now,
            expires_at=body.expires_at,
            status=GrantStatus.ACTIVE,
            audit_event_id=audit_id,
        )

        await self._repository.create(grant, actor=granted_by_user_id)

        logger.info(
            f"DataRightsGrant created: grant_id={grant_id} "
            f"tenant={body.tenant_id} connector={body.connector_id} "
            f"olympus_baseline={olympus_baseline} model_training={model_training} "
            f"audit_event={audit_id}"
        )

        return grant

    async def get_grant(
        self, grant_id: str, *, tenant_id: Optional[str] = None,
    ) -> Optional[DataRightsGrant]:
        return await self._repository.get(grant_id, tenant_id=tenant_id)

    def hold_grant_unrevoked(self, grant_id: str, *, tenant_id: str):
        """Async context manager: no revocation of this grant commits while held."""
        return self._repository.hold_unrevoked(grant_id, tenant_id=tenant_id)

    async def get_effective_grant(
        self, tenant_id: str, source_id: str,
    ) -> Optional[DataRightsGrant]:
        """Return the sole active grant for a tenant/source, denying ambiguity."""
        grants = await self._repository.list(
            tenant_id=tenant_id, source_id=source_id, status=GrantStatus.ACTIVE,
        )
        effective = [
            grant for grant in grants
            if grant.revoked_at is None and _is_not_expired(grant)
        ]
        if len(effective) != 1:
            if len(effective) > 1:
                logger.warning(
                    "Ambiguous active data-rights grants denied: "
                    f"tenant={tenant_id} source={source_id} count={len(effective)}"
                )
            return None
        return effective[0]

    async def has_any_grant(self, tenant_id: str, source_id: str) -> bool:
        """True when any grant, in any status, has existed for a tenant/source.

        Once a source has entered grant governance, compatibility fallbacks that
        admit ungoverned history no longer apply to it.
        """
        return bool(await self._repository.list(tenant_id=tenant_id, source_id=source_id))

    async def get_grant_structured(
        self, grant_id: str, *, tenant_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Structured nested rights view for a stored grant (None if not found).

        Convenience wrapper over resolve_structured_rights for the resolver stream.
        """
        grant = await self.get_grant(grant_id, tenant_id=tenant_id)
        if not grant:
            return None
        return resolve_structured_rights(grant)

    async def list_grants(
        self,
        tenant_id: Optional[str] = None,
        connector_id: Optional[str] = None,
        status: Optional[GrantStatus] = None,
    ) -> List[DataRightsGrantSummary]:
        grants = await self._repository.list(
            tenant_id=tenant_id or None,
            connector_id=connector_id or None,
            status=status,
        )
        results = [DataRightsGrantSummary(
                data_rights_grant_id=grant.data_rights_grant_id,
                tenant_id=grant.tenant_id,
                source_id=grant.source_id,
                connector_id=grant.connector_id,
                connector_class=grant.connector_class,
                status=grant.status,
                olympus_baseline_allowed=grant.olympus_baseline_allowed,
                model_training_allowed=grant.model_training_allowed,
                cross_tenant_aggregate_allowed=grant.cross_tenant_aggregate_allowed,
                commercial_reuse_allowed=grant.commercial_reuse_allowed,
                granted_at=grant.granted_at,
                revoked_at=grant.revoked_at,
                source_relationship=grant.source_relationship,
            ) for grant in grants]

        return results

    async def revoke_grant(
        self,
        grant_id: str,
        body: DataRightsGrantRevoke,
        *,
        tenant_id: Optional[str] = None,
    ) -> Optional[DataRightsGrant]:
        """Revoke a grant. Fail-closed: revoked grants block all use immediately."""
        existing = await self._repository.get(grant_id, tenant_id=tenant_id)
        if existing is None:
            return None
        now = _utc_now()
        updated = await self._repository.revoke(
            grant_id,
            tenant_id=tenant_id or existing.tenant_id,
            actor=body.revoked_by_user_id,
            reason=body.revocation_reason,
            revoked_at=now,
        )
        if not updated:
            return None
        if updated.status != GrantStatus.REVOKED:
            return updated

        logger.warning(
            f"DataRightsGrant revoked: grant_id={grant_id} "
            f"reason={body.revocation_reason} "
            f"revoked_by={body.revoked_by_user_id} "
            f"audit_event={updated.revocation_event_id}"
        )
        await self._queue_cleanup(updated)
        return updated

    async def _queue_cleanup(self, grant: DataRightsGrant) -> None:
        """List what was derived under a withdrawn grant as clean-up still to do.

        Every way to revoke passes here. The grant is already closed, so a
        failure must not look like a failed revocation: it is logged, and
        revoking the same grant again queues what is missing.
        """
        from tenancy.rights_authority.impact import compute_rights_impact, queue_revocation_impacts

        try:
            await queue_revocation_impacts(
                compute_rights_impact(grant.tenant_id, grant_id=grant.data_rights_grant_id)
            )
        except Exception as exc:  # noqa: BLE001
            metrics.increment("data_rights_cleanup_queue_failed_total")
            logger.error(
                f"Clean-up not queued for revoked grant {grant.data_rights_grant_id}: {type(exc).__name__}"
            )

    async def check_policy(
        self,
        grant_id: str,
        check_type: str,
    ) -> PolicyCheckResult:
        """Evaluate a specific policy check on a grant. Fail closed."""
        now = _utc_now()
        grant = await self.get_grant(grant_id)

        if not grant:
            return PolicyCheckResult(
                grant_id=grant_id,
                check_type=check_type,
                allowed=False,
                reason="grant_not_found",
                checked_at=now,
                grant_status=GrantStatus.PENDING_REVIEW,
            )

        check_map = {
            "olympus_baseline": (can_write_olympus_baseline, "olympus_baseline_allowed"),
            "model_training": (can_use_for_model_training, "model_training_allowed"),
            "cross_tenant_aggregate": (can_use_for_cross_tenant_aggregate, "cross_tenant_aggregate_allowed"),
            "commercial_reuse": (can_use_for_commercial_reuse, "commercial_reuse_allowed"),
            "tenant_lake": (can_write_tenant_lake, "tenant_lake_allowed"),
            "tenant_graph": (can_write_tenant_graph, "tenant_graph_allowed"),
        }

        check_fn, field_name = check_map.get(check_type, (None, "unknown"))

        if check_fn is None:
            return PolicyCheckResult(
                grant_id=grant_id,
                check_type=check_type,
                allowed=False,
                reason="unknown_check_type",
                checked_at=now,
                grant_status=grant.status,
            )

        allowed = check_fn(grant)

        if grant.status == GrantStatus.REVOKED:
            reason = "grant_revoked"
        elif not _is_not_expired(grant):
            reason = "grant_expired"
        elif not getattr(grant, field_name, False):
            reason = f"{field_name}_not_granted"
        elif allowed:
            reason = "allowed"
        else:
            reason = "denied"

        return PolicyCheckResult(
            grant_id=grant_id,
            check_type=check_type,
            allowed=allowed,
            reason=reason,
            checked_at=now,
            grant_status=grant.status,
        )


# ── Module-level singleton ─────────────────────────────────────────────────────
data_rights_service = DataRightsService()
