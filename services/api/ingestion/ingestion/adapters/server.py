"""Envelope B for records that reach the validated topic from a server, not from the SDK.

Four paths write the flat SDK-shaped payload themselves: agent and financial
reports, payment rails, messaging connectors and imported social records. They
call :func:`attach_server_envelope` just before the durable write, so a reader
sees which source sent the record in the same place as for SDK and provider
events.

The caller states the source; nothing is taken from the payload's own claims
except the identifiers the record is about. A failed build is counted and the
flat payload is kept.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping, Optional

from ingestion.ingestion.adapters.base import UniversalIngressAdapter
from shared.integration_contracts.source_relationship import SOURCE_RELATIONSHIPS
from shared.logger.logger import get_logger, metrics
from shared.observation.envelope import (
    RIGHTS_DECISION_REF_PREFIX,
    ObservationBlock,
    ProvenanceBlock,
    RightsReferenceBlock,
    SourceBlock,
    SubjectRef,
    TenancyBlock,
    UniversalObservationEnvelope,
)
from shared.temporal.instant import assume_utc

logger = get_logger("aether.ingestion.server_adapter")

SERVER_ENVELOPE_SCHEMA_VERSION = "1.0.0"
#: Who vouches for the delivery, by kind of source.
_CREDENTIALS = {"feed": "TENANT_SERVER", "import": "TENANT_SERVER", "connector": "MANAGED_CONNECTOR",
                "webhook": "VERIFIED_WEBHOOK"}


def _instant(value: Any) -> Optional[datetime]:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else assume_utc(parsed)


def _rights(stamp: Mapping[str, Any]) -> Optional[RightsReferenceBlock]:
    source = str(stamp.get("source_id") or "")
    if not source:
        return None
    grant, decision = (str(stamp.get(name) or "") for name in ("source_grant_ref", "rights_decision_ref"))
    return RightsReferenceBlock(
        source_id=source, source_grant_refs=[grant] if grant else [],
        rights_decision_refs=[decision] if decision.startswith(RIGHTS_DECISION_REF_PREFIX) else [])


class ServerIngressAdapter(UniversalIngressAdapter):
    """Feed-family adapter: a server-sent flat payload -> Envelope B."""

    adapter_id = "server_feed"
    family = "feed"
    credential_class = "TENANT_SERVER"
    adapter_version = "1.0.0"
    description = (
        "Server-sent records on the validated topic: agent and financial reports, payment rails, "
        "messaging connectors and imported social records. The calling path names the source."
    )

    def build_observation_envelope(
        self,
        normalized: Mapping[str, Any],
        *,
        ingress_path: Optional[str] = None,
        source_type: str = "feed",
        source_provider: Optional[str] = None,
        source_instance: Optional[str] = None,
        source_native_id: Optional[str] = None,
        rights: Optional[Mapping[str, Any]] = None,
    ) -> Optional[UniversalObservationEnvelope]:
        received = _instant(normalized.get("received_at") or normalized.get("ingested_at"))
        occurred = _instant(normalized.get("timestamp"))
        names = [normalized.get(name) for name in ("event_id", "tenant_id", "event_type")]
        if received is None or occurred is None or not all(names):
            return None
        stamp = rights or {}
        relationship = stamp.get("source_relationship")
        credential = _CREDENTIALS[source_type]
        return UniversalObservationEnvelope(
            observation=ObservationBlock(
                observation_id=str(names[0]), observation_type=str(names[2]),
                family=normalized.get("event_family") or None, occurred_at=occurred, received_at=received,
                ingested_at=_instant(normalized.get("ingested_at")) or datetime.now(timezone.utc),
                schema_version=SERVER_ENVELOPE_SCHEMA_VERSION),
            tenancy=TenancyBlock(tenant_id=str(names[1])),
            source=SourceBlock(
                source_type=source_type, source_provider=source_provider or None,
                source_relationship=relationship if relationship in SOURCE_RELATIONSHIPS else None,
                source_instance=source_instance or str(stamp.get("source_id") or "") or None,
                source_native_id=source_native_id or None, ingress_path=ingress_path),
            subjects=[
                SubjectRef(identifier_type=kind, identifier_value=str(normalized[kind]),
                           trust_class="SOURCE_ASSERTED", source=source_type)
                for kind in ("user_id", "anonymous_id", "session_id") if normalized.get(kind)],
            payload=dict(normalized.get("properties") or {}) or None,
            provenance=ProvenanceBlock(
                credential_class=credential, adapter=self.adapter_id, adapter_version=self.adapter_version,
                source_trust=credential),
            rights=_rights(stamp))


def attach_server_envelope(normalized: dict[str, Any], *, ingress_path: str, **source: Any) -> None:
    """Add ``observation_envelope`` to ``normalized`` when envelopes are switched on."""
    from config.settings import settings

    if not settings.observation_envelope.enabled:
        return
    try:
        envelope = ServerIngressAdapter().build_observation_envelope(normalized, ingress_path=ingress_path, **source)
    except Exception as exc:  # noqa: BLE001 - the envelope is additive and never stops a durable write
        logger.warning("server observation envelope failed for %s: %s", ingress_path, type(exc).__name__)
        envelope = None
    if envelope is None:
        metrics.increment("server_observation_envelope_failed_total", labels={"path": ingress_path})
        return
    normalized["observation_envelope"] = envelope.to_bronze_additive()


__all__ = ["ServerIngressAdapter", "attach_server_envelope"]
