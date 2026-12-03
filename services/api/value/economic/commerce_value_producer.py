"""Tenant-side computed commerce economics per subject (WO-08).

Economic360's summary reads only computed results, and the only producer of
those for tenant subjects was the Kyber operator gold backfill (ClickHouse, no
tenant route or schedule). So Value360, Account360 and Profile360 value had no
computed economics in normal operation.

This producer writes them from canonical Postgres evidence, as commerce facts
arrive. For one campaign or canonical person it reads the exact commerce orders
and adjustments admitted to that subject, through the same exact-reference
reader Economic360 itself uses (``journey_operation_evidence``): an order is
admitted only through a tenant canonical activity that carries both the
subject's key and the explicit commerce order reference. It then persists, via
the idempotent ``persist_computed_results`` writer (restatements supersede):

* ``measurement.gross_value``: the sum of admitted order totals, one effective
  revision per order reference;
* ``measurement.refunds``: the sum of admitted refunds, once per refund ID;
* ``measurement.net_value``: gross minus refunds.

Those definitions are USD-unit, so the producer writes only when every admitted
amount is USD; any other currency, a partial or truncated read, a ledger error
or an unresolved reference writes nothing (no FX rate is invented and a partial
total is never published). Nothing is attributed: these are the subject's own
observed order values, not campaign-attributed revenue.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any, Iterable, Optional

from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.economic.commerce_value_producer")

_DEFINITIONS = ("measurement.gross_value", "measurement.refunds", "measurement.net_value")


def _amount(value: Any) -> Optional[Decimal]:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return result if result.is_finite() else None


async def _evidence(tenant_id: str, subject_kind: str, subject_id: str) -> Optional[dict[str, Any]]:
    from value.economic.journey_operation_evidence import (
        campaign_commerce_operation_evidence,
        entity_commerce_operation_evidence,
    )

    if subject_kind == "campaign":
        return await campaign_commerce_operation_evidence(tenant_id, subject_id)
    if subject_kind == "entity":
        return await entity_commerce_operation_evidence(tenant_id, subject_id)
    return None


def _complete(evidence: dict[str, Any]) -> bool:
    return not (
        evidence.get("reason")
        or evidence.get("evidence_truncated") is True
        or evidence.get("ledger_read_errors")
        or evidence.get("invalid_ledger_records")
        or evidence.get("unresolved_order_references")
        or evidence.get("invalid_order_reference_count")
    )


def _effective_order(revisions: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """The one order snapshot that stands for an order reference, if determinable.

    The evidence keeps every stored revision of an order so divergent revisions
    stay visible; only one of them is the order's value. Revisions that agree on
    amount and currency are one order. Otherwise the revision with the strictly
    latest source revision time wins (the ledger's own rule); a tie or a missing
    revision time leaves the value undetermined.
    """
    values = {(_amount(r.get("amount")), str(r.get("currency") or "").strip().upper()) for r in revisions}
    if len(values) == 1:
        return revisions[0]
    from value.commerce.order_payment_reconciliation import _time_key

    timed = [(_time_key(r.get("sourceRevisionAt")), r) for r in revisions]
    if any(key == float("-inf") for key, _ in timed):
        return None
    latest = max(key for key, _ in timed)
    winners = [r for key, r in timed if key == latest]
    return winners[0] if len(winners) == 1 else None


def commerce_value_totals(facts: Iterable[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """Gross, refunds and net from admitted facts; None unless determinable, all USD.

    One effective revision counts per commerce order reference, and each refund
    counts once by its adjustment ID. A ledger conflict, an undetermined order
    revision, a refund ID with divergent amounts, an adjustment kind the ledger
    does not define, an invalid amount or a non-USD amount writes nothing.
    """
    orders_by_ref: dict[str, list[dict[str, Any]]] = {}
    refunds_by_id: dict[tuple[str, str], Decimal] = {}
    for fact in facts:
        if not isinstance(fact, dict):
            return None
        if fact.get("conflictReason") or fact.get("reconciliationState") == "conflict":
            return None
        kind = str(fact.get("kind") or "").strip()
        if kind in {"payment", "settlement"}:
            continue  # payments and settlements settle orders; they are not additional value
        if kind not in {"order", "refund"}:
            return None
        amount = _amount(fact.get("amount"))
        if amount is None or str(fact.get("currency") or "").strip().upper() != "USD":
            return None
        ref = str(fact.get("commerceOrderRef") or "")
        if kind == "order":
            orders_by_ref.setdefault(ref, []).append(fact)
            continue
        refund_key = (ref, str(fact.get("sourceRecordId") or fact.get("factId") or ""))
        if refund_key in refunds_by_id and refunds_by_id[refund_key] != abs(amount):
            return None
        refunds_by_id[refund_key] = abs(amount)
    if not orders_by_ref:
        return None
    gross = Decimal("0")
    for revisions in orders_by_ref.values():
        effective = _effective_order(revisions)
        if effective is None:
            return None
        gross += _amount(effective.get("amount"))  # type: ignore[operator]
    refunds = sum(refunds_by_id.values(), Decimal("0"))
    return {"gross": gross, "refunds": refunds, "net": gross - refunds, "orders": len(orders_by_ref)}


async def materialize_subject_commerce_value(
    tenant_id: str, subject_kind: str, subject_id: str,
) -> Optional[dict[str, Any]]:
    """Persist the subject's computed commerce value; returns the writer summary."""
    from shared.computation.context import ComputationContext
    from shared.computation.registry import get_definition
    from shared.computation.runtime import money_result
    from value.economic.computed_results import persist_computed_results

    if not tenant_id or subject_kind not in {"campaign", "entity"} or not subject_id:
        return None
    evidence = await _evidence(tenant_id, subject_kind, subject_id)
    if not isinstance(evidence, dict) or not _complete(evidence):
        metrics.increment("commerce_value_producer_skipped", labels={"reason": "partial_evidence"})
        return None
    totals = commerce_value_totals(evidence.get("payment_facts") or [])
    if totals is None:
        metrics.increment("commerce_value_producer_skipped", labels={"reason": "no_complete_usd_orders"})
        return None
    context = ComputationContext(
        tenant_id=tenant_id, subject_type=subject_kind, subject_id=subject_id, grain="lifetime",
        dimensions={"domain": "commerce", "subject_type": subject_kind, "subject_id": subject_id},
        native_currency="USD", reporting_currency="USD",
    )
    lineage = {
        "source": "commerce_order_payment_ledger",
        "join_basis": evidence.get("join_basis"),
        "admitted_orders": totals["orders"],
    }
    results = [
        money_result(get_definition(definition), context, amount=format(value, "f"),
                     currency="USD", lineage=lineage)
        for definition, value in zip(_DEFINITIONS, (totals["gross"], totals["refunds"], totals["net"]))
    ]
    summary = await persist_computed_results(results, tenant_id=tenant_id)
    metrics.increment("commerce_value_producer_materialized", labels={"subject_kind": subject_kind})
    return summary


async def _subjects_for_activities(activities: Iterable[dict[str, Any]]) -> set[tuple[str, str, str]]:
    from identity.identity.profile_identity import canonical_entity_for_sdk_user

    subjects: set[tuple[str, str, str]] = set()
    for activity in activities:
        if not isinstance(activity, dict) or not activity.get("commerce_order_ref"):
            continue
        tenant_id = activity.get("tenant_id")
        if not isinstance(tenant_id, str) or not tenant_id:
            continue
        if activity.get("campaign_id"):
            subjects.add((tenant_id, "campaign", str(activity["campaign_id"])))
        profile_id = activity.get("profile_id")
        if isinstance(profile_id, str) and profile_id:
            entity = await canonical_entity_for_sdk_user(tenant_id, profile_id)
            if entity:
                subjects.add((tenant_id, "entity", entity))
    return subjects


async def materialize_for_activities(activities: Iterable[dict[str, Any]]) -> int:
    """Best-effort: recompute value for subjects a commerce activity names."""
    written = 0
    try:
        for tenant_id, kind, subject_id in await _subjects_for_activities(list(activities)):
            try:
                if await materialize_subject_commerce_value(tenant_id, kind, subject_id):
                    written += 1
                if kind == "entity":
                    # The person's paid orders also become canonical purchase
                    # conversions (exact order-ref joins; see the producer).
                    from value.economic.commerce_conversion_producer import (
                        materialize_entity_conversions,
                    )

                    await materialize_entity_conversions(tenant_id, subject_id)
            except Exception as exc:  # noqa: BLE001 - economics never fail ingestion
                metrics.increment("commerce_value_producer_failed")
                logger.warning("commerce value materialization failed: %s", type(exc).__name__)
    except Exception as exc:  # noqa: BLE001
        logger.warning("commerce value subject resolution failed: %s", type(exc).__name__)
    return written


async def materialize_for_order_ref(tenant_id: str, commerce_order_ref: str) -> int:
    """After a ledger write, recompute value for subjects whose activity names the order."""
    try:
        from journeys.measurement.repositories.activity_repo import ActivityRepository

        rows = await ActivityRepository().list_commerce_by_order_ref(tenant_id, commerce_order_ref)
    except Exception as exc:  # noqa: BLE001
        logger.warning("commerce value order lookup failed: %s", type(exc).__name__)
        return 0
    return await materialize_for_activities(rows)


__all__ = [
    "commerce_value_totals",
    "materialize_for_activities",
    "materialize_for_order_ref",
    "materialize_subject_commerce_value",
]
