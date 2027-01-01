"""Tenant social records into the Social Silver plane (``POST /v1/social360/records``).

The six Social Silver projectors (identity, connection, interaction, content,
community membership, metric) existed with no producer: no provider, SDK route
or import emitted ``social_*_observed`` events, so Social360 never had data.
This is the tenant-side producer, on the same path the generic comms webhook
uses: each record becomes one durable Bronze event, then a publish on the
validated-events topic, where the Silver dispatcher routes it to its projector.

Provenance is explicit and never guessed: ``source_scope`` is
``tenant_imported`` and ``evidence_basis`` is ``imported_source`` (the tenant
reports records from its own systems). A social identity is bound to a
canonical person only when the request is authenticated by a server-held tenant
credential or a valid tenant webhook signature (never a publishable key) AND
the named entity exists in the tenant's entity registry; the binding basis is
recorded on the fact. Otherwise the binding is dropped and the identity stays
unresolved.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from ingestion.ingestion.adapters.server import attach_server_envelope
from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.social360.ingest")

#: Record kinds and the canonical event type each becomes.
SOCIAL_RECORD_EVENT_TYPES: dict[str, str] = {
    "identity": "social_identity_observed",
    "connection": "social_connection_observed",
    "interaction": "social_interaction_observed",
    "content": "social_content_observed",
    "community_membership": "social_community_membership_observed",
    "metric": "social_metric_observed",
}
MAX_RECORDS_PER_REQUEST = 500
#: Fields a caller may not set: provenance and tenancy are stamped here.
#: ``records`` is reserved too: the Silver projectors read a ``records`` array
#: in place of the record itself, which would bypass the binding checks and the
#: provenance stamps below. A request batches through ``body.records`` instead.
_RESERVED_FIELDS = frozenset({
    "tenant_id", "source_scope", "evidence_basis", "acquisition_mode",
    "provider_identity", "rights_ref", "consent_ref", "records",
})


class SocialRecord(BaseModel):
    kind: Literal["identity", "connection", "interaction", "content", "community_membership", "metric"]
    provider_record_id: str = Field(min_length=1, max_length=256)
    occurred_at: Optional[str] = Field(default=None, max_length=64)
    fields: dict[str, Any] = Field(default_factory=dict)


class SocialRecordsBody(BaseModel):
    #: The social platform the records come from, e.g. ``x`` or ``farcaster``.
    platform: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9][a-z0-9_.-]*$")
    records: list[SocialRecord] = Field(..., min_length=1, max_length=MAX_RECORDS_PER_REQUEST)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def _verified_entity(tenant_id: str, entity_id: Any) -> Optional[str]:
    """The entity id when it exists in the tenant's registry, else None."""
    if not isinstance(entity_id, str) or not entity_id.strip():
        return None
    from repositories.repos import EntityRepository

    rows, _truncated = await EntityRepository().find_many_for_tenant_entity_ids(
        tenant_id, {entity_id.strip()},
    )
    for row in rows or []:
        if isinstance(row, dict) and row.get("tenant_id") == tenant_id and row.get("entity_id") == entity_id.strip():
            return entity_id.strip()
    return None


async def ingest_social_records(
    tenant_id: str, body: SocialRecordsBody, *, signature_verified: bool,
    server_credential: bool = False,
) -> dict[str, int]:
    """Write each record to Bronze and publish it; returns counts."""
    from dependencies.providers import get_registry
    from ingestion.ingestion.validation import scrub_sensitive_fields
    from repositories.lake import BronzeRepository
    from shared.events.events import Event, Topic

    bronze = BronzeRepository("sdk_events")
    provider_identity = f"social.{body.platform}.tenant_records"
    accepted = bindings_kept = bindings_dropped = 0
    bindings: dict[str, str] = {}
    connections: list[dict[str, Any]] = []
    for record in body.records:
        fields = {k: v for k, v in record.fields.items() if k not in _RESERVED_FIELDS}
        fields, _ = scrub_sensitive_fields(fields)
        claimed_entity = fields.pop("canonical_entity_ref", None)
        if record.kind == "identity" and claimed_entity is not None:
            trusted = signature_verified or server_credential
            entity = await _verified_entity(tenant_id, claimed_entity) if trusted else None
            if entity is not None:
                fields["canonical_entity_ref"] = entity
                fields["canonical_entity_binding_basis"] = (
                    "tenant_webhook_signature" if signature_verified
                    else "tenant_server_credential_assertion"
                )
                bindings_kept += 1
                # Key the binding by the canonical social_identity_id the
                # identity projector derives (``<platform>:<account id>``).
                identity_id = fields.get("social_identity_id")
                account_id = fields.get("provider_account_id") or fields.get("account_id")
                if not (isinstance(identity_id, str) and identity_id.strip()):
                    identity_id = (
                        f"{body.platform}:{account_id.strip()}"
                        if isinstance(account_id, str) and account_id.strip() else None
                    )
                if identity_id:
                    bindings[identity_id.strip()] = entity
            else:
                bindings_dropped += 1
        properties = {
            **fields,
            "provider": body.platform,
            "provider_identity": provider_identity,
            "provider_record_id": record.provider_record_id,
            "acquisition_mode": "import",
            "source_scope": "tenant_imported",
            "evidence_basis": "imported_source",
        }
        if record.occurred_at:
            properties.setdefault("observed_at", record.occurred_at)
        event_type = SOCIAL_RECORD_EVENT_TYPES[record.kind]
        event_id = f"social:{body.platform}:{record.kind}:{record.provider_record_id}"
        if record.kind == "content" and (version := fields.get("deleted_at") or fields.get("edited_at")):
            # An edit or a deletion is a new fact about the same post. Under the first one's ID it would be dropped.
            event_id += f":{'deleted' if fields.get('deleted_at') else 'edited'}:{version}"
        if record.kind == "connection":
            connections.append({"event_id": event_id, "fields": fields, "occurred_at": record.occurred_at})
        normalized = {
            "event_id": event_id,
            "tenant_id": tenant_id,
            "event_type": event_type,
            "event_family": "social",
            "properties": properties,
            "context": {"tenantId": tenant_id, "sourceConnectorId": provider_identity},
            "timestamp": record.occurred_at or _now(),
            "received_at": _now(),
            "ingested_at": _now(),
            "batch_id": f"social:{body.platform}:{uuid.uuid4()}",
            "schema_version": "1.0.0",
            "source": "connector",
            "connector_ingress": True,
        }
        attach_server_envelope(
            normalized, ingress_path="social_import", source_type="import", source_provider=body.platform,
            source_native_id=record.provider_record_id)
        await bronze.ingest(
            source="connector",
            source_tag=f"connector:social.{body.platform}:{tenant_id}",
            provider_record_id=event_id,
            payload=normalized,
            schema_version="1.0.0",
            entity_id=properties.get("canonical_entity_ref") or "",
            entity_type="user",
            tenant_id=tenant_id,
        )
        try:
            await get_registry().producer.publish(Event(
                topic=Topic.SDK_EVENTS_VALIDATED, tenant_id=tenant_id,
                source_service="social360.ingest", payload=normalized,
            ))
        except Exception as exc:  # noqa: BLE001 - Bronze is durable; a replay recovers it
            logger.warning("social ingest publish failed: %s", type(exc).__name__)
            metrics.increment("social_ingest_publish_failures_total")
        accepted += 1
    metrics.increment("social_records_ingested_total", accepted)
    promoted: dict[str, int] = {}
    if connections:
        try:
            from services.social360.follows_promotion import promote_follows

            promoted = await promote_follows(tenant_id, connections, bindings, body.platform)
        except Exception as exc:  # noqa: BLE001 - promotion never fails ingestion
            logger.warning("social follows promotion failed: %s", type(exc).__name__)
    return {"accepted": accepted, "identity_bindings_kept": bindings_kept,
            "identity_bindings_dropped": bindings_dropped,
            "follows_promoted": promoted.get("projected", 0) + promoted.get("existing", 0)}


__all__ = ["MAX_RECORDS_PER_REQUEST", "SOCIAL_RECORD_EVENT_TYPES", "SocialRecordsBody",
           "ingest_social_records"]
