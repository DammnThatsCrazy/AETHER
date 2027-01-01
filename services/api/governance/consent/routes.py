"""
Aether Service — Consent
GDPR consent records, data subject requests (DSR), and audit logs.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import uuid
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, Request
from pydantic import AwareDatetime, BaseModel, Field, model_validator

from governance.consent.authority import record_consent_receipt_envelope
from governance.consent.control_plane import CanonicalConsentReceiptInput
from governance.consent import dsr_deadlines
from shared.common.all_rows import ALL_ROWS
from shared.common.common import APIResponse, BadRequestError, ForbiddenError, NotFoundError, utc_now
from shared.events.events import Event, EventProducer, Topic
from shared.logger.logger import get_logger
from dependencies.providers import get_producer
from repositories.repos import ConsentRepository

logger = get_logger("aether.service.consent")
router = APIRouter(prefix="/v1/consent", tags=["Consent"])

_repo = ConsentRepository()
DSR_TYPES = ["access", "rectification", "erasure", "portability", "restriction", "objection"]

try:
    _REGISTRY_PATH = pathlib.Path(__file__).resolve().parents[4] / "packages" / "shared" / "contracts" / "consent-registry.json"
except IndexError:
    _REGISTRY_PATH = pathlib.Path("/nonexistent/consent-registry.json")

def _load_registry() -> dict:
    try:
        return json.loads(_REGISTRY_PATH.read_text())
    except Exception:
        return {}

_CONSENT_REGISTRY: dict = _load_registry()
_CONSENT_PURPOSES = {
    str(item.get("key"))
    for item in _CONSENT_REGISTRY.get("purposes", [])
    if item.get("key")
}


class ConsentRecord(BaseModel):
    user_id: Optional[str] = None
    subject_id: Optional[str] = None
    anonymous_id: Optional[str] = None
    purposes: list[str] = Field(
        default_factory=list,
        description="e.g. analytics, marketing, personalization",
    )
    granted: bool = True
    source: str = Field(default="sdk", description="How consent was collected")
    snapshot_id: Optional[str] = Field(default=None, description="Opaque snapshot ID for this consent state")
    mode: Optional[Literal["opt_in", "opt_out", "jurisdiction_managed"]] = Field(default=None)
    jurisdiction: Optional[str] = Field(default=None, description="e.g. GDPR, CCPA, LGPD")
    gpc_observed: Optional[bool] = Field(default=None, description="Global Privacy Control signal")
    dnt_observed: Optional[bool] = Field(default=None, description="Do Not Track signal")
    idempotency_key: Optional[str] = None
    canonical_receipt: Optional[CanonicalConsentReceiptInput] = None
    # Device SDKs know the time and scope of a choice, but not the tenant.
    # Include both in the server-built canonical hash for stable retries.
    sdk_decision_at: Optional[AwareDatetime] = None

    @model_validator(mode="before")
    @classmethod
    def _explicit_sdk_choice(cls, values: Any) -> Any:
        if isinstance(values, dict) and values.get("sdk_decision_at") is not None:
            if not isinstance(values.get("granted"), bool):
                raise ValueError("SDK decision requires a boolean granted field")
        return values


_CANONICAL_HASH_FIELDS = (
    "tenant_id",
    "subject_id",
    "anonymous_id",
    "purposes",
    "state",
    "source",
    "provider",
    "policy_version",
    "jurisdiction_context",
    "mode",
    "lawful_basis",
    "granted_at",
    "denied_at",
    "revoked_at",
    "expires_at",
    "gpc_observed",
    "dnt_observed",
    "provider_consent_id",
    "metadata",
)


def _canonical_hash_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return "\x1f".join(sorted({str(item) for item in value}))
    if isinstance(value, dict):
        if not value:
            return ""
        return json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
    return str(value)


def _canonical_receipt_hash(payload: dict[str, Any]) -> str:
    digest = hashlib.sha256()
    digest.update(b"aether-consent-receipt/v1\n")
    for field in _CANONICAL_HASH_FIELDS:
        value = _canonical_hash_value(payload.get(field))
        value_bytes = value.encode("utf-8")
        digest.update(f"{field}={len(value_bytes)}:".encode("utf-8"))
        digest.update(value_bytes)
        digest.update(b"\n")
    return digest.hexdigest()


def _canonical_integrity_hash(payload: dict[str, Any]) -> str:
    return f"sha256:{_canonical_receipt_hash(payload)}"


def _canonical_receipt_id(hex_digest: str) -> str:
    return f"ccr_{hex_digest[:32]}"


def _canonical_idempotency_key(hex_digest: str) -> str:
    return f"consent-receipt:{hex_digest}"


def _normalize_receipt(
    body: ConsentRecord,
    *,
    tenant_id: str,
    effective_mode: Optional[str],
) -> CanonicalConsentReceiptInput:
    canonical = body.canonical_receipt
    if body.sdk_decision_at is not None and (
        canonical is not None or not (body.anonymous_id or "").strip()
        or body.user_id or body.subject_id
        or not (body.snapshot_id or "").strip()
    ):
        raise BadRequestError("SDK choices require an explicit device decision and snapshot id")
    if canonical is not None:
        if canonical.tenant_id != tenant_id:
            raise BadRequestError(
                "canonical_receipt.tenant_id must match the authenticated tenant"
            )
        if body.user_id and canonical.subject_id not in (None, body.user_id):
            raise BadRequestError(
                "canonical_receipt.subject_id conflicts with legacy user_id"
            )
        receipt = canonical
    else:
        subject_id = body.subject_id or body.user_id
        if not subject_id and not body.anonymous_id:
            raise BadRequestError(
                "user_id, subject_id, or anonymous_id is required"
            )
        if not body.purposes:
            raise BadRequestError("at least one consent purpose is required")
        sdk_choice = body.sdk_decision_at is not None
        now = (body.sdk_decision_at or utc_now()).isoformat()
        state = "granted" if body.granted else ("revoked" if sdk_choice else "denied")
        hash_payload = {
            "tenant_id": tenant_id,
            "subject_id": subject_id,
            "anonymous_id": body.anonymous_id,
            "purposes": sorted(set(body.purposes)),
            "state": state,
            "source": body.source,
            "provider": None,
            "policy_version": _CONSENT_REGISTRY.get(
                "contractVersion",
                _CONSENT_REGISTRY.get("schemaVersion", "unknown"),
            ),
            "jurisdiction_context": body.jurisdiction,
            "mode": effective_mode,
            "lawful_basis": None,
            "granted_at": now if body.granted else None,
            "denied_at": now if state == "denied" else None,
            "revoked_at": now if state == "revoked" else None,
            "expires_at": None,
            "gpc_observed": body.gpc_observed,
            "dnt_observed": body.dnt_observed,
            "provider_consent_id": None,
            "metadata": {"snapshot_id": body.snapshot_id} if sdk_choice else {},
        }
        digest = _canonical_receipt_hash(hash_payload)
        receipt = CanonicalConsentReceiptInput(
            **hash_payload,
            receipt_id=_canonical_receipt_id(digest),
            integrity_hash=f"sha256:{digest}",
            idempotency_key=_canonical_idempotency_key(digest),
        )

    if not receipt.subject_id and not receipt.anonymous_id:
        raise BadRequestError(
            "canonical receipt requires subject_id or anonymous_id"
        )
    unknown = set(receipt.purposes) - _CONSENT_PURPOSES
    if unknown:
        raise BadRequestError(
            f"Unknown consent purpose(s): {', '.join(sorted(unknown))}"
        )
    if not receipt.integrity_hash.strip():
        raise BadRequestError("canonical_receipt.integrity_hash is required")
    if not receipt.idempotency_key.strip():
        raise BadRequestError("canonical_receipt.idempotency_key is required")
    receipt_payload = receipt.model_dump(
        exclude={"receipt_id", "integrity_hash", "idempotency_key"}
    )
    expected_hex = _canonical_receipt_hash(receipt_payload)
    expected_integrity_hash = f"sha256:{expected_hex}"
    if receipt.integrity_hash != expected_integrity_hash:
        raise BadRequestError("canonical_receipt.integrity_hash is invalid")
    expected_receipt_id = _canonical_receipt_id(expected_hex)
    if receipt.receipt_id != expected_receipt_id:
        raise BadRequestError("canonical_receipt.receipt_id is invalid")
    expected_idempotency_key = _canonical_idempotency_key(expected_hex)
    if receipt.idempotency_key != expected_idempotency_key:
        raise BadRequestError("canonical_receipt.idempotency_key is invalid")
    return receipt


class DataSubjectRequest(BaseModel):
    user_id: str
    request_type: str = Field(..., description="access, rectification, erasure, portability, restriction, objection")
    details: str = ""
    # Optional SDK anonymous id of the same subject. An erasure also removes
    # analytics events/sessions recorded under it (e.g. pre-identify events).
    anonymous_id: Optional[str] = None
    # The law the request is made under (GDPR, UK_GDPR, CCPA, CPRA, LGPD). It
    # sets the response deadline; unknown or absent means the shortest one.
    jurisdiction: Optional[str] = None


class DsrClose(BaseModel):
    outcome: Literal["completed", "rejected"]
    note: str = Field(default="", max_length=2000)


class DsrExtend(BaseModel):
    reason: str = Field(..., min_length=1, max_length=2000)


# Error code for a publishable key asserting consent beyond its own device.
PUBLISHABLE_SUBJECT_REFUSED = "publishable_key_consent_device_scope_only"


def _require_device_scope_for_publishable(tenant: Any, body: "ConsentRecord",
                                          receipt: CanonicalConsentReceiptInput) -> None:
    """A publishable key records consent for its own device, never for a person.

    The install key ships in page HTML and app binaries, so anyone can lift it.
    It may record the visitor's receipt for the anonymous id the device holds
    (the SDK's consent banner case); the site binding still applies at the
    route policy. It may not name an identified subject: with that, a lifted
    key could grant consent for any user id. Identified consent is recorded with
    a secret key or server-side, and the device's receipt reaches the person
    through identity resolution. The receipt is refused, not rewritten, because
    its integrity hash covers the subject.
    """
    from shared.auth.auth import CREDENTIAL_CLASS_PUBLISHABLE

    if getattr(tenant, "credential_class", None) != CREDENTIAL_CLASS_PUBLISHABLE:
        return
    anonymous = (receipt.anonymous_id or "").strip()
    subjects = {str(v).strip() for v in (receipt.subject_id, body.user_id, body.subject_id) if v}
    if not anonymous or any(subject != anonymous for subject in subjects):
        raise ForbiddenError(PUBLISHABLE_SUBJECT_REFUSED)


@router.post("/records")
async def record_consent(
    body: ConsentRecord,
    request: Request,
    producer: EventProducer = Depends(get_producer),
    gdprMode: Optional[bool] = None,
):
    """Record legacy consent plus the authoritative per-purpose receipt rows."""
    tenant = request.state.tenant

    # gdprMode backward-compat: map to mode field
    effective_mode = body.mode
    if gdprMode is not None and effective_mode is None:
        effective_mode = "opt_in" if gdprMode else "opt_out"

    receipt = _normalize_receipt(
        body,
        tenant_id=tenant.tenant_id,
        effective_mode=effective_mode,
    )
    _require_device_scope_for_publishable(tenant, body, receipt)
    legacy_record_id = "consent_record_" + hashlib.sha256(
        f"{tenant.tenant_id}\0{receipt.idempotency_key}".encode("utf-8")
    ).hexdigest()
    existing = await _repo.find_by_id(legacy_record_id)
    if existing is not None:
        existing_receipt = existing.get("canonical_receipt") or {}
        if (
            existing_receipt.get("integrity_hash")
            and existing_receipt.get("integrity_hash") != receipt.integrity_hash
        ):
            raise BadRequestError(
                "idempotency_key was already used for different consent evidence"
            )
        return APIResponse(data=existing).to_dict()

    authoritative_rows = await record_consent_receipt_envelope(
        receipt, sdk_decision_at=body.sdk_decision_at,
    )
    if receipt.state != "granted":
        # Exports and transfers built before a withdrawal may hold data the
        # subject no longer agrees to share: refuse them at download (PC-05).
        from governance.policy.revocation_epoch import revocation_epochs

        await revocation_epochs.advance(
            tenant.tenant_id, reason="consent_withdrawn",
            actor_id=getattr(tenant, "user_id", None),
        )
    record = await _repo.insert(legacy_record_id, {
        "tenant_id": tenant.tenant_id,
        "user_id": receipt.subject_id or body.user_id,
        "subject_id": receipt.subject_id,
        "anonymous_id": receipt.anonymous_id,
        "purposes": receipt.purposes,
        "granted": receipt.state == "granted",
        "state": receipt.state,
        "source": receipt.source,
        "snapshot_id": body.snapshot_id or receipt.receipt_id,
        "mode": receipt.mode or effective_mode,
        "jurisdiction": receipt.jurisdiction_context,
        "gpc_observed": receipt.gpc_observed,
        "dnt_observed": receipt.dnt_observed,
        "idempotency_key": receipt.idempotency_key,
        "canonical_receipt": receipt.model_dump(),
        "authoritative_receipt_ids": [row["id"] for row in authoritative_rows],
        "recorded_at": utc_now().isoformat(),
    })

    await producer.publish(Event(
        topic=Topic.CONSENT_UPDATED,
        tenant_id=tenant.tenant_id,
        source_service="consent",
        payload={
            "user_id": receipt.subject_id,
            "anonymous_id": receipt.anonymous_id,
            "granted": receipt.state == "granted",
            "state": receipt.state,
            "purposes": receipt.purposes,
            "receipt_id": receipt.receipt_id,
        },
    ))

    return APIResponse(data=record).to_dict()


@router.get("/records/{user_id}")
async def get_consent(user_id: str, request: Request):
    """Get current consent status for a user."""
    tenant = request.state.tenant
    record = await _repo.get_consent(tenant.tenant_id, user_id)
    return APIResponse(data=record or {"user_id": user_id, "consent": None}).to_dict()


@router.post("/dsr")
async def submit_dsr(
    body: DataSubjectRequest,
    request: Request,
    producer: EventProducer = Depends(get_producer),
):
    """Submit a GDPR data subject request."""
    from governance.consent.erasure_jobs import ERASURE_JOB_TYPE
    from governance.dsr_propagation.service import dsr_propagation_service
    from workers.jobs.service import get_jobs_service

    tenant = request.state.tenant
    tenant.require_permission("consent:manage")

    if body.request_type not in DSR_TYPES:
        raise BadRequestError(f"Invalid DSR type. Allowed: {DSR_TYPES}")

    dsr_id = str(uuid.uuid4())
    submitted_at = utc_now().isoformat()
    if body.request_type == "erasure":
        # Fence asynchronous projections before the request exists: an event
        # accepted before this request but projected afterwards must not write
        # the subject back. Marker first, so no crash can leave an erasure
        # record without its marker (the one-time backfill never revisits);
        # a marker whose request then fails to persist only withholds data the
        # subject asked to erase, and markers only ever advance.
        from governance.consent.erasure_fence import record_erasure_markers

        await record_erasure_markers(
            tenant.tenant_id,
            user_id=body.user_id,
            anonymous_id=body.anonymous_id,
            submitted_at=submitted_at,
        )
        # Exports built before this request may hold the subject: advance the
        # revocation epoch so they are refused at download (PC-05).
        from governance.policy.revocation_epoch import revocation_epochs

        await revocation_epochs.advance(
            tenant.tenant_id, reason="erasure_requested",
            actor_id=getattr(tenant, "user_id", None),
        )
        # The offsite copy a database restore replays (erasure_journal). A
        # failed write stops the request here, before it is stored.
        from governance.consent.erasure_journal import journal_erasure

        journal_erasure(tenant.tenant_id, dsr_id=dsr_id, user_id=body.user_id,
                        anonymous_id=body.anonymous_id, submitted_at=submitted_at)

    dsr = await _repo.insert(f"dsr_{dsr_id}", {
        "tenant_id": tenant.tenant_id,
        "dsr_id": dsr_id,
        "user_id": body.user_id,
        "anonymous_id": body.anonymous_id,
        "request_type": body.request_type,
        "details": body.details,
        "status": "pending",
        "submitted_at": submitted_at,
        **dsr_deadlines.initial_deadline(submitted_at, body.jurisdiction, body.request_type),
    })

    await producer.publish(Event(
        topic=Topic.DATA_SUBJECT_REQUEST,
        tenant_id=tenant.tenant_id,
        source_service="consent",
        payload={"dsr_id": dsr_id, "type": body.request_type, "user_id": body.user_id},
    ))

    if body.request_type == "erasure":
        # Durable erasure: open the per-component propagation record, then
        # durably enqueue the job. A process death after this request can no
        # longer lose the erasure — the jobs worker owns retry/lease recovery,
        # and the propagation record tracks per-store completion evidence.
        propagation_request_id = await dsr_propagation_service.open_request(
            tenant.tenant_id, body.user_id, "erasure"
        )
        job = await get_jobs_service().enqueue(
            tenant.tenant_id,
            ERASURE_JOB_TYPE,
            {
                "dsr_id": dsr_id,
                "user_id": body.user_id,
                "anonymous_id": body.anonymous_id,
                "propagation_request_id": propagation_request_id,
            },
            idempotency_key=f"consent-erasure:{dsr_id}",
            correlation_id=dsr_id,
            requested_by="consent.dsr",
        )
        dsr = await _repo.update(f"dsr_{dsr_id}", {
            "status": "queued",
            "erasure_job_id": job["id"],
            "propagation_request_id": propagation_request_id,
        })

    return APIResponse(data=dsr).to_dict()


@router.get("/dsr")
async def list_dsrs(request: Request, status: Optional[str] = None, overdue: Optional[bool] = None):
    """List all data subject requests for the tenant."""
    tenant = request.state.tenant
    tenant.require_permission("consent:manage")
    filters: dict = {"tenant_id": tenant.tenant_id}
    if status:
        filters["status"] = status
    dsrs = [dsr_deadlines.annotate(d) for d in await _repo.find_many(filters=filters, limit=ALL_ROWS)]
    if overdue is not None:
        dsrs = [d for d in dsrs if bool(d.get("overdue")) == overdue]
    return APIResponse(data=dsrs).to_dict()


async def _own_dsr(tenant, dsr_id: str) -> dict:
    row = await _repo.find_by_id(f"dsr_{dsr_id}")
    if row is None or row.get("tenant_id") != tenant.tenant_id:
        raise NotFoundError("DSR")
    return row


@router.post("/dsr/{dsr_id}/close")
async def close_dsr(dsr_id: str, body: DsrClose, request: Request):
    """Close a request that is answered outside the erasure pipeline (access,
    rectification, portability, restriction, objection) or refused."""
    tenant = request.state.tenant
    tenant.require_permission("consent:manage")
    row = await _own_dsr(tenant, dsr_id)
    if row.get("status") in dsr_deadlines.TERMINAL_STATUSES:
        raise BadRequestError("the request is already closed")
    if row.get("request_type") == "erasure" and body.outcome == "completed":
        raise BadRequestError("an erasure completes when its erasure job finishes")
    updated = await _repo.update(f"dsr_{dsr_id}", {
        "status": body.outcome,
        "completed_at": utc_now().isoformat(),
        "closed_by": getattr(tenant, "user_id", None),
        "close_note": body.note,
    })
    return APIResponse(data=dsr_deadlines.annotate(updated)).to_dict()


@router.post("/dsr/{dsr_id}/extend")
async def extend_dsr(dsr_id: str, body: DsrExtend, request: Request):
    """Extend the deadline once, where the law allows it, with the reason the
    subject must be told."""
    tenant = request.state.tenant
    tenant.require_permission("consent:manage")
    row = await _own_dsr(tenant, dsr_id)
    try:
        change = dsr_deadlines.extension(row)
    except ValueError as exc:
        raise BadRequestError(str(exc)) from exc
    updated = await _repo.update(f"dsr_{dsr_id}", {
        **change,
        "extension_reason": body.reason,
        "extended_at": utc_now().isoformat(),
    })
    return APIResponse(data=dsr_deadlines.annotate(updated)).to_dict()


@router.get("/retention-manifest")
async def retention_manifest(request: Request):
    """Return per-purpose retention windows, DSR scopes, and opt-in requirements from the consent registry."""
    request.state.tenant  # validates auth
    purposes = _CONSENT_REGISTRY.get("purposes", [])
    manifest = [
        {
            "key": p.get("key"),
            "label": p.get("label"),
            "retentionDays": p.get("retentionDays"),
            "dsrDeleteScope": p.get("dsrDeleteScope", []),
            "dsrDeleteNote": p.get("dsrDeleteNote"),
            "explicitOptInRequired": p.get("explicitOptInRequired", False),
            "revocationBehavior": p.get("revocationBehavior"),
        }
        for p in purposes
    ]
    return APIResponse(data={"purposes": manifest, "schema_version": _CONSENT_REGISTRY.get("schemaVersion")}).to_dict()
