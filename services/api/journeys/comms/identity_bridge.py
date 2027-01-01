"""Provider → canonical identity bridge for communications (§13).

Every provider identity Aether observes (a Klaviyo ``provider_profile_id``, a
recipient email, a mailbox account) is recorded here as a durable mapping
toward a canonical Aether entity. When resolution is not yet possible the
mapping is preserved as a **provisional** record — never discarded, never a
fabricated user — and surfaced for mapping review.

Design rules honored:
  * shared / role / no-reply mailboxes never auto-collapse into a human
    profile (they stay provisional, org-level confidence);
  * the communication fact is always preserved even when identity is
    unresolved (this module records evidence, it does not gate ingestion);
  * merge/split repoints the bridge and triggers a communications rebuild.

Storage is the generic JSONB row shape via :class:`BaseRepository`, so the
bridge works in local mode without Postgres (like the sync-run ledger).
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any, Optional

from pydantic import BaseModel, Field

from repositories.repos import BaseRepository
from journeys.comms.mailbox import build_email_alias, identity_confidence_for_alias
from shared.common.all_rows import ALL_ROWS
from shared.logger.logger import get_logger

logger = get_logger("aether.comms")

# resolved: linked to a canonical entity · provisional: preserved, awaiting
# review · unresolved: no evidence to link yet · superseded: repointed by merge
ResolutionStatus = str


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _identity_id(
    tenant_id: str, provider: str, provider_account_id: str, discriminator: str
) -> str:
    raw = f"{tenant_id}|{provider}|{provider_account_id}|{discriminator}"
    return "provid_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


class ProviderIdentity(BaseModel):
    """One provider→canonical identity mapping (§13 field set)."""

    identity_id: str
    tenant_id: str
    provider: str
    provider_product: Optional[str] = None
    provider_account_id: str = ""
    provider_profile_id: Optional[str] = None
    provider_recipient_id: Optional[str] = None
    email_alias_hash: Optional[str] = None
    canonical_entity_id: Optional[str] = None
    canonical_profile_id: Optional[str] = None
    identity_cluster_id: Optional[str] = None
    resolution_status: ResolutionStatus = "provisional"
    resolution_method: Optional[str] = None
    confidence: float = 0.0
    is_shared_mailbox: bool = False
    first_seen_at: str = Field(default_factory=_now_iso)
    last_seen_at: str = Field(default_factory=_now_iso)
    verified_at: Optional[str] = None
    superseded_by: Optional[str] = None
    source_evidence: Optional[str] = None


class ProviderIdentityRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("comms_provider_identities")

    async def upsert(self, identity: ProviderIdentity) -> dict[str, Any]:
        existing = await self.find_by_id(identity.identity_id)
        payload = identity.model_dump()
        if existing:
            # Preserve first_seen; advance last_seen; never regress a resolved
            # mapping back to provisional on a later bare observation.
            payload["first_seen_at"] = existing.get("first_seen_at", payload["first_seen_at"])
            if existing.get("resolution_status") == "resolved":
                # A fresh observation can refresh source identifiers, but it
                # cannot erase the proof that made this provider identity safe
                # to use as a canonical subject or silently replace it with a
                # different auto-resolution. Explicit map/merge operations
                # update the row through their dedicated methods.
                for key in (
                    "resolution_status",
                    "canonical_entity_id",
                    "canonical_profile_id",
                    "identity_cluster_id",
                    "resolution_method",
                    "confidence",
                    "verified_at",
                    "is_shared_mailbox",
                    "superseded_by",
                ):
                    payload[key] = existing.get(key)
        payload["updated_at"] = _now_iso()
        return await self.insert(identity.identity_id, payload)

    async def list_provisional(self, tenant_id: str, *, limit: int = 100) -> list[dict[str, Any]]:
        return await self.find_many(
            {"tenant_id": tenant_id, "resolution_status": "provisional"},
            sort_by="updated_at",
            sort_order="desc",
            limit=limit,
        )

    async def list_for_entity(
        self, tenant_id: str, canonical_entity_id: str, *, limit: int = 200
    ) -> list[dict[str, Any]]:
        return await self.find_many(
            {"tenant_id": tenant_id, "canonical_entity_id": canonical_entity_id},
            sort_by="updated_at",
            sort_order="desc",
            limit=limit,
        )

    async def find_for_provider_recipient(
        self,
        tenant_id: str,
        provider: str,
        provider_account_id: str,
        *,
        provider_recipient_id: Optional[str] = None,
        provider_profile_id: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """Return exact tenant/account/source-recipient identity candidates."""
        filters: dict[str, Any] = {
            "tenant_id": tenant_id,
            "provider": provider,
            "provider_account_id": provider_account_id,
        }
        if provider_recipient_id:
            filters["provider_recipient_id"] = provider_recipient_id
        if provider_profile_id:
            filters["provider_profile_id"] = provider_profile_id
        if not provider_recipient_id and not provider_profile_id:
            return []
        return await self.find_many(filters, limit=2)


class ProviderIdentityBridge:
    """Records provider identity observations and resolves them when possible."""

    def __init__(self, repo: Optional[ProviderIdentityRepository] = None) -> None:
        self.repo = repo or ProviderIdentityRepository()

    async def _resolve_entity_by_alias(self, tenant_id: str, alias_hash: str) -> Optional[str]:
        """Best-effort canonical-entity lookup by email alias (never raises)."""
        try:
            from identity.identity.repository import IdentityResolutionRepository
            from identity.identity.signals import IdentitySignalType

            repo = IdentityResolutionRepository()
            entity_ids = await repo.find_subjects_by_alias(
                tenant_id, IdentitySignalType.EMAIL_HASH, alias_hash
            )
            # An alias that resolves to multiple subjects is ambiguous evidence,
            # not permission to choose whichever row happened to be first.
            return entity_ids[0] if len(entity_ids) == 1 else None
        except Exception:  # pragma: no cover - identity backend optional in local
            return None

    async def record_observation(
        self,
        *,
        tenant_id: str,
        provider: str,
        provider_account_id: Optional[str] = None,
        provider_profile_id: Optional[str] = None,
        provider_recipient_id: Optional[str] = None,
        raw_email: Optional[str] = None,
        canonical_entity_id: Optional[str] = None,
        method: str = "provider_profile",
        source_evidence: Optional[str] = None,
    ) -> Optional[ProviderIdentity]:
        """Upsert a provider identity mapping, resolving to a canonical entity
        when evidence allows. Returns None only when there is nothing to key on.
        """
        account = provider_account_id or provider
        alias = build_email_alias(raw_email, tenant_id) if raw_email else None
        alias_hash = alias.alias_hash if alias else None
        is_shared = bool(alias and alias.is_shared_mailbox)

        discriminator = provider_profile_id or alias_hash or provider_recipient_id
        if not discriminator:
            return None

        resolved_entity = canonical_entity_id
        resolution_method = method if canonical_entity_id else None
        # Shared / role / no-reply mailboxes never auto-collapse into a human.
        if not resolved_entity and alias_hash and not is_shared:
            found = await self._resolve_entity_by_alias(tenant_id, alias_hash)
            if found:
                resolved_entity = found
                resolution_method = "email_alias"

        if resolved_entity:
            status: ResolutionStatus = "resolved"
        else:
            status = "provisional"

        confidence = (
            identity_confidence_for_alias(alias, method=method)
            if alias
            else (0.7 if resolved_entity else 0.0)
        )

        identity = ProviderIdentity(
            identity_id=_identity_id(tenant_id, provider, account, str(discriminator)),
            tenant_id=tenant_id,
            provider=provider,
            provider_product=provider,
            provider_account_id=account,
            provider_profile_id=provider_profile_id,
            provider_recipient_id=provider_recipient_id,
            email_alias_hash=alias_hash,
            canonical_entity_id=resolved_entity,
            resolution_status=status,
            resolution_method=resolution_method,
            confidence=confidence,
            is_shared_mailbox=is_shared,
            verified_at=_now_iso() if status == "resolved" else None,
            source_evidence=source_evidence,
        )
        await self.repo.upsert(identity)
        return identity

    async def mark_resolved(
        self,
        tenant_id: str,
        identity_id: str,
        canonical_entity_id: str,
        *,
        method: str = "manual_mapping",
    ) -> Optional[dict[str, Any]]:
        """Operator/mapping-review resolution of a provisional identity."""
        row = await self.repo.find_by_id(identity_id)
        if not row or row.get("tenant_id") != tenant_id:
            return None
        row["canonical_entity_id"] = canonical_entity_id
        row["resolution_status"] = "resolved"
        row["resolution_method"] = method
        row["verified_at"] = _now_iso()
        row["updated_at"] = _now_iso()
        await self.repo.insert(identity_id, row)
        await self._trigger_rebuild(tenant_id, canonical_entity_id)
        return row

    async def on_identity_merge(
        self, tenant_id: str, from_entity_id: str, to_entity_id: str
    ) -> int:
        """Repoint provider identities after a canonical merge + rebuild.

        Returns the number of mappings repointed. Triggers a communications
        state rebuild for the surviving entity so Profile360/Campaign360 reflect
        the merged identity.
        """
        rows = await self.repo.list_for_entity(tenant_id, from_entity_id, limit=ALL_ROWS)
        for row in rows:
            row["canonical_entity_id"] = to_entity_id
            row["resolution_method"] = "identity_merge"
            row["updated_at"] = _now_iso()
            await self.repo.insert(row["identity_id"], row)
        if rows:
            await self._trigger_rebuild(tenant_id, to_entity_id)
        return len(rows)

    async def _trigger_rebuild(self, tenant_id: str, entity_id: str) -> None:
        """Best-effort communications state rebuild for one entity."""
        try:
            from journeys.comms.rebuild_coalescer import get_rebuild_coalescer

            await get_rebuild_coalescer().request_rebuild(
                tenant_id,
                entity_id,
                reason="identity_bridge",
            )
        except Exception:  # pragma: no cover - rebuild is best-effort
            try:
                from journeys.comms.state import CommunicationStateService

                await CommunicationStateService().rebuild_for_entity(tenant_id, entity_id)
            except Exception:
                pass


async def record_identity_from_event(
    tenant_id: str, data: dict[str, Any]
) -> Optional[ProviderIdentity]:
    """Record provider identity evidence carried on a normalized event.

    Accepts both comms events (carry recipient_email + provider_profile_id) and
    ``*.profile`` catalog records. Best-effort — never raises into ingest.
    """
    props = dict(data.get("properties") or {})
    provider = props.get("provider") or data.get("source") or "unknown"
    try:
        return await ProviderIdentityBridge().record_observation(
            tenant_id=tenant_id,
            provider=provider,
            provider_account_id=props.get("provider_account_id"),
            provider_profile_id=props.get("provider_profile_id") or props.get("provider_profile"),
            provider_recipient_id=props.get("provider_recipient_id"),
            raw_email=props.get("recipient_email") or props.get("email"),
            method="provider_profile",
            source_evidence=str(data.get("event_type") or ""),
        )
    except Exception:  # never break ingest
        logger.warning("provider identity evidence not recorded", exc_info=True)
        return None


async def resolve_provider_recipient_identity(
    tenant_id: str,
    provider: str,
    provider_account_id: Optional[str],
    *,
    provider_recipient_id: Optional[str] = None,
    provider_profile_id: Optional[str] = None,
    repository: Optional[ProviderIdentityRepository] = None,
    entity_repository: Any = None,
) -> Optional[dict[str, str]]:
    """Resolve only an explicitly verified source recipient binding.

    Source-supplied ``recipient_entity_id`` and message category never enter
    this decision. A mapping must match the exact tenant, provider account, and
    supplied source recipient/profile keys, be explicitly resolved, and point
    to a tenant-owned canonical entity.
    """
    provider = str(provider or "").strip()
    account = str(provider_account_id or provider).strip()
    recipient = str(provider_recipient_id or "").strip() or None
    profile = str(provider_profile_id or "").strip() or None
    if not tenant_id or not provider or not account or not (recipient or profile):
        return None

    repo = repository or ProviderIdentityRepository()
    rows = await repo.find_for_provider_recipient(
        tenant_id,
        provider,
        account,
        provider_recipient_id=recipient,
        provider_profile_id=profile,
    )
    if len(rows) != 1:
        return None
    row = rows[0]
    canonical_id = row.get("canonical_entity_id")
    identity_id = row.get("identity_id")
    if (
        row.get("tenant_id") != tenant_id
        or row.get("provider") != provider
        or row.get("provider_account_id") != account
        or (recipient is not None and row.get("provider_recipient_id") != recipient)
        or (profile is not None and row.get("provider_profile_id") != profile)
        or row.get("resolution_status") != "resolved"
        or row.get("resolution_method") == "provider_profile"
        or not row.get("verified_at")
        or row.get("is_shared_mailbox") is True
        or not isinstance(canonical_id, str)
        or not canonical_id
        or not isinstance(identity_id, str)
        or not identity_id
    ):
        return None

    if entity_repository is None:
        from repositories.repos import EntityRepository

        entity_repository = EntityRepository()
    entity = await entity_repository.find_by_id(canonical_id)
    if (
        not isinstance(entity, dict)
        or entity.get("tenant_id") != tenant_id
        or entity.get("entity_id") != canonical_id
    ):
        return None
    return {
        "tenant_id": tenant_id,
        "canonical_entity_id": canonical_id,
        "identity_id": identity_id,
    }


async def resolve_unique_tenant_entity_for_alias(
    tenant_id: str,
    alias_type: Any,
    alias_value_hash: str,
    *,
    alias_repository: Any = None,
) -> Optional[str]:
    """Return the one surviving canonical identity entity holding an alias.

    Canonical entities live in the identity resolution store. The alias query
    is tenant-scoped, holders are followed through merge tombstones to their
    surviving entity, and an alias whose holders survive as more than one
    entity is ambiguous evidence — never permission to pick one. A survivor
    whose subject row belongs to another tenant or is still marked merged is
    rejected. Never raises — identity storage is optional in local mode.
    """
    if not tenant_id or not alias_value_hash:
        return None
    try:
        if alias_repository is None:
            from identity.identity.repository import IdentityResolutionRepository

            alias_repository = IdentityResolutionRepository()
        holders = await alias_repository.find_subjects_by_alias(
            tenant_id, alias_type, alias_value_hash
        )
        survive = getattr(alias_repository, "resolve_surviving_canonical_entity_id", None)
        survivors: set[str] = set()
        for holder in holders:
            if not holder:
                continue
            survivor = await survive(tenant_id, str(holder)) if survive else str(holder)
            survivors.add(str(survivor))
        if len(survivors) != 1:
            return None
        canonical_id = survivors.pop()
        subject_lookup = getattr(alias_repository, "get_subject_by_canonical_entity_id", None)
        subject = await subject_lookup(tenant_id, canonical_id) if subject_lookup else None
    except Exception:  # pragma: no cover - identity backend optional in local
        return None
    if subject is not None and (
        subject.get("tenant_id") not in (None, tenant_id)
        or subject.get("status") == "merged"
    ):
        return None
    return canonical_id


__all__ = [
    "ProviderIdentity",
    "ProviderIdentityRepository",
    "ProviderIdentityBridge",
    "resolve_provider_recipient_identity",
    "resolve_unique_tenant_entity_for_alias",
    "record_identity_from_event",
]
