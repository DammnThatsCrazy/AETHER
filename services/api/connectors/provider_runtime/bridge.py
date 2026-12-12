"""Provider canonical events enter the shared Bronze and outbox transaction.

Pull and webhook ingress persist ``RawProviderRecord`` before calling this
bridge. For each consent-admitted canonical event, ``ingest_many`` commits a
typed Bronze row and an ``SDK_EVENTS_VALIDATED`` outbox row together. The
existing supervised relay retries delivery when ``OUTBOX_RELAY_ENABLED`` is
active. The Bronze row retains the canonical payload for governed replay.
This bridge does not assign graph or Silver fact authority: tenant
connector route admission and downstream writer fencing are separate gates.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Optional

from shared.events.events import Topic
from shared.integration_contracts.events import (
    AetherEvent,
    deterministic_v1_event_id_for_source_record,
)
from shared.integration_contracts.source_relationship import OLYMPUS_SOURCE_TENANT_ID
from shared.logger.logger import get_logger, metrics
from ingestion.ingestion.bronze_bulk import BronzeSDKEvent, OutboxEvent, ingest_many

logger = get_logger("aether.provider_runtime.bridge")


class EventBridge:
    """Consent-gated provider event writer using the shared durable outbox."""

    async def ingest_events(
        self,
        tenant_id: str,
        events: Iterable[AetherEvent],
        *,
        raw_records: Iterable[Any] = (),
    ) -> int:
        """Return the count of newly persisted canonical events.

        ``raw_records`` are the persisted records the events were normalized
        from. Each carries the rights admission that stored it, which the
        Envelope-B projection (``observation_envelope``) cites so a provider
        observation names its source instance, relationship and rights decision.

        Provider raw records have already been stored by the caller. A denied
        canonical event leaves that raw input available for governed replay.
        Any Bronze/outbox failure propagates so pull cursors and webhook inbox
        receipts cannot advance past a missing canonical event. A duplicate
        event keeps its original outbox row and is not queued twice.
        """
        if not tenant_id.strip():
            raise ValueError("tenant_id is required")
        if tenant_id == OLYMPUS_SOURCE_TENANT_ID:
            # Olympus-scope evidence has no tenant pipeline; the raw record stays
            # available for governed replay into an Olympus destination.
            metrics.increment("provider_bridge_olympus_scope_skipped_total")
            return 0

        raw_by_id = {getattr(record, "record_id", ""): record for record in raw_records}
        # WO-15: one tenant surface registry read per call (None when the flag is off).
        from tenancy.surfaces.assignment import registry_for_ingestion

        surface_registry = await registry_for_ingestion(tenant_id)
        surface_accounts: dict[tuple[str, str], str] = {}
        bronze_rows: list[BronzeSDKEvent] = []
        outbox_rows: list[OutboxEvent] = []
        commerce_orders: list[AetherEvent] = []
        # Per-source ingestion outcomes (accepted, duplicate, rejected) feed
        # the source's reliability evaluation (Risk360 source_trust).
        outcomes: list[tuple[str, str, str, Optional[str]]] = []
        sourced_events: list[Optional[str]] = []
        for candidate in events:
            event = candidate
            if event.schema_version == "2":
                # Event models are mutable. Revalidate at the durable boundary
                # so an in-memory mutation cannot break event_id == revision_id.
                event = AetherEvent.model_validate(event.model_dump())
            elif event.schema_version == "1" and event.event_id_needs_stable_fallback:
                event = event.model_copy(
                    update={
                        "event_id": deterministic_v1_event_id_for_source_record(
                            tenant_id=event.tenant_id,
                            provider_identity=event.provider_identity,
                            event_type=event.event_type,
                            source_record_id=event.source_record_id,
                        )
                    }
                )
            if event.tenant_id != tenant_id:
                raise ValueError("provider event tenant does not match ingress tenant")
            if not event.event_id or not event.source_record_id:
                raise ValueError("provider event requires replay-stable identity")
            source_id = _admitted_source_id(raw_by_id.get(event.source_record_id))
            if await self._consent_allows(tenant_id, event) is False:
                if source_id:
                    outcomes.append((source_id, event.event_id, "rejected", "ingress_decision_denied"))
                continue
            sourced_events.append(source_id)

            if event.provider == "shopify" and event.event_type.startswith("commerce.order."):
                commerce_orders.append(event)

            # The outbox transports the original AetherEvent envelope. Both
            # Bronze and outbox apply the shared acquisition sanitizer again;
            # the ingress scrub below runs before this durable dump.
            payload = event.model_dump()
            if surface_registry is not None:
                await _stamp_tenant_surface(payload, event, surface_registry, surface_accounts)
            payload["source"] = event.provider
            payload["source_type"] = "provider"
            envelope = _observation_envelope(payload, raw_by_id.get(event.source_record_id))
            if envelope is not None:
                payload["observation_envelope"] = envelope
            bronze_rows.append(
                BronzeSDKEvent(
                    tenant_id=tenant_id,
                    event_id=event.event_id,
                    schema_version=event.schema_version,
                    batch_id=f"provider:{event.provider_identity}",
                    event_type=event.event_type,
                    event_family=event.event_family,
                    event_timestamp=event.occurred_at,
                    received_at=event.observed_at,
                    session_id="",
                    anonymous_id="",
                    user_id=None,
                    entity_id=event.source_record_id,
                    payload=payload,
                    source=event.provider,
                    source_tag=f"provider:{event.provider_identity}:{event.account_id}",
                )
            )
            outbox_rows.append(
                OutboxEvent(
                    tenant_id=tenant_id,
                    event_id=event.event_id,
                    topic=Topic.SDK_EVENTS_VALIDATED.value,
                    partition_key=event.account_id or tenant_id,
                    payload=payload,
                )
            )

        if not bronze_rows:
            await _record_source_outcomes(tenant_id, outcomes)
            return 0
        result = await ingest_many(bronze_rows, outbox_rows)
        for row, status, source_id in zip(bronze_rows, result.statuses, sourced_events):
            if source_id and status in {"accepted", "duplicate"}:
                outcomes.append((source_id, row.event_id, status, None))
        await _record_source_outcomes(tenant_id, outcomes)
        # Persist reconciliation evidence only after the canonical event and
        # outbox commit succeeds. This remains a side ledger; it does not write
        # graph/Silver facts or infer payment settlement from Shopify status.
        if commerce_orders:
            from value.commerce.order_payment_reconciliation import (
                CommerceOrderPaymentLedger,
            )

            ledger = CommerceOrderPaymentLedger()
            for event in commerce_orders:
                reference = str((event.context or {}).get("commerce_order_ref") or "")
                total = (event.data or {}).get("total") or {}
                if not reference or not isinstance(total, dict):
                    continue
                amount = total.get("amount")
                currency = total.get("currency") or (event.data or {}).get("currency")
                order_id = (event.data or {}).get("order_id")
                if amount is None or currency is None or order_id is None:
                    continue
                await ledger.record_order(
                    tenant_id,
                    commerce_order_ref=reference,
                    provider="shopify",
                    provider_order_id=str(order_id),
                    amount=str(amount),
                    currency=str(currency),
                    revision_id=str(event.event_revision_id or event.event_id),
                    source_revision_at=(
                        str((event.data or {}).get("updated_at"))
                        if (event.data or {}).get("updated_at")
                        else None
                    ),
                    occurred_at=event.occurred_at,
                )
        metrics.increment(
            "provider_runtime_bridge_accepted_total",
            value=result.accepted_count,
        )
        if result.duplicate_count:
            metrics.increment(
                "provider_runtime_bridge_duplicate_total",
                value=result.duplicate_count,
            )
        return result.accepted_count

    async def _consent_allows(self, tenant_id: str, event: AetherEvent) -> bool:
        """Scrub every event and apply the existing provider ingress decision.

        The per-subject receipt check remains flag-gated; the unconditional
        scrub and tenant data-policy decision are never flag-gated.
        """
        from config.settings import settings
        from ingestion.ingestion.generated_registry import EVENT_CONSENT_PURPOSE
        from ingestion.ingestion.validation import (
            evaluate_ingress_decision,
            scrub_sensitive_fields,
        )

        event.data, _ = scrub_sensitive_fields(event.data or {})
        event.context, _ = scrub_sensitive_fields(event.context or {})
        subject = str(event.subject_id or "").strip() or None
        purpose = EVENT_CONSENT_PURPOSE.get(event.event_type)
        if not settings.ingress_consent.provider_runtime_consent_enforcement_enabled:
            subject = purpose = None
        allowed, reason_code, _decisions = await evaluate_ingress_decision(
            tenant_id=tenant_id,
            subject_id=subject,
            anonymous_id=None,
            purpose=purpose,
            fingerprint_obj={"data": event.data, "context": event.context},
        )
        if not allowed:
            logger.warning(
                "provider_runtime_consent_denied event=%s tenant=%s type=%s reason=%s",
                event.event_id,
                tenant_id,
                event.event_type,
                reason_code,
            )
            metrics.increment(
                "provider_runtime_consent_blocked_total",
                labels={"reason": reason_code or "unknown"},
            )
            return False
        return True


def _admitted_source_id(raw_record: Any) -> Optional[str]:
    """The rights-admitted source id stored on a provider raw record, if any."""
    if raw_record is None:
        return None
    from ingestion.ingestion.adapters.provider import _admission

    source_id = str(_admission(raw_record).get("source_id") or "").strip()
    return source_id or None


async def _record_source_outcomes(
    tenant_id: str, outcomes: list[tuple[str, str, str, Optional[str]]]
) -> None:
    if not outcomes:
        return
    from intelligence.risk360.source_reliability import record_outcomes_and_evaluate

    await record_outcomes_and_evaluate(tenant_id, outcomes)


async def _provider_source_account(
    event: AetherEvent, cache: dict[tuple[str, str], str]
) -> Optional[str]:
    """The account value a tenant surface registers for this event's provider account.

    A discovered account record's shop domain when it has one (the value a
    tenant registers for a storefront), else the provider-side account id.
    Read once per (connection, account) per call; a failed read falls back to
    the account id.
    """
    account_id = (event.account_id or "").strip()
    if not account_id:
        return None
    connection_id = str(event.context.get("connection_id") or "").strip()
    key = (connection_id, account_id)
    if key in cache:
        return cache[key]
    value = account_id
    if connection_id:
        try:
            from connectors.provider_runtime.acquisition import ProviderAccountRepository

            record = await ProviderAccountRepository().find(f"{connection_id}:{account_id}")
        except Exception as exc:  # noqa: BLE001 - assignment never blocks the durable write
            logger.info("provider account read failed for surface assignment: %s", type(exc).__name__)
            record = None
        if record is not None and record.tenant_id == event.tenant_id:
            domain = str((record.metadata or {}).get("shop_domain") or "").strip()
            value = domain or value
    cache[key] = value
    return value


def _source_account_realm(payload: dict, event: AetherEvent) -> Optional[str]:
    """The verified provider account realm (``live`` / ``test``) the normalizer stamped, if any.

    A test-account event must never land on a live surface that shares its
    account identifier, so the realm is the surface environment."""
    for context in (event.context or {}, payload.get("context") or {}):
        realm = context.get("source_account_realm") if isinstance(context, dict) else None
        if realm in ("live", "test"):
            return realm
    return None


async def _stamp_tenant_surface(
    payload: dict, event: AetherEvent, registry: Any, cache: dict[tuple[str, str], str]
) -> None:
    """Add ``context.tenant_surface`` from the provider source account (WO-15 step 2g)."""
    from datetime import datetime, timezone

    from tenancy.surfaces.assignment import assign_observed

    account = await _provider_source_account(event, cache)
    try:
        at = datetime.fromisoformat(str(event.observed_at).replace("Z", "+00:00"))
    except ValueError:
        at = datetime.now(timezone.utc)
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    stamp = assign_observed(
        registry, {"provider_source_account": account} if account else {}, at=at,
        environment=_source_account_realm(payload, event), path="provider",
    )
    if stamp is not None:
        context = dict(payload.get("context") or {})
        context["tenant_surface"] = stamp
        payload["context"] = context


def _observation_envelope(payload: dict, raw_record: Any) -> Optional[dict]:
    """The flag-gated Envelope-B projection for one provider event, as on the SDK path.

    Additive: a build failure is counted and the flat row is kept, so envelope
    shape can never stall a pull cursor or a webhook receipt.
    """
    from config.settings import settings

    if not settings.observation_envelope.enabled:
        return None
    try:
        from ingestion.ingestion.adapters.provider import ProviderIngressAdapter

        envelope = ProviderIngressAdapter().build_observation_envelope(payload, raw_record=raw_record)
    except Exception as exc:  # never fail the durable write on the additive projection
        logger.warning("provider observation envelope build failed: %s", type(exc).__name__)
        metrics.increment("provider_bridge_observation_envelope_failed_total")
        return None
    if envelope is None:
        metrics.increment("provider_bridge_observation_envelope_skipped_total")
        return None
    if raw_record is None or envelope.rights is None:
        metrics.increment("provider_bridge_observation_envelope_unattributed_total")
    return envelope.to_bronze_additive()


__all__ = ["EventBridge"]
