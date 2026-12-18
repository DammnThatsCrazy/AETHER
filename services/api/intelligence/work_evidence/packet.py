"""The evidence packet for one payment exception (pure; no I/O).

A packet links the order, payments, refunds and agent chain that the owning
sources reported under the case's exact commerce reference. It never matches
on amounts, names or times: a record without an exact identifier is not in
the packet, and correlation candidates are listed as candidates, never facts.

The packet is canonical JSON with a SHA-256 digest. Built again from the same
records it has the same digest, so a replay reproduces it.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Mapping, Optional

from .contracts import WorkCase, sha256_digest

PACKET_VERSION = 1

# Which reason codes make which exception class.
CLASS_OF_REASON = {
    "amount_differs": "amount_mismatch",
    "currency_differs": "amount_mismatch",
    "no_payment_for_order": "missing_reference",
    "no_order_for_payment": "missing_reference",
    "pending_payment_only": "missing_reference",
    "two_charges_one_order": "duplicate_charge",
}
# Evidence each class needs before an evaluator can pass anything.
REQUIRED_EVIDENCE = {
    "amount_mismatch": ("order", "completed_payment", "agent_chain"),
    "missing_reference": ("order_or_payment", "agent_chain"),
    "duplicate_charge": ("order", "completed_payment", "second_completed_payment", "agent_chain"),
}


def _fact(kind: str, source_ref: str, grade: str, **values: Any) -> dict[str, Any]:
    return {"kind": kind, "source_ref": source_ref, "grade": grade, **values}


def _payment_ref(p: Mapping[str, Any]) -> str:
    return f"{p.get('provider')}:payment:{p.get('providerPaymentId')}"


def derive_reasons(ledger: Optional[Mapping[str, Any]]) -> tuple[list[str], list[dict[str, Any]]]:
    """Reason codes and contradictions from one exact-reference ledger record."""
    reasons: list[str] = []
    contradictions: list[dict[str, Any]] = []
    if not ledger:
        return reasons, contradictions
    order = ledger.get("order")
    payments = [p for p in (ledger.get("payments") or {}).values() if isinstance(p, dict)]
    completed = [p for p in payments if p.get("status") == "completed"]
    if ledger.get("conflictReason"):
        reasons.append("ledger_conflict")
        contradictions.append({"kind": "ledger_conflict", "reason": ledger["conflictReason"],
                               "source_ref": f"ledger:{ledger.get('commerceOrderRef')}"})
    if not order:
        if payments:
            reasons.append("no_order_for_payment")
    elif not payments:
        reasons.append("no_payment_for_order")
    elif not completed:
        reasons.append("pending_payment_only")
    else:
        if any(p.get("currency") != order.get("currency") for p in completed):
            reasons.append("currency_differs")
        if any(p.get("currency") == order.get("currency") and Decimal(str(p["amount"])) != Decimal(str(order["amount"]))
               for p in completed):
            reasons.append("amount_differs")
        if len(completed) > 1:
            reasons.append("two_charges_one_order")
    # Payment ids are namespaced by provider: a refund links only its own provider's charge.
    ids = {(str(p.get("provider") or "").lower(), p.get("providerPaymentId")) for p in payments}
    for adj in (ledger.get("adjustments") or {}).values():
        if isinstance(adj, dict) and adj.get("adjustmentType") == "refund" and \
                (str(adj.get("provider") or "").lower(), adj.get("reversesPaymentId")) in ids:
            reasons.append("refund_links_charge")
            break
    return list(dict.fromkeys(reasons)), contradictions


def derived_class(reasons: list[str]) -> Optional[str]:
    """The exception class the evidence shows. Duplicate outranks amount, amount outranks missing."""
    classes = {CLASS_OF_REASON[r] for r in reasons if r in CLASS_OF_REASON}
    for cls in ("duplicate_charge", "amount_mismatch", "missing_reference"):
        if cls in classes:
            return cls
    return None


def build_packet(case: WorkCase, ledger: Optional[Mapping[str, Any]], *,
                 chain: Optional[Mapping[str, Any]] = None) -> dict[str, Any]:
    """The canonical evidence packet for ``case`` (same inputs, same digest)."""
    facts: list[dict[str, Any]] = []
    order = (ledger or {}).get("order")
    payments = sorted((p for p in ((ledger or {}).get("payments") or {}).values() if isinstance(p, dict)),
                      key=lambda p: (str(p.get("occurredAt")), str(p.get("providerPaymentId")),
                                     str(p.get("provider"))))
    completed = [p for p in payments if p.get("status") == "completed"]
    if order:
        facts.append(_fact("order", f"{order.get('provider')}:order:{order.get('providerOrderId')}",
                           "provider_reported", amount=order.get("amount"), currency=order.get("currency"),
                           revision_id=order.get("revisionId"), occurred_at=order.get("occurredAt")))
    for p in payments:
        facts.append(_fact("payment", _payment_ref(p), "provider_reported", amount=p.get("amount"),
                           currency=p.get("currency"), status=p.get("status"), occurred_at=p.get("occurredAt")))
    adjustments = sorted((a for a in ((ledger or {}).get("adjustments") or {}).values() if isinstance(a, dict)),
                         key=lambda a: (str(a.get("occurredAt")), str(a.get("adjustmentId")),
                                        str(a.get("provider")), str(a.get("reversesPaymentId"))))
    for a in adjustments:
        facts.append(_fact("refund", f"{a.get('provider')}:refund:{a.get('adjustmentId')}", "provider_reported",
                           amount=a.get("amount"), currency=a.get("currency"),
                           reverses=f"{a.get('provider')}:payment:{a.get('reversesPaymentId')}",
                           occurred_at=a.get("occurredAt")))
    reasons, contradictions = derive_reasons(ledger)
    shown = derived_class(reasons)
    if shown and shown != case.exception_class:
        contradictions.append({"kind": "class_differs", "case_class": case.exception_class, "evidence_class": shown,
                               "source_ref": f"case:{case.case_id}"})
    # Every provider reference the case names must be one the sources reported.
    seen = {f["source_ref"].split(":", 1)[1] for f in facts}
    named = [f"{kind}:{value}" for kind, values in sorted(case.provider_refs.items()) for value in values]
    missing: list[str] = [f"provider_ref:{n}" for n in named if n not in seen]

    chain_summary: Optional[dict[str, Any]] = None
    candidates: list[dict[str, Any]] = []
    if chain and chain.get("observations"):
        observations = chain.get("observations") or []
        chain_summary = {
            "task_ref": (chain.get("task") or {}).get("task_ref"),
            "observations": len(observations),
            "providers": sorted({str(o.get("provider")) for o in observations}),
            "proven_links": len(chain.get("proven_links") or []),
            "gaps": list(chain.get("gaps") or []),
        }
        facts.append(_fact("agent_chain", f"correlation:task:{chain_summary['task_ref']}", "observed",
                           observations=chain_summary["observations"], proven_links=chain_summary["proven_links"]))
        candidates = [{"from": link.get("from"), "to": link.get("to"), "status": link.get("status"),
                       "reason": link.get("reason")} for link in (chain.get("unproven_links") or [])]

    present = {
        "order": bool(order),
        "completed_payment": bool(completed),
        "second_completed_payment": len(completed) > 1,
        "order_or_payment": bool(order or payments),
        "agent_chain": chain_summary is not None,
    }
    required = REQUIRED_EVIDENCE[case.exception_class]
    missing += [f"evidence:{r}" for r in required if not present[r]]
    body = {
        "packet_version": PACKET_VERSION,
        "case_id": case.case_id,
        "case_revision": case.revision,
        "exception_class": case.exception_class,
        "evidence_class": shown,
        "commerce_order_ref": case.commerce_order_ref,
        "ledger_state": (ledger or {}).get("state"),
        "facts": facts,
        "reason_codes": reasons,
        "missing": missing,
        "contradictions": contradictions,
        "candidates": candidates,
        "agent_chain": chain_summary,
        "coverage": {"required": len(required), "present": sum(1 for r in required if present[r])},
        "difference": _difference(order, completed),
    }
    return {**body, "digest": sha256_digest(body)}


def _difference(order: Optional[Mapping[str, Any]], completed: list[Mapping[str, Any]]) -> Optional[dict[str, str]]:
    """Completed payments minus the order total, in the order currency, when every payment shares it."""
    if not order or not completed or any(p.get("currency") != order.get("currency") for p in completed):
        return None
    paid = sum((Decimal(str(p["amount"])) for p in completed), Decimal(0))
    diff = paid - Decimal(str(order["amount"]))
    return {"amount": format(diff.normalize(), "f") if diff != 0 else "0", "currency": str(order.get("currency"))}


def verify_digest(packet: Mapping[str, Any]) -> bool:
    body = {k: v for k, v in packet.items() if k != "digest"}
    return sha256_digest(body) == packet.get("digest")


__all__ = ["CLASS_OF_REASON", "PACKET_VERSION", "REQUIRED_EVIDENCE", "build_packet", "derive_reasons",
           "derived_class", "verify_digest"]
