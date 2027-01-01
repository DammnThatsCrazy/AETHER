"""Server-authoritative consent + tenant compliance policy (PR 3).

The SERVER consent-receipt store — not the SDK per-event ``context.consent``
snapshot — is the source of truth for whether processing is lawful. Absence of
a server receipt is NOT permission: it is a denial (fail-closed). SDK snapshots
become evidence, not authority.

This module adds, on top of the existing consent primitives
(``shared/privacy/consent_enforcement.py`` for the registry-derived purpose set,
and ``services/api/governance/consent/routes.py`` for the ``ConsentRepository`` write path):

* Stable rejection-code constants — a fixed vocabulary so ingestion, audit, and
  clients speak one language about *why* an event was refused.
* ``ConsentReceiptRepository`` — the authoritative server receipt store
  (BaseRepository over ``consent_receipts``).
* ``evaluate_consent(...)`` — the async decision consulted on the ingestion
  hot-path; returns ``(allowed, reason_code)``.
* ``TenantComplianceProfileRepository`` + ``evaluate_data_policy(...)`` — rejects
  prohibited data classes / unauthorized fingerprinting per tenant policy.

Pure stdlib + BaseRepository so the decision functions are unit-testable in
isolation (AETHER_ENV=local, no DATABASE_URL → in-memory repositories).
"""

from __future__ import annotations

import hashlib
import json
import pathlib
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

from config.settings import settings as _settings
from repositories.repos import BaseRepository
from governance.consent.control_plane import (
    CanonicalConsentReceiptInput,
    TenantProcessingProfile,
    TenantProcessingProfileRepository,
    consent_receipt_history,
)
from shared.common.all_rows import ALL_ROWS
from shared.common.common import BadRequestError, utc_now
from shared.logger.logger import get_logger

# Reuse the canonical, registry-derived purpose set (never re-derive it here).
from shared.privacy.consent_enforcement import CONSENT_PURPOSES

logger = get_logger("aether.consent.authority")


# ── Stable rejection-code constants ─────────────────────────────────────────
# A fixed vocabulary. Ingestion echoes these as the per-event reason; changing a
# value is a contract change. Grouped by the concern that produced them.

# Receipt existence / integrity
CONSENT_RECEIPT_MISSING = "consent_receipt_missing"
CONSENT_UNKNOWN = "consent_unknown"
CONSENT_DENIED = "consent_denied"
CONSENT_REVOKED = "consent_revoked"
CONSENT_EXPIRED = "consent_expired"
CONSENT_POLICY_MISMATCH = "consent_policy_mismatch"
CONSENT_SUBJECT_MISMATCH = "consent_subject_mismatch"
CONSENT_TENANT_MISMATCH = "consent_tenant_mismatch"

# Purpose / lawful basis
PURPOSE_NOT_AUTHORIZED = "purpose_not_authorized"
LAWFUL_PROCESSING_NOT_CONFIGURED = "lawful_processing_not_configured"

# Tenant compliance / data classification
TENANT_POLICY_DENIED = "tenant_policy_denied"
DATA_CLASSIFICATION_DENIED = "data_classification_denied"
FINGERPRINTING_NOT_AUTHORIZED = "fingerprinting_not_authorized"

# Request-time privacy signal rejection codes.
GPC_SUPPRESSED = "gpc_suppressed"
DNT_SUPPRESSED = "dnt_suppressed"

# The complete, stable set — exported for tests / audit tooling.
REJECTION_CODES: frozenset[str] = frozenset({
    CONSENT_RECEIPT_MISSING,
    CONSENT_UNKNOWN,
    CONSENT_DENIED,
    CONSENT_REVOKED,
    CONSENT_EXPIRED,
    CONSENT_POLICY_MISMATCH,
    CONSENT_SUBJECT_MISMATCH,
    CONSENT_TENANT_MISMATCH,
    PURPOSE_NOT_AUTHORIZED,
    LAWFUL_PROCESSING_NOT_CONFIGURED,
    TENANT_POLICY_DENIED,
    DATA_CLASSIFICATION_DENIED,
    FINGERPRINTING_NOT_AUTHORIZED,
    GPC_SUPPRESSED,
    DNT_SUPPRESSED,
})

# States that count as an affirmative, still-valid grant.
_GRANTED_STATES = frozenset({"granted", "active"})

# Global Privacy Control opts out of sale/sharing and maps to marketing;
# Do Not Track opts out of behavioral tracking and maps to analytics. Live
# request headers are normalized by the canonical ingestion validator.
_GPC_SUPPRESSED_PURPOSES = frozenset({"marketing"})
_DNT_SUPPRESSED_PURPOSES = frozenset({"analytics"})


# ── explicit-opt-in purpose set (registry-derived, fail-closed) ─────────────

try:
    _REGISTRY_PATH = (
        pathlib.Path(__file__).resolve().parents[4]
        / "packages" / "shared" / "contracts" / "consent-registry.json"
    )
except IndexError:
    _REGISTRY_PATH = pathlib.Path("/nonexistent/consent-registry.json")


def _load_explicit_opt_in_purposes() -> frozenset[str]:
    """Purposes the registry marks ``explicitOptInRequired``.

    For these, a granted receipt is insufficient unless it records an explicit
    opt-in lawful basis. Fail-closed to an empty set if the registry is
    unreadable (the registry always ships with the repo)."""
    try:
        data = json.loads(_REGISTRY_PATH.read_text())
        return frozenset(
            p["key"] for p in data.get("purposes", [])
            if p.get("explicitOptInRequired", False)
        )
    except Exception:  # pragma: no cover - registry file always ships with repo
        logger.warning("consent registry unreadable; explicit-opt-in set empty")
        return frozenset()


_EXPLICIT_OPT_IN_PURPOSES: frozenset[str] = _load_explicit_opt_in_purposes()


# ── Repositories (BaseRepository JSONB stores) ──────────────────────────────

class ConsentReceiptRepository(BaseRepository):
    """Authoritative server-side consent receipts (table ``consent_receipts``).

    The SERVER record decides. One row per receipt; the latest row for a
    (tenant, subject, purpose) is the current state.
    """

    def __init__(self) -> None:
        super().__init__("consent_receipts")

    async def _latest_device(
        self, tenant_id: str, purpose: str, anonymous_id: str, *, device_only: bool,
    ) -> Optional[dict]:
        """Order delayed SDK decisions by occurrence. Withdrawals win exact ties."""
        pool = await self._ensure_pool()
        if pool is None:
            rows = (
                row for row in self._store.values()
                if row.get("tenant_id") == tenant_id and row.get("purpose") == purpose
                and row.get("anonymous_id") == anonymous_id
                and not (device_only and (row.get("subject_id") or row.get("subject_ref")))
            )
            return max(rows, default=None, key=lambda row: (
                row.get("decision_time") or row["created_at"],
                row.get("state") == "revoked", row["created_at"], row["id"],
            ))
        await self._ensure_table()
        row = await pool.fetchrow("""
            SELECT data FROM consent_receipts
            WHERE tenant_id = $1 AND data->>'purpose' = $2 AND data->>'anonymous_id' = $3
              AND (NOT $4::boolean OR (COALESCE(data->>'subject_id', '') = ''
                                  AND COALESCE(data->>'subject_ref', '') = ''))
            ORDER BY COALESCE((data->>'decision_time')::timestamptz, created_at) DESC,
                     (data->>'state' = 'revoked') DESC NULLS LAST, created_at DESC, id DESC
            LIMIT 1
        """, tenant_id, purpose, anonymous_id, device_only)
        return json.loads(row["data"]) if row else None

    async def latest_for(
        self,
        tenant_id: str,
        purpose: str,
        *,
        subject_id: Optional[str] = None,
        anonymous_id: Optional[str] = None,
    ) -> Optional[dict]:
        """Return the most recent receipt for a (tenant, subject, purpose).

        Prefers ``subject_id`` when present, else falls back to
        ``anonymous_id``. With both, a person who has no receipt of their own is
        covered by the device's receipt (same anonymous id, no subject). Returns
        None when no subject identifier is supplied or no receipt exists.
        """
        if not subject_id:
            if not anonymous_id:
                return None
            return await self._latest_device(tenant_id, purpose, anonymous_id, device_only=False)
        filters = {"tenant_id": tenant_id, "purpose": purpose, "subject_id": subject_id}
        rows = await self.find_many(filters=filters, limit=1)
        # Compatibility with canonical envelopes written by newer adapters:
        # some stores retain the subject under ``subject_ref`` while the
        # legacy row shape uses ``subject_id``.  Keep tenant/purpose filtering
        # authoritative and only accept an exact subject match.
        if not rows:
            candidates = await self.find_many(
                filters={"tenant_id": tenant_id, "purpose": purpose}, limit=ALL_ROWS
            )
            rows = [row for row in candidates
                    if row.get("subject_id") == subject_id or row.get("subject_ref") == subject_id]
        if not rows and anonymous_id:
            return await self._latest_device(tenant_id, purpose, anonymous_id, device_only=True)
        return rows[0] if rows else None

    async def record(
        self,
        receipt_id: str,
        tenant_id: str,
        purpose: str,
        state: str,
        *,
        record_id: Optional[str] = None,
        sdk_decision_at: Optional[datetime] = None,
        subject_id: Optional[str] = None,
        anonymous_id: Optional[str] = None,
        policy_version: Optional[str] = None,
        source: str = "sdk",
        provider: Optional[str] = None,
        jurisdiction: Optional[str] = None,
        mode: Optional[str] = None,
        lawful_basis: Optional[str] = None,
        granted_at: Optional[str] = None,
        denied_at: Optional[str] = None,
        revoked_at: Optional[str] = None,
        expires_at: Optional[str] = None,
        gpc_observed: Optional[bool] = None,
        dnt_observed: Optional[bool] = None,
        provider_consent_id: Optional[str] = None,
        integrity_hash: Optional[str] = None,
        idempotency_key: Optional[str] = None,
        legal_hold: bool = False,
        metadata: Optional[dict] = None,
    ) -> dict:
        """Persist a server consent receipt (the authoritative record)."""
        received = utc_now()
        now = received.isoformat()
        # A device clock ahead of the server must never pin a grant in the future.
        decision_time = min(sdk_decision_at.astimezone(timezone.utc), received) if sdk_decision_at else None
        return await self.insert(record_id or receipt_id, {
            **({"decision_time": decision_time.isoformat()} if decision_time else {}),
            "receipt_id": receipt_id,
            "tenant_id": tenant_id,
            "subject_id": subject_id,
            "anonymous_id": anonymous_id,
            "purpose": purpose,
            "state": state,
            "policy_version": policy_version,
            "source": source,
            "provider": provider,
            "jurisdiction": jurisdiction,
            "mode": mode,
            "lawful_basis": lawful_basis,
            "granted_at": granted_at or (now if state in _GRANTED_STATES else None),
            "denied_at": denied_at or (now if state == "denied" else None),
            "revoked_at": revoked_at,
            "expires_at": expires_at,
            "gpc_observed": gpc_observed,
            "dnt_observed": dnt_observed,
            "provider_consent_id": provider_consent_id,
            "integrity_hash": integrity_hash,
            "idempotency_key": idempotency_key,
            "legal_hold": bool(legal_hold),
            "metadata": metadata or {},
        })


class TenantComplianceProfileRepository(TenantProcessingProfileRepository):
    """Compatibility facade over the canonical tenant processing profile.

    New writes go only to ``tenant_processing_profiles``. Reads fall back to the
    pre-PR-0 ``tenant_compliance_profiles`` store so existing deployments can
    roll forward without creating a third policy store.
    """

    def __init__(self) -> None:
        super().__init__()
        self._legacy = BaseRepository("tenant_compliance_profiles")

    async def for_tenant(self, tenant_id: str) -> Optional[dict]:
        current = await super().for_tenant(tenant_id)
        if current is not None:
            return current
        rows = await self._legacy.find_many(
            filters={"tenant_id": tenant_id},
            limit=1,
        )
        return rows[0] if rows else None

    async def upsert(
        self,
        tenant_id: str,
        *,
        profile_version: str = "1",
        commercial_stage: str = "",
        risk_tier: str = "",
        prohibited_data_classes: Optional[list[str]] = None,
        fingerprinting_allowed: bool = False,
        policy_state: str = "active",
        metadata: Optional[dict] = None,
    ) -> dict:
        normalized_status = (
            policy_state
            if policy_state in {"draft", "active", "suspended", "revoked"}
            else "draft"
        )
        profile = TenantProcessingProfile(
            tenant_id=tenant_id,
            profile_version=profile_version,
            status=normalized_status,  # type: ignore[arg-type]
            policy_version=profile_version,
            tenant_admin_approved=normalized_status == "active",
            prohibited_data_classes=[
                str(c).strip().lower()
                for c in (prohibited_data_classes or [])
            ],
            fingerprinting_allowed=bool(fingerprinting_allowed),
            commercial_stage=commercial_stage,
            risk_tier=risk_tier,
            metadata=metadata or {},
        )
        record = profile.model_dump()
        # Keep the legacy key in the JSON contract while old evaluators migrate.
        record["profile_id"] = tenant_id
        record["policy_state"] = policy_state
        return await self.insert(tenant_id, record)


# Module-level singletons (mirrors the repo's singleton pattern).
_receipt_repo = ConsentReceiptRepository()
_profile_repo = TenantComplianceProfileRepository()


def _deterministic_id(prefix: str, *parts: str) -> str:
    material = "\0".join(parts).encode("utf-8")
    return f"{prefix}_{hashlib.sha256(material).hexdigest()}"


async def record_consent_receipt_envelope(
    receipt: CanonicalConsentReceiptInput, *, sdk_decision_at: Optional[datetime] = None,
) -> list[dict[str, Any]]:
    """Persist one authoritative row per purpose plus append-only history.

    ``CanonicalConsentReceipt`` is a multi-purpose transport envelope while the
    existing authority evaluates one purpose at a time. Deterministic internal
    IDs preserve request idempotency without weakening that established lookup
    shape. The external ``receipt_id`` remains identical on every row.
    """

    rows: list[dict[str, Any]] = []
    for purpose in sorted(set(receipt.purposes)):
        per_purpose_idempotency_key = f"{receipt.idempotency_key}:{purpose}"
        record_id = _deterministic_id(
            "consent_receipt",
            receipt.tenant_id,
            per_purpose_idempotency_key,
            purpose,
        )
        existing = await _receipt_repo.find_by_id(record_id)
        if (
            existing is not None
            and existing.get("integrity_hash") != receipt.integrity_hash
        ):
            raise BadRequestError(
                "idempotency_key was already used for different consent evidence"
            )
        row = await _receipt_repo.record(
            receipt.receipt_id,
            receipt.tenant_id,
            purpose,
            receipt.state,
            record_id=record_id,
            sdk_decision_at=sdk_decision_at,
            subject_id=receipt.subject_id,
            anonymous_id=receipt.anonymous_id,
            policy_version=receipt.policy_version,
            source=receipt.source,
            provider=receipt.provider,
            jurisdiction=receipt.jurisdiction_context,
            mode=receipt.mode,
            lawful_basis=receipt.lawful_basis,
            granted_at=receipt.granted_at,
            denied_at=receipt.denied_at,
            revoked_at=receipt.revoked_at,
            expires_at=receipt.expires_at,
            gpc_observed=receipt.gpc_observed,
            dnt_observed=receipt.dnt_observed,
            provider_consent_id=receipt.provider_consent_id,
            integrity_hash=receipt.integrity_hash,
            idempotency_key=per_purpose_idempotency_key,
            legal_hold=bool(receipt.metadata.get("legal_hold", False)),
            metadata={
                **receipt.metadata,
                "canonical_idempotency_key": receipt.idempotency_key,
                "canonical_purposes": sorted(set(receipt.purposes)),
            },
        )
        history_id = _deterministic_id(
            "consent_receipt_history",
            receipt.tenant_id,
            receipt.receipt_id,
            purpose,
            receipt.state,
            receipt.integrity_hash,
        )
        await consent_receipt_history.append(
            history_id,
            {
                **row,
                "history_id": history_id,
                "authoritative_record_id": record_id,
            },
        )
        rows.append(row)
    return rows


async def get_latest_consent_receipt(
    tenant_id: str,
    purpose: str,
    *,
    subject_id: Optional[str] = None,
    anonymous_id: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    return await _receipt_repo.latest_for(
        tenant_id,
        purpose,
        subject_id=subject_id,
        anonymous_id=anonymous_id,
    )


# ── Helpers ─────────────────────────────────────────────────────────────────

def evaluate_request_privacy_signals(
    purpose: str,
    *,
    gpc_observed: bool = False,
    dnt_observed: bool = False,
) -> tuple[bool, Optional[str]]:
    """Apply live request privacy signals before receipt evaluation.

    Only normalized booleans enter this decision; raw Sec-GPC/DNT header values
    are never persisted or logged. The purpose mapping is stable and shared by
    every ingestion path.
    """
    normalized = (purpose or "").strip()
    if gpc_observed and normalized in _GPC_SUPPRESSED_PURPOSES:
        return False, GPC_SUPPRESSED
    if dnt_observed and normalized in _DNT_SUPPRESSED_PURPOSES:
        return False, DNT_SUPPRESSED
    return True, None


def _is_past(iso: Optional[str]) -> bool:
    """True if the ISO timestamp is in the past (naive → assumed UTC)."""
    if not iso:
        return False
    try:
        exp = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return False
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) >= exp


# ── Decision: server-authoritative consent ──────────────────────────────────

@dataclass(frozen=True)
class ConsentEvaluation:
    """Server consent result plus the existing receipt reference, when allowed.

    ``receipt_id`` is never generated here. It is copied only from the
    tenant/subject/purpose-scoped authoritative row after every consent check
    succeeds. Callers that only need the historical decision tuple should keep
    using :func:`evaluate_consent`.
    """

    allowed: bool
    reason_code: Optional[str]
    receipt_id: Optional[str] = None


async def evaluate_consent_with_receipt(
    tenant_id: str,
    subject_id: Optional[str],
    anonymous_id: Optional[str],
    purpose: str,
    *,
    required_policy_version: Optional[str] = None,
) -> ConsentEvaluation:
    """Decide whether processing is lawful for a (subject, purpose).

    The SERVER ConsentReceipt store is authoritative — the SDK snapshot is NOT
    consulted here. Fail-closed: any ambiguity denies.

    On an allowed result, return the actual ``receipt_id`` from the same
    authoritative row used for the decision. Denials do not disclose a receipt
    reference. ``reason_code`` is one of ``REJECTION_CODES`` when denied, and
    ``None`` when allowed.
    """
    purpose = (purpose or "").strip()
    if not purpose:
        return ConsentEvaluation(False, PURPOSE_NOT_AUTHORIZED)
    # Unknown purpose → we cannot establish a lawful basis for it.
    if purpose not in CONSENT_PURPOSES:
        return ConsentEvaluation(False, CONSENT_UNKNOWN)

    subject = (subject_id or "").strip() or None
    anon = (anonymous_id or "").strip() or None
    if not subject and not anon:
        # No identifier at all → no receipt can exist → absence is denial.
        return ConsentEvaluation(False, CONSENT_RECEIPT_MISSING)

    receipt = await _receipt_repo.latest_for(
        tenant_id, purpose, subject_id=subject, anonymous_id=anon,
    )
    if not receipt:
        # Absence of a server receipt is NOT permission (fail-closed).
        return ConsentEvaluation(False, CONSENT_RECEIPT_MISSING)

    # Defensive scope checks (the store lookup already scoped by tenant/subject).
    if receipt.get("tenant_id") not in (None, "", tenant_id):
        return ConsentEvaluation(False, CONSENT_TENANT_MISMATCH)
    if subject and receipt.get("subject_id") not in (None, "", subject):
        return ConsentEvaluation(False, CONSENT_SUBJECT_MISMATCH)

    # Explicit negative states, most specific first.
    state = (receipt.get("state") or "").strip().lower()
    if receipt.get("revoked_at") or state == "revoked":
        return ConsentEvaluation(False, CONSENT_REVOKED)
    if state == "denied" or receipt.get("granted") is False:
        return ConsentEvaluation(False, CONSENT_DENIED)
    if state == "expired" or _is_past(receipt.get("expires_at")):
        return ConsentEvaluation(False, CONSENT_EXPIRED)
    if state not in _GRANTED_STATES:
        # Present but not an affirmative grant → indeterminate.
        return ConsentEvaluation(False, CONSENT_UNKNOWN)

    # Request-time privacy signals recorded on the receipt (see DEFERRED note).
    if receipt.get("gpc_observed") is True and purpose in _GPC_SUPPRESSED_PURPOSES:
        return ConsentEvaluation(False, GPC_SUPPRESSED)
    if receipt.get("dnt_observed") is True and purpose in _DNT_SUPPRESSED_PURPOSES:
        return ConsentEvaluation(False, DNT_SUPPRESSED)

    # Explicit-opt-in purposes need an explicit lawful basis, not a soft grant.
    if purpose in _EXPLICIT_OPT_IN_PURPOSES:
        mode = (receipt.get("mode") or "").strip().lower()
        if not receipt.get("lawful_basis") and mode not in ("opt_in", "explicit"):
            return ConsentEvaluation(False, LAWFUL_PROCESSING_NOT_CONFIGURED)

    # Policy-version pinning (opt-in): only enforced when a version is required.
    if (
        required_policy_version is not None
        and str(receipt.get("policy_version") or "") != str(required_policy_version)
    ):
        return ConsentEvaluation(False, CONSENT_POLICY_MISMATCH)

    receipt_id = receipt.get("receipt_id")
    return ConsentEvaluation(
        allowed=True,
        reason_code=None,
        receipt_id=receipt_id if isinstance(receipt_id, str) and receipt_id else None,
    )


async def evaluate_consent(
    tenant_id: str,
    subject_id: Optional[str],
    anonymous_id: Optional[str],
    purpose: str,
    *,
    required_policy_version: Optional[str] = None,
) -> tuple[bool, Optional[str]]:
    """Backward-compatible decision tuple for existing consent consumers."""
    result = await evaluate_consent_with_receipt(
        tenant_id,
        subject_id,
        anonymous_id,
        purpose,
        required_policy_version=required_policy_version,
    )
    return result.allowed, result.reason_code


IDENTITY_LINKING_PURPOSE = "analytics"


def _purpose_scope_allows_identity_linking(purpose: str) -> bool:
    """Resolve identity-linking scope from the canonical consent registry."""
    try:
        registry = json.loads(_REGISTRY_PATH.read_text())
        entry = next(
            item for item in registry.get("purposes", [])
            if item.get("key") == purpose
        )
    except (OSError, ValueError, StopIteration, TypeError):
        return False
    return (
        entry.get("allowIdentityLinking") is True
        and "identity" in entry.get("allowedFamilies", [])
    )


async def evaluate_identity_link_consent(
    tenant_id: str,
    anonymous_id: Optional[str],
) -> tuple[bool, Optional[str], Optional[dict[str, Any]]]:
    """Authorize SDK late binding from a server receipt bound to its anonymous ID.

    The target ``user_id`` is intentionally absent from this API: SDK-provided
    user identifiers are source claims, not authenticated subject proof. The
    analytics receipt purpose is accepted for identity only when the canonical
    registry explicitly permits the identity family and identity linking.
    """
    anonymous = (anonymous_id or "").strip()
    if not tenant_id or not anonymous:
        return False, CONSENT_RECEIPT_MISSING, None

    purpose = IDENTITY_LINKING_PURPOSE
    if purpose not in CONSENT_PURPOSES or not _purpose_scope_allows_identity_linking(purpose):
        return False, PURPOSE_NOT_AUTHORIZED, None

    receipt = await get_latest_consent_receipt(
        tenant_id, purpose, anonymous_id=anonymous
    )
    if receipt is None:
        return False, CONSENT_RECEIPT_MISSING, None
    if receipt.get("tenant_id") != tenant_id:
        return False, CONSENT_TENANT_MISMATCH, None
    if receipt.get("purpose") != purpose:
        return False, PURPOSE_NOT_AUTHORIZED, None
    if receipt.get("anonymous_id") != anonymous:
        return False, CONSENT_SUBJECT_MISMATCH, None

    # If a receipt further narrows its scope, it must include identity. The
    # registry remains the authoritative upper bound even when no narrower
    # receipt scope was supplied.
    metadata = receipt.get("metadata") or {}
    receipt_scope = metadata.get("scope", metadata.get("scopes"))
    if receipt_scope is not None:
        scopes = {receipt_scope} if isinstance(receipt_scope, str) else set(receipt_scope)
        if not scopes.intersection({"identity", "identity_linking"}):
            return False, PURPOSE_NOT_AUTHORIZED, None

    allowed, reason = await evaluate_consent(
        tenant_id, subject_id=None, anonymous_id=anonymous, purpose=purpose
    )
    if not allowed:
        return False, reason, None

    # Only metadata needed by the resolver's policy is returned; no subject,
    # contact value, receipt evidence, or client snapshot is copied into events.
    consent_context = {
        "purposes": {purpose: True},
        "authority": "server_consent_receipt",
        "purpose": purpose,
        "scope": "identity",
        "receipt_id": str(receipt.get("receipt_id") or ""),
    }
    return True, None, consent_context


# ── Decision: tenant data-classification policy ─────────────────────────────

# Data classes that are treated as device fingerprinting (default-deny).
_FINGERPRINT_CLASSES = frozenset({
    "fingerprint", "fingerprinting", "device_fingerprint", "cross_device_fingerprint",
})


async def evaluate_data_policy(
    tenant_id: str,
    data_class: str,
) -> tuple[bool, Optional[str]]:
    """Decide whether a data class may be processed under tenant policy.

    Returns ``(allowed, reason_code)``. Default-allow when no profile exists
    (prohibitions require an explicit tenant compliance profile), EXCEPT
    fingerprinting, which is default-deny unless the profile authorizes it.

    Gated by ``TENANT_COMPLIANCE_POLICY_ENABLED``: when off (legacy / default in
    local), tenant data-class policy is not enforced and everything is allowed.
    """
    if not _settings.consent_authority.tenant_compliance_policy_enabled:
        return True, None

    data_class = (data_class or "").strip().lower()
    profile = await _profile_repo.for_tenant(tenant_id)

    # Fingerprinting is default-deny: it requires explicit tenant authorization.
    if data_class in _FINGERPRINT_CLASSES:
        if not (profile and profile.get("fingerprinting_allowed") is True):
            return False, FINGERPRINTING_NOT_AUTHORIZED
        return True, None

    if not profile:
        # No profile configured → no data-class prohibitions to enforce.
        return True, None

    profile_state = (
        profile.get("policy_state") or profile.get("status") or ""
    ).strip().lower()
    if profile_state in {"denied", "suspended", "revoked"}:
        return False, TENANT_POLICY_DENIED

    prohibited = {
        str(c).strip().lower() for c in (profile.get("prohibited_data_classes") or [])
    }
    if data_class and data_class in prohibited:
        return False, DATA_CLASSIFICATION_DENIED

    return True, None


# Live Sec-GPC/DNT extraction and recursive fingerprint classification are
# wired by ingestion.ingestion.validation. This module remains the canonical
# purpose/data-policy decision source so V1 and V2 cannot diverge.
