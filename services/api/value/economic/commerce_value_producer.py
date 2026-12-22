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

* ``measurement.gross_value``: the sum of admitted order totals, each order
  counted once at its effective revision;
* ``measurement.refunds``: the sum of admitted refunds, once per refund ID;
* ``measurement.net_value``: gross minus refunds.

Those definitions are USD-unit, so the producer writes only when every admitted
amount is USD; any other currency, a partial or truncated read, a ledger error
or an unresolved reference publishes no total (no FX rate is invented and a
partial total is never published), and supersedes any earlier totals for the
subject with ``unavailable`` results so a past amount never reads as current. Nothing is attributed: these are the subject's own
observed order values, not campaign-attributed revenue.
"""

from __future__ import annotations

import hashlib
import json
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


def _order_key(fact: dict[str, Any], index: int) -> tuple[str, ...]:
    """The order a fact is a revision of.

    Ledger facts name the provider order; a fact without one is still a
    revision of the order its explicit commerce reference names (one ledger
    record per reference). A fact with neither is its own order.
    """
    reference = str(fact.get("commerceOrderRef") or "").strip()
    provider_order_id = str(fact.get("providerOrderId") or "").strip()
    if provider_order_id:
        return ("order", reference, str(fact.get("provider") or "").strip(), provider_order_id)
    if reference:
        return ("reference", reference)
    return ("fact", str(index))


def _effective_order(revisions: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """The one order snapshot that stands for an order, if determinable.

    The ledger keeps every revision of an order as its own fact so divergent
    revisions stay visible, but an order is one unit of value. Revisions that
    agree on amount and currency are one order. Otherwise the revisions at the
    latest source revision time stand, and must agree; a time that cannot be
    read leaves the value undetermined.
    """
    from shared.temporal.instant import coerce_utc_lenient

    def value(revision: dict[str, Any]) -> tuple[Optional[Decimal], str]:
        return _amount(revision.get("amount")), str(revision.get("currency") or "").strip().upper()

    if len({value(r) for r in revisions}) == 1:
        return revisions[0]
    timed = []
    for revision in revisions:
        at = coerce_utc_lenient(revision.get("sourceRevisionAt"))
        if at is None:
            return None
        timed.append((at, revision))
    latest = max(at for at, _ in timed)
    winners = [revision for at, revision in timed if at == latest]
    return winners[0] if len({value(r) for r in winners}) == 1 else None


def commerce_value_totals(facts: Iterable[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """Gross, refunds and net from admitted facts; None unless determinable, all USD.

    Each order counts once, at its effective revision, and each refund once by
    its ledger adjustment ID. A ledger conflict (including an amount conflict), an undetermined order
    revision, a refund ID with divergent amounts, an adjustment kind the ledger
    does not define (it records only refunds), an invalid amount or a non-USD
    amount writes nothing.
    """
    orders: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    refunds_by_id: dict[tuple[str, ...], Decimal] = {}
    for index, fact in enumerate(facts):
        if not isinstance(fact, dict):
            return None
        kind = str(fact.get("kind") or "").strip()
        if kind in {"payment", "settlement"}:
            continue  # payments and settlements settle orders; they are not additional value
        if kind not in {"order", "refund"}:
            return None
        if fact.get("conflictReason") or fact.get("reconciliationState") in {"conflict", "amount_conflict"}:
            return None
        amount = _amount(fact.get("amount"))
        if amount is None or str(fact.get("currency") or "").strip().upper() != "USD":
            return None
        if kind == "order":
            orders.setdefault(_order_key(fact, index), []).append(fact)
            continue
        refund_id = str(fact.get("sourceRecordId") or fact.get("factId") or "").strip()
        refund_key = (
            str(fact.get("commerceOrderRef") or "").strip(),
            str(fact.get("provider") or "").strip(),
            refund_id or f"fact:{index}",
        )
        if refund_key in refunds_by_id and refunds_by_id[refund_key] != abs(amount):
            return None
        refunds_by_id[refund_key] = abs(amount)
    if not orders:
        return None
    gross = Decimal("0")
    for revisions in orders.values():
        effective = _effective_order(revisions)
        if effective is None:
            return None
        gross += _amount(effective.get("amount"))  # type: ignore[operator]
    refunds = sum(refunds_by_id.values(), Decimal("0"))
    return {"gross": gross, "refunds": refunds, "net": gross - refunds, "orders": len(orders)}


#: Recompute passes one materialization runs before leaving the subject to
#: the newer pass that keeps superseding it.
_MAX_RECOMPUTE_PASSES = 5
_RECOMPUTE_TICKETS_STORE = "commerce_value_recompute_tickets"


def _ticket_key(tenant_id: str, subject_kind: str, subject_id: str) -> str:
    encoded = json.dumps([tenant_id, subject_kind, subject_id], separators=(",", ":"))
    return "commerce-value:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()


async def _claim_ticket(store: Any, key: str) -> int:
    from shared.store import update_atomically

    def bump(row: Optional[dict[str, Any]]) -> dict[str, Any]:
        started = row.get("started") if isinstance(row, dict) else 0
        return {"started": (started if isinstance(started, int) else 0) + 1}

    return int((await update_atomically(store, key, bump))["started"])


async def materialize_subject_commerce_value(
    tenant_id: str, subject_kind: str, subject_id: str,
) -> Optional[dict[str, Any]]:
    """Persist the subject's computed commerce value; returns the writer summary.

    Concurrent recomputations for one subject can read the evidence at
    different moments, and the writer restates on any changed payload, so a
    pass that read older evidence and wrote last would supersede newer totals.
    Each pass therefore claims the subject's next recompute ticket (an atomic
    counter in the shared store) before it reads, and after writing checks
    whether a later pass has started; if one has, that pass may have written
    first, so this one recomputes. The final write is then always from a pass
    that read the evidence after every write that triggered a recompute.
    """
    from shared.store import get_store

    if not tenant_id or subject_kind not in {"campaign", "entity"} or not subject_id:
        return None
    store = get_store(_RECOMPUTE_TICKETS_STORE)
    key = _ticket_key(tenant_id, subject_kind, subject_id)
    summary: Optional[dict[str, Any]] = None
    for _ in range(_MAX_RECOMPUTE_PASSES):
        ticket = await _claim_ticket(store, key)
        summary = await _materialize_once(tenant_id, subject_kind, subject_id)
        latest = await store.get(key)
        if not isinstance(latest, dict) or latest.get("started") == ticket:
            return summary
        metrics.increment("commerce_value_producer_recompute", labels={"reason": "newer_pass_started"})
    # Still contended: every newer pass runs this same check after it writes.
    return summary


async def _materialize_once(
    tenant_id: str, subject_kind: str, subject_id: str,
) -> Optional[dict[str, Any]]:
    """One evidence read and one persist of the subject's commerce value."""
    from shared.computation.context import ComputationContext
    from shared.computation.registry import get_definition
    from shared.computation.runtime import money_result
    from value.economic.computed_results import persist_computed_results

    evidence = await _evidence(tenant_id, subject_kind, subject_id)
    if not isinstance(evidence, dict):
        return None
    context = ComputationContext(
        tenant_id=tenant_id, subject_type=subject_kind, subject_id=subject_id, grain="lifetime",
        dimensions={"domain": "commerce", "subject_type": subject_kind, "subject_id": subject_id},
        native_currency="USD", reporting_currency="USD",
    )
    lineage: dict[str, Any] = {
        "source": "commerce_order_payment_ledger",
        "join_basis": evidence.get("join_basis"),
    }
    totals = commerce_value_totals(evidence.get("payment_facts") or []) if _complete(evidence) else None
    if totals is None:
        # The current evidence cannot support a total. Supersede any earlier
        # totals for this scope with unavailable results, so a past amount is
        # never presented as the subject's current lifetime value.
        reason = "partial_evidence" if not _complete(evidence) else "no_complete_usd_orders"
        metrics.increment("commerce_value_producer_skipped", labels={"reason": reason})
        results = [
            money_result(get_definition(definition), context, amount=None, currency="USD",
                         lineage={**lineage, "unavailable_reason": reason})
            for definition in _DEFINITIONS
        ]
        return await persist_computed_results(results, tenant_id=tenant_id)
    lineage["admitted_orders"] = totals["orders"]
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
