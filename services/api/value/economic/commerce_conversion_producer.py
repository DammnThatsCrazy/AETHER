"""Canonical purchase conversions from paid commerce orders (WO-08).

``canonical_conversions`` held only event reports of a purchase: an SDK
``order_completed`` (Silver ``ConversionProjector``, keyed to the raw SDK user
and carrying whatever amount the client sent) or a generic-webhook record. A
paid provider order (Shopify, Stripe) never became a conversion for the
canonical person it belongs to, so Value360 revenue/LTV, Campaign360
conversions, attribution and Outcome360 had no provider-confirmed purchase.

This producer writes one ``purchase`` conversion per paid order reference for
the one canonical person the order belongs to. Joins are exact only:

* the order is admitted to the person through the same exact-reference reader
  Economic360 uses (a tenant canonical activity carrying both the person's key
  and the explicit ``commerce_order_ref``), and that read must be complete;
* every current activity naming the order must resolve to that same canonical
  person; an anonymous, unresolved or second owner writes nothing;
* the ledger order must have one effective revision (see
  ``commerce_value_producer._effective_order``) and at least one payment the
  provider reports ``completed``; no ledger conflict is tolerated, including
  an ``amount_conflict`` (a completed payment whose amount or currency differs
  from the order's);
* refunds count once per provider adjustment ID (``(provider, adjustmentId)``,
  as the ledger keys them), in the order's currency; any other
  adjustment kind, a divergent refund or a currency mismatch writes nothing.

The row is keyed by the commerce order reference exactly as the Silver
projector keys an SDK order event that carries it, so both converge on one
canonical row whichever arrives first; at authority rank 95 the provider
ledger outranks any single event report, so the canonical person and ledger
amounts own the row (the report's evidence is kept). Attribution is queued as
for a Silver-written conversion. A lineaged outcome-truth row records the
purchase for the buyer and, when the order's own activity names exactly one
canonical campaign, for that campaign (an exact campaign-scoped observation,
never attribution credit). Amounts stay in their native currency; the
repository's FX path normalizes them or marks them unconverted.
"""

from __future__ import annotations

import hashlib
import uuid
from decimal import Decimal
from typing import Any, Optional

from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.economic.commerce_conversion_producer")

COMMERCE_CONVERSION_SOURCE = "commerce_order_payment_ledger"
# A provider-reported order with a provider-completed payment outranks any
# single event report of the same purchase (the Silver projector ranks an SDK
# ``order_completed`` at 90), so the canonical person and ledger amounts win.
COMMERCE_CONVERSION_AUTHORITY_RANK = 95
_NAMESPACE = uuid.UUID("6c1f4f0e-3b7a-5d2e-9a41-0c0ffee00001")
#: Ledger reconciliation states that never confirm a purchase: a structural
#: conflict, or a completed payment whose amount/currency differs from the order.
_CONFLICT_STATES = frozenset({"conflict", "amount_conflict"})
_RECOMPUTE_TICKETS_STORE = "commerce_conversion_recompute_tickets"
_MAX_RECOMPUTE_PASSES = 5


def conversion_dedup_key(tenant_id: str, commerce_order_ref: str) -> str:
    """The purchase key for this order (the Silver projector's formula)."""
    return hashlib.sha256(f"{tenant_id}:purchase:{commerce_order_ref}".encode()).hexdigest()


def _skip(reason: str) -> None:
    metrics.increment("commerce_conversion_producer_skipped", labels={"reason": reason})
    return None


def purchase_conversion_row(
    tenant_id: str,
    entity_id: str,
    commerce_order_ref: str,
    facts: list[dict[str, Any]],
    activity_ids: list[str],
) -> Optional[dict[str, Any]]:
    """The conversion row for one order's admitted facts, or None if undeterminable."""
    from value.economic.commerce_value_producer import _amount, _effective_order

    orders: list[dict[str, Any]] = []
    payments: list[dict[str, Any]] = []
    refunds: dict[tuple[str, str], Decimal] = {}
    for fact in facts:
        if fact.get("conflictReason") or fact.get("reconciliationState") in _CONFLICT_STATES:
            return _skip("ledger_conflict")
        kind = str(fact.get("kind") or "")
        if kind == "order":
            orders.append(fact)
        elif kind == "payment":
            payments.append(fact)
        elif kind == "refund":
            amount = _amount(fact.get("amount"))
            refund_id = str(fact.get("sourceRecordId") or fact.get("factId") or "")
            # The ledger identifies an adjustment by (provider, adjustmentId):
            # two providers may reuse one provider-local ID for distinct refunds.
            key = (str(fact.get("provider") or "").strip(), refund_id)
            if amount is None or not refund_id:
                return _skip("invalid_refund")
            if key in refunds and refunds[key] != abs(amount):
                return _skip("divergent_refund")
            refunds[key] = abs(amount)
        elif kind != "settlement":
            return _skip("unsupported_adjustment")
    order = _effective_order(orders) if orders else None
    if order is None:
        return _skip("order_revision_undetermined")
    gross = _amount(order.get("amount"))
    currency = str(order.get("currency") or "").strip().upper()
    if gross is None or not currency:
        return _skip("invalid_order_amount")
    completed = sorted(
        (p for p in payments if str(p.get("lifecycleState") or "") == "completed"),
        key=lambda p: str(p.get("occurredAt") or ""),
    )
    if not completed:
        return _skip("no_completed_payment")
    refund_facts = [f for f in facts if f.get("kind") == "refund"]
    if any(str(f.get("currency") or "").strip().upper() != currency for f in refund_facts):
        return _skip("refund_currency_mismatch")
    refunded = sum(refunds.values(), Decimal("0"))
    if refunded > gross:
        return _skip("refunds_exceed_order")
    net = gross - refunded
    status = "reversed" if refunds and net == 0 else "adjusted" if refunds else "confirmed"
    latest_refund_at = max((str(f.get("occurredAt") or "") for f in refund_facts), default="") or None
    payment = completed[0]
    evidence_ids = sorted(
        {*activity_ids}
        | {str(f.get("evidenceRecordId")) for f in [order, *completed, *refund_facts] if f.get("evidenceRecordId")}
    )
    return {
        "conversion_id": str(uuid.uuid5(_NAMESPACE, f"{tenant_id}:purchase:{commerce_order_ref}")),
        "tenant_id": tenant_id,
        "conversion_type": "purchase",
        "conversion_name": "Paid commerce order",
        "profile_id": entity_id,
        "order_id": commerce_order_ref,
        "payment_id": payment.get("sourceRecordId"),
        "transaction_hash": payment.get("txHash"),
        "external_conversion_id": order.get("providerOrderId"),
        "gross_value": format(gross, "f"),
        "refund_value": format(refunded, "f"),
        "net_value": format(net, "f"),
        "currency": currency,
        "occurred_at": order.get("occurredAt"),
        "confirmed_at": payment.get("occurredAt"),
        "adjusted_at": latest_refund_at if status == "adjusted" else None,
        "reversed_at": latest_refund_at if status == "reversed" else None,
        "conversion_status": status,
        "conversion_source": COMMERCE_CONVERSION_SOURCE,
        "authority_rank": COMMERCE_CONVERSION_AUTHORITY_RANK,
        "deduplication_key": conversion_dedup_key(tenant_id, commerce_order_ref),
        "attribution_eligible": True,
        "evidence_ids": evidence_ids,
        "source_event_id": order.get("revisionId") or order.get("evidenceRecordId"),
        "provenance": {
            "producer": "commerce_conversion_producer",
            "join_basis": "explicit_canonical_profile_scoped_activity_commerce_order_ref",
            "order_provider": order.get("provider"),
            "payment_provider": payment.get("provider"),
            "completed_payments": len(completed),
            "refund_ids": sorted(f"{provider}:{refund_id}" if provider else refund_id
                                 for provider, refund_id in refunds),
        },
    }


async def _order_scope(
    tenant_id: str, commerce_order_ref: str
) -> tuple[Optional[str], set[str], set[str]]:
    """The one canonical person, the campaigns and the SDK users the order's own activity names.

    Every current activity naming the order must resolve to the same canonical
    person (an anonymous, unresolved or second owner yields no owner). The
    campaign IDs are the exact ``campaign_id`` values those activities carry,
    and the SDK users are the exact ``profile_id`` values (the journeys the
    order's activity was compiled into).
    """
    from identity.identity.profile_identity import canonical_entity_for_sdk_user
    from journeys.measurement.repositories.activity_repo import ActivityRepository

    rows = await ActivityRepository().list_commerce_by_order_ref(tenant_id, commerce_order_ref)
    owners: set[Optional[str]] = set()
    campaigns: set[str] = set()
    sdk_users: set[str] = set()
    for row in rows:
        if row.get("campaign_id"):
            campaigns.add(str(row["campaign_id"]))
        profile_id = row.get("profile_id")
        if not isinstance(profile_id, str) or not profile_id:
            continue  # a campaign- or session-only activity names no person
        sdk_users.add(profile_id)
        owners.add(await canonical_entity_for_sdk_user(tenant_id, profile_id))
    if len(owners) != 1 or None in owners:
        return None, campaigns, sdk_users
    return next(iter(owners)), campaigns, sdk_users


#: SDK-user journeys rebuilt per order (an order names one buyer's few ids).
_MAX_BUYER_JOURNEY_REBUILDS = 5


async def _rebuild_buyer_journeys(tenant_id: str, sdk_users: set[str]) -> int:
    """Recompile the order's SDK-user journeys; best-effort, never raises."""
    if not sdk_users or len(sdk_users) > _MAX_BUYER_JOURNEY_REBUILDS:
        return 0
    from journeys.measurement.engine.journey_compiler import JourneyCompiler

    rebuilt = 0
    for user_id in sorted(sdk_users):
        try:
            await JourneyCompiler().compile_for_profile(
                tenant_id, user_id, identity_type="profile", trigger_reason="conversion_received",
            )
            rebuilt += 1
        except Exception as exc:  # noqa: BLE001 - the conversion is already durable
            metrics.increment("commerce_conversion_journey_rebuild_failed")
            logger.warning("buyer journey rebuild failed: %s", type(exc).__name__)
    return rebuilt


def outcome_truth_records(
    row: dict[str, Any], campaign_id: Optional[str]
) -> list[Any]:
    """Observed purchase outcomes for the buyer and, when exact, its one campaign.

    The person's row is the purchase itself (subject ``user``). A campaign row
    is written only for the single canonical campaign the order's own activity
    carries: an exact campaign-scoped observation, not attribution credit.
    """
    from graph.operational_intelligence.models import EntityRef, EvidenceRef
    from shared.backend_interpretation.primitives import OutcomeContextRef, OutcomeTruthRecord

    net = row["net_value"]
    evidence = [
        EvidenceRef(id=row["conversion_id"], type="transaction", source="canonical_conversions",
                    uri=f"store://canonical_conversions/{row['conversion_id']}"),
        *(EvidenceRef(id=evidence_id, type="transaction", source=COMMERCE_CONVERSION_SOURCE)
          for evidence_id in row.get("evidence_ids") or []),
    ]
    common = {
        "tenant_id": row["tenant_id"],
        # A paid order can still be refunded, so the outcome is reversible.
        "state": "reversible",
        "achieved_at": row.get("confirmed_at") or row.get("occurred_at"),
        "value_amount": net,
        "value_currency": row["currency"],
        "value_state": "zero" if Decimal(net) == 0 else "present",
        "claim_type": "observed",
        "evidence_refs": evidence,
        "source_event_ids": [row["source_event_id"]] if row.get("source_event_id") else [],
        "observed_at": row.get("confirmed_at"),
    }
    records = [OutcomeTruthRecord(
        outcome_id=f"conversion:{row['conversion_id']}",
        definition_ref="purchase_conversion",
        subject=EntityRef(kind="user", id=row["profile_id"]),
        **common,
    )]
    if campaign_id:
        records.append(OutcomeTruthRecord(
            outcome_id=f"conversion:{row['conversion_id']}:campaign:{campaign_id}",
            definition_ref="campaign_conversion",
            subject=OutcomeContextRef(kind="campaign", id=campaign_id),
            **common,
        ))
    return records


async def _canonical_campaign(tenant_id: str, campaigns: set[str]) -> Optional[str]:
    if len(campaigns) != 1:
        return None  # none, or ambiguous between campaigns
    from value.economic.economic360_provider import RepositoryCampaignIdentityReader

    campaign_id = next(iter(campaigns))
    canonical = await RepositoryCampaignIdentityReader().is_canonical_campaign(tenant_id, campaign_id)
    return campaign_id if canonical is True else None


async def _withdraw_ledger_conversion(
    repository: Any, tenant_id: str, commerce_order_ref: str, campaigns: set[str],
) -> bool:
    """Withdraw the ledger-confirmed purchase for an order the ledger no longer confirms.

    Only a row this producer owns (``conversion_source`` is the ledger) is
    touched; an SDK or webhook report of the purchase stays as reported. The
    row becomes ``unconfirmed`` (out of every confirmed/adjusted read), its
    active attribution runs are deactivated (so campaign credit stops counting
    it), and the outcome-truth rows it produced (buyer, campaign and
    session-episode scoped) become ``superseded``. A later confirming pass
    rewrites the row, restores its eligibility and queues attribution again.
    """
    existing = await repository.get_by_dedup_key(
        tenant_id, conversion_dedup_key(tenant_id, commerce_order_ref)
    )
    if not isinstance(existing, dict) or existing.get("conversion_source") != COMMERCE_CONVERSION_SOURCE:
        return False
    if existing.get("conversion_status") == "unconfirmed":
        return False
    conversion_id = str(existing.get("conversion_id") or "")
    if not conversion_id:
        return False
    await repository.mark_unconfirmed(tenant_id, conversion_id)
    # Campaign credit summaries read only active runs; the withdrawn purchase's
    # credits stop counting until a reconfirming pass attributes it again.
    from journeys.measurement.repositories.attribution_run_repo import AttributionRunRepository

    await AttributionRunRepository().deactivate_prior_runs(tenant_id, conversion_id)
    metrics.increment("commerce_conversion_producer_withdrawn")
    await _supersede_conversion_outcomes(tenant_id, conversion_id, campaigns)
    return True


async def _supersede_conversion_outcomes(
    tenant_id: str, conversion_id: str, campaigns: set[str],
) -> int:
    """Mark the outcome-truth rows recorded for the conversion ``superseded``.

    Those are the buyer row, the campaign row for any campaign the order's own
    activity names (the only campaign a row can have been written for), and
    the session-episode rows the conversion linker indexed.
    """
    from journeys.measurement.episodes.conversion_linker import EpisodeConversionOutcomeIndex
    from journeys.measurement.outcome.truth_recorder import persist_outcome_truth
    from shared.backend_interpretation.stores import OutcomeTruthStore

    store = OutcomeTruthStore()
    prefix = f"conversion:{conversion_id}"
    outcome_ids = {prefix}
    outcome_ids.update(
        str(link["outcome_id"])
        for link in await EpisodeConversionOutcomeIndex().links_for(tenant_id, conversion_id)
    )
    outcome_ids.update(f"{prefix}:campaign:{campaign_id}" for campaign_id in campaigns)
    superseded = 0
    for outcome_id in sorted(outcome_ids):
        record = await store.get(tenant_id, outcome_id)
        if record is None or record.state == "superseded":
            continue
        await persist_outcome_truth(record.model_copy(update={"state": "superseded"}),
                                    register_correlation=False)
        superseded += 1
    return superseded


async def _supersede_campaign_outcomes(
    tenant_id: str, conversion_id: str, campaigns: set[Any],
) -> int:
    """Supersede the conversion's campaign rows for campaigns that no longer justify one."""
    from journeys.measurement.outcome.truth_recorder import persist_outcome_truth
    from shared.backend_interpretation.stores import OutcomeTruthStore

    store = OutcomeTruthStore()
    superseded = 0
    for campaign_id in sorted(str(c) for c in campaigns if c):
        record = await store.get(tenant_id, f"conversion:{conversion_id}:campaign:{campaign_id}")
        if record is None or record.state == "superseded":
            continue
        await persist_outcome_truth(record.model_copy(update={"state": "superseded"}),
                                    register_correlation=False)
        superseded += 1
    return superseded


async def materialize_entity_conversions(tenant_id: str, entity_id: str) -> int:
    """Upsert purchase conversions for the person's paid orders; returns rows written.

    Concurrent passes for one person can read the ledger at different moments,
    and a stale row carries the same order-derived ``occurred_at``,
    ``source_event_id`` and authority rank as a fresh one, so the repository's
    equal-rank merge would let a pass that read pre-refund evidence and wrote
    last restore the pre-refund value. Each pass therefore claims the person's
    next recompute ticket before it reads (as
    ``materialize_subject_commerce_value`` does) and, after writing, recomputes
    if a later pass has started; the final write is always from a pass that
    read the ledger after every write that triggered a recompute.
    """
    from shared.store import get_store
    from value.economic.commerce_value_producer import _claim_ticket, _ticket_key

    if not tenant_id or not entity_id:
        return 0
    store = get_store(_RECOMPUTE_TICKETS_STORE)
    key = _ticket_key(tenant_id, "entity_conversions", entity_id)
    written = 0
    for _ in range(_MAX_RECOMPUTE_PASSES):
        ticket = await _claim_ticket(store, key)
        written = await _materialize_entity_conversions_once(tenant_id, entity_id)
        latest = await store.get(key)
        if not isinstance(latest, dict) or latest.get("started") == ticket:
            return written
        metrics.increment("commerce_conversion_producer_recompute", labels={"reason": "newer_pass_started"})
    # Still contended: every newer pass runs this same check after it writes.
    return written


async def _materialize_entity_conversions_once(tenant_id: str, entity_id: str) -> int:
    """One ledger read and one upsert pass over the person's paid orders."""
    from journeys.measurement.repositories.conversion_repo import ConversionRepository
    from value.economic.commerce_value_producer import _complete
    from value.economic.journey_operation_evidence import entity_commerce_operation_evidence

    if not tenant_id or not entity_id:
        return 0
    evidence = await entity_commerce_operation_evidence(tenant_id, entity_id)
    if not isinstance(evidence, dict) or not _complete(evidence):
        _skip("partial_evidence")
        return 0
    facts_by_ref: dict[str, list[dict[str, Any]]] = {}
    for fact in evidence.get("payment_facts") or []:
        if isinstance(fact, dict) and fact.get("commerceOrderRef"):
            facts_by_ref.setdefault(str(fact["commerceOrderRef"]), []).append(fact)
    activities_by_ref: dict[str, list[str]] = {}
    source_events_by_ref: dict[str, list[str]] = {}
    for association in evidence.get("association_evidence") or []:
        if isinstance(association, dict) and association.get("commerceOrderRef"):
            order_ref = str(association["commerceOrderRef"])
            activities_by_ref.setdefault(order_ref, []).append(str(association.get("activityId")))
            if association.get("sourceEventId"):
                source_events_by_ref.setdefault(order_ref, []).append(
                    str(association["sourceEventId"])
                )
    repository = ConversionRepository()
    written = 0
    for ref, facts in sorted(facts_by_ref.items()):
        owner, campaigns, sdk_users = await _order_scope(tenant_id, ref)
        if owner != entity_id:
            _skip("order_owner_not_unique")
            continue
        row = purchase_conversion_row(tenant_id, entity_id, ref, facts, activities_by_ref.get(ref, []))
        if row is None:
            # The ledger no longer confirms this order (a later revision put it
            # in conflict, say): withdraw any purchase it confirmed earlier.
            await _withdraw_ledger_conversion(repository, tenant_id, ref, campaigns)
            continue
        await repository.upsert(row)
        written += 1
        # A merge keeps the canonical row's original conversion ID; read it back
        # so attribution and outcome evidence point at the stored conversion.
        persisted = await repository.get_by_dedup_key(tenant_id, row["deduplication_key"]) or row
        # The buyer's journeys are compiled under the SDK user ids the order's
        # activity carries; rebuild them so they record this conversion before
        # attribution looks the journey up.
        await _rebuild_buyer_journeys(tenant_id, sdk_users)
        # Same automatic attribution as the Silver conversion writer
        # (idempotent per dedup key + source event, fail-soft, kill-switched).
        from journeys.measurement.attribution_jobs import queue_conversion_attribution

        await queue_conversion_attribution(persisted)
        # Lineaged outcome truth for Outcome360 (flag-gated by the recorder).
        from journeys.measurement.outcome.truth_recorder import persist_outcome_truth

        campaign_id = await _canonical_campaign(tenant_id, campaigns)
        conversion_id = persisted.get("conversion_id") or row["conversion_id"]
        records = outcome_truth_records({**row, "conversion_id": conversion_id}, campaign_id)
        for record in records:
            await persist_outcome_truth(record, register_correlation=False)
        # A campaign row is justified only while the order names exactly one
        # canonical campaign; once its scope widens or changes, rows written
        # for the other campaigns it names are superseded (never left stale).
        await _supersede_campaign_outcomes(tenant_id, str(conversion_id), campaigns - {campaign_id})
        # Scope the same purchase to the session episodes its own activity
        # events belong to (exact source-event index; best-effort).
        from journeys.measurement.episodes.conversion_linker import link_conversion_episodes

        await link_conversion_episodes(
            tenant_id, records[0], str(conversion_id), source_events_by_ref.get(ref, []),
        )
    if written:
        metrics.increment("commerce_conversion_producer_materialized")
    return written


__all__ = [
    "COMMERCE_CONVERSION_AUTHORITY_RANK",
    "COMMERCE_CONVERSION_SOURCE",
    "conversion_dedup_key",
    "materialize_entity_conversions",
    "outcome_truth_records",
    "purchase_conversion_row",
]
