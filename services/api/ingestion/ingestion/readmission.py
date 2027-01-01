"""May a stored Bronze event be processed again, under the rights of today?

Bronze keeps what was admitted when an event arrived. A replay, a backfill or a
repair reads it later, when the person may have been erased, have withdrawn
consent, or the tenant may have revoked the source's data-rights grant. Every
path that processes ``bronze_sdk_events`` a second time asks
:func:`replay_refusal` first, so the answer cannot differ between paths.

The checks, in order:

* **erased**: an erasure covers the event, judged by its original receipt time
  (``governance.consent.erasure_fence``).
* **source_rights**: a provider event needs its raw record, the decision that
  admitted it, and a grant that still allows the same use
  (``ProviderRawRightsAdmission.authorize_replay``). A financial report needs
  its account or collector to be usable still (``current_source_rights``).
* **consent**: each purpose the event needs is still allowed by the ingress
  decision (``evaluate_ingress_decision``), which applies the same enforcement
  settings as live ingestion, and the tenant's data policy still allows it.
  A financial report names its people inside the report and arrived on their
  ``financial_activity`` consent, so that is asked for each of them instead.

A refusal is a reason code without subject, record or grant details. A store
that cannot be read raises, so the caller retries instead of processing the
event or recording it as refused.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional

from shared.logger.logger import metrics

ERASED = "erased"
SOURCE_RIGHTS = "source_rights"
CONSENT = "consent"


class ReadmissionUnavailable(RuntimeError):
    """An authority needed for the decision could not be read."""


async def replay_refusal(
    tenant_id: str, payload: Mapping[str, Any], *, rights: Any = None, path: str = "replay",
) -> Optional[str]:
    """``None`` when the event may be processed again, else why it may not."""
    reason = await _refusal(tenant_id, payload, rights)
    if reason is not None:
        metrics.increment("ingestion_replay_refused_total", labels={"reason": reason, "path": path})
    return reason


async def _refusal(tenant_id: str, payload: Mapping[str, Any], rights: Any) -> Optional[str]:
    from governance.consent.erasure_fence import erasure_covers, erasure_fences_event
    from ingestion.ingestion.spine import is_provider_canonical_event

    provider = is_provider_canonical_event(payload)
    if provider:
        # A provider event names its person in ``subject_id`` and its receipt in
        # ``observed_at``; the SDK fields the fence reads are absent.
        erased = await erasure_fences_event(
            tenant_id,
            user_id=payload.get("subject_id"),
            anonymous_id=None,
            received_at=payload.get("original_received_at") or payload.get("observed_at"),
        )
    else:
        erased = await erasure_covers(tenant_id, dict(payload))
    if erased:
        return ERASED
    if provider and not await _source_rights_current(tenant_id, payload, rights):
        return SOURCE_RIGHTS
    if not provider and not await _financial_source_current(tenant_id, payload):
        return SOURCE_RIGHTS
    if not await _consent_current(tenant_id, payload, provider=provider):
        return CONSENT
    return None


async def _financial_source_current(tenant_id: str, payload: Mapping[str, Any]) -> bool:
    """A financial report is used again only while its account or collector may still be used."""
    from actions.agentic_observability.financial_accounts import known_accounts
    from actions.agentic_observability.mcp_feed import stored_rights_source
    from ingestion.ingestion.feed_rights import current_source_rights

    if stored_rights_source(dict(payload)) is None:
        return True
    try:
        accounts = await known_accounts(tenant_id)
        source = stored_rights_source(dict(payload), accounts)
        return (await current_source_rights(tenant_id, source)).allowed
    except Exception as exc:  # noqa: BLE001 - not knowing is not a refusal
        raise ReadmissionUnavailable("source rights authority is unavailable") from exc


async def _source_rights_current(tenant_id: str, payload: Mapping[str, Any], rights: Any) -> bool:
    from connectors.provider_runtime.rights_admission import (
        ProviderRawRightsAdmission,
        ProviderRawRightsDenied,
        ProviderRightsAuthorityUnavailable,
    )
    from repositories.lake import BronzeRepository
    from shared.integration_contracts.events import RawProviderRecord, verify_checksum

    row = await BronzeRepository("provider_records").find_provider_raw(
        tenant_id, str(payload.get("source_record_id") or ""),
    )
    if (
        row is None
        or row.get("quarantine_status") != "not_quarantined"
        or row.get("provenance_status") != "valid"
    ):
        return False
    try:
        record = RawProviderRecord.model_validate(row.get("payload"))
    except ValueError:
        return False
    if (
        record.tenant_id != tenant_id
        or record.provider_identity != payload.get("provider_identity")
        or record.account_id != str(payload.get("account_id") or "")
        or not verify_checksum(record)
    ):
        return False
    try:
        await (rights or ProviderRawRightsAdmission()).authorize_replay(record)
    except ProviderRightsAuthorityUnavailable as exc:
        raise ReadmissionUnavailable("source rights authority is unavailable") from exc
    except ProviderRawRightsDenied:
        return False
    return True


async def _report_consent_current(tenant_id: str, report: Any) -> bool:
    """The check a financial report passed on arrival, for every person it names."""
    from actions.agentic_observability.mcp_feed import MCPFeedObservation

    try:
        people = MCPFeedObservation.model_validate(report).subjects().values()
    except ValueError:
        return False  # Whom it names cannot be told.
    for person in people:
        if not await person.permits_link(tenant_id):
            return False
    return True


async def _consent_current(tenant_id: str, payload: Mapping[str, Any], *, provider: bool) -> bool:
    from actions.agentic_observability.mcp_feed import financial_report
    from config.settings import settings
    from ingestion.ingestion.generated_registry import EVENT_CONSENT_PURPOSE
    from ingestion.ingestion.validation import evaluate_ingress_decision

    event_type = str(payload.get("event_type") or "")
    purpose = EVENT_CONSENT_PURPOSE.get(event_type)
    report = None if provider else financial_report(payload)
    if report is not None:
        if not await _report_consent_current(tenant_id, report):
            return False
        purpose = None
    if provider:
        subject, anonymous = payload.get("subject_id"), None
        if not settings.ingress_consent.provider_runtime_consent_enforcement_enabled:
            purpose = None
    elif payload.get("connector_ingress") is True:
        # Set by the server for messages a connector delivered, which are asked about their recipient alone.
        subject, anonymous = payload.get("user_id"), None
        if not settings.ingress_consent.connector_comms_consent_enforcement_enabled:
            purpose = None
    else:
        subject, anonymous = payload.get("user_id"), payload.get("anonymous_id")
    allowed, _reason, _decisions = await evaluate_ingress_decision(
        tenant_id=tenant_id,
        subject_id=str(subject) if subject else None,
        anonymous_id=str(anonymous) if anonymous else None,
        event_type=event_type,
        purpose=purpose,
        # The tenant may have withdrawn its fingerprinting authorization too.
        fingerprint_obj={key: payload.get(key) for key in ("data", "properties", "context")},
    )
    return allowed


__all__ = [
    "CONSENT",
    "ERASED",
    "SOURCE_RIGHTS",
    "ReadmissionUnavailable",
    "replay_refusal",
]
