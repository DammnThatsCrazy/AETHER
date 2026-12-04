"""Poisoning evidence detectors that run on ingestion paths (Risk360 C-producers).

Each detector persists one canonical :class:`RiskPoisoningEvidence` for the
exact tenant source and exact subject it evaluated, citing the exact source
record. Detectors never fail ingestion: any error records nothing.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any, Mapping, Optional
from uuid import UUID

from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.risk360.poisoning_producer")

#: An SDK event asserted a canonical Aether campaign UUID the tenant does not own.
CAMPAIGN_OWNERSHIP_DETECTOR_ID = "ingestion.campaign_canonical_id_ownership"
CAMPAIGN_OWNERSHIP_DETECTOR_VERSION = "v1"
SDK_EVENT_SOURCE_ID = "ingestion.sdk_event"


def _instant(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo is not None else None


def _is_uuid(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        UUID(value)
    except ValueError:
        return False
    return True


async def record_unowned_campaign_claim(
    row: Mapping[str, Any], *, canonical_campaign_id: Optional[str], resolution_status: Optional[str]
) -> Optional[Any]:
    """Campaign spoofing evidence for an event that claimed another campaign identity.

    The SDK event asserted an explicit canonical campaign UUID and the tenant's
    campaign authority has no such campaign (resolution ``invalid`` for a
    well-formed UUID). A malformed id is a client bug, not a claim, and records
    nothing. The subject is the canonical person the event's SDK user resolves
    to; the evidence cites the exact SDK event and stays ``inferred``: a
    deleted campaign or a stale link can produce the same signal.
    """
    tenant_id = row.get("tenant_id")
    event_id = row.get("source_event_id")
    user_id = row.get("profile_id")
    if (
        resolution_status != "invalid"
        or not _is_uuid(canonical_campaign_id)
        or not isinstance(tenant_id, str) or not tenant_id
        or not isinstance(event_id, str) or not event_id.strip()
        or not isinstance(user_id, str) or not user_id.strip()
    ):
        return None
    observed = _instant(row.get("occurred_at") or row.get("received_at"))
    if observed is None:
        return None
    try:
        from identity.identity.profile_identity import canonical_entity_for_sdk_user
        from intelligence.risk360.contracts import EvidenceRef, RiskPoisoningEvidence
        from intelligence.risk360.store import (
            RiskPoisoningEvidenceConflict,
            RiskPoisoningEvidenceRepository,
        )

        entity_id = await canonical_entity_for_sdk_user(tenant_id, user_id)
        if not entity_id:
            return None
        event_id = event_id.strip()
        source_id = str(row.get("source_connector_id") or SDK_EVENT_SOURCE_ID)
        evidence_id = "poison_" + hashlib.sha256(
            f"{tenant_id}:{CAMPAIGN_OWNERSHIP_DETECTOR_ID}:{event_id}".encode()
        ).hexdigest()[:24]
        evidence = RiskPoisoningEvidence(
            evidence_id=evidence_id,
            tenant_id=tenant_id,
            source_id=source_id,
            subject_kind="entity",
            subject_id=entity_id,
            poisoning_type="campaign_spoofing",
            signal_strength=0.5,
            confidence="medium",
            detector_id=CAMPAIGN_OWNERSHIP_DETECTOR_ID,
            detector_version=CAMPAIGN_OWNERSHIP_DETECTOR_VERSION,
            source_record_id=event_id,
            evidence_refs=[EvidenceRef(
                id=event_id, type="event", source=SDK_EVENT_SOURCE_ID,
                observedAt=observed.isoformat(),
            )],
            first_seen_at=observed,
            last_seen_at=observed,
        )
        try:
            return await RiskPoisoningEvidenceRepository().create(evidence)
        except RiskPoisoningEvidenceConflict:
            return None
    except Exception:  # noqa: BLE001 - detectors never fail ingestion
        metrics.increment("risk_poisoning_detector_failed",
                          labels={"detector": CAMPAIGN_OWNERSHIP_DETECTOR_ID})
        logger.warning("campaign ownership poisoning detector failed", exc_info=True)
        return None
